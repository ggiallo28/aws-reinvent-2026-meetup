# Policy analysis: the cap rule, v1 against v2

This folder holds material for one automated-reasoning result and for the regression moment of the demo. Nothing here is attached by `rulesdemo/menu.py`; the menu attaches only `../cedar/` and `../dogwood/`.

## The two files

| File | What it is |
|---|---|
| `cap_v1.cedar` | The rule R1, "No refund above 100 EUR", exactly as attached by the menu (`../cedar/01_refund_cap.cedar`): `issue_refund` is forbidden when `context.input.amount_cents > 10000`. |
| `cap_v2.cedar` | The same statement with one change made on purpose: the threshold is `100000` cents (1000 EUR). It stands for a careless edit that weakens the rule. |

Both files use the placeholder `<gateway-arn>` for the gateway resource. Replace it with the same value in both before an analysis, or keep the placeholder in both if the tool accepts any string there.

## What to run, and what result is expected

- Compare `cap_v1.cedar` with `cap_v2.cedar` with a Cedar policy analysis tool that can compare two policies.
- **Tool and command: to be filled by the person who runs it.** An open-source command-line tool for Cedar policy analysis, including the comparison of two policies, is described in the AWS post "Why Policy in Amazon Bedrock AgentCore chose Cedar for securing agentic workflows" (https://aws.amazon.com/blogs/security/why-policy-in-amazon-bedrock-agentcore-chose-cedar-for-securing-agentic-workflows/). Its name, its command and whether it accepts the AgentCore schema were not confirmed when this file was written.
- Expected result: v2 is **more permissive** than v1. A request is allowed under v2 and denied under v1 whenever `issue_refund` is called with `10000 < amount_cents <= 100000`. A tool that produces counterexamples should return one in that range, for example a refund of 15000 cents. Nothing is allowed under v1 and denied under v2.
- Both are forbid policies. They only take effect together with the base permit (`../cedar/00_base_permit.cedar`), and the comparison is about what each one forbids.

## Where to save the output

Save the tool's output unchanged in this folder, as `cap-v1-vs-v2-<YYYY-MM-DD>.txt`. Add at the top:
- the tool's name and version
- the exact command
- the date
- the name of the person who ran it

Only the properties that this output covers may be called proved. With no output saved, R1 stays "enforced by the engine" and nothing is called proved.

## The regression check that needs no analysis tool

`rulesdemo/policy_checks.py --variant ../policies/analysis/cap_v2.cedar` attaches v2 in place of the source and runs the R1 calls. It must exit 1 and name the refund of 15000 that should have been denied. The normal run, without `--variant`, exits 0.
