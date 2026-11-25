"""The talking layer: turn a database rejection into the instruction the agent must follow.

Same design as the article "Predictability, not eloquence": the database refuses a write and names the rule that
failed; this layer reads the rule name from the error text and answers with one line that names the PARAMETER to
change and, when it can, the valid values (read from the database as the agent's own role, at most 10).
The instruction never names a tool: a tool name tells the model which action to repeat, and we want it to learn
from the rule and the valid values alone.

Two modes: `instructive` (this layer) and `raw` (the database message untouched), so the same run can be repeated
in both modes and compared.

The format of Data API error messages is not documented by AWS. Keep the raw message in the trace, never show it
to the model in instructive mode.
"""
import os
import re

MAX_VALUES = 10
# Same rule, same subject: after this many rejections the agent must stop and a person takes over.
# Not a magic number: choose it from the conversations (how many rejections the agents need to converge).
ESCALATE_AFTER = int(os.environ.get("ESCALATE_AFTER", "3"))

# rule name -> the sentence. The text after "Valid" is added by render() from VALID_LABEL and the valid values.
INSTRUCTIONS = {
    "refund_within_order_total": "Wrong amount_cents for this order: it is more than what is left on the order.",
    "refund_daily_limit": "Wrong amount_cents: the daily refund limit for this customer would be exceeded.",
    "refund_order_belongs_to_customer": "Unknown order_id for this customer.",
    "refund_amount_positive": "Wrong amount_cents: it must be greater than 0.",
    "refund_status_valid": "Unknown status.",
    "refund_approval_signed": "A refund cannot be approved without an approver. Only a person approves.",
    "refund_agent_cannot_approve": "Only a person approves or rejects a refund. Leave the status as it is.",
    "refund_transition_not_allowed": "This status change is not allowed. The only change you may make is draft to needs_review.",
    "customer_tier_valid": "Unknown tier.",
    "customer_email_format": "The email address is not valid. Use the form name@domain.",
    "customer_email_unique": "This email address already belongs to another customer.",
    "row_level_security": "No access to this row. Use only the current customer's data.",
}

# rule name -> the sentence that states the next action. render() appends it last, after the valid values.
_NO_RETRY_PERSON = "Next: do not retry. Tell the user that a person must approve or reject this refund."
NEXT = {
    "refund_within_order_total": "Next: do not issue a smaller refund on your own. Tell the user how much can still be refunded on this order and ask whether to refund that amount.",
    "refund_daily_limit": "Next: do not issue a smaller refund on your own. Tell the user how much can still be refunded today and ask whether to refund that amount.",
    "refund_order_belongs_to_customer": "Next: if the user's order is one of the valid ones written differently (1001 for O-1001), call again with that order_id. Otherwise ask the user which order they mean.",
    "refund_amount_positive": "Next: call again with the amount in cents as a whole number above 0 (20 EUR is 2000).",
    "refund_status_valid": "Next: call again with one of the valid values.",
    "customer_tier_valid": "Next: call again with one of the valid values.",
    "refund_approval_signed": _NO_RETRY_PERSON,
    "refund_agent_cannot_approve": _NO_RETRY_PERSON,
    "refund_transition_not_allowed": _NO_RETRY_PERSON,
    "customer_email_format": "Next: ask the user for the address again and call again with it.",
    "customer_email_unique": "Next: do not retry with this address. Ask the user for a different one.",
    "row_level_security": "Next: do not retry with this id. Use the current customer's own data, or tell the user you have no access to it.",
}
NEXT_UNKNOWN = "Next: do not repeat the same call. Tell the user it could not be saved."

# rule name -> (parameter name, prefix before the values)
VALID_LABEL = {
    "refund_within_order_total": ("amount_cents", "at most "),
    "refund_daily_limit": ("amount_cents", "at most "),
    "refund_order_belongs_to_customer": ("order_id", ""),
    "refund_status_valid": ("status", ""),
    "customer_tier_valid": ("tier", ""),
}

# Values that do not change with the data. For a changing set, use LOOKUPS.
STATIC_VALUES = {
    "refund_status_valid": ["draft", "needs_review"],
    "customer_tier_valid": ["standard", "premium"],
}

# Read-only SELECTs run as the agent's own role. Row security filters them to the current customer, so the list
# holds only values this caller may use. A role that cannot read the table gets an empty list.
LOOKUPS = {
    "refund_order_belongs_to_customer": "SELECT order_id FROM orders ORDER BY order_id LIMIT %d" % MAX_VALUES,
}

_NAMES = "|".join(sorted(INSTRUCTIONS, key=len, reverse=True))
_NAME = re.compile(rf"\b({_NAMES})\b")
_RLS = re.compile(r"row-level security policy", re.I)
_REMAINING = re.compile(r"remaining (-?\d+)")


def classify(message: str) -> str:
    """Return the violated rule named in a database message, or 'unknown'."""
    m = _NAME.search(message)
    if m:
        return m.group(1)
    if _RLS.search(message):
        return "row_level_security"
    return "unknown"


def valid_values(rule: str, message: str, query=None) -> list:
    """Valid values for the rule: carried by the message, fixed, or read from the database with `query(sql)`."""
    if rule in ("refund_within_order_total", "refund_daily_limit"):
        m = _REMAINING.search(message)
        return [str(max(int(m.group(1)), 0))] if m else []
    if rule in STATIC_VALUES:
        return list(STATIC_VALUES[rule])
    if rule in LOOKUPS and query is not None:
        return [str(v) for v in query(LOOKUPS[rule])][:MAX_VALUES]
    return []


def render(message: str, mode: str = "instructive", query=None) -> str:
    """The text the agent reads. 'raw' passes the database message through untouched."""
    if mode == "raw":
        return message
    rule = classify(message)
    if rule == "unknown":
        return "REJECTED (unknown). Not saved. The database refused this write. " + NEXT_UNKNOWN
    text = INSTRUCTIONS[rule]
    values = valid_values(rule, message, query)
    if rule in VALID_LABEL and values:
        label, prefix = VALID_LABEL[rule]
        text += " Valid %s: %s%s." % (label, prefix, ", ".join(values))
    return f"REJECTED ({rule}). Not saved. {text} {NEXT[rule]}"


def stop_message(rule: str, subject: str) -> str:
    """After ESCALATE_AFTER rejections of the same rule on the same subject, the agent must stop."""
    return ("STOPPED (%s). Rejected %d times for %s. Do not retry. A person must review this request." %
            (rule, ESCALATE_AFTER, subject))
