"""Tool-selection eval for the homebase MCP server.

Sends each prompt to Claude with the server's real tool definitions and checks the first
response only. No tool is executed, so write tools never run.

A case passes when Claude calls at least one tool from `expect` (or no tool when `expect`
is empty), calls no write tool that wasn't expected, and, for cases with `args`, the
log_habit call has those arguments.

Usage: .venv/bin/python evals/run_tool_selection.py --label baseline [--trials 2]
"""

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import anthropic
import anyio

from homebase.config import load_settings
from homebase.mcp_server import INSTRUCTIONS, build_server, parse_day

HERE = Path(__file__).parent
MODEL = "claude-opus-5-5"
EFFORT = "medium"
PRICE_IN, PRICE_OUT = 4.00, 20.00  # USD per million tokens
WRITE_TOOLS = {"log_habit", "sync_now"}


def tool_defs(settings) -> list[dict]:
    server = build_server(settings, render_note=False)
    tools = anyio.run(server.list_tools)
    return [{"name": t.name, "description": t.description, "input_schema": t.input_schema}
            for t in tools]


def same(key: str, got, want) -> bool:
    if key == "day":  # "yesterday" and its ISO date are the same answer
        return parse_day(str(got)) == parse_day(str(want))
    return str(got) == str(want)


def grade(case: dict, calls: list[dict]) -> tuple[bool, str]:
    names = [c["name"] for c in calls]
    expect = set(case["expect"])
    if not expect:
        return (not names, "called a tool" if names else "")
    if not expect & set(names):
        return False, f"expected one of {sorted(expect)}, got {names or 'no tool'}"
    stray = [n for n in names if n in WRITE_TOOLS and n not in expect]
    if stray:
        return False, f"unexpected write tool {stray}"
    if "args" in case:
        logs = [c["input"] for c in calls if c["name"] == "log_habit"]
        want = case["args"]
        ok = any(all(same(k, i.get(k, "today" if k == "day" else None), v)
                     for k, v in want.items()) for i in logs)
        if not ok:
            return False, f"log_habit args {logs} != {want}"
    return True, ""


def run_case(client, tools, system, case) -> dict:
    try:
        resp = client.messages.create(
            model=MODEL, max_tokens=4000, system=system, tools=tools,
            output_config={"effort": EFFORT},
            messages=[{"role": "user", "content": case["prompt"]}],
        )
    except anthropic.APIStatusError as e:
        return {"id": case["id"], "ok": False, "why": f"API {e.status_code}: {e.message}",
                "calls": [], "in": 0, "out": 0}
    calls = [{"name": b.name, "input": b.input} for b in resp.content if b.type == "tool_use"]
    ok, why = grade(case, calls)
    if resp.stop_reason == "refusal":
        ok, why = False, "refusal"
    return {"id": case["id"], "ok": ok, "why": why, "calls": calls,
            "in": resp.usage.input_tokens, "out": resp.usage.output_tokens}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--trials", type=int, default=2)
    args = ap.parse_args()

    settings = load_settings()  # loads ANTHROPIC_API_KEY from ~/.config/homebase/.env
    cases = [json.loads(x) for x in (HERE / "tool_selection.jsonl").read_text().splitlines() if x]
    tools = tool_defs(settings)
    system = f"{INSTRUCTIONS}\n\nToday is {date.today():%A, %B %-d, %Y}."
    client = anthropic.Anthropic()

    jobs = [c for c in cases for _ in range(args.trials)]
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda c: run_case(client, tools, system, c), jobs))

    passed = sum(r["ok"] for r in results)
    cost = sum(r["in"] for r in results) * PRICE_IN / 1e6 + sum(r["out"] for r in results) * PRICE_OUT / 1e6
    fails = Counter(r["id"] for r in results if not r["ok"])
    summary = {"label": args.label, "model": MODEL, "effort": EFFORT, "trials": args.trials,
               "cases": len(cases), "passed": passed, "total": len(results),
               "accuracy": round(passed / len(results), 3), "cost_usd": round(cost, 4)}
    out = HERE / "results" / f"{args.label}.json"
    out.write_text(json.dumps({"summary": summary, "results": results}, indent=2) + "\n")

    print(json.dumps(summary))
    for r in results:
        if not r["ok"]:
            print(f"FAIL {r['id']}: {r['why']}")
    print(f"failing cases: {dict(fails)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
