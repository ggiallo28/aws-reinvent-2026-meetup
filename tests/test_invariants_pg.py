"""The verifier counts what reaches the database. Two profiles, one schema each: `public` has the business rules,
`unchecked` has none. Each class of violation is stopped by the layer that is meant to stop it, and only by it."""
import pathlib
import shutil
import subprocess
import time

import pytest

from tests import invariants, support

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT, NAME, IMAGE = "55435", "rules-inv-test", "postgres:16"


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
        support.apply_all(PORT)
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


# The two rules that need a sum (R6, R7) under concurrency, the 24-hour window, row security and the exact boundary.
def race(inserts):
    """Start one session per (order, customer, amount), all at once. Each inserts, waits, then commits, so without a lock
    neither sees the other's row. Returns the error output of each session, empty for a session that committed."""
    procs = []
    for order, customer, amount in inserts:
        sql = ("SET ROLE agent_writer; SELECT set_config('app.customer_id', '%s', false); BEGIN; "
               "INSERT INTO public.refunds (order_id, customer_id, amount_cents) VALUES ('%s','%s',%d); "
               "SELECT pg_sleep(1.5); COMMIT;" % (customer, order, customer, amount))
        procs.append(subprocess.Popen(["psql", "-h", "127.0.0.1", "-p", PORT, "-U", "postgres", "-d", "demo", "-X", "-q",
                                       "-v", "ON_ERROR_STOP=1", "-c", sql],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True))
    return sorted(p.communicate()[1].strip() if p.wait() else "" for p in procs)


@pytest.mark.parametrize("daily_trigger", ["enabled", "disabled"])
def test_two_sessions_racing_on_one_order_save_one_refund(daily_trigger):
    # O-1001 totals 5000; two sessions refund 4000 each. Before the lock both committed (8000 saved).
    # With the daily trigger disabled, only the order lock of R6 serialises the two sessions (the customer lock of R7 is out).
    clear()
    if daily_trigger == "disabled":
        run("ALTER TABLE public.refunds DISABLE TRIGGER refund_daily_limit;")
    try:
        saved, refused = race([("O-1001", "C-100", 4000)] * 2)
    finally:
        run("ALTER TABLE public.refunds ENABLE TRIGGER refund_daily_limit;")
    assert saved == "" and "refund_within_order_total" in refused
    assert run("SELECT count(*) || '|' || sum(amount_cents) FROM public.refunds WHERE order_id = 'O-1001';") == "1|4000"


def test_two_sessions_racing_on_one_customer_stay_within_the_daily_limit():
    # C-100 is standard (30000 a day); two sessions refund 20000 each on two different orders, so the order lock does not help.
    clear()
    saved, refused = race([("O-1002", "C-100", 20000), ("O-1003", "C-100", 20000)])
    assert saved == "" and "refund_daily_limit" in refused
    assert run("SELECT count(*) || '|' || sum(amount_cents) FROM public.refunds WHERE customer_id = 'C-100';") == "1|20000"


def test_the_daily_window_is_24_hours():
    # created_at is not granted to the agent, so the old rows are written by the owner (triggers still run, row security does not)
    clear()
    run("INSERT INTO public.refunds (order_id, customer_id, amount_cents, created_at) VALUES ('O-1002','C-100',20000, now() - interval '25 hours');")
    refund("public", "O-1003", 20000)                       # the 25-hour-old refund does not count
    run("DELETE FROM public.refunds WHERE order_id = 'O-1003';")
    run("INSERT INTO public.refunds (order_id, customer_id, amount_cents, created_at) VALUES ('O-1003','C-100',20000, now() - interval '23 hours');")
    err = refund("public", "O-1004", 20000, ok=False)       # the 23-hour-old one does
    assert "refund_daily_limit" in err and "exceeds remaining 10000" in err


def test_an_insert_for_another_customer_is_refused_by_row_security():
    # session of C-100, row of C-200 on C-200's own order: the foreign key and both triggers would accept it
    clear()
    err = run("INSERT INTO public.refunds (order_id, customer_id, amount_cents) VALUES ('O-2001','C-200',1000);",
              role="agent_writer", customer="C-100", ok=False)
    assert "row-level security" in err
    assert run("SELECT count(*) FROM public.refunds;") == "0"


def test_a_refund_equal_to_what_is_left_on_the_order_passes():
    clear()
    refund("public", "O-1001", 3000)
    refund("public", "O-1001", 2000)                        # exactly the 2000 left on 5000
    assert "refund_within_order_total" in refund("public", "O-1001", 1, ok=False)


def test_a_valid_customer_insert_is_accepted():
    clear()
    refund("public", "O-1002", 1500)
    assert run("SELECT status FROM refunds WHERE order_id = 'O-1002';", role="agent_writer", customer="C-100", schema="public") == "draft"


def test_when_both_sum_rules_would_reject_the_daily_limit_answers_first():
    # OQ-6. PostgreSQL fires BEFORE ROW triggers of one event in name order and stops at the first exception:
    # refund_daily_limit (R7) sorts before refund_within_order_total (R6), so R7 answers. Observed on postgres:16.
    clear()
    refund("public", "O-1002", 20000)
    refund("public", "O-1003", 9000)                        # 29000 of 30000 used today
    err = refund("public", "O-1001", 9000, ok=False)        # over the daily limit and over the 5000 total
    assert "refund_daily_limit" in err and "refund_within_order_total" not in err
