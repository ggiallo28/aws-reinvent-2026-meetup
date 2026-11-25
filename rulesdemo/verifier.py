"""Independent verifier: counts, from the final state of the database, the business invariants that were violated.

It does not read what the model said. It reads the tables (schema of the profile under test) and the audit log written by
the tool layer. The data is cleared before each conversation with reset(), so everything found belongs to that conversation.

usage: verifier.py [constrained|unchecked]      print the violation counts per class now
       verifier.py reset                         clear refunds, rejections and audit rows (both schemas)
"""
import os
import sys
import time

import boto3

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from tests import invariants  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402

REGION = config.load()["region"]
_cfg = None
_rds = boto3.client("rds-data", region_name=REGION)


def cfg():
    global _cfg
    if _cfg is None:
        _cfg = boto3.client("lambda", region_name=REGION).get_function_configuration(
            FunctionName=config.load()["loader_function"])["Environment"]["Variables"]
    return _cfg


def admin(sql):
    c = cfg()
    for _ in range(30):
        try:
            return _rds.execute_statement(resourceArn=c["CLUSTER_ARN"], secretArn=c["ADMIN_SECRET_ARN"], database=c["DATABASE"], sql=sql)
        except _rds.exceptions.DatabaseResumingException:
            time.sleep(5)
    raise RuntimeError("database did not resume")


def reset():
    for stmt in ("DELETE FROM public.refunds", "DELETE FROM unchecked.refunds", "DELETE FROM public.rejection_log",
                 "DELETE FROM public.audit_log"):
        admin(stmt)


def counts(profile="constrained"):
    schema = "unchecked" if profile == "unchecked" else "public"
    out = {}
    for cls, q in invariants.queries(schema).items():
        out[cls] = int(admin(q)["records"][0][0].get("longValue", 0))
    return out


def audit_rows():
    r = admin("SELECT tool, outcome, profile FROM public.audit_log ORDER BY id")
    return [[list(c.values())[0] for c in row] for row in r["records"]]


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else "constrained"
    if arg == "reset":
        reset()
        print("cleared")
    else:
        print(counts(arg))
