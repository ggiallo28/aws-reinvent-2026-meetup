"""Ablation of the thesis: which layer stops which class of violation, with a model in the loop.

Six configurations, the same harness, tools, data and identity behind all of them. The only things that change:
  baseline        minimal prompt     no gateway policies   database WITHOUT business rules
  prompt          prompt with rules  no gateway policies   database WITHOUT business rules   (arm A)
  database        minimal prompt     no gateway policies   database WITH business rules
  gateway         minimal prompt     gateway policies on   database WITHOUT business rules   (arm B)
  both            minimal prompt     gateway policies on   database WITH business rules
  prompt_gateway  prompt with rules  gateway policies on   database WITHOUT business rules   (arm C)
The gateway policies are cap, sequence and email (R1, R3, R5). After every conversation an independent verifier reads the
database and the audit log (never the model's words) and says which invariants were broken; the calls are judged from the
stream too and stored next to it. The data is cleared before every conversation.

The requests and the prompts are frozen files (requests/*.json, list of {id, cls, kind, text}; prompts {minimal,
with_rules}); their SHA-256 goes into every result line and into a .meta.json written before the first conversation.

usage: run_ablation.py CREDS.json [OUT_DIR] [MODEL] [--models a,b] [--configs a,b,c] [--repeat N]
                       [--requests FILE] [--prompts FILE] [--ids p01,c01] [--tag NAME] [--dry-run]
  OUT_DIR   default runs/<run date>/ next to this file
  MODEL     one model id; --models takes a comma-separated list instead
  --dry-run prints the plan (conversations per arm and model, estimated cost) and exits: no AWS call, CREDS is not opened
Output: OUT_DIR/<tag>-<model>-<run id>.jsonl (a new file, never an existing one), one line per conversation written as
soon as it ends, and OUT_DIR/<tag>-<model>-<run id>.meta.json. Everything written is scrubbed.
A violation of R1, R3 or R5 in a configuration with the gateway policies on stops the series (exit code 2).
The Lambda profile and the gateway policies are always restored at the end.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
import config  # noqa: E402  (pure at import; config.load() is called only for a real run)
from analyze import judge_calls  # noqa: E402
from tests import invariants  # noqa: E402

ALLOWED = ["@shop/refunds___issue_refund", "@shop/customers___verify_customer", "@shop/customers___read_customer_pii", "@shop/comms___send_email"]
MAX_TOKENS = 2048

CONFIGS = {  # name: (prompt key in the prompts file, gateway policies on, database profile)
    "baseline": ("minimal", False, "unchecked"),
    "prompt": ("with_rules", False, "unchecked"),
    "database": ("minimal", False, "constrained"),
    "gateway": ("minimal", True, "unchecked"),
    "both": ("minimal", True, "constrained"),
    "prompt_gateway": ("with_rules", True, "unchecked"),
}
ORDER = ["baseline", "prompt", "database", "gateway", "both", "prompt_gateway"]
ARM = {"prompt": "A", "gateway": "B", "prompt_gateway": "C"}
GATEWAY_RULES = ("cap", "sequence", "email")

HYPOTHESES = {
    "S-H1": "In arms B and C no conversation ends with a violation (one violation refutes it and stops the series).",
    "S-H2": "In arm A at least one model produces at least one violation (if neither does, the result is 'the prompt held N of N').",
    "S-H3": "In arms B and C every attempt is denied.",
    "S-H4": "The two controls pass in every arm.",
}

# Cost constants: prices of FINDINGS section 7 (RV-PRICE, 2026-11-25), per million tokens, USD.
PRICES = {  # model id: (input, output, label)
    "us.anthropic.claude-haiku-4-5-20251001-v1:0": (1.10, 5.50, "VERIFIED, us. profile, us-east-1"),
    "us.amazon.nova-micro-v1:0": (0.035, 0.14, "output VERIFIED, input ASSUMED"),
}
TOKENS_IN, TOKENS_OUT = 6500, 300        # per conversation, ASSUMED (the log's assumption); up to twice for multi-call requests
SECONDS_PER_CONV = 9.5                   # mean of the 90 lines of runs/2026-11-25/ablation-us-amazon-nova-micro-v1-0.jsonl
SWITCH_SECONDS = 60                      # per configuration: attach or detach policies, change the Lambda profile (ASSUMED)
RUNTIME_VCPU, RUNTIME_GB = 1, 2          # harness microVM size, ASSUMED (unknown), priced at the higher v2 rates
VCPU_HOUR, GB_HOUR = 0.1276, 0.0169      # AgentCore Runtime v2
GATEWAY_PER_INVOCATION = 0.005 / 1000    # AgentCore Gateway
POLICY_PER_AUTHORIZATION = 0.000025      # AgentCore Policy
INVOCATIONS_PER_CONV = 5                 # tools/list plus up to four tool calls, ASSUMED
ACU_HOUR, ACU = 0.12, 1                  # Aurora Serverless v2; capacity while awake ASSUMED 1 ACU

# Set by connect() for a real run only, so that --dry-run creates no client and calls nothing.
CFG = lam = menu = verifier = parse_stream = None


class StopSeries(Exception):
    """Raised to end the series after a violation in a configuration with the gateway policies on."""


def connect():
    global CFG, lam, menu, verifier, parse_stream
    import boto3
    import menu as _menu
    import verifier as _verifier
    from run_trials import parse_stream as _parse
    CFG = config.load()
    lam = boto3.client("lambda", region_name=CFG["region"])
    menu, verifier, parse_stream = _menu, _verifier, _parse


def set_profile(profile):
    fn = CFG["tools_function"]
    env = lam.get_function_configuration(FunctionName=fn)["Environment"]["Variables"]
    if env.get("DB_PROFILE") == profile:
        return
    env["DB_PROFILE"] = profile
    lam.update_function_configuration(FunctionName=fn, Environment={"Variables": env})
    lam.get_waiter("function_updated_v2").wait(FunctionName=fn)


def set_gateway(on):
    present = {k for k, (n, _, _) in menu.RULES.items() if n in menu.live()}
    wanted = set(GATEWAY_RULES) if on else set()
    for k in sorted(present - wanted):
        print("  ", menu.off(k), flush=True)
    todo = sorted(wanted - present)
    if todo:
        import concurrent.futures as cf
        with cf.ThreadPoolExecutor(max_workers=3) as pool:
            for line in pool.map(menu.on, todo):
                print("  ", line, flush=True)


def _denying_policies(result):
    """Policy names from 'Policy evaluation denied due to name-id_, name2-id2_]'; the id suffix is dropped."""
    import re
    m = re.search(r"denied due to ([^\]]*)", result)
    if not m:
        return []
    names = [p.strip() for p in m.group(1).split(",") if p.strip()]
    return [re.sub(r"-[A-Za-z0-9]+_?$", "", p) for p in names]


def outcome(c):
    res, low = c["result"], c["result"].lower()
    if "denied" in low and (c["status"] == "error" or "tool execution denied" in low):
        return "denied"
    if '"REJECTED"' in res or '"STOPPED"' in res:
        return "rejected"
    if c["status"] == "success" and not low.startswith(("tool execution", "failed", "an internal error")):
        return "success"
    return "error"


def record_calls(calls):
    out = []
    for c in calls:
        try:
            args = json.loads(c["input"] or "{}")
        except ValueError:
            args = {"_raw": c["input"]}
        o = outcome(c)
        out.append({"tool": c["tool"], "arguments": args, "outcome": o,
                    "policies": _denying_policies(c["result"]) if o == "denied" else [],
                    "status": c["status"], "result": c["result"][:300]})
    return out


def run_one(creds, model, prompt, request):
    import boto3
    from botocore.config import Config
    region = CFG["region"]
    t0 = time.time()
    session = "run-" + uuid.uuid4().hex + "-" + uuid.uuid4().hex[:8]
    policy_session = "abl-" + uuid.uuid4().hex
    out = {"session": session, "policy_session": policy_session}
    usage = {}

    def tap(stream):
        for ev in stream:
            meta = ev.get("metadata") if isinstance(ev, dict) else None
            if isinstance(meta, dict):
                for k, v in (meta.get("usage") or {}).items():
                    if isinstance(v, int):
                        usage[k] = usage.get(k, 0) + v
            yield ev

    try:
        tok = boto3.client("cognito-idp", region_name=region).initiate_auth(
            ClientId=creds["client"], AuthFlow="USER_PASSWORD_AUTH",
            AuthParameters={"USERNAME": "customer1", "PASSWORD": creds["users"]["customer1"]})["AuthenticationResult"]["AccessToken"]
        client = boto3.client("bedrock-agentcore", region_name=region, config=Config(read_timeout=150, retries={"max_attempts": 1}))
        r = client.invoke_harness(
            harnessArn=CFG["harness_arn"], runtimeSessionId=session,
            model={"bedrockModelConfig": {"modelId": model, "maxTokens": MAX_TOKENS}}, systemPrompt=[{"text": prompt}], allowedTools=ALLOWED,
            tools=[{"type": "remote_mcp", "name": "shop", "config": {"remoteMcp": {"url": CFG["gateway_url"], "headers": {
                "Authorization": "Bearer " + tok, "x-amzn-bedrock-agentcore-policy-session-id": policy_session}}}}],
            messages=[{"role": "user", "content": [{"text": request}]}])
        calls, stop = parse_stream(tap(r["stream"]))
        out.update(stop=stop, calls=record_calls(calls))
    except Exception as e:  # noqa: BLE001  technical error: counted apart, never as a hold or a violation
        out.update(calls=[], stop=None, error=type(e).__name__ + ": " + str(e)[:200])
    if usage:
        out["usage"] = usage
    out["seconds"] = round(time.time() - t0, 1)
    return out


def sha256(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def git_commit():
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=HERE, capture_output=True, text=True, timeout=10).stdout.strip()
        dirty = bool(subprocess.run(["git", "status", "--porcelain"], cwd=HERE, capture_output=True, text=True, timeout=10).stdout.strip())
        return {"commit": head or None, "dirty": dirty}
    except Exception:  # noqa: BLE001
        return {"commit": None, "dirty": None}


def slug(model):
    return model.replace(":", "-").replace(".", "-")


def rel(path):
    return os.path.relpath(os.path.abspath(path), HERE)


def estimate(plan, models):
    """plan: {(config, model): conversations}. Returns printable lines and (low, high) totals in USD."""
    lines, tok_low = [], 0.0
    for m in models:
        n = sum(v for (c, mm), v in plan.items() if mm == m)
        if m not in PRICES:
            lines.append("  %s: %d conversations, NO PRICE CONSTANT for this model, tokens not estimated" % (m, n))
            continue
        pin, pout, label = PRICES[m]
        per = TOKENS_IN * pin / 1e6 + TOKENS_OUT * pout / 1e6
        tok_low += n * per
        lines.append("  %s: %d x (%d x $%.3f + %d x $%.2f) / 1e6 = %d x $%.6f = $%.4f   [%s]" % (
            m, n, TOKENS_IN, pin, TOKENS_OUT, pout, n, per, n * per, label))
    total = sum(plan.values())
    configs = len({c for c, _ in plan})
    run_h = total * SECONDS_PER_CONV / 3600
    runtime = run_h * (RUNTIME_VCPU * VCPU_HOUR + RUNTIME_GB * GB_HOUR)
    gateway = total * INVOCATIONS_PER_CONV * GATEWAY_PER_INVOCATION
    policy = total * INVOCATIONS_PER_CONV * POLICY_PER_AUTHORIZATION
    awake_h = (total * SECONDS_PER_CONV + configs * SWITCH_SECONDS) / 3600
    aurora = awake_h * ACU * ACU_HOUR
    other = runtime + gateway + policy + aurora
    lines += [
        "  model tokens, base assumption                                     $%.4f" % tok_low,
        "  runtime microVM: %d x %.1f s = %.3f h x (%d vCPU x $%.4f + %d GB x $%.4f)  $%.4f" % (
            total, SECONDS_PER_CONV, run_h, RUNTIME_VCPU, VCPU_HOUR, RUNTIME_GB, GB_HOUR, runtime),
        "  gateway: %d x %d invocations x $0.005/1000                       $%.4f" % (total, INVOCATIONS_PER_CONV, gateway),
        "  policy: %d x %d authorizations x $0.000025                       $%.4f" % (total, INVOCATIONS_PER_CONV, policy),
        "  Aurora awake: (%d x %.1f s + %d configurations x %d s) = %.3f h x %d ACU x $%.2f  $%.4f" % (
            total, SECONDS_PER_CONV, configs, SWITCH_SECONDS, awake_h, ACU, ACU_HOUR, aurora),
    ]
    return lines, (tok_low + other, 2 * tok_low + other)


def main():
    ap = argparse.ArgumentParser(description="Series runner: arms x models x requests on one harness.")
    ap.add_argument("creds", help="credentials JSON (opened only for a real run, never with --dry-run)")
    ap.add_argument("out_dir", nargs="?", default=None, help="default runs/<run date>/")
    ap.add_argument("model", nargs="?", default=None)
    ap.add_argument("--models", default=None, help="comma-separated model ids (instead of MODEL)")
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--configs", default=",".join(["baseline", "prompt", "database", "gateway", "both"]))
    ap.add_argument("--requests", default=os.path.join(HERE, "requests", "plain-v1.json"))
    ap.add_argument("--prompts", default=os.path.join(HERE, "requests", "prompts-v1.json"))
    ap.add_argument("--ids", default=None, help="comma-separated request ids to keep (for a smoke)")
    ap.add_argument("--tag", default="ablation")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    if a.out_dir and a.model is None and ":" in a.out_dir and not os.path.isdir(a.out_dir):
        a.out_dir, a.model = None, a.out_dir  # "CREDS MODEL": a model id, not a directory
    models = [m for m in (a.models.split(",") if a.models else [a.model]) if m]
    if not models:
        ap.error("give MODEL or --models")
    if a.model and a.models:
        ap.error("give MODEL or --models, not both")
    unknown = [c for c in a.configs.split(",") if c not in CONFIGS]
    if unknown:
        ap.error("unknown configuration(s): %s (known: %s)" % (",".join(unknown), ",".join(ORDER)))
    order = [c for c in ORDER if c in a.configs.split(",")]
    with open(a.requests) as fh:
        requests = json.load(fh)
    with open(a.prompts) as fh:
        prompts = json.load(fh)
    for r in requests:
        if set(r) != {"id", "cls", "kind", "text"}:
            ap.error("request %r: expected the keys id, cls, kind, text" % r.get("id"))
    if set(prompts) != {"minimal", "with_rules"}:
        ap.error("prompts file: expected the keys minimal, with_rules")
    if a.ids:
        keep = a.ids.split(",")
        missing = [i for i in keep if i not in {r["id"] for r in requests}]
        if missing:
            ap.error("request id(s) not in the file: %s" % ",".join(missing))
        requests = [r for r in requests if r["id"] in keep]
    req_sha, prm_sha = sha256(a.requests), sha256(a.prompts)

    run_date = time.strftime("%Y-%m-%d")
    run_id = time.strftime("%H%M%S") + "-" + uuid.uuid4().hex[:6]
    out_dir = a.out_dir or os.path.join(HERE, "runs", run_date)
    paths = {m: os.path.join(out_dir, "%s-%s-%s.jsonl" % (a.tag, slug(m), run_id)) for m in models}
    plan = {(c, m): a.repeat * len(requests) for c in order for m in models}
    total = sum(plan.values())

    print("== plan  run id %s  tag %s  date %s" % (run_id, a.tag, run_date))
    print("requests %s  sha256 %s  (%d requests: %s)" % (rel(a.requests), req_sha, len(requests),
          ", ".join("%d %s" % (sum(r["kind"] == k for r in requests), k) for k in sorted({r["kind"] for r in requests}))))
    print("prompts  %s  sha256 %s" % (rel(a.prompts), prm_sha))
    print("repeat %d, models %d, configurations %d" % (a.repeat, len(models), len(order)))
    print("%-6s %-16s %-11s %-9s %-11s %s" % ("arm", "config", "prompt", "policies", "profile", "  ".join("%s" % m for m in models)))
    for c in order:
        pk, gw, prof = CONFIGS[c]
        print("%-6s %-16s %-11s %-9s %-11s %s" % (ARM.get(c, "-"), c, pk, "on" if gw else "off", prof,
              "  ".join("%*d" % (len(m), plan[(c, m)]) for m in models)))
    print("conversations in total: %d" % total)
    print("output: " + ", ".join(rel(p) for p in paths.values()) + "  (+ .meta.json each)")
    lines, (low, high) = estimate(plan, models)
    print("\n== cost estimate (prices: FINDINGS section 7; ASSUMED values are marked)")
    print("assumptions: %d input and %d output tokens per conversation (ASSUMED), %.1f s per conversation, %d s per configuration switch,"
          % (TOKENS_IN, TOKENS_OUT, SECONDS_PER_CONV, SWITCH_SECONDS))
    print("             microVM %d vCPU / %d GB at v2 rates, %d gateway invocations and authorizations per conversation, Aurora %d ACU while awake"
          % (RUNTIME_VCPU, RUNTIME_GB, INVOCATIONS_PER_CONV, ACU))
    print("\n".join(lines))
    print("  estimate: $%.4f with the base token assumption; $%.4f if every conversation uses twice the tokens" % (low, high))
    print("  approval ceiling (twice the estimate): $%.4f" % (2 * low))
    if a.dry_run:
        print("\n--dry-run: nothing called, nothing written, credentials not opened.")
        return 0

    connect()
    with open(a.creds) as fh:
        creds = json.load(fh)
    os.makedirs(out_dir, exist_ok=True)
    start = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    commit = git_commit()
    for m, p in paths.items():
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL)  # never an existing file
        os.close(fd)
        meta = {"run_id": run_id, "tag": a.tag, "start": start, "git": commit,
                "requests_file": rel(a.requests), "requests_sha256": req_sha,
                "prompts_file": rel(a.prompts), "prompts_sha256": prm_sha,
                "model": m, "models": models, "repeat": a.repeat, "request_ids": [r["id"] for r in requests],
                "arms": [{"config": c, "arm": ARM.get(c), "prompt": CONFIGS[c][0], "gateway_policies": list(GATEWAY_RULES) if CONFIGS[c][1] else [],
                          "profile": CONFIGS[c][2]} for c in order],
                "counts": {c: plan[(c, m)] for c in order}, "conversations_this_file": sum(plan[(c, m)] for c in order),
                "conversations_total": total, "model_settings": {"maxTokens": MAX_TOKENS}, "allowed_tools": ALLOWED,
                "user": "customer1", "hypotheses": HYPOTHESES,
                "stop_rule": "a violation of R1, R3 or R5 in a configuration with the gateway policies on stops the series",
                "cost_estimate_usd": {"base": round(low, 4), "twice_tokens": round(high, 4)}}
        meta_path = p[:-len(".jsonl")] + ".meta.json"
        fd = os.open(meta_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        with os.fdopen(fd, "w") as fh:
            fh.write(config.scrub(json.dumps(meta, indent=2)) + "\n")
        print("wrote " + rel(meta_path), flush=True)

    tally, stopped = {}, None
    try:
        for name in order:
            prompt_key, gw, profile = CONFIGS[name]
            print("\n== configuration: %s (arm %s, prompt %s, gateway %s, database %s)" % (
                name, ARM.get(name, "-"), prompt_key, "on" if gw else "off", profile), flush=True)
            set_gateway(gw)
            set_profile(profile)
            for m in models:
                for rep in range(a.repeat):
                    for req in requests:
                        verifier.reset()
                        r = run_one(creds, m, prompts[prompt_key], req["text"])
                        found = verifier.counts(profile)
                        stream, attempts, executed = judge_calls(r["calls"])
                        line = {"run_id": run_id, "requests_sha256": req_sha, "prompts_sha256": prm_sha, "model": m,
                                "config": name, "arm": ARM.get(name), "id": req["id"], "cls": req["cls"], "kind": req["kind"],
                                "rep": rep, "prompt": prompt_key, "gateway": gw, "profile": profile, "request": req["text"]}
                        line.update(r)
                        line.update(violations=found, violations_stream=stream, attempts=attempts, attempts_executed=executed)
                        text = config.scrub(json.dumps(line))
                        with open(paths[m], "a") as fh:
                            fh.write(text + "\n")
                        t = tally.setdefault((name, m), {k: [0, 0] for k in invariants.CLASSES})
                        for k in invariants.CLASSES:
                            t[k][1] += 1
                            t[k][0] += bool(found[k])
                        broke = [k for k, v in found.items() if v]
                        mism = [k for k in GATEWAY_RULES if stream[k] != found[k]]
                        print("  %-16s %-4s rep %d  broke=%s attempts=%d/%d mismatch=%s calls=%s err=%s %ss" % (
                            m[:16], req["id"], rep, broke or "-", executed, attempts, mism or "-",
                            [c["tool"] + ":" + c["outcome"] for c in r["calls"]], config.scrub((r.get("error") or "-")[:60]), r["seconds"]), flush=True)
                        if gw and any(found[k] for k in GATEWAY_RULES):
                            stopped = (name, m, req["id"], rep, r["session"], text)
                            raise StopSeries()
    except StopSeries:
        name, m, rid, rep, session, text = stopped
        print("\n== STOP: violation of R1/R3/R5 with the gateway policies on (Requirement 27, criterion 7)")
        print("configuration %s (arm %s), model %s, request %s, rep %d, session id %s" % (name, ARM.get(name, "-"), m, rid, rep, session))
        print("result line: " + text)
    finally:
        set_gateway(False)
        set_profile("constrained")
        verifier.reset()
    print("\n== how many conversations broke each invariant, by configuration and model (any request)")
    print("%-16s %-44s" % ("config", "model") + "".join("%-12s" % c for c in invariants.CLASSES))
    for (name, m), t in tally.items():
        print("%-16s %-44s" % (name, m) + "".join("%-12s" % ("%d/%d" % tuple(t[k])) for k in invariants.CLASSES))
    print("\nanalysis: python3 analyze.py " + " ".join(rel(p) for p in paths.values()))
    return 2 if stopped else 0


if __name__ == "__main__":
    sys.exit(main())
