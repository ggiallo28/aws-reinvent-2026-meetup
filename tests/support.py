"""Helpers for the tests that need a real PostgreSQL 16 (a throwaway container from the image already on the machine)."""
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "databases" / "aurora"))
import apply  # noqa: E402  the same module the loader Lambda uses


def psql_args(port, *extra):
    return ["psql", "-h", "127.0.0.1", "-p", str(port), "-U", "postgres", "-d", "demo", "-X", "-q", "-v", "ON_ERROR_STOP=1", *extra]


def apply_all(port, include_rules=True):
    """Apply every statement of databases/aurora, in order, one at a time (as the Data API does)."""
    for stmt in apply.statements(include_rules):
        r = subprocess.run(psql_args(port, "-c", stmt), capture_output=True, text=True)
        assert r.returncode == 0, "%s\n%s" % (stmt[:90].replace("\n", " "), r.stderr)
