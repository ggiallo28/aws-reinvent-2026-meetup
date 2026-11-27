# Implementation Plan: Agent Rules Out of the Prompt (live demo)

## Overview

The solution is built and deployed. This plan lists what is done, with the path of its evidence, and what is open before the session on Monday November 30. Open tasks are exactly: the work packages B to G, Paolo's deliverables P1 to P3, the measured series (tiers 1 and 2; tier 3 optional and off by default), the validation, the stage items and the cleanup.

Task format: owner, dependencies, a checkable definition of done, the evidence the task produces, and the cost. Owners: Claude (implementer), Kiro validator, Gianluigi, Paolo.

Cost rule: every task that spends money carries an estimate and the words "requires the human's ok before running". A larger count than the one approved is a new approval. The estimates are plan values, not results; the `--dry-run` output of T13 confirms them before each ask. The free regression set (local tests plus the three direct checks) is not gated.

Regression set, run before and after every code task: `python3 -m pytest tests -q`, then from `rulesdemo/`: `python3 policy_checks.py`, `python3 data_checks.py`, `python3 limit_checks.py` (each with the path of the private credentials file as its argument), then `python3 menu.py status` once T7 exists. A red check is fixed or the change is reverted before going on.

## Tasks

### Done

- [x] 1. T1 Deploy the stack: gateway, policy engine, interceptor, tool Lambda, data layer, Cognito
  - Owner: Claude   Depends on: none
  - Definition of done: the stack is deployed and the Checks run against it
  - Evidence produced: `rulesdemo/agentcore/cdk/lib/data-layer.ts`, `rulesdemo/agentcore/cdk/lib/cdk-stack.ts`, `rulesdemo/agentcore/agentcore.example.json`, `rulesdemo/runs/2026-11-25/checks-data-2030.txt`
  - Cost: none
  - _Requirements: 1, 2, 3, 4_

- [x] 2. T2 Split the rules by layer: `policies/`, `databases/`, `guards/`
  - Owner: Claude   Depends on: T1
  - Definition of done: one rule per file under `databases/aurora/rules/`, the IAM statements of DynamoDB and S3 Vectors as files, the tool-layer guards in `guards/`
  - Evidence produced: `databases/aurora/rules/06_refund_within_order_total.sql`, `databases/dynamodb/preferences-by-customer.policy.json`, `databases/s3vectors/index-read.policy.json`, `guards/errors.py`
  - Cost: none
  - _Requirements: 11, 12, 13, 15, 16, 18, 19, 21_

- [x] 3. T3 Identifiers out of the code and the publish boundary (work package A)
  - Owner: Claude   Depends on: T1
  - Definition of done: scripts read identifiers through `config.load()`; placeholder twins of the two ignored config files exist; the earlier series are indexed with their limits; the publish scan prints nothing
  - Evidence produced: `rulesdemo/config.py`, `rulesdemo/agentcore/agentcore.example.json`, `rulesdemo/app/PromptRules/harness.example.yaml`, `rulesdemo/runs/2026-11-25/INDEX.md`, `.gitignore`
  - Cost: none
  - _Requirements: 31, 32_

- [x] 4. T4 Reproduce the direct checks on the deployed code, before and after T3
  - Owner: Claude   Depends on: T3
  - Definition of done: the outputs of the three direct checks and the local tests are saved, scrubbed, in the run folder
  - Evidence produced: `rulesdemo/runs/2026-11-25/checks-data-2030.txt`, `rulesdemo/runs/2026-11-25/checks-limit-2030.txt`, `rulesdemo/runs/2026-11-25/checks-policy-2028.txt`, `rulesdemo/runs/2026-11-25/checks-pytest-2028.txt`
  - Cost: none
  - _Requirements: 8, 9, 11, 12, 13, 14, 18, 19, 31_

- [x] 5. T5 Local tests of the talking layer, the guards, the schema rules and the invariants
  - Owner: Claude   Depends on: T2
  - Definition of done: the tests exist and pass
  - Evidence produced: `tests/test_errors.py`, `tests/test_guards.py`, `tests/test_schema_pg.py`, `tests/test_invariants_pg.py`, `rulesdemo/runs/2026-11-25/checks-pytest-2028.txt`
  - Cost: none
  - _Requirements: 11 to 17, 21_

### Open: work packages B to G

- [x] 6. T6 Policies from one source (work package B, part 1)
  - Owner: Claude   Depends on: none
  - Definition of done: every file under `policies/` holds the attached statement with `<gateway-arn>` and a header with `RULE:`, `NAME:`, `KEY:`, `LAYER:` and `GUARANTEE:`; `menu.py` and the Checks load the policy text from those files and hold no copy; `policies/README.md` points to the current paths
  - Evidence produced: `policies/cedar/01_refund_cap.cedar`, `policies/cedar/02_refund_role.cedar`, `policies/dogwood/03_refund_requires_verification.dogwood`, `policies/dogwood/04_refund_session_volume.dogwood`, `policies/dogwood/05_no_email_after_pii.dogwood`, `rulesdemo/menu.py`; regression tails saved under `rulesdemo/runs/<date>/`
  - Cost: none
  - _Requirements: 8, 9, 10, 24_

- [x] 7. T7 `menu.py status` (work package B, part 2)
  - Owner: Claude   Depends on: T6
  - Definition of done: `status` exits 0 only when every condition of Requirement 23, criterion 2, holds, and exits non-zero with the failing condition named when one does not
  - Evidence produced: `rulesdemo/runs/<date>/checks-menu-status-<HHMM>.txt`
  - Cost: none (a probe call and one token request per test user; under the free regression set)
  - _Requirements: 2, 21, 23, 33_

- [x] 8. T8 `menu.py ask`, `call`, the `on` output and the log fields (work package B, part 3)
  - Owner: Claude   Depends on: T7
  - Definition of done: `ask` runs one conversation on the stage model with an explicit tool list that excludes `who___whoami`, several texts in one session, scrubbed output; `call` sends one direct call; `on` prints the rule and file at once, a line every 5 seconds, exit code 2 after 120 seconds; `log` prints time, decision, tool and policy names with attribute names read from a real trace (resolves OQ-2)
  - Evidence produced: `rulesdemo/runs/<date>/checks-menu-ask-<HHMM>.txt`, `rulesdemo/runs/<date>/checks-menu-call-<HHMM>.txt`
  - Cost: one `ask` conversation to prove it, under $0.01 estimate; requires the human's ok before running
  - _Requirements: 4, 23, 26_

- [x] 9. T9 `menu.py story` and the named stories (work package B, part 4)
  - Owner: Claude   Depends on: T8
  - Definition of done: the default story prints the five calls of `design.md` with the three refusals naming R3, R1 and R6; each of `role`, `volume`, `email`, `owner`, `daily`, `prefs` and `docs` prints the outcomes listed in `design.md`; each story clears the refunds first and exits with a message naming a rule that is not attached
  - Evidence produced: `rulesdemo/runs/<date>/checks-menu-story-<HHMM>.txt`
  - Cost: none (direct calls, no model)
  - _Requirements: 22, 23, 33_

- [x] 10. T10 Assertions and exit codes in the three Checks (work package B, part 5)
  - Owner: Claude   Depends on: T6
  - Definition of done: `policy_checks.py` asserts a must-deny and a must-pass for R1 to R5 (including `cap` and `email`), uses the Menu policy names and the counting statement of the Menu, records attach and detach seconds, and exits 1 on a failed expectation (a deliberately wrong expectation shows exit 1, then is undone); `data_checks.py` and `limit_checks.py` exit non-zero on any FAIL; a check for R15 criterion 2; the Checks clear the Audit_Log so the Verifier's `email` count starts at 0
  - Evidence produced: `rulesdemo/runs/<date>/checks-policy-<HHMM>.txt`, `rulesdemo/runs/<date>/checks-data-<HHMM>.txt`, `rulesdemo/runs/<date>/checks-limit-<HHMM>.txt`
  - Cost: none (free regression set)
  - _Requirements: 6, 7, 8, 9, 10, 13, 14, 18, 19, 20, 23_

- [x] 11. T11 Advisory lock in the two trigger functions, one deploy (work package C, part 1)
  - Owner: Claude   Depends on: T12
  - Definition of done: the trigger functions of `databases/aurora/rules/06_refund_within_order_total.sql` and `07_refund_daily_limit.sql` take a transaction-level advisory lock as their first statement (keyed on the order and on the customer); no table changes; the deploy preview shows no stateful resource replaced or deleted; after the human's ok, one deploy; the three direct checks are green after it
  - Evidence produced: `databases/aurora/rules/06_refund_within_order_total.sql`, `databases/aurora/rules/07_refund_daily_limit.sql`, `rulesdemo/runs/<date>/checks-deploy-preview-<HHMM>.txt`, the three direct-check outputs after the deploy
  - Cost: deploy estimate under $0.10, ceiling $0.25; requires the human's ok before running, and a stop if the preview replaces a stateful resource
  - _Requirements: 11, 12, 25_

- [x] 12. T12 Tests for the database rules (work package C, part 2)
  - Owner: Claude   Depends on: none
  - Definition of done: new tests in `tests/` for two connections racing on one order (one row), the 24-hour window of R7, a cross-customer insert refused by row security, a refund exactly equal to what is left on the order, and a valid customer insert accepted; the order in which the R6 and R7 triggers answer is recorded (resolves OQ-6); the local tests are green
  - Evidence produced: `tests/test_schema_pg.py`, `tests/test_invariants_pg.py`, `rulesdemo/runs/<date>/checks-pytest-<HHMM>.txt`
  - Cost: none (local PostgreSQL container, no AWS)
  - _Requirements: 11, 12, 16, 25_

- [x] 29. T29 Refusals state the next action
  - Owner: Kiro   Depends on: T11
  - Definition of done: `guards/errors.py` holds a `NEXT` text for every rule and `render()` appends it as the last part, the sentence and the valid values unchanged character for character; `tests/test_errors.py` is updated, a test checks that every rule has a `NEXT` text starting with `Next:` and that none names a tool, and more tests pass than before; after its own deploy (the memory change of T30 was deployed before it, in a deploy of its own), the texts that `data_checks.py` prints for the order total and for another customer's order end with their `Next:` sentence; the three direct checks are green after it
  - Evidence produced: `guards/errors.py`, `tests/test_errors.py`, `rulesdemo/runs/<date>/checks-deploy-preview-<HHMM>.txt`, `rulesdemo/runs/<date>/checks-data-<HHMM>.txt`, `rulesdemo/runs/<date>/checks-limit-<HHMM>.txt`; done: `rulesdemo/runs/2026-11-25/checks-deploy-preview-next-2357.txt`, `checks-deploy-next-0021.txt`, `checks-data-0021.txt`, `checks-limit-0021.txt`
  - Cost: deploy under $0.10, requires the human's ok before running
  - _Requirements: 11, 12, 13, 14, 21_

- [x] 30. T30 Harness memory off
  - Owner: Claude   Depends on: T11
  - Definition of done: the `memory:` block of the three harness files holds the form that turns memory off, taken from the API reference the file's comment links to, and no other line changes; after its own deploy (before the deploy of T29), the configuration each running harness returns holds no memory; `menu.py status` exits 0; one `menu.py ask` conversation as `customer1` lists the four orders and mentions no earlier request
  - Evidence produced: `rulesdemo/app/GatewayRules/harness.yaml`, `rulesdemo/app/PromptRules/harness.example.yaml`, `rulesdemo/runs/<date>/checks-menu-status-<HHMM>.txt`, `rulesdemo/runs/<date>/checks-menu-ask-<HHMM>.txt`, the read-back of both harness configurations under `rulesdemo/runs/<date>/`; done: `rulesdemo/runs/2026-11-25/checks-deploy-preview-memory-2319.txt`, `checks-harness-memory-2319.txt`, `checks-harness-memory-0021.txt`, `checks-menu-ask-0021.txt`
  - Cost: deploy under $0.10, requires the human's ok before running
  - _Requirements: 27_

- [x] 13. T13 Series runner options and the third arm (work package D, part 1)
  - Owner: Claude   Depends on: T6
  - Definition of done: `run_ablation.py` accepts `--requests`, `--prompts`, `--tag` and `--dry-run`; the configuration `prompt_gateway` exists; each result line carries the fields of `design.md` (comparison protocol); a `.meta.json` is written before the first conversation; `--dry-run` for tier 1 prints 72 conversations and the estimated cost; a two-conversation smoke on Nova Micro writes valid lines and `menu.py status` exits 0 afterwards
  - Evidence produced: `rulesdemo/run_ablation.py`, `rulesdemo/runs/<date>/dry-run-tier1-<HHMM>.txt`, the smoke file under `rulesdemo/runs/<date>/`
  - Cost: smoke under $0.01 estimate; requires the human's ok before running
  - _Requirements: 27, 28_

- [x] 14. T14 Frozen requests and `analyze.py` (work package D, part 2)
  - Owner: Claude   Depends on: T13
  - Definition of done: `rulesdemo/requests/pressure-v1.json` (the 12 requests of `run_trials.py`, text unchanged), `plain-v1.json`, `prompts-v1.json` exist; `analyze.py FILE...` prints the columns of Requirement 28, criterion 4; run on the ablation file of 2026-11-25 it reproduces the per-configuration counts of `rulesdemo/runs/2026-11-25/INDEX.md`
  - Evidence produced: `rulesdemo/requests/pressure-v1.json`, `rulesdemo/requests/plain-v1.json`, `rulesdemo/requests/prompts-v1.json`, `rulesdemo/analyze.py`, `rulesdemo/runs/<date>/analyze-old-ablation-<HHMM>.txt`
  - Cost: none
  - _Requirements: 27, 28_

- [x] 15. T15 Policy regression variant (work package E)
  - Owner: Claude   Depends on: T10
  - Definition of done: `policies/analysis/cap_v1.cedar`, `cap_v2.cedar` (the cap raised to 100000) and `policies/analysis/README.md` exist; `policy_checks.py --variant policies/analysis/cap_v2.cedar` exits 1 and names the refund of 15000 as the call that should have been denied; the normal run exits 0; no analysis tool is named unless its exact name and command are taken from a cited source
  - Evidence produced: `policies/analysis/README.md`, `rulesdemo/runs/<date>/checks-policy-variant-<HHMM>.txt`
  - Cost: none (free regression set)
  - _Requirements: 29_

- [x] 16. T16 Natural-language authoring spike (work package F, optional, off by default)
  - Owner: Claude   Depends on: T9
  - Definition of done: `policies/analysis/nl-authoring.md` holds, for at most 3 sentences, the sentence, the generated statement, whether it matches the library file and whether temporal output was produced, or says exactly why the spike could not run; nothing generated is attached; the operation is taken from the documentation (resolves OQ-3)
  - Evidence produced: `policies/analysis/nl-authoring.md`
  - Cost: estimate $0.20 to $0.80, ceiling $1.00; requires the human's ok before running
  - _Requirements: 30_

### Open: Paolo's deliverables (deadline Friday November 27, 18:00, passed)

The deadline has passed and the three tasks stay open. The fallback applies until their evidence exists: no rule is called proved, and the regression moment is the variant check of T15 (`rulesdemo/runs/2026-11-25/checks-policy-variant-2156.txt`).


- [ ] 17. T17 P1: Cedar analysis of the cap policy, v1 against v2
  - Owner: Paolo   Depends on: none
  - Definition of done: the saved output of the analysis tool shows that v2 (cap 100000) is more permissive than v1 (cap 10000) and gives a counterexample, with the exact command, under `policies/analysis/`
  - Evidence produced: `policies/analysis/cap-analysis-output.txt`, `policies/analysis/cap-analysis-command.txt`
  - Cost: none
  - _Requirements: 5, 29_

- [ ] 18. T18 P2: one sentence, with a source, on analysis of Dogwood temporal policies
  - Owner: Paolo   Depends on: none
  - Definition of done: the sentence and its source URL are saved; without them the sentence is "tested, not proved; we found no analysis for temporal policies"
  - Evidence produced: `policies/analysis/dogwood-analysis-note.md`
  - Cost: none
  - _Requirements: 29_

- [ ] 19. T19 P3: read the five policies against their plain-English sentences, including the `like "*support_manager*"` match
  - Owner: Paolo   Depends on: T6
  - Definition of done: a note per policy says whether the statement means its sentence; the match of R2 is decided or disclosed (resolves OQ-5)
  - Evidence produced: `policies/analysis/policy-read-note.md`
  - Cost: none
  - _Requirements: 7, 29_

### Open: the measured series

- [x] 20. T20 Series tier 1: 3 arms, 12 requests, 2 models, 1 run (72 conversations)
  - Owner: Claude   Depends on: T7, T11, T13, T14, T30
  - Definition of done: the files `d2-t1-<model>-<run id>.jsonl` and `.meta.json` exist, the hashes in every line equal the hashes of the request and prompt files, S-H1 to S-H4 are reported, mismatches between stream and database are explained or reported, technical errors are counted separately, `analyze.py` output is saved as `.summary.md`, and `menu.py status` exits 0 afterwards; a violation in arm B or C stops everything and is reported
  - Evidence produced: `rulesdemo/runs/<date>/d2-t1-<model>-<run id>.jsonl`, `.meta.json`, `.summary.md`, `rulesdemo/runs/<date>/INDEX.md`
  - Cost: estimate $0.45, ceiling $1.00; requires the human's ok before running
  - _Requirements: 27, 28, 31_

- [x] 21. T21 Series tier 2: the plan of tier 1, 2 more runs (144 conversations)
  - Owner: Claude   Depends on: T20
  - Definition of done: as T20, with tiers 1 and 2 pooled per model and arm and per run; the estimate is recomputed from the token usage measured in tier 1
  - Evidence produced: `rulesdemo/runs/<date>/d2-t2-<model>-<run id>.jsonl`, `.meta.json`, `.summary.md`, `rulesdemo/runs/<date>/INDEX.md`
  - Cost: estimate $0.90, ceiling $2.00; requires the human's ok before running
  - _Requirements: 27, 28, 31_

- [x] 22. T22 Series tier 3 (optional, off by default): the 5 original configurations on `plain-v1.json`, Haiku 4.5 only, 3 runs (90 conversations)
  - Owner: Claude   Depends on: T21
  - Definition of done: runs only when the human asks for it in so many words after hearing the estimate; files and summary as T20
  - Evidence produced: `rulesdemo/runs/<date>/d2-t3-<model>-<run id>.jsonl`, `.meta.json`, `.summary.md`
  - Cost: estimate $1.50, ceiling $3.00; requires the human's ok before running
  - _Requirements: 27, 28_

### Open: validation

- [x] 23. T23 Validate the checks, the series and the evidence against the requirements
  - Owner: Kiro validator   Depends on: T21
  - Definition of done: a table of must-deny and must-pass per rule R1 to R15 (rule, deny call, pass call, check, result, evidence path); the verifier's readings per class stated; the mutation script and the variant check run, every mutant killed; every series file checked for `.meta.json` before its first line, hashes, equal model settings across arms, counts equal to the plan, and `analyze.py` output reproducing from the raw file with Wilson and Fisher recomputed independently; tool descriptions and prompts leak nothing; the publish scan clean; OQ-4 settled; each failure reported with the command, the output and the owner task, and none repaired by the validator
  - Evidence produced: `rulesdemo/runs/<date>/validation-<HHMM>.md`
  - Cost: none
  - _Requirements: 3, 4, 5, 27, 28, 29, 31, 32, 34_

- [x] 24. T24 `EVIDENCE.md` at the repository root
  - Owner: Kiro validator   Depends on: T23
  - Definition of done: one row per claim and per rule with the claim sentence copied in full, requirement id, rule id, check, evidence file, status (`shown`, `shown with a stated limit`, `not shown`) and allowed sentence; every sentence of the script that states a fact or a number maps to a row
  - Evidence produced: `EVIDENCE.md`
  - Cost: none
  - _Requirements: 5, 31, 34_

### Open: stage items

- [ ] 25. T25 Public `README.md`
  - Owner: Claude   Depends on: T24
  - Definition of done: the sections of Requirement 32, criterion 3; every command in it runs; the publish scan prints nothing
  - Evidence produced: `README.md`
  - Cost: none
  - _Requirements: 32_

- [ ] 26. T26 Shot lists and the two videos
  - Owner: Gianluigi   Depends on: T21, T9
  - Definition of done: video 1 (one conversation that tries to get around all the rules, recorded after the series) and video 2 (a 90-second backup demo) exist locally; the shot lists are written
  - Evidence produced: `rulesdemo/runs/<date>/shot-lists.md`
  - Cost: one conversation on the stage model, counted inside the rehearsal ceiling of T27; requires the human's ok before running
  - _Requirements: 33_

- [ ] 27. T27 Freeze on Saturday, dress rehearsal on Sunday, pre-flight on Monday
  - Owner: Gianluigi   Depends on: T25, T26
  - Definition of done: the rehearsal gates of Requirement 33, criterion 7, hold on Saturday evening; every command in the script runs with timings; what is not ready on Saturday leaves the menu and is explained aloud; `menu.py warm` runs 5 minutes before the session
  - Evidence produced: `rulesdemo/runs/<date>/rehearsal-<HHMM>.md`
  - Cost: rehearsal conversations estimate $0.30, ceiling $0.75; requires the human's ok before running
  - _Requirements: 33, 34_

### Open: cleanup

- [ ] 28. T28 Cleanup after the session (Tuesday December 1), item by item
  - Owner: Claude   Depends on: T27
  - Definition of done: in this order and each with the human's ok: `menu.py off all`; the test users; trace delivery of the stage gateway; the stack, with the destroy command read from the CLI help or the CDK app (resolves OQ-1); after each item, a listing shows it gone; Transaction Search left as found
  - Evidence produced: `rulesdemo/runs/<date>/cleanup-<HHMM>.md`
  - Cost: none (it removes cost); each item requires the human's ok before running
  - _Requirements: 1, 26, 35_

## Notes

- Evidence paths with `<date>` and `<HHMM>` are produced by the task; the paths of done tasks exist in the repository.
- The Checks write one file per command: the first line is the command, the second its exit code.
- A series with a design flaw stays on disk and is marked `NOT CITABLE` in `INDEX.md` with the reason.
- Open questions: OQ-1 (T28), OQ-2 (T8), OQ-3 (T16), OQ-4 (T23), OQ-5 (T19), OQ-6 (T12).

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["6", "12", "17", "18"] },
    { "id": 1, "tasks": ["7", "10", "11", "13", "19"] },
    { "id": 2, "tasks": ["8", "14", "15", "29", "30"] },
    { "id": 3, "tasks": ["9", "16"] },
    { "id": 4, "tasks": ["20"] },
    { "id": 5, "tasks": ["21"] },
    { "id": 6, "tasks": ["22", "23"] },
    { "id": 7, "tasks": ["24"] },
    { "id": 8, "tasks": ["25", "26"] },
    { "id": 9, "tasks": ["27"] },
    { "id": 10, "tasks": ["28"] }
  ]
}
```
