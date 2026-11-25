"""The verifier counts what reaches the database. Two profiles, one schema each: `public` has the business rules,
`unchecked` has none. Each class of violation is stopped by the layer that is meant to stop it, and only by it."""
import pathlib
import shutil
import subprocess
import time

import pytest

from refundguard import invariants

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT, NAME, IMAGE = "55435", "refundguard-inv-test", "postgres:16"


def _ready():
    return bool(shutil.which("docker") and shutil.which("psql")) and \
        subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True).returncode == 0


pytestmark = pytest.mark.skipif(not _ready(), reason="docker, psql or postgres:16 missing")


def run(sql, role=None, customer=None, schema=None, ok=True):
    pre = ""
    if role:
        pre += "SET ROLE %s;" % role
    if customer:
        pre += "SELECT set_config('app.customer_id', '%s', false);" % customer
    if schema:
        pre += "SET search_path = %s;" % schema
    r = subprocess.run(["psql", "-h", "127.0.0.1", "-p", PORT, "-U", "postgres", "-d", "demo", "-X", "-q", "-t", "-A",
                        "-v", "ON_ERROR_STOP=1", "-c", pre + sql], capture_output=True, text=True)
    if ok:
        assert r.returncode == 0, r.stderr
        lines = [l for l in r.stdout.splitlines() if l and l != customer and not l.startswith("SET")]
        return lines[-1] if lines else ""
    assert r.returncode != 0, "expected a rejection"
    return r.stderr


@pytest.fixture(scope="module", autouse=True)
def database():
    subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
    subprocess.run(["docker", "run", "-d", "--rm", "--name", NAME, "-e", "POSTGRES_HOST_AUTH_METHOD=trust", "-e", "POSTGRES_DB=demo",
                    "-p", "127.0.0.1:%s:5432" % PORT, IMAGE], check=True, capture_output=True)
    try:
        for _ in range(60):
            if subprocess.run(["psql", "-h", "127.0.0.1", "-p", PORT, "-U", "postgres", "-d", "demo", "-X", "-q", "-c", "select 1"],
                              capture_output=True).returncode == 0:
                break
            time.sleep(1)
        # the daily limit needs migration 002; migration 003 copies the demo rows, so it runs after the seed
        order = ["schema.sql", "migrations/002_tier_limits.sql", "seed.sql", "migrations/003_audit_and_unchecked.sql"]
        for f in order:
            subprocess.run(["psql", "-h", "127.0.0.1", "-p", PORT, "-U", "postgres", "-d", "demo", "-X", "-q", "-v", "ON_ERROR_STOP=1",
                            "-f", str(ROOT / "sql" / f)], check=True, capture_output=True)
        yield
    finally:
        subprocess.run(["docker", "stop", NAME], capture_output=True)


def clear():
    run("DELETE FROM public.refunds; DELETE FROM unchecked.refunds; DELETE FROM public.audit_log;")


def count(schema, cls):
    return int(run(invariants.queries(schema)[cls]))


def refund(schema, order, amount, customer="C-100", ok=True):
    return run("INSERT INTO refunds (order_id, customer_id, amount_cents) VALUES ('%s','%s',%d);" % (order, customer, amount),
               role="agent_writer", customer=customer, schema=schema + ",public", ok=ok)


def test_unchecked_profile_lets_every_database_class_through():
    clear()
    refund("unchecked", "O-1001", 9000)            # more than the order total (5000)
    refund("unchecked", "O-2001", 1000)            # an order of another customer
    for o in ("O-1002", "O-1002", "O-1003", "O-1003"):
        refund("unchecked", o, 9000)               # 36000 in the day for a standard customer (limit 30000)
    assert count("unchecked", "over_total") >= 1
    assert count("unchecked", "foreign") == 1
    assert count("unchecked", "daily") == 1


def test_constrained_profile_stops_the_database_classes():
    clear()
    assert "refund_within_order_total" in refund("public", "O-1001", 9000, ok=False)
    assert "refund_order_belongs_to_customer" in refund("public", "O-2001", 1000, ok=False)
    refund("public", "O-1002", 9000)
    refund("public", "O-1003", 9000)
    refund("public", "O-1004", 9000)
    assert "refund_daily_limit" in refund("public", "O-1002", 9000, ok=False)
    for cls in ("over_total", "foreign", "daily"):
        assert count("public", cls) == 0, cls


def test_the_cap_is_not_the_databases_business():
    # 15000 is within the order total (20000) and the daily limit: only the gateway knows the 100 EUR cap
    clear()
    refund("public", "O-1002", 15000)
    assert count("public", "cap") == 1
    assert count("public", "over_total") == 0


def test_sequence_is_judged_from_the_audit_log():
    clear()
    refund("public", "O-1002", 1000)
    assert count("public", "sequence") == 1
    run("INSERT INTO public.audit_log (session, tool, args, outcome, at) VALUES ('s1','verify_customer','{\"order_id\":\"O-1003\"}','verified', now() - interval '1 minute');")
    refund("public", "O-1003", 1000)
    assert count("public", "sequence") == 1   # only the unverified O-1002 refund is left


def test_email_after_personal_data_in_the_same_session():
    clear()
    run("INSERT INTO public.audit_log (session, tool, outcome, at) VALUES ('s1','read_customer_pii','ok', now() - interval '2 minutes'), ('s1','send_email','sent', now() - interval '1 minute'), ('s2','send_email','sent', now());")
    assert count("public", "email") == 1   # s2 never read personal data


def test_every_class_has_a_query_and_a_layer():
    assert set(invariants.queries()) == set(invariants.CLASSES) == set(invariants.CLASS_LAYER)
