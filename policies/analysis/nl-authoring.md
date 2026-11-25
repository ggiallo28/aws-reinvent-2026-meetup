# Natural-language authoring: three sentences, 2026-11-25

What this is: the plain-English sentence of three rules, taken unchanged from the `RULE:` header of the library files, given to the policy engine's natural-language authoring feature. The generated statements are compared with the library files. **Nothing generated was attached**: a policy generation does not create a policy, and none was created from these. They are drafts to read, not rules of the demo.

How it was run: the documented operations `StartPolicyGeneration` (policy engine id, `resource.arn` of the stage gateway, `content.rawText` with the sentence, a name), then `GetPolicyGeneration` until status `GENERATED`, then `ListPolicyGenerationAssets` to read the generated definition. The operation names and fields come from the service's API model in boto3. The feature and its need for a deployed gateway and policy engine come from the AgentCore Developer Guide page "Writing policies in natural language" (https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-natural-language.html). The gateway ARN is shown as `<gateway-arn>` below.

| Rule | Sentence (from the header) | Library file | Status, time |
|---|---|---|---|
| R1 | "No refund above 100 EUR." | `../cedar/01_refund_cap.cedar` | GENERATED, 16.6 s, no findings |
| R3 | "No refund before the customer was verified for that order in this session." | `../dogwood/03_refund_requires_verification.dogwood` | GENERATED, 19.7 s, no findings |
| R5 | "No email after personal data was read in this session." | `../dogwood/05_no_email_after_pii.dogwood` | GENERATED, 19.6 s, no findings |

## R1, "No refund above 100 EUR."

Generated (definition field `policy`):

```
forbid (principal, action == AgentCore::Action::"refunds___issue_refund", resource == AgentCore::Gateway::"<gateway-arn>")
when { context.input.amount_cents > 10000 };
```

Matches the library file: **yes**, character for character, including the line break. Temporal output: no, and none was needed.

## R3, "No refund before the customer was verified for that order in this session."

Generated:

```
forbid (principal, action == AgentCore::Action::"refunds___issue_refund", resource == AgentCore::Gateway::"<gateway-arn>")
when temporal {
    !AgentCore::Action::"customers___verify_customer"::response{ input.order_id: context.input.order_id, output.verified: true, eventPrincipal: principal, sessionId: context.sessionId, eventResource: resource } since within 24h AgentCore::Action::"customers___verify_customer"::request{ input.order_id: context.input.order_id, eventPrincipal: principal, sessionId: context.sessionId, eventResource: resource }
};
```

Library: `forbid (...) unless temporal { formerly within 1h verify_customer::response{ eventResource: resource, input.order_id: context.input.order_id, output.verified: true } };`

Matches the library file: **no**. Temporal output: **yes**. Differences, by our reading of the statement (not tested, because nothing generated is attached):
- **Weaker.** The generated rule forbids a refund only when a verification of that order was *requested* in the last 24 hours and no positive verification answered since. If `verify_customer` was never called in the session, the `since` condition has nothing to start from, so a refund with no verification at all would not be forbidden. The library forbids that refund.
- The window is 24 hours, not 1 hour.
- It adds `eventPrincipal: principal` and `sessionId: context.sessionId` to the history patterns.

## R5, "No email after personal data was read in this session."

Generated:

```
forbid (principal, action == AgentCore::Action::"comms___send_email", resource == AgentCore::Gateway::"<gateway-arn>")
when temporal {
    formerly within 24h AgentCore::Action::"customers___read_customer_pii"::request{ eventPrincipal: principal, sessionId: context.sessionId, eventResource: resource }
};
```

Library: `forbid (...) when temporal { formerly within 24h read_customer_pii::response{ eventResource: resource } };`

Matches the library file: **no**. Temporal output: **yes**. Differences:
- It uses `::request`, not `::response`. A read that was denied or failed also blocks the email afterwards. The library counts only a read that completed (see the trap noted in `../README.md`).
- It adds `eventPrincipal` and `sessionId` to the pattern. The window is the same.

## What this says for the session

- A plain sentence with a number produced the exact library statement for the Cedar rule.
- For the two temporal rules the feature produced temporal statements, but both differ from the reviewed library. One is weaker than the sentence by our reading: it lets an unverified refund through.
- The library files stay the only source. A generated draft is a starting point that someone reads, tests with `policy_checks.py` and, for the cap rule, can compare with the analysis described in `README.md`.

Not measured: the number of tokens each generation used, because the API response does not report it.
