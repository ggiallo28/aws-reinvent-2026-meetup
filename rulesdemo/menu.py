"""The rule menu: attach and detach demo policies on the live gateway, and read the decision log.

usage:
  menu.py list                 show every rule and whether it is on
  menu.py on RULE [RULE ...]   attach rules (several at once run in parallel; each takes about 30 s to be ACTIVE)
  menu.py off RULE | all       detach (about 5 s)
  menu.py log [MINUTES]        last policy decisions from the traces (default 15 minutes)
  menu.py warm                 wake Aurora from its pause (do it 5 minutes before the session)

Rule names are deliberately descriptive: the gateway tells the model which policy denied it, so the name is
the only reason the model sees. Policies created here live outside the CDK stack and are removed with `off all`.
Temporal rules go in the `policy` definition field; plain Cedar in `cedar`.
After attaching or changing a temporal rule, open policy sessions are invalidated: start with a new session id.
"""
import concurrent.futures as cf
import json
import sys
import time

import boto3

REGION = "us-east-1"
ENGINE = "rulesdemo_default_rulesengine-mdyq12k9in"
GATEWAY = "arn:aws:bedrock-agentcore:us-east-1:<ACCOUNT_ID>:gateway/rulesdemo-default-rulesgw-hiblapo9r8"
R = 'resource == AgentCore::Gateway::"%s"' % GATEWAY

RULES = {
    "cap": ("refund_max_100_eur", "Cedar, tool input",
            'forbid (principal, action == AgentCore::Action::"refunds___issue_refund", %s) when { context.input.amount_cents > 10000 };' % R),
    "role": ("refund_managers_only", "Cedar, identity claim",
             'forbid (principal is AgentCore::OAuthUser, action == AgentCore::Action::"refunds___issue_refund", %s) '
             'unless { principal.hasTag("cognito:groups") && principal.getTag("cognito:groups") like "*support_manager*" };' % R),
    "sequence": ("refund_only_after_verifying_customer", "Dogwood, sequence",
                 'forbid (principal, action == AgentCore::Action::"refunds___issue_refund", %s) unless temporal { '
                 'formerly within 1h AgentCore::Action::"customers___verify_customer"::response{ eventResource: resource, input.order_id: context.input.order_id, output.verified: true } };' % R),
    "volume": ("refund_max_3_per_session", "Dogwood, count of completed refunds (output.status = refunded)",
               'forbid (principal, action == AgentCore::Action::"refunds___issue_refund", %s) when temporal { exists (n: Long). ( '
               '(count for (t: Timepoint). where ( formerly within 24h ( AgentCore::Action::"refunds___issue_refund"::response{ eventResource: resource, output.status: "refunded" } && tp(t) ) )) == n && n >= 3 ) };' % R),
    "email": ("no_email_after_reading_personal_data", "Dogwood, sequence",
              'forbid (principal, action == AgentCore::Action::"comms___send_email", %s) when temporal { '
              'formerly within 24h AgentCore::Action::"customers___read_customer_pii"::response{ eventResource: resource } };' % R),
}

ctl = boto3.client("bedrock-agentcore-control", region_name=REGION)
logs = boto3.client("logs", region_name=REGION)


def live():
    return {p["name"]: p for p in ctl.list_policies(policyEngineId=ENGINE)["policies"]}


def on(key):
    name, _, stmt = RULES[key]
    if name in live():
        return "%-8s already on" % key
    t0 = time.time()
    definition = {"policy": {"statement": stmt}} if "temporal" in stmt else {"cedar": {"statement": stmt}}
    pid = ctl.create_policy(policyEngineId=ENGINE, name=name, definition=definition)["policyId"]
    while True:
        p = ctl.get_policy(policyEngineId=ENGINE, policyId=pid)
        if p["status"] == "ACTIVE":
            return "%-8s ACTIVE after %.0f s" % (key, time.time() - t0)
        if "FAIL" in p["status"]:
            ctl.delete_policy(policyEngineId=ENGINE, policyId=pid)
            return "%-8s REJECTED: %s" % (key, p.get("statusReasons"))
        time.sleep(1)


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


def show_log(minutes):
    q = logs.start_query(logGroupName="aws/spans", startTime=int(time.time()) - minutes * 60, endTime=int(time.time()) + 60,
                         queryString="fields @timestamp, @message | filter name like /AuthorizeAction/ | sort @timestamp desc | limit 15")["queryId"]
    while True:
        r = logs.get_query_results(queryId=q)
        if r["status"] in ("Complete", "Failed", "Cancelled"):
            break
        time.sleep(1)
    for row in r["results"]:
        f = {x["field"]: x["value"] for x in row}
        a = json.loads(f["@message"]).get("attributes", {})
        print("%s  %-5s %s" % (f["@timestamp"][11:19], a.get("aws.agentcore.policy.authorization_decision"),
                               a.get("aws.agentcore.policy.authorization_reason", "")[:110]))
    if not r["results"]:
        print("no decisions in the last %d minutes" % minutes)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    args = sys.argv[2:]
    if cmd == "list":
        cur = live()
        for key, (name, kind, _) in RULES.items():
            print("%-8s %-3s %-40s %s" % (key, "ON" if name in cur else "off", name, kind))
    elif cmd in ("on", "off"):
        keys = list(RULES) if args == ["all"] else args
        bad = [k for k in keys if k not in RULES]
        if bad:
            sys.exit("unknown rule(s): %s (use: %s)" % (", ".join(bad), ", ".join(RULES)))
        with cf.ThreadPoolExecutor(max_workers=5) as pool:
            for line in pool.map(on if cmd == "on" else off, keys):
                print(line)
    elif cmd == "warm":
        cfg = boto3.client("lambda", region_name=REGION).get_function_configuration(FunctionName="rulesdemo-data-loader")["Environment"]["Variables"]
        rds = boto3.client("rds-data", region_name=REGION)
        t0 = time.time()
        for _ in range(30):
            try:
                rds.execute_statement(resourceArn=cfg["CLUSTER_ARN"], secretArn=cfg["ADMIN_SECRET_ARN"], database=cfg["DATABASE"], sql="SELECT 1")
                print("Aurora is awake after %.0f s (it pauses again after 15 minutes without use)" % (time.time() - t0))
                break
            except rds.exceptions.DatabaseResumingException:
                time.sleep(5)
        else:
            sys.exit("Aurora did not resume in time")
    elif cmd == "log":
        show_log(int(args[0]) if args else 15)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
