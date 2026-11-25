"""Identifiers of the deployed demo, read at run time instead of written in the code.

config.load() returns a dict with: region, stack, gateway_arn, gateway_url (the MCP endpoint), engine_id,
harness_arn (GatewayRules), prompt_harness_arn (PromptRules), tools_function, loader_function.

Each value is looked up in this order:
  1. the environment variable RULESDEMO_<KEY> (for example RULESDEMO_GATEWAY_URL)
  2. the local cache infra-inventory.json next to this file (ignored by git)
  3. the outputs of the CloudFormation stack (name from RULESDEMO_STACK, default AgentCore-rulesdemo-default),
     matched by output-key prefix
A value found nowhere stops the program with the name of the key.

config.scrub(text) replaces JWT-shaped strings, Bearer values and 12-digit numbers, so that what the scripts print
can be saved and shared.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "infra-inventory.json")
DEFAULT_STACK = "AgentCore-rulesdemo-default"

# key: (stack output-key prefix, logical-id pattern of a stack resource in the cache, transform)
_FUNCTION_NAME = lambda v: v.split(":function:")[-1]  # noqa: E731  an ARN or a name -> the name
_MCP = lambda v: v if v.rstrip("/").endswith("/mcp") else v.rstrip("/") + "/mcp"  # noqa: E731
SOURCES = {
    "gateway_arn": ("ApplicationGatewayRulesgwArnOutput", None, None),
    "gateway_url": ("ApplicationGatewayRulesgwUrlOutput", None, _MCP),
    "engine_id": ("ApplicationPolicyEngineRulesengineIdOutput", None, None),
    "harness_arn": ("ApplicationHarnessGatewayRulesArnOutput", None, None),
    "prompt_harness_arn": ("ApplicationHarnessPromptRulesArnOutput", None, None),
    "tools_function": ("DataToolsArn", r"^DataTools[0-9A-F]{8}$", _FUNCTION_NAME),
    "loader_function": ("DataLoaderArn", r"^DataLoader[0-9A-F]{8}$", _FUNCTION_NAME),
}

_loaded = None


def _cache():
    try:
        with open(CACHE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _by_prefix(outputs, prefix):
    for k, v in (outputs or {}).items():
        if k.startswith(prefix):
            return v
    return None


def _stack_outputs(stack, region):
    import boto3
    cfn = boto3.client("cloudformation", region_name=region)
    out = cfn.describe_stacks(StackName=stack)["Stacks"][0].get("Outputs", [])
    return {o["OutputKey"]: o["OutputValue"] for o in out}


def load():
    global _loaded
    if _loaded is not None:
        return _loaded
    cache = _cache()
    env = lambda k: os.environ.get("RULESDEMO_" + k.upper())  # noqa: E731
    cfg = {
        "stack": env("stack") or cache.get("stack") or DEFAULT_STACK,
        "region": env("region") or cache.get("region") or os.environ.get("AWS_REGION"),
    }
    if not cfg["region"]:
        sys.exit("config: no value for region (set RULESDEMO_REGION or AWS_REGION)")
    stack_outputs = None
    for key, (prefix, logical, transform) in SOURCES.items():
        value = env(key) or _by_prefix(cache.get("outputs"), prefix)
        if not value and logical:
            for r in cache.get("resources", []):
                if re.match(logical, r.get("logical_id", "")):
                    value = r.get("physical_id")
                    break
        if not value:
            if stack_outputs is None:
                try:
                    stack_outputs = _stack_outputs(cfg["stack"], cfg["region"])
                except Exception as e:  # no credentials, no stack: report the key, not the trace
                    sys.exit("config: no value for %s (stack outputs unavailable: %s)" % (key, type(e).__name__))
            value = _by_prefix(stack_outputs, prefix)
        if not value:
            sys.exit("config: no value for %s" % key)
        cfg[key] = transform(value) if transform else value
    _loaded = cfg
    return cfg


_JWT = re.compile(r"eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*")
_BEARER = re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]+")
_ACCOUNT = re.compile(r"(?<!\d)\d{12}(?!\d)")


def scrub(text):
    text = str(text)
    text = _JWT.sub("<JWT>", text)
    text = _BEARER.sub(r"\1<TOKEN>", text)
    return _ACCOUNT.sub("<ACCOUNT_ID>", text)


if __name__ == "__main__":  # filter: python3 config.py < raw.txt > scrubbed.txt
    sys.stdout.write(scrub(sys.stdin.read()))
