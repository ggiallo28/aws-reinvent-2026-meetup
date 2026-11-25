"""The guards, without a database: a fake that records what is run, in order."""
import pytest

from guards import audit, errors, escalation, identity
from guards.db import RdsData, val


class FakeDb:
    def __init__(self, rows=None, fail_in_work=False):
        self.calls, self.rows, self.fail = [], rows or {}, fail_in_work

    def begin(self):
        self.calls.append("begin")
        return "tx1"

    def commit(self, tx):
        self.calls.append("commit")

    def rollback(self, tx):
        self.calls.append("rollback")

    def run(self, statement, params=None, tx=None):
        self.calls.append(statement.split("(")[0].strip()[:40] if statement.startswith("SELECT set_config") else statement[:40])
        for key, rows in self.rows.items():
            if key in statement:
                return {"records": rows}
        return {"records": []}


def test_the_customer_and_the_schema_are_set_before_the_work_then_committed():
    db = FakeDb()
    out = identity.in_customer_tx(db, "C-100", lambda tx: (db.run("SELECT 1", tx=tx), "done")[1], "constrained")
    assert out == "done"
    assert db.calls[0] == "begin" and db.calls[-1] == "commit"
    assert db.calls.index("SELECT set_config") < db.calls.index("SELECT 1")


def test_a_failure_rolls_back_and_the_error_goes_up():
    db = FakeDb()

    def work(tx):
        raise RuntimeError("database refused")
    with pytest.raises(RuntimeError):
        identity.in_customer_tx(db, "C-100", work)
    assert db.calls[-1] == "rollback" and "commit" not in db.calls


def test_the_unchecked_profile_changes_the_schema_not_the_customer():
    assert identity.search_path("unchecked") == "unchecked,public"
    assert identity.search_path("constrained") == "public"


def test_customer_of_maps_a_user_name():
    db = FakeDb({"FROM identities": [[{"stringValue": "C-200"}]]})
    assert identity.customer_of(db, "customer2") == "C-200"
    assert identity.customer_of(FakeDb(), "nobody") is None


def test_the_stop_is_reported_only_when_a_rule_reached_the_threshold():
    stopped = FakeDb({"FROM rejection_log": [[{"stringValue": "refund_within_order_total"}]]})
    assert escalation.stopped_rule(stopped, "C-100", "O-1001") == "refund_within_order_total"
    assert escalation.stopped_rule(FakeDb(), "C-100", "O-1001") is None


def test_the_stop_threshold_is_configurable_and_defaults_to_three():
    assert errors.ESCALATE_AFTER == 3


def test_audit_outcomes():
    assert audit.outcome_of("verify_customer", {"verified": True}) == "verified"
    assert audit.outcome_of("verify_customer", {"verified": False}) == "not_verified"
    assert audit.outcome_of("read_customer_pii", {"email": "a@example.invalid"}) == "ok"
    assert audit.outcome_of("read_customer_pii", {"status": "REJECTED"}) == "rejected"
    assert audit.outcome_of("send_email", {"sent": True}) == "sent"
    assert audit.outcome_of("issue_refund", {"status": "refunded"}) == "refunded"
    assert audit.outcome_of("issue_refund", {"status": "REJECTED"}) == "REJECTED"


def test_an_audit_failure_never_breaks_the_tool(capsys):
    class Broken:
        def run(self, *a, **k):
            raise RuntimeError("audit table unavailable")
    audit.record(Broken(), {"username": "u"}, "C-100", "issue_refund", {}, {"status": "refunded"}, "constrained")
    assert "audit_failed" in capsys.readouterr().out


def test_aurora_resume_is_waited_for_not_failed():
    class Resuming(Exception):
        pass

    class Client:
        class exceptions:
            DatabaseResumingException = Resuming
            DatabaseErrorException = type("E", (Exception,), {})
            BadRequestException = type("B", (Exception,), {})
        n = 0

        def execute_statement(self, **kw):
            Client.n += 1
            if Client.n < 3:
                raise Resuming("resuming after auto-pause")
            return {"records": [[{"longValue": 1}]]}
    out = RdsData(Client(), "arn", "secret", "db", tries=5, wait=0).run("SELECT 1")
    assert Client.n == 3 and val(out["records"][0][0]) == 1
