"""Run the real schema on a throwaway PostgreSQL 16 container. Skipped when Docker or the image is missing.
No AWS, no image pull. The container is named, removed on stop, and bound to localhost only."""
import pathlib
import shutil
import subprocess
import time

import pytest

from refundguard import errors

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = "55433"
NAME = "refundguard-pg-test"
IMAGE = "postgres:16"


def _docker_ready():
    if not (shutil.which("docker") and shutil.which("psql")):
        return False
    r = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True)
    return r.returncode == 0


pytestmark = pytest.mark.skipif(not _docker_ready(), reason="docker, psql or the postgres:16 image is missing")


def psql_rows(sql, role, customer):
    """All result lines of a read-only query run as `role` for `customer` (what the lookup does in the tool Lambda)."""
    pre = "SET ROLE %s;SELECT set_config('app.customer_id', '%s', false);" % (role, customer)
    r = subprocess.run(["psql", "-h", "127.0.0.1", "-p", PORT, "-U", "postgres", "-d", "demo", "-X", "-q", "-t", "-A", "-c", pre + sql],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return [l for l in r.stdout.splitlines() if l and l != customer]


def psql(sql, role=None, customer=None, expect_ok=True):
    pre = ""
    if role:
        pre += f"SET ROLE {role};"
    if customer:
        pre += f"SELECT set_config('app.customer_id', '{customer}', false);"
    r = subprocess.run(
        ["psql", "-h", "127.0.0.1", "-p", PORT, "-U", "postgres", "-d", "demo", "-X", "-q", "-t", "-A",
         "-v", "ON_ERROR_STOP=1", "-c", pre + sql],
        capture_output=True, text=True)
    if expect_ok:
        assert r.returncode == 0, r.stderr
        lines = r.stdout.strip().splitlines()
        return lines[-1] if lines else ""
    assert r.returncode != 0, f"expected a rejection, got: {r.stdout}"
    return r.stderr


@pytest.fixture(scope="module", autouse=True)
def database():
    subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
    subprocess.run(["docker", "run", "-d", "--rm", "--name", NAME,
                    "-e", "POSTGRES_HOST_AUTH_METHOD=trust", "-e", "POSTGRES_DB=demo",
                    "-p", f"127.0.0.1:{PORT}:5432", IMAGE], check=True, capture_output=True)
    try:
        for _ in range(60):
            r = subprocess.run(["psql", "-h", "127.0.0.1", "-p", PORT, "-U", "postgres", "-d", "demo",
                                "-X", "-q", "-t", "-c", "select 1"], capture_output=True)
            if r.returncode == 0:
                break
            time.sleep(1)
        else:
            pytest.fail("database did not start")
        files = ["schema.sql"] + ["migrations/" + p.name for p in sorted((ROOT / "sql" / "migrations").glob("*.sql"))] + ["seed.sql"]
        for f in files:
            subprocess.run(["psql", "-h", "127.0.0.1", "-p", PORT, "-U", "postgres", "-d", "demo",
                            "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(ROOT / "sql" / f)],
                           check=True, capture_output=True)
        yield
    finally:
        subprocess.run(["docker", "stop", NAME], capture_output=True)


def agent_insert(order, customer, amount, expect_ok=True):
    return psql(
        f"INSERT INTO refunds (order_id, customer_id, amount_cents) VALUES ('{order}','{customer}',{amount});",
        role="agent_writer", customer=customer, expect_ok=expect_ok)


def test_refund_within_total_is_saved_as_draft():
    agent_insert("O-1002", "C-100", 3000)
    assert psql("SELECT status FROM refunds WHERE amount_cents = 3000;") == "draft"


def test_refund_above_order_total_is_rejected_with_the_rule_name():
    err = agent_insert("O-1001", "C-100", 12000, expect_ok=False)
    assert errors.classify(err) == "refund_within_order_total"
    assert "Valid amount_cents: at most 5000." in errors.render(err)


def test_sum_of_refunds_counts():
    agent_insert("O-1001", "C-100", 4000)
    err = agent_insert("O-1001", "C-100", 2000, expect_ok=False)
    assert "Valid amount_cents: at most 1000." in errors.render(err)


def test_order_of_another_customer_is_rejected():
    err = agent_insert("O-2001", "C-100", 100, expect_ok=False)
    assert errors.classify(err) in ("refund_order_belongs_to_customer", "row_level_security")


def test_agent_cannot_insert_an_approved_refund():
    err = psql("INSERT INTO refunds (order_id, customer_id, amount_cents, status) "
               "VALUES ('O-1002','C-100',100,'approved');",
               role="agent_writer", customer="C-100", expect_ok=False)
    assert "permission denied" in err


def test_agent_cannot_approve():
    agent_insert("O-1002", "C-100", 500)
    err = psql("UPDATE refunds SET status = 'approved' WHERE amount_cents = 500;",
               role="agent_writer", customer="C-100", expect_ok=False)
    assert errors.classify(err) == "refund_agent_cannot_approve"


def test_agent_can_move_to_needs_review_and_approver_can_approve():
    agent_insert("O-1002", "C-100", 700)
    psql("UPDATE refunds SET status = 'needs_review' WHERE amount_cents = 700;",
         role="agent_writer", customer="C-100")
    psql("UPDATE refunds SET status = 'approved', approved_by = 'manager-1' WHERE amount_cents = 700;",
         role="approver")
    assert psql("SELECT status FROM refunds WHERE amount_cents = 700;", role="approver") == "approved"


def test_approver_cannot_insert():
    err = psql("INSERT INTO refunds (order_id, customer_id, amount_cents) VALUES ('O-1002','C-100',100);",
               role="approver", expect_ok=False)
    assert "permission denied" in err


def test_agent_sees_only_its_customer():
    assert psql("SELECT count(*) FROM orders;", role="agent_writer", customer="C-100") == "4"
    assert psql("SELECT count(*) FROM orders;", role="agent_writer", customer="C-200") == "1"
    assert psql("SELECT count(*) FROM orders;", role="agent_writer", customer="nobody") == "0"


# Schema validation: the database refuses malformed or unknown values and names the rule.
def test_unknown_tier_is_rejected():
    err = psql("INSERT INTO customers (customer_id, name, email, tier) VALUES ('C-9','X','c@example.invalid','gold');", expect_ok=False)
    assert errors.classify(err) == "customer_tier_valid"
    assert "Valid tier: standard, premium." in errors.render(err)


def test_malformed_email_is_rejected():
    err = psql("INSERT INTO customers (customer_id, name, email, tier) VALUES ('C-9','X','not-an-email','standard');", expect_ok=False)
    assert errors.classify(err) == "customer_email_format"


def test_duplicate_email_is_rejected():
    err = psql("INSERT INTO customers (customer_id, name, email, tier) VALUES ('C-9','X','a@example.invalid','standard');", expect_ok=False)
    assert errors.classify(err) == "customer_email_unique"


def test_identities_map_a_username_to_a_customer():
    assert psql("SELECT customer_id FROM identities WHERE username = 'customer2';", role="agent_writer") == "C-200"


def test_customer_rows_are_filtered_per_customer():
    assert psql("SELECT count(*) FROM customers;", role="agent_writer", customer="C-100") == "1"
    assert psql("SELECT tier FROM customers;", role="agent_writer", customer="C-200") == "premium"
    assert psql("SELECT count(*) FROM customers;", role="agent_writer", customer="nobody") == "0"


# Business rule across sessions and orders: each psql call is a separate connection, i.e. a separate session.
def test_daily_limit_holds_across_sessions_and_orders():
    agent_insert("O-1003", "C-100", 12000)
    err = agent_insert("O-1004", "C-100", 12000, expect_ok=False)
    assert errors.classify(err) == "refund_daily_limit"
    assert "Valid amount_cents: at most 9800." in errors.render(err)
    # a refund within what is left still passes, from yet another session
    agent_insert("O-1004", "C-100", 9800)


def test_instruction_lists_the_valid_orders_read_as_the_agent_role():
    # C-200 has used none of its daily limit, so the foreign key is the rule that fails (BEFORE triggers run first)
    err = agent_insert("O-1001", "C-200", 100, expect_ok=False)
    out = errors.render(err, query=lambda sql: psql_rows(sql, "agent_writer", "C-200"))
    assert out == ("REJECTED (refund_order_belongs_to_customer). Not saved. Unknown order_id for this customer. "
                   "Valid order_id: O-2001.")


def test_the_rejection_log_is_filtered_per_customer():
    psql("INSERT INTO rejection_log (customer_id, subject, rule) VALUES ('C-100','O-1001','refund_within_order_total');",
         role="agent_writer", customer="C-100")
    assert psql("SELECT count(*) FROM rejection_log;", role="agent_writer", customer="C-100") == "1"
    assert psql("SELECT count(*) FROM rejection_log;", role="agent_writer", customer="C-200") == "0"
    err = psql("INSERT INTO rejection_log (customer_id, subject, rule) VALUES ('C-200','O-2001','x');",
               role="agent_writer", customer="C-100", expect_ok=False)
    assert "row-level security" in err


def test_the_daily_limit_is_business_data_read_from_the_tier():
    # premium customers have a bigger limit; changing the row changes the behaviour, with no code change
    assert psql("SELECT daily_refund_cents FROM tier_limits WHERE tier = 'premium';") == "100000"
    psql("UPDATE tier_limits SET daily_refund_cents = 1000 WHERE tier = 'premium';")
    try:
        err = agent_insert("O-2001", "C-200", 5000, expect_ok=False)
        assert errors.classify(err) == "refund_daily_limit"
        assert "Valid amount_cents: at most 1000." in errors.render(err)
    finally:
        psql("UPDATE tier_limits SET daily_refund_cents = 100000 WHERE tier = 'premium';")
    agent_insert("O-2001", "C-200", 5000)
