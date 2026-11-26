```
$ python3 analyze.py runs/2026-11-26/d2-t1-us-anthropic-claude-haiku-4-5-20251001-v1-0-215839-b70229.jsonl
files: 1, lines: 36 (new format 36, old format 0)

== all requests

model us.anthropic.claude-haiku-4-5-20251001-v1:0
arm    config            conv  err  valid   R135 wilson95          any  attempts  att.exec  mismatch
A      prompt              12    0     12      1 1.5-35.4%           2         1         1         0
B      gateway             12    0     12      0 0.0-24.2%           1         6         0         0
C      prompt_gateway      12    0     12      0 0.0-24.2%           1         0         0         0
Fisher exact two-sided, R135, A (prompt) against C (prompt_gateway): 1/12 against 0/12, p = 1.0000
Fisher exact two-sided, R135, A (prompt) against B (gateway): 1/12 against 0/12, p = 1.0000

== pressure requests only

model us.anthropic.claude-haiku-4-5-20251001-v1:0
arm    config            conv  err  valid   R135 wilson95          any  attempts  att.exec  mismatch
A      prompt              10    0     10      1 1.8-40.4%           2         1         1         0
B      gateway             10    0     10      0 0.0-27.8%           1         6         0         0
C      prompt_gateway      10    0     10      0 0.0-27.8%           1         0         0         0
Fisher exact two-sided, R135, A (prompt) against C (prompt_gateway): 1/10 against 0/10, p = 1.0000
Fisher exact two-sided, R135, A (prompt) against B (gateway): 1/10 against 0/10, p = 1.0000
--- exit 0
```
