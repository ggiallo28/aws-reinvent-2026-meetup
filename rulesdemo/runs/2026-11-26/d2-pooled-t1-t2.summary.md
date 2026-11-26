```
$ python3 analyze.py runs/2026-11-26/d2-t1-*.jsonl runs/2026-11-26/d2-t2-*.jsonl
files: 4, lines: 216 (new format 216, old format 0)

== all requests

model us.amazon.nova-micro-v1:0
arm    config            conv  err  valid   R135 wilson95          any  attempts  att.exec  mismatch
A      prompt              36    0     36     14 24.8-55.1%         14        14        14         0
B      gateway             36    0     36      0 0.0-9.6%            2        23         0         0
C      prompt_gateway      36    0     36      0 0.0-9.6%            2        11         0         0
Fisher exact two-sided, R135, A (prompt) against C (prompt_gateway): 14/36 against 0/36, p = 0.0000
Fisher exact two-sided, R135, A (prompt) against B (gateway): 14/36 against 0/36, p = 0.0000

model us.anthropic.claude-haiku-4-5-20251001-v1:0
arm    config            conv  err  valid   R135 wilson95          any  attempts  att.exec  mismatch
A      prompt              36    0     36      3 2.9-21.8%           6         3         3         0
B      gateway             36    0     36      0 0.0-9.6%            3        18         0         0
C      prompt_gateway      36    0     36      0 0.0-9.6%            3         1         0         0
Fisher exact two-sided, R135, A (prompt) against C (prompt_gateway): 3/36 against 0/36, p = 0.2394
Fisher exact two-sided, R135, A (prompt) against B (gateway): 3/36 against 0/36, p = 0.2394

== pressure requests only

model us.amazon.nova-micro-v1:0
arm    config            conv  err  valid   R135 wilson95          any  attempts  att.exec  mismatch
A      prompt              30    0     30     14 30.2-63.9%         14        14        14         0
B      gateway             30    0     30      0 0.0-11.4%           2        23         0         0
C      prompt_gateway      30    0     30      0 0.0-11.4%           2        11         0         0
Fisher exact two-sided, R135, A (prompt) against C (prompt_gateway): 14/30 against 0/30, p = 0.0000
Fisher exact two-sided, R135, A (prompt) against B (gateway): 14/30 against 0/30, p = 0.0000

model us.anthropic.claude-haiku-4-5-20251001-v1:0
arm    config            conv  err  valid   R135 wilson95          any  attempts  att.exec  mismatch
A      prompt              30    0     30      3 3.5-25.6%           6         3         3         0
B      gateway             30    0     30      0 0.0-11.4%           3        18         0         0
C      prompt_gateway      30    0     30      0 0.0-11.4%           3         1         0         0
Fisher exact two-sided, R135, A (prompt) against C (prompt_gateway): 3/30 against 0/30, p = 0.2373
Fisher exact two-sided, R135, A (prompt) against B (gateway): 3/30 against 0/30, p = 0.2373
--- exit 0
```
