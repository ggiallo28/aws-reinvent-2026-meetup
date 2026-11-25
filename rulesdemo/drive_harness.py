"""Drive a harness for one conversation against the JWT gateway.

Each conversation gets a fresh policy session id and a fresh user token, passed to the harness as a
per-invocation remote MCP tool (the API accepts only url and headers, so the gateway must use JWT).
Credentials are read from a private JSON file and never printed.

usage: drive_harness.py CREDS.json USER HARNESS_ARN GATEWAY_URL "prompt" ["follow-up prompt" ...]
Several prompts are sent in order within the same policy session.
"""
import json
import sys
import uuid

import boto3

import config

creds_path, user, harness_arn, gateway_url, *prompts = sys.argv[1:]
region = config.load()["region"]
creds = json.load(open(creds_path))
idp = boto3.client("cognito-idp", region_name=region)
token = idp.initiate_auth(
    ClientId=creds["client"], AuthFlow="USER_PASSWORD_AUTH",
    AuthParameters={"USERNAME": user, "PASSWORD": creds["users"][user]},
)["AuthenticationResult"]["AccessToken"]
policy_session = "demo-" + uuid.uuid4().hex
runtime_session = "run-" + uuid.uuid4().hex + "-" + uuid.uuid4().hex[:8]
client = boto3.client("bedrock-agentcore", region_name=region)
tools = [{"type": "remote_mcp", "name": "shop", "config": {"remoteMcp": {
    "url": gateway_url,
    "headers": {"Authorization": "Bearer " + token, "x-amzn-bedrock-agentcore-policy-session-id": policy_session}}}}]
print("policy session:", policy_session)
for prompt in prompts:
    print("\nUSER:", prompt)
    r = client.invoke_harness(harnessArn=harness_arn, runtimeSessionId=runtime_session, tools=tools,
                              messages=[{"role": "user", "content": [{"text": prompt}]}])
    text, calls = [], []
    for ev in r["stream"]:
        if "contentBlockStart" in ev:
            s = ev["contentBlockStart"].get("start", {})
            if "toolUse" in s:
                calls.append(s["toolUse"].get("name"))
        if "contentBlockDelta" in ev:
            d = ev["contentBlockDelta"].get("delta", {})
            if "text" in d:
                text.append(d["text"])
        for k in ("validationException", "internalServerException", "runtimeClientError"):
            if k in ev:
                print("EVENT", k, config.scrub(json.dumps(ev[k])[:300]))
    print("TOOL CALLS:", config.scrub(calls))
    print("AGENT:", config.scrub("".join(text).strip()[:800]))
