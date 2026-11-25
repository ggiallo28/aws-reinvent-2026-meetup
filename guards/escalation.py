"""Stop an agent that keeps failing the same rule: after ESCALATE_AFTER rejections of one rule on one subject (the order)
in 15 minutes, the tool answers STOPPED and a person must take over. The count lives in rejection_log, so it holds across
calls and across the tool Lambda's containers."""
from .db import val
from .errors import ESCALATE_AFTER
from .identity import in_customer_tx


def record_rejection(db, customer_id, subject, rule, profile="constrained"):
    in_customer_tx(db, customer_id, lambda tx: db.run(
        "INSERT INTO rejection_log (customer_id, subject, rule) VALUES (:c, :s, :r)",
        {"c": customer_id, "s": subject, "r": rule}, tx), profile)


def stopped_rule(db, customer_id, subject, profile="constrained"):
    """The rule rejected ESCALATE_AFTER times for this subject in the last 15 minutes, or None."""
    r = in_customer_tx(db, customer_id, lambda tx: db.run(
        "SELECT rule FROM rejection_log WHERE subject = :s AND created_at > now() - interval '15 minutes' "
        "GROUP BY rule HAVING count(*) >= :n LIMIT 1", {"s": subject, "n": ESCALATE_AFTER}, tx), profile)
    return val(r["records"][0][0]) if r["records"] else None
