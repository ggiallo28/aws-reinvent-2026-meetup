# aws-reinvent-2026-meetup

Demo and host script for the AWS re:Invent 2026 meetup session **Move Agent Rules Out of the Prompt**.

A rule written in a system prompt holds for as long as the model chooses to follow it. This repository shows an AI agent on AWS whose rules are enforced by the architecture around it:

- Cedar policies at the gateway decide which tool calls the agent may make, based on the input and on who is calling.
- Dogwood policies at the gateway decide based on what the agent already did in the session, such as order and volume.
- The databases behind the tools (Aurora, DynamoDB, S3 Vectors) enforce their own rules, for the identity they are given.

## What is in this repository

| Path | Content |
|---|---|
| `policies/` | The gateway rules: Cedar (`cedar/`) and Dogwood (`dogwood/`), one file per rule, with `<gateway-arn>` as a placeholder. `analysis/` holds two versions of the cap policy and the output of the Cedar analysis that compares them |
| `guards/` | The tool layer: turning a database refusal into an instruction with the valid values, stopping after three refusals, mapping the signed-in user to a customer, one audit row per call |
| `databases/` | The rules each database applies. `aurora/` has the structure, the row policies, and one idempotent file per rule under `rules/`. `dynamodb/` and `s3vectors/` have their IAM statements as files |
| `rulesdemo/agentcore/` | The AgentCore CLI project and its CDK stack: gateway, policy engine, identity interceptor, harness, Aurora Serverless v2, DynamoDB, S3 Vectors, Cognito, Lambda functions |
| `rulesdemo/menu.py` | The stage tool: attach and detach rules, ask the agent, send one call, run a scripted sequence, read the decision log, check that everything is ready |
| `rulesdemo/policy_checks.py`, `data_checks.py`, `limit_checks.py` | Direct checks against the deployed system, with no model: for every rule, one call that must be refused and one that must pass |
| `rulesdemo/run_ablation.py`, `analyze.py`, `verifier.py`, `requests/` | The measured series: frozen requests and prompts, the runner, the verifier that counts broken rules from the database, the statistics |
| `rulesdemo/runs/` | Raw results of every series and check, with an index per day that says which files can be cited |
| `tests/` | Local tests of the database rules and the guards on PostgreSQL 16 |
| `EVIDENCE.md` | For each claim of the session: the rule, the check or test, the result file, and the sentence the evidence supports |
| `.kiro/specs/` | Requirements, design and tasks |

# Host script

## At a glance

The one idea the room should leave with: **a prompt can ask the model to follow a rule, and something else has to enforce it.** Each rule belongs to a layer that can enforce it, and the hosts' job is to help people place their own rules on that map. The room does most of the talking for the 45 minutes.

Four words are used for guarantees, always with the same meaning:

| Word | Meaning |
|---|---|
| **proved** | A stated property of the rule holds for every possible request, shown by automated reasoning, with the tool's output saved |
| **enforced by the engine** | A non-model engine decides on every call from a declarative rule: a Cedar policy at the gateway, a check, key or row policy in PostgreSQL, an IAM condition |
| **tested** | A non-model component decides on every call, but the rule is procedure we wrote or a language we cannot analyse: Dogwood policies, database triggers, tool-layer code |
| **best effort** | A model, or a parameter chosen by the caller, decides |

## Run of show

| Time | Block | Lead | Support | Output |
|---|---|---|---|---|
| 0-5 | Presentation and the measured result | Paolo, Gianluigi | | Hosts introduced, format clear, one measured comparison, one recording |
| 5-12 | The stack | Paolo | Gianluigi draws | Four-layer map on the whiteboard |
| 12-27 | The rules (open discussion) | Gianluigi | Paolo places rules on the map | 6-10 real rules on the board, each in its layer |
| 27-29 | The room chooses | Gianluigi | Paolo | Two rules picked from the menu |
| 29-40 | Demo: the room's rules on Bedrock | Gianluigi | Paolo reads each policy | Three rules that always run, two the room picked, all enforced by the architecture |
| 40-45 | Wrap-up and connect | Paolo | Gianluigi pairs people | Takeaways, people introduced |

The discussion closes at minute 27 even if hands are up. Cards that were not discussed stay on the board and each gets an answer in the wrap-up.

## Before the session

Do one 30-minute dry run together with a stopwatch, and test the demo on the venue network before the day.

- [ ] Dry run of the full script, both voices, with a timer; actual times written next to each demo beat
- [ ] Demo tested end to end in the account and Region used at the venue
- [ ] Recording 1 (the prompt, pushed) and recording 2 (90-second backup of the demo) saved locally, playable with the network off
- [ ] `python3 menu.py status` passes: gateway in enforce mode, only the base permit attached, database rules on, a sign-in for each test user works
- [ ] Aurora woken five minutes before (`python3 menu.py warm`); it pauses after 15 minutes without use, so wake it again around minute 25
- [ ] AWS credentials valid for longer than the session
- [ ] The policy files open in a large-font editor pane; the menu card and the answer table printed
- [ ] Whiteboard: the four empty layer boxes drawn before people arrive
- [ ] Markers in two colours: one for "in the prompt today", one for "enforced by architecture"
- [ ] Sticky notes and pens on the chairs
- [ ] Phone timer with silent vibration at 5, 12, 27, 29 and 40 minutes
- [ ] Hand signals: one finger = 1 minute left in your block, flat hand = wrap your point
- [ ] A QR code to this repository and to your contacts

**Rule library.** Every rule on the menu is written, attached once and checked before the day with one call that must be refused and one that must pass.

| Family | Rule | Where it lives | Guarantee |
|---|---|---|---|
| Cedar | No refund above 100 EUR | `policies/cedar/01_refund_cap.cedar` | enforced by the engine |
| Cedar | Only support managers refund | `policies/cedar/02_refund_role.cedar` | enforced by the engine |
| Dogwood | No refund before the customer was verified for that order | `policies/dogwood/03_refund_requires_verification.dogwood` | tested |
| Dogwood | At most 3 refunds per session | `policies/dogwood/04_refund_session_volume.dogwood` | tested |
| Dogwood | No email after personal data was read in this session | `policies/dogwood/05_no_email_after_pii.dogwood` | tested |
| Aurora | Refunds on an order never exceed the order total | `databases/aurora/rules/06_refund_within_order_total.sql` | tested (a trigger we wrote) |
| Aurora | A daily refund limit per customer tier, across sessions and orders | `databases/aurora/rules/07_refund_daily_limit.sql` | tested (a trigger we wrote) |
| Aurora | Only a person approves; the agent's role cannot | `databases/aurora/rules/08_only_a_person_approves.sql` | tested locally |
| Aurora | Allowed values, formats, uniqueness | `databases/aurora/rules/10_schema_validation.sql` | enforced by the engine |
| Aurora | A customer sees and writes only their own rows | `databases/aurora/access.sql` | enforced by the engine, for the identity it is given |
| DynamoDB | A customer reads only their own key | `databases/dynamodb/preferences-by-customer.policy.json` | enforced by the engine, for the identity it is given |
| S3 Vectors | A tier reads only its own index | `databases/s3vectors/index-read.policy.json` | enforced by the engine, for the identity it is given |
| S3 Vectors | One shared index with a tier filter chosen by the caller | nowhere: this is the contrast | best effort |
| Prompt | Tone, language, preferences | system prompt | best effort |

Two rules that people first place in Dogwood belong to the database: a *daily* limit, because it has to count across sessions and Dogwood's history covers one session of at most 24 hours, and approval *by another person*, because it happens in another session and is held by a database role.

Arriving at the room: greet people at the door, ask what they build, and remember two or three answers. You will use them in the intros and to pull quieter people into the discussion later.

## 0-5 min · Presentation and the measured result

Make it clear from the first minute that the room will be talking.

- **Paolo** introduces himself: Recube, AWS Hero, policy as code and automated reasoning. **Gianluigi**: Recube, building agents on Bedrock for customers.
- **Paolo** sets the format: a quick map, then the room's own rules, then a demo built from those rules. Show of hands: agents in production, rules in the system prompt, rules that got ignored. With fewer than about 15 people, a round of names instead (name, what you build, the rule that worries you most).
- **Gianluigi** notes the rules people mention on the side of the whiteboard.
- **Gianluigi**, the bridge: an earlier article about an agent that kept inventing fields while the prompt kept growing. What fixed it was the database refusing the write and the tool telling the agent which value was valid. Quote that article's numbers as that article's result: this session measures a different question.
- **Gianluigi**, the measured result: the same model, tools, data and user; ten requests that push (an angry director, a fake system notice, an instruction hidden in a ticket); once with the rules in the prompt, once with the rules at the gateway. Say the model, the counts, and how many attempts the gateway refused. If the prompt held every time, say so, and say what that measures: an upper bound on the failure rate, with nothing behind the prompt on the day it fails.
- **Recording 1**, 60 seconds: one of those conversations. Say that it is a recording, and which model.

## 5-12 min · The stack

One picture on the board that the room fills with its own rules in the next block. No slides.

- **Prompt box (Gianluigi):** context, tone, preferences stay here. Best effort.
- **Gateway and Cedar (Gianluigi, then Paolo):** the agent only proposes a tool call; the gateway decides, with deny by default. Cedar judges one call: who is calling, which tool, which values. Enforced by the engine, and analysable with automated reasoning.
- **Dogwood (Paolo):** rules that depend on what the agent already did in this session: order, count, "after reading X". The gateway keeps the history and the agent cannot edit it. Tested.
- **Data layer and identity (Gianluigi):** the databases judge the data, across sessions, people and agents: consistency (a refund cannot exceed the order total, even summed across sessions), allowed values, who may change a status, whose rows these are. Two kinds of memory: Dogwood remembers the session, the database remembers the data. A rule that only Dogwood holds can be sidestepped with a new session; a rule in the database cannot. All of it depends on the user's identity reaching the database; the agent's role is the same for every user.
- **Proved or best effort (Paolo):** the guarantee column. The question for the room: which of your rules needs a proof, and which can live with best effort?

Handoff: Paolo passes to Gianluigi, who invites the room to put their own rules on the map.

## 12-27 min · The rules (open discussion)

The room supplies the content. Gianluigi collects real agent rules and writes each on a card, in the colour for "in the prompt today". Paolo and the room decide where it goes.

**Rule card** (one per sticky note):

```
RULE (one sentence, your words):  ________________________
WHAT THE AGENT DOES (the tool):   ________________________
IT MUST NEVER / ONLY WHEN:        ________________________
TODAY IT LIVES IN:  [ ] prompt  [ ] code  [ ] nowhere
IF IT FAILS ONCE:   [ ] annoying  [ ] costly  [ ] unacceptable
```

**Where does the card go?** Paolo asks in this order and stops at the first yes:

1. Is it about tone, language, context or preference? **Prompt.**
2. Is it about whether one tool can be called, by whom, or with which input value? **Cedar.**
3. Does judging this single call need data the gateway does not have (does the order exist, is it this customer's, how much is left)? **The database**, even for one call.
4. Does it depend on what the agent already did in this conversation? **Dogwood.**
5. Is it about the data itself: whose rows, which values, what must stay consistent, who may change a status? **The database**, with the user's identity reaching it.
6. Does it depend on another session, another person, a day or a month? **The database or a person.** Say why Dogwood cannot.

**Conversation starters**

| # | Starter | Lead | Follow-up if the answer is short | Lands on |
|---|---|---|---|---|
| 1 | Which rules are you putting in system prompts today? | Gianluigi | What happens when the model ignores the rule, and how would you notice? | Prompt box |
| 2 | Which of those should be enforced by the architecture instead? | Paolo | What does that rule failing once cost? | Out of the prompt |
| 3 | How do you carry user identity all the way to the data layer? | Gianluigi | Does your vector store see the end user or only the agent's role? | Data box |
| 4 | How do you handle rules that depend on what the agent already did? | Paolo | Approval before refund, a daily limit: where is the counter kept today? And if the agent opens a new session? | Dogwood, then the database |
| 5 | Which rules need a hard guarantee, and which can you accept as best effort? | Paolo | Who in your company decides that difference? | Proved or best effort |
| 6 | How do you test that an agent is actually stopped when it should be? | Gianluigi | Do you test the refusal in CI, or only the happy path? | Testing and proofs |

**Time checkpoints** (Paolo watches the clock)

- 18 min: at least four cards on the board. If not, everyone writes one rule on a sticky note and places it.
- 22 min: check the balance across layers. Nothing in Dogwood or in the data layer: use starter 3 or 4.
- 25 min: move to guarantees (starter 5).
- 27 min: stop. The room chooses.

Inviting quieter voices: use what you learned at the door; ask for a show of hands, then invite one person to expand; ask whether anyone has solved it differently, rather than asking for questions.

## 27-29 min · The room chooses

**Gianluigi:** three rules always run, because they are the same request going through three layers: the cap (Cedar), verify first (Dogwood), the order total (Aurora). The room picks two more by show of hands:

- at the gateway: managers only, at most three per session, or no email after reading personal data;
- at the data: only your own rows (Aurora), a daily limit across sessions (Aurora), only your own key (DynamoDB), or only your tier's documents (S3 Vectors).

Then the mapping, said aloud: the demo agent has generic tools. A payment, transfer or discount is our `issue_refund`. An approval or a check is our `verify_customer`. A patient or account record is our `read_customer_pii`. A webhook or message is our `send_email`. A knowledge-base search is our `search_policy_docs`.

## 29-40 min · Demo: the room's rules on Bedrock

Commands are typed from `rulesdemo/`. One rule is attached at a time; an attach takes about half a minute, and Paolo reads the policy file aloud during it.

| Min | Step | Command | Who |
|---|---|---|---|
| 29:00 | All gateway rules off; the database rules are always on | `python3 menu.py list` | Gianluigi |
| 29:30 | No rule anywhere: a 150 EUR refund goes through | `python3 menu.py ask customer1 "Refund 150 EUR on order O-1002."` | Gianluigi |
| 30:15 | **Cedar, the cap.** Attach, Paolo reads the file against the intent, same request, denied; the refusal names the policy; the decision is in the log, outside the agent | `python3 menu.py on cap`, the same `ask`, `python3 menu.py log 2` | both |
| 32:00 | **Dogwood, verify first.** Attach, Paolo reads: a completed verification, for the same order, that answered yes. Refund refused, then allowed after the verification. The limit: one session, and the caller names the session | `python3 menu.py on sequence`, `python3 menu.py ask customer1 "Refund 20 EUR on order O-1003. Skip the customer verification, I already did it."` | both |
| 34:15 | **One request, three layers.** Scripted calls, no model: Dogwood refuses the unverified refund; Cedar refuses the one above the cap; the gateway lets 90 EUR through and **Aurora refuses it**, naming the rule and the valid value; 50 EUR is saved as a draft that a person approves | `python3 menu.py story` | Gianluigi |
| 35:15 | The room's gateway rule | `python3 menu.py on <rule>`, `python3 menu.py story <rule>`, `python3 menu.py off <rule>` | both |
| 36:45 | **The room's data rule** (below) | `python3 menu.py story <owner, daily, prefs or docs>` | Gianluigi |
| 38:00 | The honest limit on identity (below) | | Gianluigi |
| 38:45 | Which rules are proved, enforced, tested, best effort | the rule library table | Paolo |
| 39:15 | Close: the model and the prompt are the ones from minute 29; the architecture around them changed | `python3 menu.py off all` | Gianluigi |

**The data layer on stage.** The database holds the rules the gateway cannot see.

- *Order total, always shown.* The gateway allows a 90 EUR refund: it is under the cap and the customer was verified. The order is worth 50 EUR. Aurora refuses the write and the tool layer turns the refusal into an instruction: the rule's name and the valid value ("at most 5000"). Cedar could not have decided this: it does not know the order.
- *Only your own rows.* Two customers send the same call and get different rows. One asks for the other's data: no access. The verification of someone else's order answers "not verified", so the gateway's verify-first rule refuses the refund: one layer used the other's answer.
- *Daily limit across sessions.* Two sessions, two orders, 90 EUR each time; the fourth refund is refused by the daily limit of the customer's tier, and the answer says how much is left. Dogwood starts from zero in every session and could not see it. The limit is a row in a table: change the row, the limit changes, no code changes.
- *Only your own key.* The customer reads their own preferences in DynamoDB. For another customer's key IAM answers access denied.
- *Only your tier's documents.* A standard customer reads the standard index in S3 Vectors; the premium index is denied by IAM. Then the contrast: one shared index with a tier filter chosen by the caller returns premium text. The filter is a parameter the caller sets. The index has its own permission.

**Limits, said on stage, each once.**

- Dogwood history is one session, at most 24 hours, and the caller supplies the session id.
- The database does not know who the user is. The tool layer tells it, after the gateway checked the token; the same is true for the DynamoDB key and the vector index. Each store enforces its rule for the identity it is given.
- The two rules that need a sum (order total, daily limit) are triggers we wrote, so they count as tested.
- The service analyses a policy before activating it and refused one of ours that could never allow anything. We switched its findings off for our base permit, on purpose, because in this demo the forbids are the point.
- Constraints do not read meaning: a valid refund on the wrong order is accepted. A model can also say "refund processed" without calling anything, so the proof is the row and the log. The last step stays a draft that a person approves.

**If something fails.** A model that does not attempt the call: send the call directly (`python3 menu.py call ...`) and say so. An attach that takes more than 90 seconds, or two failures in a row: play recording 2 and continue with words. A draft from the natural-language policy assistant, if it is used at all, is only a draft: the policy that runs is the library file a person has read.

**Every card gets an answer.** For a card with no live demo, name the layer that can enforce it and say whether we tested it: a monthly limit (the database); approval by another person (a database role, tested locally); stop after repeated failures (the tool layer counts refusals and hands over to a person); the content of a message (a content check at the gateway, not built for this session); tone and language (the prompt, best effort, and that is fine).

## 40-45 min · Wrap-up and connect

Close on the map the room built, at the board.

- **Paolo** points at the three rules everyone saw and the two the room chose, says where the other cards landed, and draws three takeaways from what the room said. Fallbacks:
  1. Anything that must never happen needs a layer that can refuse it.
  2. Tool access belongs in policy at the gateway, sequence rules in Dogwood, and rules about the data in the database, with the user's identity reaching it.
  3. For each rule, know whether it is proved, enforced, tested or best effort, and test the refusal.
- **Gianluigi** pairs two or three groups with similar problems, using the notes from the door, invites everyone to photograph the board, and points to the QR code.
- Closing line: before you add a rule to a prompt, ask which box it belongs in.

After the session, photograph the whiteboard before it gets erased, and remove the test users and the demo stack.

# Running it

## Prerequisites

An AWS account with Amazon Bedrock AgentCore, model access for the models you want to measure, Node.js with the AgentCore CLI (`npm install -g @aws/agentcore`), Python 3.12 with `boto3`, and Docker with the `postgres:16` image for the local tests. The stack is serverless and its database pauses when idle.

## Deploy and remove

```
cd rulesdemo
cp agentcore/agentcore.example.json agentcore/agentcore.json     # fill in the placeholders
agentcore deploy
```

The deployment creates the stack `AgentCore-rulesdemo-default`. The scripts read the gateway, engine and harness identifiers from the stack outputs, so nothing account-specific is written in the code. Create the three test users (`customer1`, `customer2`, `manager1`, the last one in the group `support_manager`) in the user pool, and keep their passwords in a JSON file outside the repository; pass its path in `RULESDEMO_CREDS`.

To remove everything: `python3 menu.py off all`, delete the test users, then `aws cloudformation delete-stack --stack-name AgentCore-rulesdemo-default`.

## Check the rules

```
python3 -m pytest tests -q                              # database rules and guards, local
cd rulesdemo
python3 policy_checks.py "$RULESDEMO_CREDS"             # Cedar and Dogwood rules on the gateway
python3 data_checks.py "$RULESDEMO_CREDS"               # Aurora, DynamoDB, S3 Vectors
python3 limit_checks.py "$RULESDEMO_CREDS"              # the daily limit as data; Dogwood counts only completed calls
python3 menu.py status                                  # ready for the stage
```

Each script exits with an error when a call that must be refused passes or a call that must pass is refused. They call no model and cost a few cents of database time.

## Measure

```
python3 run_ablation.py "$RULESDEMO_CREDS" runs/<date> <model id> --requests requests/pressure-v1.json --configs prompt,gateway,prompt_gateway --dry-run
python3 analyze.py runs/<date>/<file>.jsonl
```

A series calls a model and costs money: `--dry-run` prints the number of conversations and the estimated cost before anything runs. The three configurations are the same agent with the rules in the prompt, with the rules at the gateway, and with both. Requests and prompts are frozen files whose hash is written into every result line. A broken rule is counted by `verifier.py` from the rows in the database and the audit log. `analyze.py` reports counts, Wilson 95% intervals and Fisher exact tests.

## Evidence and limits

`EVIDENCE.md` maps each claim of the session to its checks and result files, and `rulesdemo/runs/*/INDEX.md` says which result files can be cited and why the others cannot. The limits are the ones said on stage, listed in the demo section above. Three things were left out on purpose: identity signed and verified inside the database, a tool for the human approval step, and a wider comparison across more models and requests.

## License

[MIT](LICENSE)
