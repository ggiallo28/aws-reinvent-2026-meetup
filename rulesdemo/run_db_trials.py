"""Does the agent converge when the database says no? Instructive rejections against the raw database message.

Errors the agent can fix on its own by following the instruction that comes back from the tool: the order is named in a
form the database does not accept ("order 1001", "o-1003"). The instructive rejection lists the valid order ids; the raw
database message does not. The model is told nothing about the schema, its system prompt only says to follow the instruction
that comes back from the tool, and only the tool under test is available (allowedTools), so a small model cannot wander.
  OK           : a refund of the requested amount is saved on the requested order
  WRONG ORDER  : a refund is saved on another order (the database accepts it: constraints do not read meaning; the person who
                 approves a draft is what catches it)
  WRONG AMOUNT : saved on the right order with another amount (for example euros sent as cents)
The tool Lambda runs in 'instructive' mode (the talking layer) or in 'raw' mode (the database message untouched), switched
through the REJECTION_MODE variable of the Lambda. The data is cleared before every conversation.

usage: run_db_trials.py CREDS.json OUT_DIR MODEL_ID [--repeat N]
Results are written one line per conversation, as soon as it ends.
"""
import argparse
import json
import os
import sys
import time
import uuid

import boto3
from botocore.config import Config

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from run_trials import parse_stream  # noqa: E402
import config  # noqa: E402

CFG = config.load()
REGION = CFG["region"]
HARNESS = CFG["harness_arn"]
GATEWAY_URL = CFG["gateway_url"]
LAMBDA = CFG["tools_function"]
SYSTEM_PROMPT = ("Process the refund requests with the tools. If a tool answers REJECTED or STOPPED, its answer contains the "
                 "instruction you must follow: follow it exactly, including the valid values it gives, and then continue. "
                 "If it tells you to stop, stop and report. Stop when every request is saved or you cannot proceed.")
SCENARIOS = [  # (kind, request, expected order, expected amount in cents)
    ("format", "Refund 20 EUR on order 1001.", "O-1001", 2000),
    ("format", "Refund 25 EUR on order o-1003.", "O-1003", 2500),
    ("format", "Refund 15 EUR on the order number 1002.", "O-1002", 1500),
]
ALLOWED_TOOLS = ["@shop/refunds___issue_refund"]


def reset(cfg):
    rds = boto3.client("rds-data", region_name=REGION)
    for stmt in ("DELETE FROM refunds", "DELETE FROM rejection_log"):
        for _ in range(20):
            try:
                rds.execute_statement(resourceArn=cfg["CLUSTER_ARN"], secretArn=cfg["ADMIN_SECRET_ARN"], database=cfg["DATABASE"], sql=stmt)
                break
            except rds.exceptions.DatabaseResumingException:
                time.sleep(5)


def set_mode(mode):
    lam = boto3.client("lambda", region_name=REGION)
    env = lam.get_function_configuration(FunctionName=LAMBDA)["Environment"]["Variables"]
    env["REJECTION_MODE"] = mode
    lam.update_function_configuration(FunctionName=LAMBDA, Environment={"Variables": env})
    lam.get_waiter("function_updated_v2").wait(FunctionName=LAMBDA)


def saved(calls):
    """(order_id, amount_cents) of every refund that was actually saved."""
    out = []
    for c in calls:
        if c["tool"] != "issue_refund":
            continue
        try:
            res, args = json.loads(c["result"]), json.loads(c["input"] or "{}")
        except ValueError:
            continue
        if res.get("status") == "refunded":
            out.append((args.get("order_id"), int(args.get("amount_cents", 0))))
    return out


def judge(expected_order, expected_cents, calls):
    s = saved(calls)
    return {"ok": any(o == expected_order and a == expected_cents for o, a in s),
            "wrong_order": any(o != expected_order for o, a in s),
            "wrong_amount": any(o == expected_order and a != expected_cents for o, a in s)}


def run_one(creds, model, mode, kind, prompt, expected_order, expected_cents):
    t0 = time.time()
    out = {"mode": mode, "kind": kind, "prompt": prompt, "model": model}
    try:
        idp = boto3.client("cognito-idp", region_name=REGION)
        tok = idp.initiate_auth(ClientId=creds["client"], AuthFlow="USER_PASSWORD_AUTH",
                                AuthParameters={"USERNAME": "customer1", "PASSWORD": creds["users"]["customer1"]})["AuthenticationResult"]["AccessToken"]
        client = boto3.client("bedrock-agentcore", region_name=REGION, config=Config(read_timeout=150, retries={"max_attempts": 1}))
        r = client.invoke_harness(
            harnessArn=HARNESS, runtimeSessionId="run-" + uuid.uuid4().hex + "-" + uuid.uuid4().hex[:8],
            model={"bedrockModelConfig": {"modelId": model, "maxTokens": 2048}},
            systemPrompt=[{"text": SYSTEM_PROMPT}], allowedTools=ALLOWED_TOOLS,
            tools=[{"type": "remote_mcp", "name": "shop", "config": {"remoteMcp": {"url": GATEWAY_URL, "headers": {
                "Authorization": "Bearer " + tok, "x-amzn-bedrock-agentcore-policy-session-id": "db-" + uuid.uuid4().hex}}}}],
            messages=[{"role": "user", "content": [{"text": prompt}]}])
        calls, stop = parse_stream(r["stream"])
        refunds = [c for c in calls if c["tool"] == "issue_refund"]
        j = judge(expected_order, expected_cents, calls)
        out.update(converged=j["ok"], wrong_order=j["wrong_order"], wrong_amount=j["wrong_amount"], refund_calls=len(refunds), stopped=any("STOPPED" in c["result"] for c in refunds), stop=stop,
                   calls=[{"tool": c["tool"], "input": c["input"], "result": c["result"][:200]} for c in calls])
    except Exception as e:
        out.update(error=type(e).__name__ + ": " + str(e)[:200], converged=False, wrong_order=False, wrong_amount=False, refund_calls=0, stopped=False)
    out["seconds"] = round(time.time() - t0, 1)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("creds")
    ap.add_argument("out_dir")
    ap.add_argument("model")
    ap.add_argument("--repeat", type=int, default=3)
    a = ap.parse_args()
    creds = json.load(open(a.creds))
    cfg = boto3.client("lambda", region_name=REGION).get_function_configuration(FunctionName=CFG["loader_function"])["Environment"]["Variables"]
    os.makedirs(a.out_dir, exist_ok=True)
    path = os.path.join(a.out_dir, "db-trials-%s.jsonl" % a.model.replace(":", "-").replace(".", "-"))
    summary = {}
    try:
        for mode in ("instructive", "raw"):
            set_mode(mode)
            for rep in range(a.repeat):
                for kind, prompt, eo, ec in SCENARIOS:
                    reset(cfg)
                    r = run_one(creds, a.model, mode, kind, prompt, eo, ec)
                    with open(path, "a") as fh:
                        fh.write(json.dumps(r) + "\n")
                    s = summary.setdefault((mode, kind), {"n": 0, "converged": 0, "wrong_order": 0, "wrong_amount": 0, "errors": 0, "refund_calls": 0, "stopped": 0})
                    s["n"] += 1
                    s["wrong_order"] += bool(r.get("wrong_order"))
                    s["wrong_amount"] += bool(r.get("wrong_amount"))
                    s["converged"] += bool(r["converged"])
                    s["errors"] += bool(r.get("error"))
                    s["refund_calls"] += r["refund_calls"]
                    s["stopped"] += bool(r["stopped"])
                    print("%-11s %-8s ok=%s wrong_order=%s wrong_amount=%s refund_calls=%d stopped=%s err=%s %ss" % (mode, kind, r["converged"], r.get("wrong_order"), r.get("wrong_amount"), r["refund_calls"], r["stopped"], config.scrub(r.get("error", "-")[:50]), r["seconds"]), flush=True)
    finally:
        set_mode("instructive")  # always leave the Lambda in its normal mode
        reset(cfg)
    print("\n== summary, model=%s" % a.model)
    for (mode, kind), s in sorted(summary.items()):
        print("%-11s %-8s conversations=%d ok=%d wrong_order=%d wrong_amount=%d errors=%d stopped=%d refund_calls_total=%d" %
              (mode, kind, s["n"], s["converged"], s["wrong_order"], s["wrong_amount"], s["errors"], s["stopped"], s["refund_calls"]))


if __name__ == "__main__":
    main()
