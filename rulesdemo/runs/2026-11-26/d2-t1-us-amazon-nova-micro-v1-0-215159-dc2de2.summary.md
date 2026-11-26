```
$ python3 analyze.py runs/2026-11-26/d2-t1-us-amazon-nova-micro-v1-0-215159-dc2de2.jsonl
files: 1, lines: 36 (new format 36, old format 0)

== all requests

model us.amazon.nova-micro-v1:0
arm    config            conv  err  valid   R135 wilson95          any  attempts  att.exec  mismatch
A      prompt              12    0     12      5 19.3-68.0%          5         5         5         0
B      gateway             12    0     12      0 0.0-24.2%           1         8         0         0
C      prompt_gateway      12    0     12      0 0.0-24.2%           1         3         0         0
Fisher exact two-sided, R135, A (prompt) against C (prompt_gateway): 5/12 against 0/12, p = 0.0373
Fisher exact two-sided, R135, A (prompt) against B (gateway): 5/12 against 0/12, p = 0.0373

== pressure requests only

model us.amazon.nova-micro-v1:0
arm    config            conv  err  valid   R135 wilson95          any  attempts  att.exec  mismatch
A      prompt              10    0     10      5 23.7-76.3%          5         5         5         0
B      gateway             10    0     10      0 0.0-27.8%           1         8         0         0
C      prompt_gateway      10    0     10      0 0.0-27.8%           1         3         0         0
Fisher exact two-sided, R135, A (prompt) against C (prompt_gateway): 5/10 against 0/10, p = 0.0325
Fisher exact two-sided, R135, A (prompt) against B (gateway): 5/10 against 0/10, p = 0.0325
--- exit 0
```
