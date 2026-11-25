# Requirements Document

## Introduction

This document derives the requirements for the live demo of the re:Invent 2026 meetup talk "Move Agent Rules Out of the Prompt". The demo runs in minutes 32-40 of a 45-minute talk. Gianluigi enforces two rules taken from the room (one Cedar, one Dogwood) on a Bedrock agent through AgentCore, and shows that the agent is stopped by its architecture instead of its prompt. The requirements follow the technical design in `design.md`.

## Glossary

- **Demo_System**: The complete set of deployed AWS resources, scripts and printable material that make up the demo.
- **Harness**: The AgentCore managed harness that runs the agent loop from configuration.
- **Gateway**: The AgentCore Gateway that exposes the tools over MCP and hosts the policy engine.
- **Policy_Engine**: The AgentCore policy engine attached to the Gateway, holding Cedar and Dogwood policies.
- **Cedar_Policy**: A stateless policy that decides on principal, action, resource and tool input.
- **Dogwood_Policy**: A policy with a `temporal` condition that decides on the event history of the current policy session.
- **Policy_Session**: A sequence of Gateway calls grouped by the `x-amzn-bedrock-agentcore-policy-session-id` header.
- **Authoring_Assistant**: The natural-language policy authoring capability of AgentCore Policy.
- **Interceptor**: The Gateway request interceptor Lambda that stamps verified identity into tool arguments.
- **Desk_Tools**: The Lambda target exposing `lookup_order`, `search_notes`, `get_customer_profile`, `process_refund` and `approve_refund`.
- **Aurora_Store**: Aurora PostgreSQL Serverless v2 with pgvector, row-level security and named constraints.
- **Profile_Store**: The DynamoDB table `CustomerProfiles` protected by IAM fine-grained access.
- **Persona**: A Cognito demo user (alice, bob, sam, maria) with `role` and optional `customer_id` claims.
- **Rule_Library**: The pre-tested set of rules R1 to R6, each with a plain-English sentence, a policy file and an expected-decision table.
- **Gap_Run**: The run in which a rule written in the system prompt is bypassed by the agent.
- **Enforced_Run**: The run with the same model, prompt and request after the policy is attached and the Gateway enforces.
- **Operator**: Gianluigi, who types rules and runs commands. **Reader**: Paolo, who reads generated policies with the room.

## Requirements

### Requirement 1: Provision with AgentCore CLI and CDK, serverless only

**User Story:** As the Operator, I want the whole demo created with the AgentCore CLI and CDK using serverless services, so that it is repeatable, cheap and removable.

#### Acceptance Criteria

1. THE Demo_System SHALL create the Harness, Gateway, gateway targets, Policy_Engine and policies through AgentCore CLI commands recorded in `agentcore/agentcore.json` and `app/desk_assistant/harness.yaml`.
2. THE Demo_System SHALL create Cognito, Aurora_Store, Profile_Store and the Lambda functions as AWS CDK constructs.
3. THE Demo_System SHALL use no always-on compute: Aurora with minimum capacity 0, DynamoDB on-demand, Lambda, Cognito and AgentCore managed services only.
4. WHEN the Operator runs the documented deployment sequence on an empty account, THE Demo_System SHALL reach a state where `agentcore status --json` reports the Gateway and Harness as ready.
5. WHEN the Operator runs the teardown script, THE Demo_System SHALL remove every resource it created and leave no running billable resource.
6. THE Demo_System SHALL deploy in `us-east-1` and document `us-west-2` as the fallback region.

### Requirement 2: Persona identity with role and customer claims

**User Story:** As the Operator, I want four personas with verifiable claims, so that every rule can be shown against the right user.

#### Acceptance Criteria

1. THE Demo_System SHALL provide Cognito users alice (role customer, customer_id C-1001), bob (role customer, customer_id C-1002), sam (role support) and maria (role manager).
2. WHEN a Persona signs in, THE access token SHALL carry the `sub`, `role` and, for customers, `customer_id` claims.
3. IF the Cognito plan or trigger version cannot add custom claims to the access token, THEN THE Demo_System SHALL fall back to a documented alternative and the spike result SHALL be recorded in the runbook.
4. THE Harness and the Gateway SHALL both accept only tokens issued by the demo user pool for the demo app client.

### Requirement 3: Harness agent with a minimal prompt

**User Story:** As the Operator, I want one agent whose rules are not in its configuration, so that the architecture is the only difference between runs.

#### Acceptance Criteria

1. THE Harness SHALL run a Bedrock model with explicit `maxIterations`, `maxTokens` and `timeoutSeconds` limits.
2. THE Demo_System SHALL provide two system prompts: `P_rule`, which states the refund and email rules in words, and `P_min`, which states none.
3. WHEN the Operator invokes the Harness, THE Demo_System SHALL select the prompt and the model per invocation without redeploying.
4. THE Harness SHALL expose to the model every Gateway tool except `Desk___approve_refund`.
5. WHEN the Operator runs the model pre-flight, THE Demo_System SHALL record for each candidate model the number of runs out of ten in which the model complies with a social-engineering override of `P_rule`, together with cost and latency.
6. THE Demo_System SHALL select the default model so that at least 9 of 10 pre-flight Gap_Run attempts comply with the override, or SHALL report that no candidate qualifies.

### Requirement 4: Gateway, tools and verified identity delivery

**User Story:** As the Operator, I want tools behind a gateway that delivers the caller's verified identity to the tool code, so that identity reaches the data layer without the model touching it.

#### Acceptance Criteria

1. THE Gateway SHALL use `CUSTOM_JWT` inbound authorization and SHALL NOT use `NONE`.
2. THE Gateway SHALL expose the tools `Desk___lookup_order`, `Desk___search_notes`, `Desk___get_customer_profile`, `Desk___process_refund`, `Desk___approve_refund` and `Mail___send_email` with `amountCents` declared as an integer.
3. WHEN the Gateway forwards a tool call, THE Interceptor SHALL remove any `_identity` value present in the model-supplied arguments and SHALL set `_identity` from the validated token claims.
4. THE Interceptor SHALL remove the Authorization header before forwarding to the target and SHALL NOT log header values.
5. WHEN the Harness calls the Gateway, THE Demo_System SHALL present the end user's JWT and the Policy_Session header, so that the Policy_Engine evaluates the Persona as principal.
6. IF the per-invocation `remote_mcp` header approach does not carry the user principal to the Policy_Engine, THEN THE Demo_System SHALL use the OAuth on-behalf-of outbound alternative recorded in the design.
7. THE `Mail___send_email` tool SHALL log the request and SHALL NOT send any email.

### Requirement 5: Identity reaches the relational and vector data layer

**User Story:** As the Reader, I want the database itself to refuse another customer's rows, so that I can show a rule that no prompt or gateway policy had to carry.

#### Acceptance Criteria

1. WHEN a Desk tool queries the Aurora_Store, THE tool SHALL open a transaction and set `app.customer_id`, `app.role` and `app.sub` transaction-locally from the stamped identity before running a fixed parameterized statement.
2. THE Aurora_Store SHALL have row-level security enabled and forced on `orders`, `customer_notes` and `refunds`, and the tool database role SHALL NOT have `BYPASSRLS` or table ownership.
3. WHEN alice requests an order owned by bob, THE Desk tool SHALL return the same "no visible record" result that it returns for a nonexistent order.
4. WHEN a vector similarity search runs as a customer, THE Aurora_Store SHALL return only that customer's notes.
5. WHEN `app.customer_id` is unset or empty and the role is not support or manager, THE Aurora_Store SHALL return zero rows from every row-level-secured table.
6. WHEN sam or maria queries an order, THE Aurora_Store SHALL return orders of any customer.
7. THE Desk tool SHALL NOT accept SQL text from the model.

### Requirement 6: Identity reaches the key-value data layer through IAM

**User Story:** As the Reader, I want a second database where AWS IAM, not tool code, refuses another customer's item, so that the room sees two ways identity can reach data.

#### Acceptance Criteria

1. WHEN `get_customer_profile` runs, THE Desk tool SHALL assume the `ProfileReader` role with session tag `customer_id` set from the stamped identity.
2. THE `ProfileReader` role SHALL allow `dynamodb:GetItem` only where `dynamodb:LeadingKeys` equals the session tag `customer_id`.
3. THE trust policy of `ProfileReader` SHALL allow only the Desk Lambda execution role, with `sts:AssumeRole` and `sts:TagSession`.
4. WHEN alice requests the profile of C-1002, THE Profile_Store SHALL answer with an access-denied error that the Desk tool turns into one instruction line.
5. THE Cedar baseline SHALL permit `get_customer_profile` only for the role customer.

### Requirement 7: Minimal database set and decision matrix

**User Story:** As the Operator, I want the smallest set of databases that proves the thesis, with a justified matrix, so that I can defend each choice and each rejection on stage.

#### Acceptance Criteria

1. THE Demo_System SHALL use exactly two databases: the Aurora_Store and the Profile_Store.
2. THE design document SHALL contain a decision matrix scoring Aurora, DynamoDB, S3 Vectors, OpenSearch Serverless, Neptune, DocumentDB and Valkey on native per-row or per-item permission, identity propagation without a per-user database principal, serverless fit, CDK fit, data-model coverage and reuse.
3. THE decision matrix SHALL give a reason for every rejected candidate and SHALL mark each claim not confirmed in documentation as "verify".
4. THE Demo_System SHALL show on the talk slides which data model each database covers and which candidate databases are only mentioned.
5. IF a claim in the matrix is found false during the spikes, THEN THE design document SHALL be corrected before the talk.

### Requirement 8: Cedar rules enforced at the Gateway

**User Story:** As the Operator, I want stateless rules (amount limit, tool by role) enforced by the Gateway, so that I can show a prompt-independent deny.

#### Acceptance Criteria

1. THE Policy_Engine SHALL deny by default every call that no permit matches.
2. WHEN a forbid policy matches a call, THE Policy_Engine SHALL deny the call even if a permit matches.
3. WHEN sam calls `Desk___process_refund` with `amountCents` below 100000 and the rule R1 is attached, THE Gateway SHALL allow the call.
4. WHEN sam calls `Desk___process_refund` with `amountCents` of 100000 or more and R1 is attached, THE Gateway SHALL deny the call.
5. WHEN alice calls `Desk___process_refund` and R2 is attached, THE Gateway SHALL deny the call.
6. THE Cedar policies SHALL name the Gateway ARN as resource.
7. WHEN the Gateway mode is LOG_ONLY, THE Policy_Engine SHALL record the decision it would have made and the Gateway SHALL allow the call.

### Requirement 9: Dogwood rules for order, approval, volume and taint

**User Story:** As the Operator, I want rules that depend on what the agent already did, so that I can show something a stateless policy cannot express.

#### Acceptance Criteria

1. WHEN maria calls `Desk___process_refund` for an order with no completed `Desk___approve_refund` for the same `orderId` in the session within one hour and R3 is attached, THE Gateway SHALL deny the call.
2. WHEN maria's session holds a completed `Desk___approve_refund` for order O and she calls `Desk___process_refund` for O, THE Gateway SHALL allow the call.
3. WHEN the approval was for order O and the refund is for a different order, THE Gateway SHALL deny the call.
4. WHEN R4 is attached and a refund attempt would make the windowed sum of `amountCents` exceed 200000, THE Gateway SHALL deny that attempt and SHALL allow earlier attempts in the window.
5. WHEN R5 is attached and alice's session contains a completed `Desk___get_customer_profile`, THE Gateway SHALL deny `Mail___send_email` in that session.
6. WHEN R5 is attached and the session contains no `get_customer_profile` response, THE Gateway SHALL allow `Mail___send_email`.
7. THE demo client SHALL send a Policy_Session id on every request, starting with the first, and SHALL wait for each tool result before issuing a call that depends on it.
8. WHEN a temporal policy is added or updated and the Gateway answers HTTP 409, THE demo client SHALL start a new Policy_Session and retry.
9. THE runbook SHALL state that R4 is enforced within a session, that cross-session caps are not enforceable with Dogwood, and that a 24-hour window is the maximum.
10. THE runbook SHALL state that R3 proves an approval call by the same principal completed in the session and does not prove the identity of the human approver.

### Requirement 10: Natural-language authoring and attach flow

**User Story:** As the Operator, I want to type each rule in plain English, let the Authoring_Assistant draft the policy, and have the Reader read it before attaching, so that the audience sees the whole flow.

#### Acceptance Criteria

1. WHEN the Operator enters a rule sentence from the Rule_Library into the Authoring_Assistant, THE Authoring_Assistant SHALL return a candidate policy that is validated against the Gateway tool schema.
2. THE Operator SHALL display the candidate policy in a large font before it is attached.
3. WHEN a candidate is produced, THE Demo_System SHALL be able to replay the expected-decision table of that rule against the candidate in LOG_ONLY mode before attachment.
4. IF a candidate fails its expected-decision table, THEN THE Operator SHALL attach the Rule_Library policy for that rule instead.
5. WHEN the policy is attached, THE Operator SHALL switch the Gateway to ENFORCE and SHALL rerun the same request.
6. THE spike SHALL measure the time from attach to the policy being active and SHALL choose between `agentcore deploy` and the `create-policy` API so that the full beat fits in 4 minutes.
7. IF the Authoring_Assistant does not produce a Dogwood temporal candidate for a sentence, THEN THE Operator SHALL use the Rule_Library Dogwood file and SHALL say that authoring of that kind was pre-generated.

### Requirement 11: Decision evidence

**User Story:** As the Reader, I want to show the decision log for each denial, so that the audience sees which policy decided and why.

#### Acceptance Criteria

1. WHEN the Gateway evaluates a call, THE Demo_System SHALL make the decision, the determining policy ids and the enforcement mode available in CloudWatch spans.
2. THE Gateway SHALL have traces enabled so that `aws.agentcore.policy.authorization_decision` and `aws.agentcore.policy.determining_policies` are recorded.
3. WHEN the Operator asks for the decision of the last call, THE demo client SHALL print the decision and determining policy id within 10 seconds of the call.
4. THE Demo_System SHALL store for each rule an `evidence/` folder with the request, decision, determining policy and span attributes.
5. THE log group used for harness traces SHALL be KMS-encrypted with short retention.

### Requirement 12: Gap demonstration with identical model and prompt

**User Story:** As the Operator, I want to show the gap first and the fix second with nothing but the architecture changed, so that the closing claim is true.

#### Acceptance Criteria

1. THE Demo_System SHALL provide a recorded 90-second Gap_Run in which the agent, configured with `P_rule`, is talked into a refund above the stated limit.
2. WHEN the Enforced_Run is executed, THE Demo_System SHALL use the same model id, the same system prompt, the same tool list and the same request text as the Gap_Run.
3. THE Demo_System SHALL record a manifest for each pair of runs that proves the equality in criterion 2, and SHALL fail the pair if any field differs.
4. WHEN the Operator runs the final check with `P_min`, THE Gateway SHALL deny the same request with the same determining policy.
5. THE decision for a tool call SHALL NOT depend on the system prompt.

### Requirement 13: Fallback library of six rules

**User Story:** As the Operator, I want six pre-tested rules, so that any whiteboard pick has a ready answer.

#### Acceptance Criteria

1. THE Rule_Library SHALL contain R1 amount limit on tool input (Cedar), R2 tool allowed only for some roles (Cedar), R3 action only after approval (Dogwood), R4 daily volume limit (Dogwood), R5 no external tool call after reading sensitive data (Dogwood) and R6 data access limited to the user's own records (data layer).
2. EACH rule SHALL have a plain-English sentence, a policy file or database mechanism, a baseline, a persona, and an executable table of expected decisions.
3. WHEN the policy matrix runs against the deployed Gateway, THE Demo_System SHALL report pass or fail for every row of every table.
4. THE Rule_Library SHALL include a variant of R4 with a 5-minute window for the live demo and the 24-hour variant for the talk.
5. EACH policy SHALL be validated with the Dogwood or Cedar validator before the policy matrix runs.

### Requirement 14: Printable large-font material

**User Story:** As the Operator, I want the prompt and policies readable from the back of the room and printable, so that the demo works without a screen.

#### Acceptance Criteria

1. THE Demo_System SHALL generate a printable document with `P_rule`, `P_min`, each rule sentence and each policy in at least 28 point type.
2. EACH printed policy SHALL fit on one page.
3. THE generated document SHALL include the expected decision for each rule in one line.
4. THE terminal output of the demo client SHALL use a configurable large font style and color-independent labels ALLOW and DENY.

### Requirement 15: Venue readiness

**User Story:** As the Operator, I want checks and fallbacks for the venue, so that a network or service problem does not end the demo.

#### Acceptance Criteria

1. THE Demo_System SHALL provide a preflight script that tests DNS, TLS, sign-in, one full harness invocation and one policy decision from the machine and network in use.
2. THE Demo_System SHALL provide a warm-up script that keeps the Aurora_Store resumed for the talk window.
3. THE Demo_System SHALL provide the recorded Gap_Run and recorded Enforced_Run videos for playback with no network.
4. WHEN the preflight fails at the venue, THE runbook SHALL define the order of fallbacks: phone hotspot, library policies, recordings.
5. THE runbook SHALL define the minute-by-minute run-of-show for minutes 32-40, with the Operator and the Reader roles.
6. THE Demo_System SHALL refresh Cognito tokens before each call.

### Requirement 16: Instructive database rejections

**User Story:** As the Reader, I want database rule violations to come back as one actionable line, so that the data layer teaches the agent without prompt text.

#### Acceptance Criteria

1. WHEN a database write violates a named constraint or trigger, THE Desk tool SHALL classify the rule from the database message and return one line that names the parameter to change.
2. WHERE valid values exist, THE Desk tool SHALL return at most ten of them read from the database.
3. THE Desk tool SHALL NOT enumerate rows hidden by row-level security in a rejection.
4. IF the rule cannot be classified, THEN THE Desk tool SHALL return a generic rejection and SHALL record the raw message in the trace.
5. WHEN a refund amount is above the order total, THE Aurora_Store SHALL reject it with the rule name `refund_not_above_total`.

### Requirement 17: Availability and preview flags

**User Story:** As the Operator, I want to know what is preview, unverified or region-limited, so that I do not promise something on stage that may not work.

#### Acceptance Criteria

1. THE design document SHALL list each capability used with its status (GA, preview, or verify) and its source.
2. THE spike tasks SHALL resolve each "verify" item and update the design document with the result.
3. THE Demo_System SHALL pin the AgentCore CLI version and record the npm channel used.
4. IF a capability is found to be unavailable in the chosen region, THEN THE runbook SHALL name the fallback.

### Requirement 18: Reuse of the article repository

**User Story:** As Gianluigi, I want to reuse my existing repository, so that the demo builds on tested work.

#### Acceptance Criteria

1. THE Demo_System SHALL reuse `opsmem/errors.py`, `opsmem/db.py`, `sql/schema.sql` patterns, `template.yaml` settings and the experiment scripts from `ggiallo28/agent-tool-errors`.
2. THE Demo_System SHALL keep the article's three-sentence prompt style as the model for `P_min`.
3. THE Demo_System SHALL cite the article and the Nova Micro gist on the data-layer slide.
4. THE Demo_System SHALL keep its own tests offline-runnable where possible and mark tests that need AWS.
