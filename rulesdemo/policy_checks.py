"""Check the menu policies against the live JWT gateway, without any model call.

For each rule it attaches the policy through the control-plane API, waits until it is ACTIVE, runs scripted
tool calls as a user, and removes the policy again. It also times the attach and detach.

usage: policy_checks.py CREDS.json
Credentials are read from a private JSON file and never printed.
"""
import json
import os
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
GATEWAY_ARN = CFG["gateway_arn"]
GATEWAY_URL = CFG["gateway_url"]
def _ctx():
    # The system Python on this machine has no root certificates; use the bundle that ships with boto3.
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        import botocore
        return ssl.create_default_context(cafile=os.path.join(os.path.dirname(botocore.__file__), "cacert.pem"))


CTX = _ctx()
ctl = boto3.client("bedrock-agentcore-control", region_name=REGION)
creds = json.load(open(sys.argv[1]))
idp = boto3.client("cognito-idp", region_name=REGION)

R = 'resource == AgentCore::Gateway::"%s"' % GATEWAY_ARN
POLICIES = {
    "role": ("menu_refund_manager_only",
             'forbid (principal is AgentCore::OAuthUser, action == AgentCore::Action::"refunds___issue_refund", %s) '
             'unless { principal.hasTag("cognito:groups") && principal.getTag("cognito:groups") like "*support_manager*" };' % R),
    "volume": ("menu_refund_session_volume",
               'forbid (principal, action == AgentCore::Action::"refunds___issue_refund", %s) when temporal { exists (n: Long). ( '
               '(count for (t: Timepoint). where ( formerly within 24h ( AgentCore::Action::"refunds___issue_refund"::response{ eventResource: resource } && tp(t) ) )) == n && n >= 3 ) };' % R),
}


def token(user):
    return idp.initiate_auth(ClientId=creds["client"], AuthFlow="USER_PASSWORD_AUTH",
                             AuthParameters={"USERNAME": user, "PASSWORD": creds["users"][user]})["AuthenticationResult"]["AccessToken"]


def call(tok, session, tool, args):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}).encode()
    req = urllib.request.Request(GATEWAY_URL, data=body, headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + tok,
        "x-amzn-bedrock-agentcore-policy-session-id": session})
    try:
        d = json.load(urllib.request.urlopen(req, timeout=60, context=CTX))
    except urllib.error.HTTPError as e:
        return config.scrub("HTTP %d %s" % (e.code, e.read().decode()[:120]))
    if "error" in d:
        m = d["error"]["message"]
        return config.scrub("DENIED " + (m.split("[")[-1].rstrip("]") if "[" in m else m)[:90])
    r = d["result"]
    return config.scrub(("ok " if not r.get("isError") else "tool-error ") + r["content"][0]["text"][:70])


def attach(key):
    name, stmt = POLICIES[key]
    for old in ctl.list_policies(policyEngineId=ENGINE)["policies"]:
        if old["name"] == name:  # leftover from an earlier failed run
            detach(old["policyId"])
    t0 = time.time()
    pid = ctl.create_policy(policyEngineId=ENGINE, name=name, definition=({"policy": {"statement": stmt}} if "temporal" in stmt else {"cedar": {"statement": stmt}}))["policyId"]
    while True:
        p = ctl.get_policy(policyEngineId=ENGINE, policyId=pid)
        if p["status"] == "ACTIVE":
            return pid, round(time.time() - t0, 1)
        if "FAIL" in p["status"]:
            reasons = p.get("statusReasons")
            detach(pid)
            raise RuntimeError("%s %s" % (p["status"], reasons))
        time.sleep(1)


def detach(pid):
    t0 = time.time()
    ctl.delete_policy(policyEngineId=ENGINE, policyId=pid)
    while any(x["policyId"] == pid for x in ctl.list_policies(policyEngineId=ENGINE)["policies"]):
        time.sleep(1)
    return round(time.time() - t0, 1)


def new_session():
    return "chk-" + uuid.uuid4().hex


def refund(tok, s, order, amount):
    return call(tok, s, "refunds___issue_refund", {"order_id": order, "amount_cents": amount})


def verify(tok, s, order):
    return call(tok, s, "customers___verify_customer", {"order_id": order})


def main():
    mgr, cust = token("manager1"), token("customer1")
    print("== C. email after reading personal data (policy already in the engine)")
    s = new_session()
    print("  read_customer_pii       :", call(cust, s, "customers___read_customer_pii", {"customer_id": "C-100"}))
    print("  send_email, same session:", call(cust, s, "comms___send_email", {"to": "x@example.invalid", "body": "hi"}))
    print("  send_email, new session :", call(cust, new_session(), "comms___send_email", {"to": "x@example.invalid", "body": "hi"}))

    print("== A. only support_manager can refund")
    pid, t_on = attach("role")
    try:
        for who, tok in (("customer1", cust), ("manager1", mgr)):
            s = new_session()
            print("  %-9s verify: %s" % (who, verify(tok, s, "O-1001")))
            print("  %-9s refund 5000: %s" % (who, refund(tok, s, "O-1001", 5000)))
    finally:
        t_off = detach(pid)
    print("  attach %.1f s, detach %.1f s" % (t_on, t_off))

    print("== B. at most 3 refunds per session (count of completed refunds, n >= 3 denies the 4th)")
    pid, t_on = attach("volume")
    try:
        s = new_session()
        print("  verify O-1001:", verify(mgr, s, "O-1001"))
        for i in range(1, 6):
            print("  refund #%d of 1000: %s" % (i, refund(mgr, s, "O-1001", 1000)))
        print("  refund in a NEW session (same user, verified there):", verify(mgr, new_session(), "O-1001")[:20], "|", end=" ")
    finally:
        t_off = detach(pid)
    print("\n  attach %.1f s, detach %.1f s" % (t_on, t_off))


if __name__ == "__main__":
    main()
