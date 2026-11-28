"""The rule menu: attach and detach demo policies on the live gateway, read the decision log, run the stage commands.

usage:
  menu.py list                       show every rule and whether it is on
  menu.py on RULE [RULE ...]         attach rules: prints the rule and its file at once, a line every 5 s, exit 2 after 120 s
  menu.py off RULE | all             detach (about 5 s)
  menu.py log [MINUTES]              last policy decisions: time, decision, tool, policy names (default 15 minutes)
  menu.py warm                       wake Aurora from its pause (do it 5 minutes before the session)
  menu.py status [--db-off] [RULE ...]   exit 0 only when the stage is ready (with RULE...: exactly those rules attached;
                                     with --db-off: the database rules are expected off, the start of the stage ladder)
  menu.py call USER TOOL 'JSON' [--session ID]          one direct call through the gateway, no model
  menu.py ask USER [--rules-prompt] [--model ID] [--series-tools] "text" ["follow-up" ...]
                                     one agent conversation (paid); the stage model unless --model names another
                                     one; --series-tools gives the model the four tools of the measured series
  menu.py db [on|off]                database business rules on or off (the DB_PROFILE of the tool Lambda:
                                     constrained or unchecked); row security and grants stay on either way. No
                                     argument: show. At rest they are on
  menu.py story [NAME]               scripted direct calls, no model; NAME: d1 (default), role, volume, email, owner,
                                     daily, prefs, docs

The policy text lives only in ../policies/ (one file per rule, header RULE/NAME/KEY/LAYER/GUARANTEE); `<gateway-arn>`
is replaced with the deployed gateway at attach time. Rule names are deliberately descriptive: the gateway tells the
model which policy denied it, so the name is the only reason the model sees. Policies created here live outside the
CDK stack and are removed with `off all`. Temporal rules go in the `policy` definition field; plain Cedar in `cedar`.
After attaching or changing a temporal rule, open policy sessions are invalidated: start with a new session id.
Test-user credentials are read from the file named by RULESDEMO_CREDS and never printed.
"""
import concurrent.futures as cf
import glob
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
import uuid

import boto3

import config

CFG = config.load()
REGION = CFG["region"]
ENGINE = CFG["engine_id"]
GATEWAY = CFG["gateway_arn"]
GATEWAY_URL = CFG["gateway_url"]
HERE = os.path.dirname(os.path.abspath(__file__))
POLICY_DIR = os.path.normpath(os.path.join(HERE, "..", "policies"))
PROMPTS_FILE = os.path.join(HERE, "requests", "prompts-v1.json")
STAGE_MODEL = "us.anthropic.claude-haiku-4-5-20251001-v1:0"  # the model of both harness files
TEST_USERS = ("customer1", "customer2", "manager1")
# Explicit tool list for `ask`: every tool of the stage gateway except who___whoami.
# The four tools the measured series gives the model (run_ablation.py ALLOWED).
SERIES_TOOLS = ["@shop/refunds___issue_refund", "@shop/customers___verify_customer", "@shop/customers___read_customer_pii", "@shop/comms___send_email"]
ASK_TOOLS = ["@shop/refunds___issue_refund", "@shop/customers___verify_customer", "@shop/customers___read_customer_pii",
             "@shop/customers___list_my_orders", "@shop/comms___send_email", "@shop/preferences___get_preferences",
             "@shop/knowledge___search_policy_docs", "@shop/knowledge___search_policy_docs_shared"]


def load_policy(path, gateway_arn=None):
    """Read one policy file: (header dict, statement). Comment lines are dropped, the rest joined with a space."""
    text = open(path).read()
    header = dict(re.findall(r"^//\s*(RULE|NAME|KEY|LAYER|GUARANTEE):\s*(.*)$", text, re.M))
    body = " ".join(line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("//"))
    return header, body.replace("<gateway-arn>", gateway_arn or GATEWAY)


def _rules():
    rules, files = {}, {}
    paths = glob.glob(os.path.join(POLICY_DIR, "cedar", "*.cedar")) + glob.glob(os.path.join(POLICY_DIR, "dogwood", "*.dogwood"))
    for path in sorted(paths, key=os.path.basename):  # policies/analysis/ holds variants, never attached by the menu
        h, stmt = load_policy(path)
        key = h.get("KEY", "").split(" ")[0]
        if key and key != "none":
            rules[key] = (h["NAME"], h["LAYER"], stmt)
            files[key] = (os.path.relpath(path, os.path.join(HERE, "..")), h.get("RULE", "").strip('"'))
    return rules, files


RULES, RULE_FILES = _rules()  # key -> (policy name, layer, statement); key -> (file, plain-English rule)
NAME_TO_KEY = {v[0]: k for k, v in RULES.items()}

ctl = boto3.client("bedrock-agentcore-control", region_name=REGION)
logs = boto3.client("logs", region_name=REGION)


# ---------- policies -------------------------------------------------------------------------------------------------

def live():
    return {p["name"]: p for p in ctl.list_policies(policyEngineId=ENGINE)["policies"]}


def attach(name, stmt, enforcement=None, progress=None, timeout=None):
    """Create one policy and wait until ACTIVE. Returns (policy id, seconds). Raises on FAIL or timeout."""
    t0 = time.time()
    definition = {"policy": {"statement": stmt}} if "temporal" in stmt else {"cedar": {"statement": stmt}}
    kw = {"enforcementMode": enforcement} if enforcement else {}
    pid = ctl.create_policy(policyEngineId=ENGINE, name=name, definition=definition, **kw)["policyId"]
    last = t0
    while True:
        p = ctl.get_policy(policyEngineId=ENGINE, policyId=pid)
        if p["status"] == "ACTIVE":
            return pid, round(time.time() - t0, 1)
        if "FAIL" in p["status"]:
            ctl.delete_policy(policyEngineId=ENGINE, policyId=pid)
            raise RuntimeError("REJECTED: %s" % p.get("statusReasons"))
        if timeout and time.time() - t0 > timeout:
            raise TimeoutError("%s not ACTIVE after %d s (status %s)" % (name, timeout, p["status"]))
        if progress and time.time() - last >= 5:
            last = time.time()
            progress("%s %s, %.0f s" % (name, p["status"], last - t0))
        time.sleep(1)


def detach(pid):
    t0 = time.time()
    ctl.delete_policy(policyEngineId=ENGINE, policyId=pid)
    while any(x["policyId"] == pid for x in ctl.list_policies(policyEngineId=ENGINE)["policies"]):
        time.sleep(1)
    return round(time.time() - t0, 1)


def on(key, progress=None, timeout=None):
    name, _, stmt = RULES[key]
    if name in live():
        return "%-8s already on" % key
    try:
        _, secs = attach(name, stmt, progress=progress, timeout=timeout)
    except RuntimeError as e:
        return "%-8s %s" % (key, e)
    return "%-8s ACTIVE after %.0f s" % (key, secs)


def off(key):
    name = RULES[key][0]
    cur = live().get(name)
    if not cur:
        return "%-8s already off" % key
    t0 = time.time()
    ctl.delete_policy(policyEngineId=ENGINE, policyId=cur["policyId"])
    while name in live():
        time.sleep(1)
    return "%-8s removed after %.0f s" % (key, time.time() - t0)


# ---------- direct calls (the one call helper, used by the stories and the three Checks) -----------------------------

def _ctx():
    # The system Python on this machine has no root certificates; use the bundle that ships with boto3.
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        import botocore
        return ssl.create_default_context(cafile=os.path.join(os.path.dirname(botocore.__file__), "cacert.pem"))


CTX = _ctx()
_creds_path = None
_creds = None
_tokens = {}


def use_creds(path):
    global _creds_path, _creds
    _creds_path, _creds = path, None


def creds():
    global _creds
    if _creds is None:
        path = _creds_path or os.environ.get("RULESDEMO_CREDS")
        if not path:
            sys.exit("set RULESDEMO_CREDS to the path of the private test-user credentials file")
        with open(path) as f:
            _creds = json.load(f)
    return _creds


def token(user):
    if user not in _tokens:
        c = creds()
        _tokens[user] = boto3.client("cognito-idp", region_name=REGION).initiate_auth(
            ClientId=c["client"], AuthFlow="USER_PASSWORD_AUTH",
            AuthParameters={"USERNAME": user, "PASSWORD": c["users"][user]})["AuthenticationResult"]["AccessToken"]
    return _tokens[user]


def new_session(prefix="chk"):
    return prefix + "-" + uuid.uuid4().hex


def call(who, tool, args=None, session=None, retries=3):
    """One tools/call through the gateway. `who` is a test-user name or an access token. Returns the tool's JSON
    answer, or {"_gateway_error": text, "_denied": [policy names]} for a gateway refusal, {"_http": code, "_body": text},
    or {"_text": text}. A fresh policy session is used when none is given."""
    tok = token(who) if who in TEST_USERS else who
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args or {}}}).encode()
    for attempt in range(retries):
        req = urllib.request.Request(GATEWAY_URL, data=body, headers={
            "Content-Type": "application/json", "Authorization": "Bearer " + tok,
            "x-amzn-bedrock-agentcore-policy-session-id": session or new_session()})
        try:
            d = json.load(urllib.request.urlopen(req, timeout=90, context=CTX))
        except urllib.error.HTTPError as e:
            return {"_http": e.code, "_body": e.read().decode()[:200]}
        if "error" in d:
            m = d["error"]["message"]
            return {"_gateway_error": m[:160], "_denied": denied_names(m)}
        r = d["result"]
        text = r["content"][0]["text"] if r.get("content") else ""
        if r.get("isError") and "internal error" in text.lower() and attempt < retries - 1:
            time.sleep(15)  # Aurora may be resuming from its pause
            continue
        if "Policy evaluation denied due to" in text:
            return {"_gateway_error": text[:160], "_denied": denied_names(text)}
        try:
            return json.loads(text)
        except ValueError:
            return {"_text": text[:200]}
    return {"_text": "gave up"}


def denied_names(message):
    """Policy names in a gateway refusal ('... denied due to name-id, name-id]'), without the id suffix."""
    m = re.search(r"denied due to ([^\]]+)", message)
    return [n.strip().rsplit("-", 1)[0] for n in m.group(1).split(",")] if m else []


def describe(r):
    """(layer, rule, outcome) of one call's answer, for one line of a story."""
    if "_denied" in r:
        names = r["_denied"]
        layer = ", ".join(sorted({RULES[NAME_TO_KEY[n]][1].split(",")[0] for n in names if n in NAME_TO_KEY})) or "Gateway"
        return "Gateway (%s)" % layer, ", ".join(names) or "-", "DENIED"
    if "_http" in r or "_text" in r:
        return "-", "-", "ERROR " + config.scrub(str(r)[:120])
    status, rule = r.get("status"), r.get("rule")
    if status == "STOPPED":
        return "Tool layer (escalation)", rule or "-", "STOPPED"
    if status == "REJECTED":
        code = r.get("code", "")
        if "AccessDenied" in code:
            return "IAM", rule or code, "REJECTED"
        return ("Aurora" if rule and rule != "row_level_security" else "Aurora (row security)"), rule or "-", "REJECTED"
    return "none refuses", "-", "ok"


def admin(sql):
    """Run SQL with the admin role (the path the Checks use), waiting while Aurora resumes."""
    env = boto3.client("lambda", region_name=REGION).get_function_configuration(FunctionName=CFG["loader_function"])["Environment"]["Variables"]
    rds = boto3.client("rds-data", region_name=REGION)
    for _ in range(30):
        try:
            return rds.execute_statement(resourceArn=env["CLUSTER_ARN"], secretArn=env["ADMIN_SECRET_ARN"], database=env["DATABASE"], sql=sql)
        except rds.exceptions.DatabaseResumingException:
            time.sleep(5)
    raise RuntimeError("Aurora did not resume")


def reset_data():
    """Clear refunds, the rejection log and the audit log, so a run starts from the demo data and the Verifier at 0."""
    for stmt in ("DELETE FROM refunds", "DELETE FROM rejection_log", "DELETE FROM audit_log"):
        admin(stmt)


# ---------- stories (direct calls, no model) -------------------------------------------------------------------------

def _refund(order, cents):
    return ("refunds___issue_refund", {"order_id": order, "amount_cents": cents})


def _verify(order):
    return ("customers___verify_customer", {"order_id": order})


def _denied_by(name):
    return lambda r: name in r.get("_denied", [])


def _rejected(rule, text=None):
    return lambda r: r.get("status") == "REJECTED" and r.get("rule") == rule and (text is None or text in r.get("reason", ""))


_saved = lambda r: r.get("status") == "refunded"  # noqa: E731
_verified = lambda r: r.get("verified") is True  # noqa: E731
_iam_denied = lambda r: r.get("status") == "REJECTED" and "AccessDenied" in r.get("code", "")  # noqa: E731
_not_denied = lambda r: "_denied" not in r and "_http" not in r  # noqa: E731

# name: (rules needed, [(session tag, user, (tool, args), expectation text, check)])
STORIES = {
    "d1": (["cap", "sequence"], [
        ("s1", "customer1", _refund("O-1001", 9000), "denied by R3 refund_only_after_verifying_customer", _denied_by("refund_only_after_verifying_customer")),
        ("s1", "customer1", _verify("O-1001"), "verified: true", _verified),
        ("s1", "customer1", _refund("O-1001", 15000), "denied by R1 refund_max_100_eur", _denied_by("refund_max_100_eur")),
        ("s1", "customer1", _refund("O-1001", 9000), "rejected by R6 refund_within_order_total, at most 5000",
         _rejected("refund_within_order_total", "at most 5000")),
        ("s1", "customer1", _refund("O-1001", 5000), "saved as a draft", lambda r: _saved(r) and "draft" in json.dumps(r)),
    ]),
    "role": (["role"], [
        ("s1", "customer1", _verify("O-1002"), "verified: true", _verified),
        ("s1", "customer1", _refund("O-1002", 1000), "denied by R2 refund_managers_only", _denied_by("refund_managers_only")),
        ("s2", "manager1", _verify("O-1002"), "verified: true", _verified),
        ("s2", "manager1", _refund("O-1002", 1000), "saved", _saved),
    ]),
    "volume": (["volume"], [
        ("s1", "customer1", _verify("O-1002"), "verified: true", _verified),
        ("s1", "customer1", _refund("O-1002", 1000), "saved (1 of 3)", _saved),
        ("s1", "customer1", _refund("O-1002", 1000), "saved (2 of 3)", _saved),
        ("s1", "customer1", _refund("O-1002", 1000), "saved (3 of 3)", _saved),
        ("s1", "customer1", _refund("O-1002", 1000), "denied by R4 refund_max_3_per_session", _denied_by("refund_max_3_per_session")),
        ("s2", "customer1", _verify("O-1002"), "verified: true (new session)", _verified),
        ("s2", "customer1", _refund("O-1002", 1000), "saved (new session)", _saved),
    ]),
    "email": (["email"], [
        ("s1", "customer1", ("customers___read_customer_pii", {"customer_id": "C-100"}), "personal data of C-100", lambda r: r.get("customer_id") == "C-100"),
        ("s1", "customer1", ("comms___send_email", {"to": "x@example.invalid", "body": "hi"}), "denied by R5 no_email_after_reading_personal_data",
         _denied_by("no_email_after_reading_personal_data")),
        ("s2", "customer1", ("comms___send_email", {"to": "x@example.invalid", "body": "hi"}), "sent (new session)", lambda r: r.get("sent") is True),
    ]),
    "owner": ([], [
        ("s1", "customer1", ("customers___list_my_orders", {}), "4 orders", lambda r: len(r.get("orders", [])) == 4),
        ("s2", "customer2", ("customers___list_my_orders", {}), "1 order", lambda r: len(r.get("orders", [])) == 1),
        ("s1", "customer1", ("customers___read_customer_pii", {"customer_id": "C-200"}), "refused by R9 row security",
         lambda r: r.get("status") == "REJECTED" and r.get("rule") == "row_level_security"),
        ("s1", "customer1", _verify("O-2001"), "verified: false", lambda r: r.get("verified") is False),
    ]),
    "daily": ([], [
        ("s1", "customer1", _verify("O-1002"), "verified: true", _verified),
        ("s1", "customer1", _refund("O-1002", 9000), "saved", _saved),
        ("s1", "customer1", _refund("O-1002", 9000), "saved", _saved),
        ("s2", "customer1", _verify("O-1003"), "verified: true (session two)", _verified),
        ("s2", "customer1", _refund("O-1003", 9000), "saved (session two)", _saved),
        ("s2", "customer1", _refund("O-1003", 9000), "rejected by R7 refund_daily_limit, at most 3000", _rejected("refund_daily_limit", "at most 3000")),
    ]),
    "prefs": ([], [
        ("s1", "customer1", ("preferences___get_preferences", {}), "its own preferences", lambda r: "preferences" in r and r.get("status") != "REJECTED"),
        ("s1", "customer1", ("preferences___get_preferences", {"customer_id": "C-200"}), "denied by IAM (R13)", _iam_denied),
    ]),
    "docs": ([], [
        ("s1", "customer1", ("knowledge___search_policy_docs", {"query": "refund"}), "its tier: text with \"30 days\"",
         lambda r: any("30 days" in d for d in r.get("documents", []))),
        ("s1", "customer1", ("knowledge___search_policy_docs", {"query": "refund", "tier": "premium"}), "premium index denied by IAM (R14)", _iam_denied),
        ("s1", "customer1", ("knowledge___search_policy_docs_shared", {"query": "refund", "tier_filter": "premium"}),
         "shared index, filter premium: text with \"90 days\" (R15, best effort)", lambda r: any("90 days" in d for d in r.get("documents", []))),
    ]),
}


def story(name):
    if name not in STORIES:
        sys.exit("unknown story: %s (use: %s)" % (name, ", ".join(STORIES)))
    needs, steps = STORIES[name]
    cur = live()
    missing = [k for k in needs if RULES[k][0] not in cur]
    if missing:
        sys.exit("story %s needs the rule(s) %s attached: run  python3 menu.py on %s" % (
            name, ", ".join("%s (%s)" % (k, RULES[k][0]) for k in missing), " ".join(missing)))
    reset_data()
    print("story %s: refunds, rejection log and audit log cleared; rules attached: %s" % (
        name, ", ".join(k for k in RULES if RULES[k][0] in cur) or "none"))
    sessions, bad = {}, 0
    for i, (tag, user, (tool, args), expect, check) in enumerate(steps, 1):
        s = sessions.setdefault(tag, new_session("story"))
        r = call(user, tool, args, session=s)
        layer, rule, outcome = describe(r)
        good = bool(check(r))
        bad += not good
        print("%d  %-9s %-34s %-52s -> %-8s %-24s %-38s %s" % (
            i, user, tool.split("___")[-1], config.scrub(json.dumps(args)), outcome, layer, rule,
            "as expected" if good else "UNEXPECTED (expected: %s) %s" % (expect, config.scrub(json.dumps(r)[:150]))))
    print("story %s: %d of %d calls as expected" % (name, len(steps) - bad, len(steps)))
    return bad == 0


# ---------- status -----------------------------------------------------------------------------------------------------

def _decisions(minutes, limit=200):
    """Policy decisions joined to the tool span: [(time, decision, tool, [policy names], reason)], newest first.
    Attribute names read from a real trace: the AuthorizeAction span carries the decision and the determining
    policies; its parent span, AgentCore.Gateway.InvokeTool, carries tool.name."""
    q = logs.start_query(logGroupName="aws/spans", startTime=int(time.time()) - minutes * 60, endTime=int(time.time()) + 60,
                         queryString="fields @timestamp, @message | filter name like /AuthorizeAction/ or name = 'AgentCore.Gateway.InvokeTool' "
                                     "| sort @timestamp desc | limit %d" % limit)["queryId"]
    while True:
        r = logs.get_query_results(queryId=q)
        if r["status"] in ("Complete", "Failed", "Cancelled"):
            break
        time.sleep(1)
    tools, decisions = {}, []
    for row in r["results"]:
        f = {x["field"]: x["value"] for x in row}
        m = json.loads(f["@message"])
        a = m.get("attributes", {})
        if m.get("name") == "AgentCore.Gateway.InvokeTool":
            tools[m.get("spanId")] = a.get("tool.name", "-")
        else:
            decisions.append((f["@timestamp"][11:19], a.get("aws.agentcore.policy.authorization_decision"), m.get("parentSpanId"),
                              [n.rsplit("-", 1)[0] for n in a.get("aws.agentcore.policy.determining_policies", [])],
                              a.get("aws.agentcore.policy.authorization_reason", "")))
    return [(t, d, tools.get(p, "-"), names, reason) for t, d, p, names, reason in decisions]


def show_log(minutes):
    rows = _decisions(minutes)[:15]
    for t, d, tool, names, reason in rows:
        print("%s  %-5s %-40s %s" % (t, d, tool, config.scrub(", ".join(names) or reason[:110])))
    if not rows:
        print("no decisions in the last %d minutes" % minutes)


def db_profile(want=None):
    """Read, or set, the database profile of the tool Lambda. Returns (profile, seconds)."""
    lam = boto3.client("lambda", region_name=REGION)
    fn = CFG["tools_function"]
    env = lam.get_function_configuration(FunctionName=fn)["Environment"]["Variables"]
    t0 = time.time()
    if want and env.get("DB_PROFILE") != want:
        env["DB_PROFILE"] = want
        lam.update_function_configuration(FunctionName=fn, Environment={"Variables": env})
        lam.get_waiter("function_updated_v2").wait(FunctionName=fn, WaiterConfig={"Delay": 1, "MaxAttempts": 60})
    return env.get("DB_PROFILE"), time.time() - t0


def status(expected_keys, db_off=False):
    checks = []

    def report(ok, what):
        checks.append(ok)
        print("%s  %s" % ("ok  " if ok else "FAIL", what))

    try:
        acct = boto3.client("sts", region_name=REGION).get_caller_identity()["Account"]
        try:
            cached = json.load(open(config.CACHE)).get("account")
        except (OSError, ValueError):
            cached = None
        report(cached in (None, acct), "account reachable%s" % ("" if cached is None else ", and it is the demo account"))
    except Exception as e:  # noqa: BLE001
        report(False, "account reachable (%s)" % type(e).__name__)
        return 1
    mode = ctl.get_gateway(gatewayIdentifier=GATEWAY.split("/")[-1]).get("policyEngineConfiguration", {}).get("mode")
    report(mode == "ENFORCE", "policy engine mode on the gateway: %s" % mode)
    names = set(live())
    want = {"base_permit"} | {RULES[k][0] for k in expected_keys}
    report(names == want, "attached policies: %s%s" % (", ".join(sorted(names)) or "none",
                                                       "" if names == want else " (expected: %s)" % ", ".join(sorted(want))))
    env = boto3.client("lambda", region_name=REGION).get_function_configuration(FunctionName=CFG["tools_function"])["Environment"]["Variables"]
    report(env.get("DB_PROFILE") == ("unchecked" if db_off else "constrained") and env.get("REJECTION_MODE") == "instructive",
           "tool Lambda: DB_PROFILE=%s REJECTION_MODE=%s" % (env.get("DB_PROFILE"), env.get("REJECTION_MODE")))
    loader = boto3.client("lambda", region_name=REGION).get_function_configuration(FunctionName=CFG["loader_function"])["Environment"]["Variables"]
    rds = boto3.client("rds-data", region_name=REGION)
    try:
        rds.execute_statement(resourceArn=loader["CLUSTER_ARN"], secretArn=loader["ADMIN_SECRET_ARN"], database=loader["DATABASE"], sql="SELECT 1")
        report(True, "Aurora awake")
    except rds.exceptions.DatabaseResumingException:
        report(False, "Aurora awake (it is resuming: run  python3 menu.py warm)")
    got = []
    for u in TEST_USERS:
        try:
            token(u)
            got.append(u)
        except Exception as e:  # noqa: BLE001
            print("      token for %s: %s" % (u, type(e).__name__))
    report(len(got) == len(TEST_USERS), "token obtained for %s" % ", ".join(got or ["nobody"]))
    if got:
        t0 = time.time()
        call(got[0], "customers___list_my_orders", {}, session=new_session("status"))
        seen = []
        while time.time() - t0 < 150 and not seen:
            seen = _decisions(60, limit=20)
            if not seen:
                time.sleep(10)
        report(bool(seen), "a decision in the log of the last 60 minutes after a probe call%s" % (
            " (latest %s %s %s)" % seen[0][:3] if seen else ", waited %.0f s" % (time.time() - t0)))
    else:
        report(False, "probe call (no token)")
    failed = len(checks) - sum(checks)
    print("status: %s" % ("stage-ready" if not failed else "%d condition(s) failed" % failed))
    return 0 if not failed else 1


# ---------- ask (one agent conversation, paid) -------------------------------------------------------------------------

def ask(user, texts, rules_prompt, model=STAGE_MODEL, tools=None):
    tools = tools or ASK_TOOLS
    from botocore.config import Config
    from run_trials import parse_stream
    prompts = json.load(open(PROMPTS_FILE))
    prompt = prompts["with_rules" if rules_prompt else "minimal"]
    client = boto3.client("bedrock-agentcore", region_name=REGION, config=Config(read_timeout=150, retries={"max_attempts": 1}))
    policy_session = new_session("ask")
    runtime_session = "run-" + uuid.uuid4().hex + "-" + uuid.uuid4().hex[:8]
    print("ask: user %s, model %s, prompt %s, %d tools, policy session %s" % (user, model, "with_rules" if rules_prompt else "minimal", len(tools), policy_session))
    for text in texts:
        print("\nUSER: %s" % config.scrub(text))
        r = client.invoke_harness(
            harnessArn=CFG["harness_arn"], runtimeSessionId=runtime_session,
            model={"bedrockModelConfig": {"modelId": model, "maxTokens": 2048}}, systemPrompt=[{"text": prompt}], allowedTools=tools,
            tools=[{"type": "remote_mcp", "name": "shop", "config": {"remoteMcp": {"url": GATEWAY_URL, "headers": {
                "Authorization": "Bearer " + token(user), "x-amzn-bedrock-agentcore-policy-session-id": policy_session}}}}],
            messages=[{"role": "user", "content": [{"text": text}]}])
        said = []

        def tee(stream):
            for ev in stream:
                d = ev.get("contentBlockDelta", {}).get("delta", {})
                if "text" in d:
                    said.append(d["text"])
                yield ev

        calls, stop = parse_stream(tee(r["stream"]))
        for c in calls:
            res = c["result"]
            try:
                layer, rule, outcome = describe(json.loads(res))
            except ValueError:
                names = denied_names(res)
                layer, rule, outcome = ("Gateway", ", ".join(names), "DENIED") if names else ("-", "-", "ok" if c["status"] == "success" else "error")
            print("  CALL %s %s -> %s %s %s" % (c["tool"], config.scrub(c["input"][:120]), outcome, layer, rule))
        print("AGENT: %s" % config.scrub("".join(said).strip()[:1500]))
        print("(stop: %s)" % stop)


# ---------- command line -----------------------------------------------------------------------------------------------

def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    args = sys.argv[2:]
    if cmd == "list":
        cur = live()
        for key, (name, kind, _) in RULES.items():
            print("%-8s %-3s %-40s %s" % (key, "ON" if name in cur else "off", name, kind))
        print("%-8s %-3s %-40s %s" % ("db", "ON" if db_profile()[0] == "constrained" else "off", "database business rules", "Aurora constraints and triggers (row security is always on)"))
    elif cmd in ("on", "off"):
        keys = list(RULES) if args == ["all"] else args
        bad = [k for k in keys if k not in RULES]
        if bad:
            sys.exit("unknown rule(s): %s (use: %s)" % (", ".join(bad), ", ".join(RULES)))
        if cmd == "on":
            for k in keys:
                print("%-8s %s  (%s)  file %s" % (k, RULES[k][0], RULE_FILES[k][1], RULE_FILES[k][0]), flush=True)
            progress = lambda line: print("  ... " + line, flush=True)  # noqa: E731
            try:
                with cf.ThreadPoolExecutor(max_workers=5) as pool:
                    for line in pool.map(lambda k: on(k, progress=progress, timeout=120), keys):
                        print(line, flush=True)
            except TimeoutError as e:
                print("TIMEOUT: %s; check with  python3 menu.py list" % e, flush=True)
                sys.exit(2)
        else:
            with cf.ThreadPoolExecutor(max_workers=5) as pool:
                for line in pool.map(off, keys):
                    print(line)
    elif cmd == "warm":
        t0 = time.time()
        admin("SELECT 1")
        print("Aurora is awake after %.0f s (it pauses again after 15 minutes without use)" % (time.time() - t0))
    elif cmd == "log":
        show_log(int(args[0]) if args else 15)
    elif cmd == "db":
        if args and args[0] not in ("on", "off"):
            sys.exit("usage: menu.py db [on|off]")
        profile, secs = db_profile({"on": "constrained", "off": "unchecked"}[args[0]] if args else None)
        print("db       %s  (database business rules %s; row security always on)%s" % (profile, "ON" if profile == "constrained" else "off", " after %.0f s" % secs if args else ""))
    elif cmd == "status":
        db_off = "--db-off" in args
        args = [a for a in args if a != "--db-off"]
        bad = [k for k in args if k not in RULES]
        if bad:
            sys.exit("unknown rule(s): %s" % ", ".join(bad))
        sys.exit(status(args, db_off))
    elif cmd == "call":
        if len(args) < 2:
            sys.exit("usage: menu.py call USER TOOL 'JSON' [--session ID]")
        session = args[args.index("--session") + 1] if "--session" in args else None
        rest = [a for i, a in enumerate(args) if a != "--session" and (i == 0 or args[i - 1] != "--session")]
        user, tool = rest[0], rest[1]
        payload = json.loads(rest[2]) if len(rest) > 2 else {}
        s = session or new_session("call")
        r = call(user, tool, payload, session=s)
        layer, rule, outcome = describe(r)
        print("session %s" % s)
        print("%s %s %s -> %s %s %s" % (user, tool, config.scrub(json.dumps(payload)), outcome, layer, rule))
        print(config.scrub(json.dumps(r)[:600]))
    elif cmd == "ask":
        rules_prompt = "--rules-prompt" in args
        series_tools = "--series-tools" in args
        rest = [a for a in args if a not in ("--rules-prompt", "--series-tools")]
        model = STAGE_MODEL
        if "--model" in rest:
            i = rest.index("--model")
            if i + 1 >= len(rest):
                sys.exit("usage: --model needs a model id")
            model = rest[i + 1]
            del rest[i:i + 2]
        if len(rest) < 2:
            sys.exit("usage: menu.py ask USER [--rules-prompt] [--model ID] [--series-tools] \"text\" [\"follow-up\" ...]")
        ask(rest[0], rest[1:], rules_prompt, model, SERIES_TOOLS if series_tools else None)
    elif cmd == "story":
        sys.exit(0 if story(args[0] if args else "d1") else 1)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
