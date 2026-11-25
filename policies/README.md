# Policy library (drafts)

Verified on the live JWT gateway on 2026-11-25: 01 cap, 02 role, 03 sequence, 04 volume, 05 email after personal data (see `rulesdemo/policy_checks.py` and `LOG.md`). The rest is still a draft. Placeholders in angle brackets must be filled
from the deployed gateway. Validate each one with the `writing-agentcore-policy` skill, then run it
in LOG_ONLY before ENFORCE.

| # | Plain English (for the assistant) | Layer | File | Needs |
|---|---|---|---|---|
| 1 | Refunds above 100 EUR are not allowed | Cedar | `cedar/01_refund_cap.cedar` | `amount_cents` integer in the tool schema |
| 2 | Only support managers can issue refunds | Cedar | `cedar/02_refund_role.cedar` | real claim name from the token |
| 3 | No refund unless the customer was verified earlier in the conversation | Dogwood | `dogwood/03_refund_requires_verification.dogwood` | `response` events recorded in ENFORCE |
| 4 | At most 3 refunds per conversation in 24 hours | Dogwood | `dogwood/04_refund_session_volume.dogwood` | scripted 4-refund test for the count |
| 5 | No email after reading customer data in this conversation | Dogwood | `dogwood/05_no_email_after_pii.dogwood` | tools `read_customer_pii`, `send_email` |
| 6 | A customer sees only their own orders and refunds | Data layer | `../sql/schema.sql` (row-level security) | tool layer sets `app.customer_id` per call |
| 0 | Base permit | Cedar | `cedar/00_base_permit.cedar` | demo only |

Also in the data layer, already tested locally: refund within the order total, only a person approves,
the agent role cannot insert an approved refund (`../sql/schema.sql`, `../tests/test_schema_pg.py`).

## Traps to rehearse
- `request` also matches a denied call. Use `response` to prove that a step completed.
- A bare self-`formerly` on the same action matches the current call. Counts use `response` of the same action.
- History is per session; the longest window is 24 hours; sums and counts use integers.
- The rule "a manager approves from another session" cannot be written in Dogwood. It lives in the database roles.

## Phrasing for the assistant (to test, not yet tested)
Short, one tool, one condition, numbers in the tool's unit ("amount_cents above 10000"), the tool named exactly.

## Learned while testing on AWS
- The service analyses a policy before activating it and can reject it: `Overly Restrictive` (it would deny every request for some principal/action) or `Overly Permissive`. An unconditional forbid is rejected; limit a role rule with `principal is AgentCore::OAuthUser`.
- Temporal (Dogwood) statements use `definition={"policy": {"statement": ...}}` in the API; plain Cedar uses `{"cedar": ...}`.
- Attaching through the API takes about 25-35 seconds to be ACTIVE, removing about 5-6 seconds. `agentcore deploy` takes 1-2 minutes.
- A session id is required on every call once the engine holds a temporal policy; attaching or changing a temporal policy invalidates open sessions.
