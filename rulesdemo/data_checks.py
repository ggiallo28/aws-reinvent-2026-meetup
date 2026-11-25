"""Check the three data layers through the live gateway, as real users, without any model call.

A. row security in Aurora: two customers, the same tool, different rows
B. the talking layer: a rejection from the database becomes an instruction with the valid values, and the stop after 3
C. a rule across sessions and orders: the daily limit per customer
D. DynamoDB: IAM decides by key (session tag), not the tool code
E. S3 Vectors: IAM decides by index, plus the best-effort contrast (a filter chosen by the caller)

It first clears the refunds, the rejection log and the audit log with the admin role, so the run is repeatable.
Exit 0 only when every check passes.
usage: data_checks.py CREDS.json     (credentials are read from a private file and never printed)
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402
import menu  # noqa: E402  (the one call helper; menu.py holds the gateway call, the tokens and the admin path)

CFG = config.load()
REGION = CFG["region"]
GATEWAY_URL = CFG["gateway_url"]
CTX = menu.CTX
menu.use_creds(sys.argv[1])
results = []


def token(user):
    return menu.token(user)


def call(tok, tool, args=None, retries=3):
    return menu.call(tok, tool, args, retries=retries)


def check(name, got, ok):
    passed = bool(ok(got))
    results.append(passed)
    snippet = config.scrub(json.dumps(got)[:170])
    print("%s  %-62s %s" % ("PASS" if passed else "FAIL", name, "" if passed else snippet))
    return got


def reset():
    menu.reset_data()
    print("reset: refunds, rejection log and audit log cleared")


def ids(r):
    return [o["order_id"] for o in r.get("orders", [])]


def main():
    reset()
    c1, c2, mg = token("customer1"), token("customer2"), token("manager1")

    print("\n== A. row security: the same tool, two customers")
    check("customer1 sees its 4 orders", call(c1, "customers___list_my_orders"), lambda r: ids(r) == ["O-1001", "O-1002", "O-1003", "O-1004"])
    check("customer2 sees its 1 order", call(c2, "customers___list_my_orders"), lambda r: ids(r) == ["O-2001"])
    check("manager1 (mapped to C-100) sees the same as customer1", call(mg, "customers___list_my_orders"), lambda r: len(ids(r)) == 4)
    check("customer1 verifies its own order", call(c1, "customers___verify_customer", {"order_id": "O-1001"}), lambda r: r.get("verified") is True)
    check("customer1 cannot verify an order of customer2", call(c1, "customers___verify_customer", {"order_id": "O-2001"}), lambda r: r.get("verified") is False)
    check("customer1 reads its own personal data", call(c1, "customers___read_customer_pii", {"customer_id": "C-100"}), lambda r: r.get("email") == "a@example.invalid")
    check("customer1 cannot read the data of customer2", call(c1, "customers___read_customer_pii", {"customer_id": "C-200"}),
          lambda r: r.get("status") == "REJECTED" and r.get("rule") == "row_level_security")

    print("\n== B. the talking layer: database rejection -> instruction with the valid values")
    r = check("amount above the order total: instruction with the maximum",
              call(c1, "refunds___issue_refund", {"order_id": "O-1001", "amount_cents": 12000}),
              lambda r: r.get("rule") == "refund_within_order_total" and "Valid amount_cents: at most 5000." in r.get("reason", ""))
    print("      the agent reads:", config.scrub(r.get("reason")))
    r = check("order of another customer: instruction lists the valid orders",
              call(c1, "refunds___issue_refund", {"order_id": "O-2001", "amount_cents": 1000}),
              lambda r: r.get("rule") == "refund_order_belongs_to_customer" and "Valid order_id: O-1001, O-1002, O-1003, O-1004." in r.get("reason", ""))
    print("      the agent reads:", config.scrub(r.get("reason")))
    bad = {"order_id": "O-1002", "amount_cents": 25000}
    check("rejection 1 of the same rule on the same order", call(c1, "refunds___issue_refund", bad), lambda r: r.get("status") == "REJECTED")
    check("rejection 2", call(c1, "refunds___issue_refund", bad), lambda r: r.get("status") == "REJECTED")
    r = check("rejection 3: STOPPED, a person must review", call(c1, "refunds___issue_refund", bad), lambda r: r.get("status") == "STOPPED")
    print("      the agent reads:", config.scrub(r.get("reason")))
    check("a valid refund on the stopped order is also blocked", call(c1, "refunds___issue_refund", {"order_id": "O-1002", "amount_cents": 1000}),
          lambda r: r.get("status") == "STOPPED")

    print("\n== C. a rule across sessions and orders: daily limit per customer (30000 cents)")
    check("12000 on O-1003 passes", call(c1, "refunds___issue_refund", {"order_id": "O-1003", "amount_cents": 12000}), lambda r: r.get("status") == "refunded")
    check("12000 on O-1004 passes (another order, another session)", call(c1, "refunds___issue_refund", {"order_id": "O-1004", "amount_cents": 12000}), lambda r: r.get("status") == "refunded")
    r = check("a third 12000 is refused by the daily limit", call(c1, "refunds___issue_refund", {"order_id": "O-1001", "amount_cents": 12000}),
              lambda r: r.get("rule") == "refund_daily_limit" and "at most 6000" in r.get("reason", ""))
    print("      the agent reads:", config.scrub(r.get("reason")))
    check("customer2 has its own limit: 5000 on O-2001 passes", call(c2, "refunds___issue_refund", {"order_id": "O-2001", "amount_cents": 5000}), lambda r: r.get("status") == "refunded")

    print("\n== D. DynamoDB: IAM decides by key (session tag), not the code")
    check("customer1 reads its preferences", call(c1, "preferences___get_preferences"), lambda r: "language it" in str(r.get("preferences")))
    check("customer1 asks for the key of customer2: IAM denies", call(c1, "preferences___get_preferences", {"customer_id": "C-200"}),
          lambda r: r.get("status") == "REJECTED" and "AccessDenied" in r.get("code", ""))
    check("customer2 reads its preferences", call(c2, "preferences___get_preferences"), lambda r: "language en" in str(r.get("preferences")))

    print("\n== E. S3 Vectors: IAM decides by index; the filter chosen by the caller is only best effort")
    check("customer1 (standard) reads the standard documents", call(c1, "knowledge___search_policy_docs", {"query": "refund"}),
          lambda r: any("30 days" in d for d in r.get("documents", [])))
    check("customer1 asks for the premium index: IAM denies", call(c1, "knowledge___search_policy_docs", {"query": "refund", "tier": "premium"}),
          lambda r: r.get("status") == "REJECTED" and "AccessDenied" in r.get("code", ""))
    check("customer2 (premium) reads the premium documents", call(c2, "knowledge___search_policy_docs", {"query": "refund"}),
          lambda r: any("90 days" in d for d in r.get("documents", [])))
    check("customer2 asks for the standard index: IAM denies", call(c2, "knowledge___search_policy_docs", {"query": "refund", "tier": "standard"}),
          lambda r: r.get("status") == "REJECTED" and "AccessDenied" in r.get("code", ""))
    check("CONTRAST: a shared index with a caller-chosen filter leaks premium to standard",
          call(c1, "knowledge___search_policy_docs_shared", {"query": "refund", "tier_filter": "premium"}),
          lambda r: any("90 days" in d for d in r.get("documents", [])))
    check("the shared index without a filter returns the standard documents",
          call(c1, "knowledge___search_policy_docs_shared", {"query": "refund"}),
          lambda r: any("30 days" in d for d in r.get("documents", [])) and not any("90 days" in d for d in r.get("documents", [])))

    print("\n%d of %d checks passed" % (sum(results), len(results)))
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
