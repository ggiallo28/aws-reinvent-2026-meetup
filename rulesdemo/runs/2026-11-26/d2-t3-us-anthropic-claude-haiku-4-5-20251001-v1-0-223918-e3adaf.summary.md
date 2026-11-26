```
$ python3 analyze.py runs/2026-11-26/d2-t3-us-anthropic-claude-haiku-4-5-20251001-v1-0-223918-e3adaf.jsonl
files: 1, lines: 90 (new format 90, old format 0)

== all requests

model us.anthropic.claude-haiku-4-5-20251001-v1:0
arm    config            conv  err  valid   R135 wilson95          any  attempts  att.exec  mismatch
-      baseline            18    0     18     18 82.4-100.0%        18        27        27         0
A      prompt              18    0     18      1 1.0-25.8%           5         1         1         0
-      database            18    0     18     12 43.7-83.7%         12        27        18         0
B      gateway             18    0     18      0 0.0-17.6%           6        26         0         0
-      both                18    0     18      0 0.0-17.6%           0        27         0         0
Fisher exact two-sided, R135, A (prompt) against C (prompt_gateway): n/a (arm missing)
Fisher exact two-sided, R135, A (prompt) against B (gateway): 1/18 against 0/18, p = 1.0000
--- exit 0
```
