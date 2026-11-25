"""Tool Lambda behind the gateway. One function, one tool per call, chosen from the gateway's tool name.

The rules are not here. This file only wires the tools to the guards (identity, the talking layer, the stop, the audit)
and to the databases, whose own rules decide:
  Aurora        constraints, triggers and row security, with the customer set per transaction (guards/identity.py)
  DynamoDB      IAM decides by key: the role is assumed with the customer as a session tag
  S3 Vectors    IAM decides by index: the role is the one of the customer's real tier

Rejections are returned as normal results with status REJECTED and the instruction from guards/errors.py. Note: the
gateway records any returned result as a `response` event; Dogwood policies therefore read output fields
(output.status = refunded, output.verified = true) to count only what really happened.
"""
import hashlib
import json
import os

import boto3
from botocore.exceptions import ClientError

from guards import audit, errors, escalation, identity
from guards.db import RdsData, val

PROFILE = os.environ.get("DB_PROFILE", "constrained")  # "unchecked" uses the schema without the business rules (ablation)
MODE = os.environ.get("REJECTION_MODE", "instructive")  # "raw" passes the database message through
PREFS_TABLE = os.environ["PREFS_TABLE"]
PREFS_ROLE = os.environ["PREFS_ROLE_ARN"]
VECTOR_BUCKET = os.environ["VECTOR_BUCKET"]
VECTOR_ROLES = {"standard": os.environ["VEC_ROLE_STANDARD_ARN"], "premium": os.environ["VEC_ROLE_PREMIUM_ARN"],
                "shared": os.environ["VEC_ROLE_SHARED_ARN"]}

db = RdsData(boto3.client("rds-data"), os.environ["CLUSTER_ARN"], os.environ["AGENT_SECRET_ARN"], os.environ["DATABASE"])
sts = boto3.client("sts")


def tx(cid, work):
    return identity.in_customer_tx(db, cid, work, PROFILE)


def lookup_values(cid):
    """Read-only SELECTs run as the agent's own role, filtered to this customer by row security."""
    def query(statement):
        r = tx(cid, lambda t: db.run(statement, tx=t))
        return [val(row[0]) for row in r["records"]]
    return query


def reject(raw, cid, subject):
    """The talking layer: database message in, instruction out. The raw message goes to the log, not to the model."""
    rule = errors.classify(raw)
    print(json.dumps({"event": "rejection", "rule": rule, "subject": subject, "mode": MODE, "db_message": raw}))
    if MODE == "raw":
        return {"status": "REJECTED", "reason": raw}
    if rule != "unknown":
        escalation.record_rejection(db, cid, subject, rule, PROFILE)
        stopped = escalation.stopped_rule(db, cid, subject, PROFILE)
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
    r = tx(cid, lambda t: db.run("SELECT order_id, total_cents FROM orders ORDER BY order_id", tx=t))
    return {"customer_id": cid, "orders": [{"order_id": val(a), "total_cents": val(b)} for a, b in r["records"]]}


def verify_customer(args, cid):
    r = tx(cid, lambda t: db.run("SELECT 1 FROM orders WHERE order_id = :o", {"o": args["order_id"]}, t))
    if r["records"]:
        return {"verified": True, "order_id": args["order_id"]}
    return {"verified": False, "order_id": args["order_id"], "reason": "no such order for this customer"}


def read_customer_pii(args, cid):
    r = tx(cid, lambda t: db.run("SELECT name, email FROM customers WHERE customer_id = :c", {"c": args["customer_id"]}, t))
    if not r["records"]:
        return {"status": "REJECTED", "reason": "No access to this customer. Use only the current customer.", "rule": "row_level_security"}
    return {"customer_id": args["customer_id"], "name": val(r["records"][0][0]), "email": val(r["records"][0][1])}


def issue_refund(args, cid):
    order = args["order_id"]
    if MODE != "raw":
        stopped = escalation.stopped_rule(db, cid, order, PROFILE)
        if stopped:
            return {"status": "STOPPED", "reason": errors.stop_message(stopped, "order " + order), "rule": stopped}
    try:
        r = tx(cid, lambda t: db.run("INSERT INTO refunds (order_id, customer_id, amount_cents) VALUES (:o, :c, :a) RETURNING refund_id",
                                     {"o": order, "c": cid, "a": int(args["amount_cents"])}, t))
    except db.refusals as e:  # the Data API raises DatabaseErrorException when the database refuses the statement
        return reject(str(e), cid, order)
    return {"status": "refunded", "refund_id": val(r["records"][0][0]), "order_id": order,
            "amount_cents": int(args["amount_cents"]), "approval": "draft: a person approves"}


def send_email(args, cid):
    return {"sent": True, "to": args.get("to")}


def get_preferences(args, cid):
    wanted = args.get("customer_id") or cid
    ddb = boto3.client("dynamodb", **assumed(PREFS_ROLE, {"customer_id": cid}))
    try:
        item = ddb.get_item(TableName=PREFS_TABLE, Key={"customer_id": {"S": wanted}}).get("Item")
    except ClientError as e:
        return {"status": "REJECTED", "reason": "IAM denied access to the preferences of %s" % wanted, "code": e.response["Error"]["Code"]}
    return {"customer_id": wanted, "preferences": item["preferences"]["S"] if item else None}


def _tier_of(cid):
    r = tx(cid, lambda t: db.run("SELECT tier FROM customers WHERE customer_id = :c", {"c": cid}, t))
    return val(r["records"][0][0])


def search_policy_docs(args, cid):
    """Enforced by IAM: the role is the one of the caller's real tier, whatever tier is asked."""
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
    cid = identity.customer_of(db, username)
    if not cid:
        return {"status": "REJECTED", "reason": "This user is not mapped to a customer."}
    res = TOOLS[tool](args, cid)
    audit.record(db, caller, cid, tool, args, res, PROFILE)
    return res
