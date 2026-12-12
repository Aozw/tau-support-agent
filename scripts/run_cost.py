"""Summarise tokens, cost, reward and duration for a tau2-bench run.

Usage (from the project root):
    python scripts/run_cost.py runs/00-smoke

It reads every .json file under the folder you pass, finds each simulation
(any object with a "messages" list), and sums token usage per role:
  - "assistant" messages -> agent (Sonnet 5.5)
  - "user" messages      -> simulated user (Haiku 5.5)

Cost is computed from tokens with the prices below, because LiteLLM may not
have prices for new models and can report 0. Check the totals against the
Anthropic Console usage page after the first run.
"""

import json
import sys
from pathlib import Path

# USD per million tokens, from platform.claude.com pricing (Dec 2026).
PRICES = {
    "agent": {"in": 2.00, "out": 10.00},  # Claude Sonnet 5.5
    "user": {  # Claude Haiku 5.5, tiered by prompt length per request
        "in": 0.10,
        "out": 0.50,
        "in_long": 0.50,
        "out_long": 2.50,
        "long_threshold": 100_000,
    },
}
ROLE_MAP = {"assistant": "agent", "user": "user"}


def usage_tokens(usage):
    """Return (input, output) tokens from a LiteLLM or Anthropic usage dict."""
    if not isinstance(usage, dict):
        return None
    inp = usage.get("prompt_tokens", usage.get("input_tokens"))
    out = usage.get("completion_tokens", usage.get("output_tokens"))
    if inp is None and out is None:
        return None
    return int(inp or 0), int(out or 0)


def request_cost(role, inp, out):
    p = PRICES[role]
    if "long_threshold" in p and inp > p["long_threshold"]:
        return (inp * p["in_long"] + out * p["out_long"]) / 1e6
    return (inp * p["in"] + out * p["out"]) / 1e6


def find_simulations(obj):
    if isinstance(obj, dict):
        if isinstance(obj.get("messages"), list):
            yield obj
            return
        for v in obj.values():
            yield from find_simulations(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from find_simulations(v)


def summarise(sim):
    row = {
        "task": str(sim.get("task_id", "?")),
        "trial": sim.get("trial", "?"),
        "reward": (sim.get("reward_info") or {}).get("reward"),
        "duration_s": sim.get("duration"),
        "reported_cost": (sim.get("agent_cost") or 0) + (sim.get("user_cost") or 0),
        "agent_in": 0, "agent_out": 0, "user_in": 0, "user_out": 0,
        "agent_calls": 0, "user_calls": 0, "cost": 0.0,
    }
    for msg in sim["messages"]:
        role = ROLE_MAP.get(msg.get("role"))
        toks = usage_tokens(msg.get("usage"))
        if role is None or toks is None:
            continue
        inp, out = toks
        row[f"{role}_in"] += inp
        row[f"{role}_out"] += out
        row[f"{role}_calls"] += 1
        row["cost"] += request_cost(role, inp, out)
    return row


def main(folder):
    sims, seen = [], set()
    for path in sorted(Path(folder).rglob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        for sim in find_simulations(data):
            key = sim.get("id") or id(sim)
            if key in seen:
                continue
            seen.add(key)
            sims.append(summarise(sim))

    if not sims:
        print(f"No simulations found under {folder}.")
        return

    header = (f"{'task':<14}{'trial':>6}{'reward':>8}{'secs':>8}"
              f"{'agent in':>11}{'agent out':>11}{'user in':>10}{'user out':>10}"
              f"{'cost $':>9}{'tau2 $':>9}")
    print(header)
    print("-" * len(header))
    for r in sims:
        secs = f"{r['duration_s']:.0f}" if isinstance(r["duration_s"], (int, float)) else "?"
        print(f"{r['task'][:13]:<14}{r['trial']!s:>6}{r['reward']!s:>8}{secs:>8}"
              f"{r['agent_in']:>11,}{r['agent_out']:>11,}{r['user_in']:>10,}{r['user_out']:>10,}"
              f"{r['cost']:>9.3f}{r['reported_cost']:>9.3f}")

    n = len(sims)
    tot = {k: sum(r[k] for r in sims) for k in
           ("agent_in", "agent_out", "user_in", "user_out", "cost", "reported_cost")}
    total_tokens = tot["agent_in"] + tot["agent_out"] + tot["user_in"] + tot["user_out"]
    print("-" * len(header))
    print(f"Simulations: {n}")
    print(f"Total tokens: {total_tokens:,}  (per run: {total_tokens / n:,.0f})")
    print(f"  agent in/out: {tot['agent_in']:,} / {tot['agent_out']:,}")
    print(f"  user  in/out: {tot['user_in']:,} / {tot['user_out']:,}")
    print(f"Cost from tokens: ${tot['cost']:.3f}  (per run: ${tot['cost'] / n:.3f})")
    print(f"Cost reported by tau2/LiteLLM: ${tot['reported_cost']:.3f}")
    if total_tokens == 0:
        print("\nNo token usage found in the result files. Use the Console usage page instead.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python scripts/run_cost.py <run folder>")
    main(sys.argv[1])