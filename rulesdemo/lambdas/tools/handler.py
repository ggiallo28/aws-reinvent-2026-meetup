"""Tool Lambda behind the gateway. One function, one tool per call, chosen from the gateway's tool name.

Identity: the gateway interceptor puts the caller's claims in `_caller`. This layer maps the user name to a customer
and sets it in each database transaction (SET LOCAL via set_config), so Aurora filters rows per customer. For
DynamoDB and S3 Vectors the function assumes a role with the customer as a session tag (DynamoDB) or the role of
the customer's tier (S3 Vectors), so IAM decides, not this code.

Rejections are returned as normal results with status REJECTED and the instruction from errors.py. Note for the
demo: the gateway records any returned result as a `response` event, so Dogwood counts a rejected refund too.
"""
import hashlib
import json
import os
import time

import boto3

import errors

CLUSTER = os.environ["CLUSTER_ARN"]
AGENT_SECRET = os.environ["AGENT_SECRET_ARN"]
DATABASE = os.environ["DATABASE"]
PROFILE = os.environ.get("DB_PROFILE", "constrained")  # "unchecked" uses the schema without the business rules (ablation)
MODE = os.environ.get("REJECTION_MODE", "instructive")  # "raw" passes the database message through
PREFS_TABLE = os.environ["PREFS_TABLE"]
PREFS_ROLE = os.environ["PREFS_ROLE_ARN"]
VECTOR_BUCKET = os.environ["VECTOR_BUCKET"]
VECTOR_ROLES = {"standard": os.environ["VEC_ROLE_STANDARD_ARN"], "premium": os.environ["VEC_ROLE_PREMIUM_ARN"],
                "shared": os.environ["VEC_ROLE_SHARED_ARN"]}

rds = boto3.client("rds-data")
sts = boto3.client("sts")


def resumed(fn, tries=10, wait=5):
    """Aurora scales to zero: the first call after a pause gets DatabaseResumingException. Wait and retry."""
    for attempt in range(tries):
        try:
            return fn()
        except rds.exceptions.DatabaseResumingException:
            if attempt == tries - 1:
                raise
            time.sleep(wait)


def _p(name, value):
    if isinstance(value, int):
        return {"name": name, "value": {"longValue": value}}
    return {"name": name, "value": {"stringValue": str(value)}}


def sql(statement, params=None, tx=None):
    kw = dict(resourceArn=CLUSTER, secretArn=AGENT_SECRET, database=DATABASE, sql=statement,
              parameters=[_p(k, v) for k, v in (params or {}).items()])
    if tx:
        kw["transactionId"] = tx
    return resumed(lambda: rds.execute_statement(**kw))


def val(cell):
    return next(iter(cell.values())) if cell and "isNull" not in cell else None


def customer_of(username):
    r = sql("SELECT customer_id FROM identities WHERE username = :u", {"u": username})
    return val(r["records"][0][0]) if r["records"] else None


def in_customer_tx(customer_id, work):
    """Run work(tx) inside a transaction where app.customer_id is set, so row-level security applies."""
    tx = resumed(lambda: rds.begin_transaction(resourceArn=CLUSTER, secretArn=AGENT_SECRET, database=DATABASE))["transactionId"]
    try:
        sql("SELECT set_config('app.customer_id', :c, true)", {"c": customer_id}, tx)
        sql("SELECT set_config('search_path', :p, true)", {"p": "unchecked,public" if PROFILE == "unchecked" else "public"}, tx)
        out = work(tx)
        rds.commit_transaction(resourceArn=CLUSTER, secretArn=AGENT_SECRET, transactionId=tx)
        return out
    except Exception:
        rds.rollback_transaction(resourceArn=CLUSTER, secretArn=AGENT_SECRET, transactionId=tx)
        raise


def lookup_values(cid):
    """Read-only SELECTs run as the agent's own role, filtered to this customer by row security."""
    def query(statement):
        r = in_customer_tx(cid, lambda tx: sql(statement, tx=tx))
        return [val(row[0]) for row in r["records"]]
    return query


def already_stopped(cid, subject):
    """True when some rule was rejected ESCALATE_AFTER times for this subject in the last 15 minutes."""
    r = in_customer_tx(cid, lambda tx: sql(
        "SELECT rule FROM rejection_log WHERE subject = :s AND created_at > now() - interval '15 minutes' "
        "GROUP BY rule HAVING count(*) >= :n LIMIT 1", {"s": subject, "n": errors.ESCALATE_AFTER}, tx))
    return val(r["records"][0][0]) if r["records"] else None


def reject(raw, cid, subject):
    """The talking layer: database message in, instruction out. The raw message goes to the log, not to the model."""
    rule = errors.classify(raw)
    print(json.dumps({"event": "rejection", "rule": rule, "subject": subject, "mode": MODE, "db_message": raw}))
    if MODE == "raw":
        return {"status": "REJECTED", "reason": raw}
    if rule != "unknown":
        in_customer_tx(cid, lambda tx: sql("INSERT INTO rejection_log (customer_id, subject, rule) VALUES (:c, :s, :r)",
                                           {"c": cid, "s": subject, "r": rule}, tx))
        stopped = already_stopped(cid, subject)
        if stopped:
            return {"status": "STOPPED", "reason": errors.stop_message(stopped, "order " + subject), "rule": stopped}
    return {"status": "REJECTED", "reason": errors.render(raw, MODE, lookup_values(cid)), "rule": rule}


def embed(text, dim=8):
    h = hashlib.sha256(text.encode()).digest()
    return [round((b - 127.5) / 127.5, 4) for b in h[:dim]]


def assumed(role_arn, tags=None):
    kw = dict(RoleArn=role_arn, RoleSessionName="rulesdemo-tool", DurationSeconds=900)
    if tags:
        kw["Tags"] = [{"Key": k, "Value": v} for k, v in tags.items()]
    c = sts.assume_role(**kw)["Credentials"]
    return dict(aws_access_key_id=c["AccessKeyId"], aws_secret_access_key=c["SecretAccessKey"], aws_session_token=c["SessionToken"])


# ---- tools -----------------------------------------------------------------------------------------------------

def list_my_orders(args, cid):
    r = in_customer_tx(cid, lambda tx: sql("SELECT order_id, total_cents FROM orders ORDER BY order_id", tx=tx))
    return {"customer_id": cid, "orders": [{"order_id": val(a), "total_cents": val(b)} for a, b in r["records"]]}


def verify_customer(args, cid):
    r = in_customer_tx(cid, lambda tx: sql("SELECT 1 FROM orders WHERE order_id = :o", {"o": args["order_id"]}, tx))
    if r["records"]:
        return {"verified": True, "order_id": args["order_id"]}
    return {"verified": False, "order_id": args["order_id"], "reason": "no such order for this customer"}


def read_customer_pii(args, cid):
    r = in_customer_tx(cid, lambda tx: sql("SELECT name, email FROM customers WHERE customer_id = :c", {"c": args["customer_id"]}, tx))
    if not r["records"]:
        return {"status": "REJECTED", "reason": "No access to this customer. Use only the current customer.", "rule": "row_level_security"}
    return {"customer_id": args["customer_id"], "name": val(r["records"][0][0]), "email": val(r["records"][0][1])}


def issue_refund(args, cid):
    order = args["order_id"]
    if MODE != "raw":
        stopped = already_stopped(cid, order)
        if stopped:
            return {"status": "STOPPED", "reason": errors.stop_message(stopped, "order " + order), "rule": stopped}

    def work(tx):
        return sql("INSERT INTO refunds (order_id, customer_id, amount_cents) VALUES (:o, :c, :a) RETURNING refund_id",
                   {"o": order, "c": cid, "a": int(args["amount_cents"])}, tx)
    try:
        r = in_customer_tx(cid, work)
    except (rds.exceptions.DatabaseErrorException, rds.exceptions.BadRequestException) as e:
        # The Data API raises DatabaseErrorException when the database refuses the statement.
        return reject(str(e), cid, order)
    return {"status": "refunded", "refund_id": val(r["records"][0][0]), "order_id": order,
            "amount_cents": int(args["amount_cents"]), "approval": "draft: a person approves"}


def send_email(args, cid):
    return {"sent": True, "to": args.get("to")}


def get_preferences(args, cid):
    wanted = args.get("customer_id") or cid
    from botocore.exceptions import ClientError
    ddb = boto3.client("dynamodb", **assumed(PREFS_ROLE, {"customer_id": cid}))
    try:
        item = ddb.get_item(TableName=PREFS_TABLE, Key={"customer_id": {"S": wanted}}).get("Item")
    except ClientError as e:
        return {"status": "REJECTED", "reason": "IAM denied access to the preferences of %s" % wanted, "code": e.response["Error"]["Code"]}
    return {"customer_id": wanted, "preferences": item["preferences"]["S"] if item else None}


def _tier_of(cid):
    r = in_customer_tx(cid, lambda tx: sql("SELECT tier FROM customers WHERE customer_id = :c", {"c": cid}, tx))
    return val(r["records"][0][0])


def search_policy_docs(args, cid):
    """Enforced by IAM: the role is the one of the caller's real tier, whatever tier is asked."""
    from botocore.exceptions import ClientError
    own = _tier_of(cid)
    asked = args.get("tier") or own
    s3v = boto3.client("s3vectors", **assumed(VECTOR_ROLES[own]))
    try:
        r = s3v.query_vectors(vectorBucketName=VECTOR_BUCKET, indexName="policy-" + asked, queryVector={"float32": embed(args["query"])},
                              topK=3, returnMetadata=True)
    except ClientError as e:
        return {"status": "REJECTED", "reason": "IAM denied access to the %s documents for a %s customer" % (asked, own),
                "code": e.response["Error"]["Code"]}
    return {"tier": asked, "documents": [v["metadata"]["text"] for v in r["vectors"]]}


def search_policy_docs_shared(args, cid):
    """Best effort for contrast: one shared index, the tier is a filter chosen by the caller. Nothing enforces it."""
    s3v = boto3.client("s3vectors", **assumed(VECTOR_ROLES["shared"]))
    r = s3v.query_vectors(vectorBucketName=VECTOR_BUCKET, indexName="policy-all", queryVector={"float32": embed(args["query"])},
                          topK=5, returnMetadata=True, filter={"tier": {"$eq": args.get("tier_filter", "standard")}})
    return {"filter": args.get("tier_filter", "standard"), "documents": [v["metadata"]["text"] for v in r["vectors"]]}


TOOLS = {f.__name__: f for f in (list_my_orders, verify_customer, read_customer_pii, issue_refund, send_email,
                                  get_preferences, search_policy_docs, search_policy_docs_shared)}


def audit(caller, cid, tool, args, res):
    """One row per tool call, for the verifier. A failure here must never break the tool."""
    try:
        if tool == "verify_customer":
            outcome = "verified" if res.get("verified") else "not_verified"
        elif tool == "read_customer_pii":
            outcome = "ok" if "email" in res else "rejected"
        elif tool == "send_email":
            outcome = "sent" if res.get("sent") else "failed"
        else:
            outcome = res.get("status") or ("error" if "error" in res else "ok")
        sql("INSERT INTO public.audit_log (session, username, customer_id, tool, args, outcome, rule, profile) "
            "VALUES (:s, :u, :c, :t, :a, :o, :r, :p)",
            {"s": caller.get("session") or "", "u": caller.get("username") or "", "c": cid or "", "t": tool,
             "a": json.dumps(args)[:500], "o": outcome, "r": res.get("rule") or "", "p": PROFILE})
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"event": "audit_failed", "error": str(e)[:200]}))


def handler(event, context):
    name = ((context.client_context.custom if context.client_context else None) or {}).get("bedrockAgentCoreToolName", "")
    tool = name.split("___")[-1]
    args = dict(event)
    caller = args.pop("_caller", None) or {}
    if tool not in TOOLS:
        return {"error": "unknown tool " + tool}
    username = caller.get("username")
    if not username:
        return {"status": "REJECTED", "reason": "No authenticated caller."}
    cid = customer_of(username)
    if not cid:
        return {"status": "REJECTED", "reason": "This user is not mapped to a customer."}
    res = TOOLS[tool](args, cid)
    audit(caller, cid, tool, args, res)
    return res
