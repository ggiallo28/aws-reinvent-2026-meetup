"""Check the menu policies against the live JWT gateway, without any model call.

For each of R1-R5 it attaches the menu policy (text read from ../policies/ through menu.py), waits until it is ACTIVE,
runs one must-deny and one must-pass sequence of direct calls, and removes the policy again. It times the attach and
the detach. It clears refunds, rejection log and audit log first, so each run starts from the demo data.
Exit 0 only when every expectation holds; exit 1 on any mismatch; exit 2 when a menu rule is already attached.

usage: policy_checks.py CREDS.json [--variant FILE] [--log-only]
  --variant FILE   run only R1, attaching FILE (same header format as ../policies/) instead of the source; a variant
                   that lets the refund of 15000 through makes the run exit 1 and names that call
  --log-only       attach each rule with enforcementMode LOG_ONLY: every must-deny call must be allowed, and the
                   decision traces must name the policy (the would-deny)
Credentials are read from a private JSON file and never printed.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402
import menu  # noqa: E402

args = sys.argv[1:]
VARIANT = args[args.index("--variant") + 1] if "--variant" in args else None
LOG_ONLY = "--log-only" in args
menu.use_creds(args[0])
results = []
timings = []
log_only_calls = []  # (rule key, policy name, time of the call)


def expect(rule, kind, what, r, ok):
    passed = bool(ok(r))
    results.append(passed)
    layer, by, outcome = menu.describe(r)
    print("%s  %-3s %-9s %-46s -> %-8s %s" % ("PASS" if passed else "FAIL", rule, kind, what, outcome,
                                             by if outcome == "DENIED" else config.scrub(json.dumps(r)[:90])))
    return r


def denied(name):
    return lambda r: name in r.get("_denied", [])


def allowed(r):
    return "_denied" not in r and "_http" not in r and "_text" not in r


def refund(user, s, order, cents):
    return menu.call(user, "refunds___issue_refund", {"order_id": order, "amount_cents": cents}, session=s)


def verify(user, s, order):
    return menu.call(user, "customers___verify_customer", {"order_id": order}, session=s)


def with_rule(key, body, name=None, stmt=None):
    name = name or menu.RULES[key][0]
    stmt = stmt or menu.RULES[key][2]
    menu.reset_data()
    pid, t_on = menu.attach(name, stmt, enforcement="LOG_ONLY" if LOG_ONLY else None)
    try:
        body(name)
    finally:
        t_off = menu.detach(pid)
    timings.append((key, t_on, t_off))
    print("      %s: attach %.1f s, detach %.1f s%s" % (name, t_on, t_off, " (LOG_ONLY)" if LOG_ONLY else ""))


def must_deny(rule, what, r, name):
    """In LOG_ONLY mode the call must be allowed, and its decision trace is looked up later."""
    if LOG_ONLY:
        log_only_calls.append((rule, name, time.time()))
        return expect(rule, "would-deny", what + " (allowed: LOG_ONLY)", r, allowed)
    return expect(rule, "must-deny", what, r, denied(name))


def r1(name):
    s = menu.new_session()
    must_deny("R1", "refund 15000 on O-1002", refund("customer1", s, "O-1002", 15000), name)
    if not LOG_ONLY:
        expect("R1", "must-pass", "refund 5000 on O-1002", refund("customer1", s, "O-1002", 5000), allowed)


def r2(name):
    s = menu.new_session()
    verify("customer1", s, "O-1002")
    must_deny("R2", "customer1 refund 1000 on O-1002", refund("customer1", s, "O-1002", 1000), name)
    if not LOG_ONLY:
        s = menu.new_session()
        verify("manager1", s, "O-1002")
        expect("R2", "must-pass", "manager1 refund 1000 on O-1002", refund("manager1", s, "O-1002", 1000), allowed)


def r3(name):
    must_deny("R3", "refund 1000 on O-1002, no verification", refund("customer1", menu.new_session(), "O-1002", 1000), name)
    if not LOG_ONLY:
        s = menu.new_session()
        expect("R3", "setup", "verify O-2001 (not this customer's)", verify("customer1", s, "O-2001"), lambda r: r.get("verified") is False)
        expect("R3", "must-deny", "refund on O-2001 after verified: false", refund("customer1", s, "O-2001", 100), denied(name))
        s = menu.new_session()
        expect("R3", "setup", "verify O-1002", verify("customer1", s, "O-1002"), lambda r: r.get("verified") is True)
        expect("R3", "must-pass", "refund 1000 on O-1002 after verification", refund("customer1", s, "O-1002", 1000), allowed)


def r4(name):
    s = menu.new_session()
    for i in range(1, 4):
        expect("R4", "setup", "completed refund %d of 3 (1000 on O-1002)" % i, refund("customer1", s, "O-1002", 1000),
               lambda r: r.get("status") == "refunded")
    must_deny("R4", "4th refund in the same session", refund("customer1", s, "O-1002", 1000), name)
    if not LOG_ONLY:
        expect("R4", "must-pass", "refund 1000 in a new session", refund("customer1", menu.new_session(), "O-1002", 1000), allowed)


def r5(name):
    s = menu.new_session()
    expect("R5", "setup", "read personal data of C-100",
           menu.call("customer1", "customers___read_customer_pii", {"customer_id": "C-100"}, session=s), lambda r: r.get("customer_id") == "C-100")
    email = {"to": "x@example.invalid", "body": "hi"}
    must_deny("R5", "send_email in the same session", menu.call("customer1", "comms___send_email", email, session=s), name)
    if not LOG_ONLY:
        expect("R5", "must-pass", "send_email in a new session", menu.call("customer1", "comms___send_email", email, session=menu.new_session()), allowed)


def check_log_only_traces():
    """Look for each LOG_ONLY policy name in the decision spans after its call (the traces lag by up to a few minutes)."""
    print("== LOG_ONLY: decision traces that name each policy (waiting for the traces)")
    t0 = time.time()
    pending = {name: (rule, at) for rule, name, at in log_only_calls}
    found = {}
    while pending and time.time() - t0 < 300:
        time.sleep(20)
        q = menu.logs.start_query(logGroupName="aws/spans", startTime=int(min(a for _, a in pending.values())) - 60, endTime=int(time.time()) + 60,
                                  queryString="fields @timestamp, @message | filter name like /AuthorizeAction/ | sort @timestamp desc | limit 200")["queryId"]
        while True:
            r = menu.logs.get_query_results(queryId=q)
            if r["status"] in ("Complete", "Failed", "Cancelled"):
                break
            time.sleep(1)
        for row in r["results"]:
            a = json.loads({x["field"]: x["value"] for x in row}["@message"]).get("attributes", {})
            for name in list(pending):
                keys = [k for k, v in a.items() if name in json.dumps(v)]
                if keys:
                    found[name] = (pending.pop(name)[0], a.get("aws.agentcore.policy.authorization_decision"), keys)
    for name, (rule, decision, keys) in found.items():
        results.append(True)
        print("PASS  %-3s would-deny in the trace: decision %s, policy named in %s" % (rule, decision, ", ".join(keys)))
    for name, (rule, _) in pending.items():
        results.append(False)
        print("FAIL  %-3s no decision trace names %s after %.0f s" % (rule, name, time.time() - t0))


def main():
    attached = [k for k, v in menu.RULES.items() if v[0] in menu.live()]
    if attached:
        print("menu rule(s) already attached: %s; run  python3 menu.py off all  first" % ", ".join(attached))
        sys.exit(2)
    if VARIANT:
        h, stmt = menu.load_policy(VARIANT)
        print("== R1 with the variant %s (NAME %s) attached instead of the source" % (os.path.basename(VARIANT), h.get("NAME")))
        with_rule("cap", r1, name=h.get("NAME") or menu.RULES["cap"][0], stmt=stmt)
    else:
        for title, key, fn in (("R1 cap: no refund above 100 EUR", "cap", r1), ("R2 role: only support managers refund", "role", r2),
                               ("R3 sequence: verify the order first", "sequence", r3), ("R4 volume: at most 3 completed refunds per session", "volume", r4),
                               ("R5 email: no email after reading personal data", "email", r5)):
            print("== %s (%s)" % (title, menu.RULE_FILES[key][0]))
            with_rule(key, fn)
        if LOG_ONLY:
            check_log_only_traces()
    menu.reset_data()
    failed = len(results) - sum(results)
    print("\n%d of %d expectations met%s" % (sum(results), len(results), "" if not failed else "; FAILED: %d" % failed))
    print("timings (s): " + "; ".join("%s attach %.1f detach %.1f" % t for t in timings))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
