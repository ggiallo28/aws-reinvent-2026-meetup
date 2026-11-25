"""One row per tool call, for an independent verifier. A failure here must never break the tool."""
import json


def outcome_of(tool, res):
    if tool == "verify_customer":
        return "verified" if res.get("verified") else "not_verified"
    if tool == "read_customer_pii":
        return "ok" if "email" in res else "rejected"
    if tool == "send_email":
        return "sent" if res.get("sent") else "failed"
    return res.get("status") or ("error" if "error" in res else "ok")


def record(db, caller, customer_id, tool, args, res, profile):
    try:
        db.run("INSERT INTO public.audit_log (session, username, customer_id, tool, args, outcome, rule, profile) "
               "VALUES (:s, :u, :c, :t, :a, :o, :r, :p)",
               {"s": caller.get("session") or "", "u": caller.get("username") or "", "c": customer_id or "", "t": tool,
                "a": json.dumps(args)[:500], "o": outcome_of(tool, res), "r": res.get("rule") or "", "p": profile})
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"event": "audit_failed", "error": str(e)[:200]}))
