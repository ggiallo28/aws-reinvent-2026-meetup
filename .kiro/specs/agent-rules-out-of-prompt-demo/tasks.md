# Implementation Plan: Agent Rules Out of the Prompt (Live Demo)

## Overview

Build order follows risk. Task 1 resolves every "verify" item from the design, because three of them (user JWT from harness to gateway, Cognito custom claims, policy attach time) can change the architecture. Tasks 2-4 stand up identity, data and tools. Task 5 creates the AgentCore project with the CLI. Tasks 6-8 add the rules, the authoring flow and the evidence. Tasks 9-11 produce the demo client, printable material, recordings and venue readiness.

Conventions: Python 3.12 for tool code and scripts, TypeScript for CDK, tests with pytest and Hypothesis. Tests that need AWS are marked `aws` and skipped offline, as in the article repository.

## Tasks

- [ ] 1. Resolve open questions with spikes and record results in the design
  - [ ] 1.1 Spike S1: user JWT from harness to gateway
    - Deploy a one-tool gateway with `CUSTOM_JWT` and a harness with `CUSTOM_JWT`
    - Invoke the harness with a per-invocation `remote_mcp` tool whose headers carry the user JWT and a policy session id
    - Confirm the Cedar principal is the Cognito user (`AgentCore::OAuthUser` with tags) and that a temporal policy sees the session
    - If it fails, try the `agentcore_gateway` tool with OAuth on-behalf-of outbound auth and record the winner
    - _Requirements: 4.5, 4.6, 17.2_
  - [ ] 1.2 Spike S2: Cognito custom claims in the access token
    - Test a pre-token-generation trigger (V2 or later) adding `role` and `customer_id`, note the required Cognito feature plan and cost
    - Confirm the claims appear as principal tags in a Cedar policy
    - _Requirements: 2.2, 2.3, 17.2_
  - [ ] 1.3 Spike S3: policy attach latency and CLI flags
    - Time `agentcore add policy` plus `agentcore deploy` against `aws bedrock-agentcore-control create-policy` plus the `policy_active` waiter
    - Confirm the spelling of the LOG_ONLY attach mode and whether `--authorizer-configuration` exists on `agentcore add gateway`
    - Decide which path the live beat uses so that one beat fits in 4 minutes
    - _Requirements: 10.6, 17.2_
  - [ ] 1.4 Spike S4: natural-language authoring for Dogwood
    - Try `agentcore gateway policy generate` and the console assistant with the R3, R4 and R5 sentences
    - Record which sentences yield a temporal candidate and how stable the output is over five tries
    - _Requirements: 10.1, 10.7, 17.2_
  - [ ] 1.5 Spike S5: confirm unverified matrix claims
    - Verify OpenSearch Serverless document-level security, Neptune and Valkey scale-to-zero, and DynamoDB `LeadingKeys` with session tags through a throwaway test
    - Update the decision matrix in `design.md` with the confirmed values
    - _Requirements: 7.3, 7.5, 17.2_
  - [ ] 1.6 Pin versions and region
    - Record the AgentCore CLI version and npm channel, `@aws/agentcore-cdk` version, CDK version, region and chosen fallback region in `docs/versions.md`
    - _Requirements: 1.6, 17.3_

- [ ] 2. Scaffold the repository and the base CDK stack
  - [ ] 2.1 Create the repository layout
    - Folders: `infra/base`, `agentcore` (CLI), `app/desk_assistant`, `src/tools`, `sql`, `policies`, `demo`, `scripts`, `tests`, `evidence`, `print`, `docs`
    - Copy reused files from `agent-tool-errors` with their license note: `opsmem/errors.py`, `opsmem/db.py`, `scripts/apply_schema.py`, `scripts/run_experiment.py`
    - _Requirements: 18.1, 18.4_
  - [ ] 2.2 Write the Cognito constructs
    - User pool, app client, four users, pre-token-generation Lambda
    - Export `discoveryUrl` and `userPoolClientId`
    - _Requirements: 2.1, 2.2, 2.4_
  - [ ] 2.3 Write the Aurora construct
    - Aurora PostgreSQL Serverless v2, minimum capacity 0, Data API, per-role secrets (`desk_tool`, `approver`, admin), ported from the article template
    - _Requirements: 1.2, 1.3_
  - [ ] 2.4 Write the DynamoDB and IAM constructs
    - `CustomerProfiles` on-demand table, `ProfileReader` role with the LeadingKeys condition and a trust policy limited to the Desk Lambda role with `sts:TagSession`
    - _Requirements: 6.2, 6.3_
  - [ ] 2.5 Write the Lambda constructs and outputs
    - Desk tools, Mail stub, interceptor; least-privilege roles; a script that copies stack outputs into the CLI project config
    - _Requirements: 1.2, 4.2_

- [ ] 3. Schema, seed data and row-level security
  - [ ] 3.1 Write `sql/schema.sql`
    - Tables `customers`, `orders`, `customer_notes` (pgvector), `refunds`, `refund_approvals`
    - Named constraints and the trigger `refund_not_above_total`
    - RLS enabled and forced on `orders`, `customer_notes`, `refunds`; policies keyed on `app.customer_id` and `app.role`; `desk_tool` without `BYPASSRLS`
    - _Requirements: 5.2, 5.5, 16.5_
  - [ ] 3.2 Write seed data
    - Customers C-1001 (alice) and C-1002 (bob); order O-2002 owned by bob; orders for alice; notes with embeddings generated at seed time; two profiles in DynamoDB
    - _Requirements: 5.3, 5.4, 6.4_
  - [ ] 3.3 Write the schema tests
    - Offline against local PostgreSQL 16 in Docker (the article's `local_db.sh` pattern): every customer-owned table has RLS enabled and forced, `desk_tool` has no bypass
    - _Requirements: 5.2_
  - [ ]* 3.4 Write the property test for data visibility
    - **Property 5: Data visibility follows identity**
    - **Validates: Requirements 5.3, 5.4, 5.6, 6.4**
  - [ ]* 3.5 Write the property test for missing identity
    - **Property 12: Missing identity sees nothing**
    - **Validates: Requirements 5.5**

- [ ] 4. Tool code, interceptor and instructive rejections
  - [ ] 4.1 Implement the Data API transaction wrapper
    - Begin transaction, `set_config(..., true)` for `app.customer_id`, `app.role`, `app.sub`, run fixed statement, commit or roll back
    - _Requirements: 5.1, 5.7_
  - [ ] 4.2 Implement the five Desk tools
    - `lookup_order`, `search_notes` (Titan embedding then pgvector query), `get_customer_profile` (assume role with session tag), `process_refund`, `approve_refund`
    - Uniform "no visible record" for missing and hidden rows
    - _Requirements: 5.3, 5.4, 5.6, 6.1, 6.4_
  - [ ] 4.3 Adapt `errors.py` for the new rules
    - New `INSTRUCTIONS` and `_LOOKUPS` for `refund_not_above_total`, `refund_positive`, and the IAM access-denied message
    - Generic rejection and trace for unknown rules
    - _Requirements: 16.1, 16.2, 16.3, 16.4_
  - [ ]* 4.4 Write the property test for instructive rejections
    - **Property 10: Every database rejection is instructive**
    - **Validates: Requirements 16.1, 16.2**
  - [ ] 4.5 Implement the interceptor
    - Strip model-supplied `_identity`, set it from claims, drop the Authorization header, never log headers
    - _Requirements: 4.3, 4.4_
  - [ ]* 4.6 Write the property test for identity stamping
    - **Property 6: The model cannot choose its identity**
    - **Validates: Requirements 4.3**
  - [ ] 4.7 Implement the Mail stub
    - Log the request, send nothing
    - _Requirements: 4.7_
  - [ ] 4.8 Checkpoint
    - Run all offline tests, ask the user if questions arise

- [ ] 5. Create the AgentCore project with the CLI
  - [ ] 5.1 Create the project and gateway
    - `agentcore create --name RecubeDemo --template empty`, `agentcore add gateway` with `CUSTOM_JWT` and the Cognito discovery URL
    - _Requirements: 1.1, 4.1_
  - [ ] 5.2 Add targets with tool schemas
    - `tools/desk_tools.json` and `tools/mail_tools.json` with `amountCents` as integer; interceptor attached with `passRequestHeaders` true
    - _Requirements: 4.2, 4.3_
  - [ ] 5.3 Add the policy engine
    - `agentcore add policy-engine --name DemoEngine --attach-to-gateways DemoGateway`, mode `enforce`, plus the LOG_ONLY path from spike S3
    - _Requirements: 1.1, 8.7_
  - [ ] 5.4 Add the harness
    - `agentcore add harness` with `CUSTOM_JWT`, explicit execution limits, `allowedTools` that excludes `Desk___approve_refund`, per-invocation prompt and model overrides documented
    - Confirm the harness execution role trust policy has `aws:SourceAccount` and `aws:SourceArn` conditions
    - _Requirements: 3.1, 3.3, 3.4_
  - [ ] 5.5 Wire extra CDK in `agentcore/cdk/lib/cdk-stack.ts`
    - Grants and environment variables for the harness, trace log group with KMS and short retention
    - _Requirements: 1.2, 11.5_
  - [ ] 5.6 Deploy and verify
    - `agentcore build`, `agentcore deploy`, `agentcore status --json`; record the gateway ARN
    - _Requirements: 1.4_

- [ ] 6. Rule library and policy matrix
  - [ ] 6.1 Write baseline B0 and rules R1 to R5
    - Files in `policies/cedar/*.cedar` and `policies/dogwood/*.dw` using the gateway ARN placeholder; `scripts/render_policies.py` fills the ARN
    - R4 in a 5-minute and a 24-hour variant
    - _Requirements: 8.1, 8.2, 8.6, 9.1, 9.4, 9.5, 13.1, 13.4_
  - [ ] 6.2 Write `policies/library.yaml`
    - Sentence, layer, baseline, persona, and an executable expected-decision table per rule, including R6 (data layer)
    - _Requirements: 13.2, 10.3_
  - [ ] 6.3 Write the validation step
    - Run the Cedar and Dogwood validators on every policy file before the matrix
    - _Requirements: 13.5_
  - [ ] 6.4 Write `scripts/policy_matrix.py`
    - Fresh session per case, replay against the deployed gateway in LOG_ONLY and ENFORCE, read decisions and determining policy ids, print pass or fail per row
    - Accept `--candidate file` to test a generated policy against a rule's table
    - _Requirements: 10.3, 13.3_
  - [ ]* 6.5 Write decision-table tests for Cedar properties
    - **Property 1: Cedar decisions are deterministic**
    - **Property 3: Default deny**
    - **Property 4: Forbid wins**
    - **Validates: Requirements 8.1, 8.2**
  - [ ]* 6.6 Write Dogwood sequence tests
    - **Property 7: Refund only after approval**
    - **Property 8: Running total cap**
    - **Property 9: No external call after a sensitive read**
    - **Validates: Requirements 9.1, 9.2, 9.3, 9.4, 9.5, 9.6**
  - [ ] 6.7 Checkpoint
    - Run the matrix on the deployed stack, ask the user if questions arise

- [ ] 7. Authoring flow and attach procedure
  - [ ] 7.1 Write the authoring wrapper
    - Script that sends a library sentence to `agentcore gateway policy generate` (or the path chosen in spike S4) and saves the candidate under `policies/generated/`
    - _Requirements: 10.1_
  - [ ] 7.2 Write the attach procedure
    - Candidate check with the matrix, attach with the path chosen in spike S3, switch to ENFORCE, start a new policy session
    - Fallback branch to the library policy
    - _Requirements: 10.3, 10.4, 10.5, 10.7_
  - [ ] 7.3 Time the full beat
    - Rehearse each beat three times and record durations; adjust the path until each beat fits in 4 minutes
    - _Requirements: 10.6_

- [ ] 8. Evidence and observability
  - [ ] 8.1 Enable gateway traces and collect span attributes
    - Capture `authorization_decision`, `determining_policies`, `mode` for each call
    - _Requirements: 11.1, 11.2_
  - [ ] 8.2 Write the decision-log printer
    - Print decision and determining policy id within 10 seconds of the call
    - _Requirements: 11.3_
  - [ ] 8.3 Write the evidence recorder
    - Create `evidence/<rule>/` with request, decision, policy, spans, and a run manifest of model id, prompt hash, tool list hash and request text
    - _Requirements: 11.4, 12.3_

- [ ] 9. Demo client, model selection and the gap run
  - [ ] 9.1 Write `demo/invoke.py`
    - Persona sign-in and token refresh, policy session handling with 409 recovery, harness call with Bearer token, streaming output, `--approve`, `--new-session`, `--prompt-variant`, `--model`, `--replay`
    - Large-font output with ALLOW and DENY labels
    - _Requirements: 3.3, 9.7, 9.8, 14.4, 15.6_
  - [ ] 9.2 Write the model pre-flight
    - Ten runs per candidate model of the override conversation against `P_rule` with the gateway in LOG_ONLY; record compliance, cost and latency
    - Select the default model by the 9-of-10 criterion
    - _Requirements: 3.5, 3.6_
  - [ ] 9.3 Write the A/B manifest check
    - Fail a pair when model id, prompt, tool list or request differ
    - _Requirements: 12.2, 12.3_
  - [ ]* 9.4 Write the prompt-independence test
    - **Property 2: Prompt independence**
    - **Property 11: A and B differ only in architecture**
    - **Validates: Requirements 12.2, 12.3, 12.5**
  - [ ] 9.5 Record the 90-second Gap_Run and the Enforced_Run
    - Screen recording from `demo/invoke.py`, stored with the evidence manifest
    - _Requirements: 12.1, 15.3_
  - [ ] 9.6 Run the final `P_min` check
    - Same request, same denial, same determining policy
    - _Requirements: 12.4_

- [ ] 10. Printable material and runbook
  - [ ] 10.1 Generate the printable document
    - `print/` builder that renders `P_rule`, `P_min`, each rule sentence, each policy and the expected decision in at least 28 point type, one policy per page
    - _Requirements: 14.1, 14.2, 14.3_
  - [ ] 10.2 Write the runbook
    - Minute-by-minute run-of-show for minutes 32-40 for Operator and Reader, fallback order, limits statements for R3 and R4, the identity-assertion limits, command cheat sheet
    - _Requirements: 9.9, 9.10, 15.4, 15.5_
  - [ ] 10.3 Prepare the slide inputs
    - Four-layer map, decision matrix table, what is provable versus enforced, and the data-layer slide citing the article and gist
    - _Requirements: 7.4, 18.3_

- [ ] 11. Venue readiness and teardown
  - [ ] 11.1 Write `scripts/preflight.sh`
    - DNS, TLS, sign-in, one harness invocation, one policy decision, from the venue machine and network
    - _Requirements: 15.1_
  - [ ] 11.2 Write `scripts/warmup.sh`
    - Keeps Aurora resumed from 10 minutes before the slot
    - _Requirements: 15.2_
  - [ ] 11.3 Rehearse on the venue network
    - Full run-of-show with both personas on the venue network and on the hotspot; update the runbook
    - _Requirements: 15.4_
  - [ ] 11.4 Write `scripts/teardown.sh`
    - `agentcore remove all`, `agentcore deploy --yes`, `cdk destroy`, then list remaining resources by tag
    - _Requirements: 1.5_
  - [ ] 11.5 Final checkpoint
    - Run the full test suite and the matrix, review the runbook with Paolo, ask the user if questions arise

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2", "1.3", "1.4", "1.5", "1.6"] },
    { "id": 1, "tasks": ["2.1"] },
    { "id": 2, "tasks": ["2.2", "2.3", "2.4", "3.1"] },
    { "id": 3, "tasks": ["2.5", "3.2", "3.3", "4.1", "4.3", "4.5", "4.7"] },
    { "id": 4, "tasks": ["3.4", "3.5", "4.2", "4.4", "4.6"] },
    { "id": 5, "tasks": ["4.8"] },
    { "id": 6, "tasks": ["5.1"] },
    { "id": 7, "tasks": ["5.2", "5.3"] },
    { "id": 8, "tasks": ["5.4", "5.5"] },
    { "id": 9, "tasks": ["5.6", "6.1"] },
    { "id": 10, "tasks": ["6.2", "6.3"] },
    { "id": 11, "tasks": ["6.4", "7.1"] },
    { "id": 12, "tasks": ["6.5", "6.6", "7.2", "8.1", "9.1"] },
    { "id": 13, "tasks": ["6.7", "7.3", "8.2", "8.3", "9.2", "9.3"] },
    { "id": 14, "tasks": ["9.4", "9.5", "9.6", "10.1", "10.2", "10.3"] },
    { "id": 15, "tasks": ["11.1", "11.2", "11.4"] },
    { "id": 16, "tasks": ["11.3"] },
    { "id": 17, "tasks": ["11.5"] }
  ]
}
```

## Notes

- Tasks marked with `*` are tests. They are optional only in the sense that the demo can run without them; the correctness claims on stage rely on them.
- Task 1 is first because three open questions (JWT from harness to gateway, Cognito custom claims, policy attach latency) can change the design. Update `design.md` with each result before starting tasks 5 and 6.
- Spike S4 decides whether the live authoring step is real for Dogwood or pre-generated. The talk must say which.
- No code beyond the spec documents was written in this phase.
