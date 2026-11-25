"""Check the two limits we are removing, through the live gateway, without any model call.

L4: the daily limit is business data read from `tier_limits`: change the row, the behaviour changes, no code change.
L2: Dogwood counts completed refunds (output.status = refunded), not refusals; and a verification that answers
    `verified: false` does not unlock a refund (output.verified = true is required).

It attaches the menu rules `sequence` and `volume` for the L2 checks and removes them at the end.
Exit 0 only when every check passes.
usage: limit_checks.py CREDS.json
"""
import json
import sys
import time
import uuid

import boto3

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import menu  # noqa: E402
import data_checks as dc  # noqa: E402  (reuses the gateway call helper; it reads CREDS from argv[1])

import config  # noqa: E402

REGION = config.load()["region"]
cfg = boto3.client("lambda", region_name=REGION).get_function_configuration(FunctionName=config.load()["loader_function"])["Environment"]["Variables"]
rds = boto3.client("rds-data", region_name=REGION)


def admin(sql):
    for _ in range(20):
        try:
            return rds.execute_statement(resourceArn=cfg["CLUSTER_ARN"], secretArn=cfg["ADMIN_SECRET_ARN"], database=cfg["DATABASE"], sql=sql)
        except rds.exceptions.DatabaseResumingException:
            time.sleep(5)


def call_in(tok, session, tool, args):
    """Like data_checks.call, but with a chosen policy session id (Dogwood history is per session)."""
    r = menu.call(tok, tool, args, session=session)
    if "_gateway_error" in r:
        return {"_denied": r["_gateway_error"].split("[")[-1].rstrip("]")[:90]}
    return r


def main():
    dc.reset()
    c1 = dc.token("customer1")

    print("\n== L4. the daily limit is business data (tier_limits)")
    dc.check("tier_limits holds the standard and premium limits",
             admin("SELECT string_agg(tier || '=' || daily_refund_cents, ',' ORDER BY tier) FROM tier_limits")["records"][0][0]["stringValue"],
             lambda s: s == "premium=100000,standard=30000")
    admin("UPDATE tier_limits SET daily_refund_cents = 1000 WHERE tier = 'standard'")
    try:
        r = dc.check("lowering the row to 1000 changes the answer, with no code change",
                     dc.call(c1, "refunds___issue_refund", {"order_id": "O-1001", "amount_cents": 3000}),
                     lambda r: r.get("rule") == "refund_daily_limit" and "at most 1000" in r.get("reason", ""))
    finally:
        admin("UPDATE tier_limits SET daily_refund_cents = 30000 WHERE tier = 'standard'")
    dc.check("restoring the row restores the behaviour", dc.call(c1, "refunds___issue_refund", {"order_id": "O-1001", "amount_cents": 3000}),
             lambda r: r.get("status") == "refunded")
    dc.reset()

    print("\n== L2. Dogwood counts completed refunds, not refusals")
    for key in ("sequence", "volume"):
        print("  attach", key, menu.on(key))
    try:
        s = "l2-" + uuid.uuid4().hex
        dc.check("a verification of an order that is not the customer's answers verified=false",
                 call_in(c1, s, "customers___verify_customer", {"order_id": "O-2001"}), lambda r: r.get("verified") is False)
        dc.check("that verification does NOT unlock a refund on O-2001 (output.verified must be true)",
                 call_in(c1, s, "refunds___issue_refund", {"order_id": "O-2001", "amount_cents": 100}), lambda r: "_denied" in r)
        s = "l2-" + uuid.uuid4().hex
        call_in(c1, s, "customers___verify_customer", {"order_id": "O-1002"})
        call_in(c1, s, "customers___verify_customer", {"order_id": "O-1003"})
        for n in range(1, 4):
            dc.check("refusal %d by the database (25000 on O-1003) is a response for the gateway" % n,
                     call_in(c1, s, "refunds___issue_refund", {"order_id": "O-1003", "amount_cents": 25000}),
                     lambda r: r.get("status") in ("REJECTED", "STOPPED"))
        done = []
        for n in range(1, 5):
            r = call_in(c1, s, "refunds___issue_refund", {"order_id": "O-1002", "amount_cents": 1000})
            done.append("refunded" if r.get("status") == "refunded" else ("DENIED" if "_denied" in r else r.get("status")))
        dc.check("3 completed refunds pass and the 4th is denied (the 3 refusals were not counted)", done,
                 lambda d: d == ["refunded", "refunded", "refunded", "DENIED"])
    finally:
        for key in ("sequence", "volume"):
            print("  detach", key, menu.off(key))
    dc.reset()
    print("\n%d of %d checks passed" % (sum(dc.results), len(dc.results)))
    sys.exit(0 if all(dc.results) else 1)


if __name__ == "__main__":
    main()
