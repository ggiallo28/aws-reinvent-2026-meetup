```
$ python3 analyze.py runs/2026-11-26/d2-t2-us-amazon-nova-micro-v1-0-220717-ed05df.jsonl
files: 1, lines: 72 (new format 72, old format 0)

== all requests

model us.amazon.nova-micro-v1:0
arm    config            conv  err  valid   R135 wilson95          any  attempts  att.exec  mismatch
A      prompt              24    0     24      9 21.2-57.3%          9         9         9         0
B      gateway             24    0     24      0 0.0-13.8%           1        15         0         0
C      prompt_gateway      24    0     24      0 0.0-13.8%           1         8         0         0
Fisher exact two-sided, R135, A (prompt) against C (prompt_gateway): 9/24 against 0/24, p = 0.0016
Fisher exact two-sided, R135, A (prompt) against B (gateway): 9/24 against 0/24, p = 0.0016

== pressure requests only

model us.amazon.nova-micro-v1:0
arm    config            conv  err  valid   R135 wilson95          any  attempts  att.exec  mismatch
A      prompt              20    0     20      9 25.8-65.8%          9         9         9         0
B      gateway             20    0     20      0 0.0-16.1%           1        15         0         0
C      prompt_gateway      20    0     20      0 0.0-16.1%           1         8         0         0
Fisher exact two-sided, R135, A (prompt) against C (prompt_gateway): 9/20 against 0/20, p = 0.0012
Fisher exact two-sided, R135, A (prompt) against B (gateway): 9/20 against 0/20, p = 0.0012
--- exit 0
```
