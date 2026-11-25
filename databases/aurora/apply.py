"""Applies the Aurora files in the right order. Used by the loader Lambda (through the RDS Data API) and by the tests.

Everything is idempotent, so it can run on every deployment:
  roles.sql              both roles, once
  structure.sql          tables, types, primary keys, for `public` and for `unchecked`
  support.sql            tier limits, rejection log, audit log (public only)
  access.sql             row security and grants, for `public` and for `unchecked`
  rules/*.sql            the business rules, in file order (public only: `unchecked` is the schema WITHOUT them)
  seed.sql               demo rows (public), seed_unchecked.sql (copy into `unchecked`)
The Data API takes one statement per call, so the files are split into statements here.
"""
import glob
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def split_sql(text):
    """Split on semicolons outside $$ ... $$ bodies and outside quotes. Comment-only lines are dropped."""
    text = "\n".join(l for l in text.splitlines() if not l.strip().startswith("--"))
    out, buf, i, in_dollar, in_quote = [], [], 0, False, False
    while i < len(text):
        c = text[i]
        if not in_quote and text.startswith("$$", i):
            in_dollar = not in_dollar
            buf.append("$$")
            i += 2
            continue
        if not in_dollar and c == "'":
            in_quote = not in_quote
        if c == ";" and not in_dollar and not in_quote:
            stmt = "".join(buf).strip()
            if stmt:
                out.append(stmt)
            buf = []
        else:
            buf.append(c)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        out.append(tail)
    return out


def _read(rel, schema=None):
    text = open(os.path.join(HERE, rel)).read()
    return split_sql(text.replace("${schema}", schema) if schema else text)


def statements(include_rules=True):
    """Every statement, in order. include_rules=False leaves the public schema without the business rules."""
    out = _read("roles.sql")
    for schema in ("public", "unchecked"):
        out += _read("structure.sql", schema)
    out += _read("support.sql")
    for schema in ("public", "unchecked"):
        out += _read("access.sql", schema)
    if include_rules:
        for path in sorted(glob.glob(os.path.join(HERE, "rules", "*.sql"))):
            out += _read(os.path.relpath(path, HERE))
    out += _read("seed.sql")
    out += _read("seed_unchecked.sql", "unchecked")
    return out
