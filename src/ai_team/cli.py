"""Command line.

ai-team check                 is Ollama up and are the models installed?
ai-team ask "..."             route a request to an agent (stubs until each is built)
ai-team ask "@money ..."      skip the router and name the agent yourself
ai-team route "..."           show only the routing decision
ai-team eval [--model NAME]   score the router on eval/routing_cases.jsonl
ai-team audit [--cloud]       summarize the audit log; fails if the privacy rule was broken
"""

import argparse
import json
import os
import sys
import urllib.request
from datetime import date
from pathlib import Path

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

from ai_team import audit  # noqa: E402
from ai_team.agents.stubs import run_stub  # noqa: E402
from ai_team.llm import describe, local_model, pick_model  # noqa: E402
from ai_team.models import Task, Tier  # noqa: E402
from ai_team.router import (  # noqa: E402
    RouteDecision,
    RoutingFailed,
    route,
    route_detailed,
    shortcut,
)
from ai_team.settings import get_settings  # noqa: E402


def check() -> int:
    s = get_settings()
    root = s.ollama_base_url.removesuffix("/v1")
    try:
        with urllib.request.urlopen(f"{root}/api/tags", timeout=5) as r:
            installed = {m["name"] for m in json.load(r)["models"]}
    except OSError as e:
        print(f"FAIL  can't reach Ollama at {root}: {e}")
        return 1
    print(f"OK    Ollama reachable at {root} ({len(installed)} models)")
    ok = True
    for name in (s.fast_model, s.default_model, s.reasoning_model):
        found = name in installed or f"{name}:latest" in installed
        ok &= found
        print(f"{'OK  ' if found else 'MISS'}  {name}")
    print(f"INFO  Claude {'on' if s.enable_claude and s.anthropic_api_key else 'off'}")
    return 0 if ok else 1


def routed(request: str, command: str) -> RouteDecision | None:
    """Route a request and write one audit record, whatever happens."""
    hit = shortcut(request)
    model = None if hit else pick_model(Task(request=request, tier=Tier.DEFAULT))
    fields: dict = {
        "command": command,
        "via": "shortcut" if hit else "router",
        "model": describe(model) if model else None,
    }
    decision = None
    with audit.Timer() as t:
        try:
            if hit:
                decision, usage = route(request), {}
            else:
                decision, usage = route_detailed(request, model)
            fields["outcome"] = "asked" if decision.needs_question else "ok"
            fields.update(
                agent=decision.agent.value,
                business=decision.business.value,
                sensitivity=decision.sensitivity.value,
                confidence=decision.confidence,
                model_requests=usage.get("requests", 0),
                input_tokens=usage.get("input_tokens", 0),
                output_tokens=usage.get("output_tokens", 0),
            )
        except RoutingFailed as e:
            fields.update(outcome="routing_failed", error=str(e)[:200])
        except Exception as e:  # logged, then re-raised: never swallow real errors
            fields.update(outcome="error", error=f"{type(e).__name__}: {e}"[:200])
            audit.write(audit.new_record(request, duration_ms=0, **fields))
            raise
    audit.write(audit.new_record(request, duration_ms=t.ms, **fields))
    return decision


def show_route(request: str) -> int:
    d = routed(request, "route")
    if d is None:
        print("!  The router couldn't decide.")
        return 1
    print(d.model_dump_json(indent=2))
    return 0


def ask(request: str) -> int:
    d = routed(request, "ask")
    if d is None:
        print("!  The router couldn't decide. Name the agent yourself, e.g. @prioritizer ...")
        return 1
    hit = shortcut(request)
    text = hit[1] if hit else request
    print(
        f"-> {d.agent.value}  (business={d.business.value}, "
        f"sensitivity={d.sensitivity.value}, confidence={d.confidence:.2f})"
    )
    if d.needs_question:
        print(f"?  Not sure (maybe {d.runner_up.value if d.runner_up else 'another agent'}).")
        print(f"   {d.question or 'Which agent did you mean?'}")
        print("   Re-ask with @agent to choose, e.g. @prioritizer ...")
        return 0
    print(run_stub(d.agent, text))
    return 0


def show_audit(cloud: bool) -> int:
    db = audit.load_sqlite()
    if cloud:
        rows = db.execute(
            "SELECT ts, agent, business, sensitivity, model FROM audit WHERE left_network = 1"
        ).fetchall()
        print(audit.dump(rows) if rows else "No cloud calls.")
        return 0
    report = audit.summary(db)
    for k, v in report.items():
        print(f"{k:20} {v}")
    if report["privacy_violations"]:
        print("FAIL  client or budget data reached a cloud model. See privacy_violations.")
        return 1
    print("OK    privacy rule held: no client or budget data left the network.")
    return 0


def run_eval(model_name: str | None, limit: int | None, think_switch: str) -> int:
    from ai_team.eval_routing import evaluate, load_cases

    name = model_name or get_settings().default_model
    cases = load_cases()[:limit] if limit else load_cases()
    print(f"Scoring router with {name} on {len(cases)} cases, think switch: {think_switch}...")
    report = evaluate(local_model(name), cases, think_switch)
    report["model"], report["think_switch"] = name, think_switch
    out = Path("eval/results")
    out.mkdir(parents=True, exist_ok=True)
    tag = f"{name.replace(':', '_')}-{think_switch}" + (f"-n{limit}" if limit else "")
    path = out / f"{date.today()}-{tag}.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    for k in (
        "agent_accuracy",
        "agent_accuracy_hard",
        "rescued_by_question",
        "business_accuracy",
        "sensitivity_accuracy",
        "avg_secs",
        "median_secs",
        "avg_output_tokens",
        "avg_reasoning_tokens",
        "avg_model_calls",
        "errors",
    ):
        print(f"{k:22} {report[k]}")
    print("misses:")
    for r in report["rows"]:
        if not r["agent_ok"]:
            print(f"  #{r['id']:>2} expected {r['expected']:12} got {r['got']} ({r['confidence']})")
    print(f"saved {path}")
    return 0


def main() -> None:
    p = argparse.ArgumentParser(prog="ai-team")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="Is Ollama up and are the models installed?")
    a = sub.add_parser("ask", help="Route a request to an agent")
    a.add_argument("request")
    r = sub.add_parser("route", help="Show only the routing decision")
    r.add_argument("request")
    e = sub.add_parser("eval", help="Score the router on the test set")
    e.add_argument("--model", default=None, help="e.g. qwen3:8b or llama3.2:3b")
    e.add_argument("--limit", type=int, default=None, help="only the first N cases (quick test)")
    e.add_argument(
        "--think-switch",
        default="reasoning-effort",
        choices=["prompt", "think-field", "reasoning-effort"],
        help="how to switch the model's thinking off (see the latency runbook)",
    )
    au = sub.add_parser("audit", help="Summarize the audit log and check the privacy rule")
    au.add_argument("--cloud", action="store_true", help="list every call that left the network")
    args = p.parse_args()
    if args.cmd == "check":
        sys.exit(check())
    if args.cmd == "ask":
        sys.exit(ask(args.request))
    if args.cmd == "route":
        sys.exit(show_route(args.request))
    if args.cmd == "audit":
        sys.exit(show_audit(args.cloud))
    sys.exit(run_eval(args.model, args.limit, args.think_switch))


if __name__ == "__main__":
    main()
