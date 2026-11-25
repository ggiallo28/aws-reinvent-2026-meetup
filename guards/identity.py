"""Identity at the tool layer: the user name in the token becomes a customer, and the customer is set in every transaction.

The gateway interceptor puts the caller's claims in `_caller`. Here the user name is mapped to a customer, and each
database transaction starts with set_config('app.customer_id', ...), so row security shows only that customer's rows.
This is trusted-tool-layer identity, not a cryptographic proof that the end user owns the customer (see the plan to
verify a signed identity in the database).

The profile chooses the schema: `constrained` is `public` (with the business rules), `unchecked` has the same tables
without them, for the ablation.
"""
from .db import val


def search_path(profile):
    return "unchecked,public" if profile == "unchecked" else "public"


def customer_of(db, username):
    r = db.run("SELECT customer_id FROM identities WHERE username = :u", {"u": username})
    return val(r["records"][0][0]) if r["records"] else None


def in_customer_tx(db, customer_id, work, profile="constrained"):
    """Run work(tx) in a transaction where the customer and the schema are set. Commit on success, roll back on any error."""
    tx = db.begin()
    try:
        db.run("SELECT set_config('app.customer_id', :c, true)", {"c": customer_id}, tx)
        db.run("SELECT set_config('search_path', :p, true)", {"p": search_path(profile)}, tx)
        out = work(tx)
        db.commit(tx)
        return out
    except Exception:
        db.rollback(tx)
        raise
