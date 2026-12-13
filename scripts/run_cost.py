"""Summarise tokens, cost, reward and duration for a tau2-bench run.

Usage (from the project root):
    python scripts/run_cost.py runs/01-baseline-dev

Reads every .json file under the folder, finds each simulation (any object
with a "messages" list) and reports per simulation:
  - tokens for the agent ("assistant" messages) and simulated user ("user")
  - cache reads and writes (from raw_data.usage), so caching savings show up
  - cost: the sum of each message's "cost" field, which LiteLLM computes from
    the real prices including cache discounts
  - a cross-check cost computed from tokens, priced by each message's model
"""

import json
import sys
from pathlib import Path

# USD per million tokens (platform.claude.com pricing, Dec 2026).
SONNET = {"in": 2.00, "out": 10.00, "cache_read": 0.10, "cache_write": 2.50}      # Sonnet 5.5
HAIKU = {"in": 0.10, "out": 0.50, "cache_read": 0.01, "cache_write": 0.125}       # Haiku 5.5 (<=100K prompt)
HAIKU_LONG = {"in": 0.50, "out": 2.50, "cache_read": 0.05, "cache_write": 0.625}  # Haiku 5.5 (>100K prompt)
ROLE_MAP = {"assistant": "agent", "user": "user"}
FIELDS = ("in", "out", "cache_read", "cache_write")


def message_usage(msg):
    """Return dict of in (uncached), out, cache_read, cache_write tokens, or None."""
    usage = msg.get("usage")
    if not isinstance(usage, dict):
        return None
    prompt = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
    out = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
    raw = ((msg.get("raw_data") or {}).get("usage")) or {}
    read = int(raw.get("cache_read_input_tokens") or 0)
    write = int(raw.get("cache_creation_input_tokens") or 0)
    # LiteLLM's prompt_tokens includes cached tokens; split them out.
    uncached = max(prompt - read - write, 0)
    return {"in": uncached, "out": out, "cache_read": read, "cache_write": write, "prompt": prompt}


def token_cost(msg, u):
    model = str((msg.get("raw_data") or {}).get("model") or "")
    if "sonnet" in model:
        p = SONNET
    elif "haiku" in model:
        p = HAIKU_LONG if u["prompt"] > 100_000 else HAIKU
    else:
        return 0.0  # unknown model: rely on the LiteLLM cost column
    return sum(u[f] * p[f] for f in FIELDS) / 1e6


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
        "cost": 0.0,        # sum of LiteLLM per-message costs
        "token_cost": 0.0,  # cross-check from the price table
    }
    for role in ("agent", "user"):
        for f in FIELDS:
            row[f"{role}_{f}"] = 0
    for msg in sim["messages"]:
        role = ROLE_MAP.get(msg.get("role"))
        if role is None:
            continue
        if isinstance(msg.get("cost"), (int, float)):
            row["cost"] += msg["cost"]
        u = message_usage(msg)
        if u is None:
            continue
        for f in FIELDS:
            row[f"{role}_{f}"] += u[f]
        row["token_cost"] += token_cost(msg, u)
    return row


def fmt_reward(r):
    return f"{r:.1f}" if isinstance(r, (int, float)) else "err"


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

    sims.sort(key=lambda r: (int(r["task"]) if r["task"].isdigit() else r["task"], str(r["trial"])))
    header = (f"{'task':<8}{'trial':>6}{'reward':>8}{'secs':>7}"
              f"{'agent in':>10}{'cached':>10}{'agent out':>11}{'user in':>9}{'user out':>10}"
              f"{'cost $':>9}{'check $':>9}")
    print(header)
    print("-" * len(header))
    for r in sims:
        secs = f"{r['duration_s']:.0f}" if isinstance(r["duration_s"], (int, float)) else "?"
        agent_in = r["agent_in"] + r["agent_cache_write"]
        print(f"{r['task'][:7]:<8}{r['trial']!s:>6}{fmt_reward(r['reward']):>8}{secs:>7}"
              f"{agent_in:>10,}{r['agent_cache_read']:>10,}{r['agent_out']:>11,}"
              f"{r['user_in'] + r['user_cache_read'] + r['user_cache_write']:>9,}{r['user_out']:>10,}"
              f"{r['cost']:>9.3f}{r['token_cost']:>9.3f}")

    n = len(sims)
    rewards = [r["reward"] for r in sims if isinstance(r["reward"], (int, float))]
    durations = [r["duration_s"] for r in sims if isinstance(r["duration_s"], (int, float))]
    tot = {k: sum(r[k] for r in sims) for k in sims[0] if k not in ("task", "trial", "reward", "duration_s")}
    total_tokens = sum(tot[f"{role}_{f}"] for role in ("agent", "user") for f in FIELDS)

    print("-" * len(header))
    print(f"Simulations: {n}  (scored: {len(rewards)}, errors: {n - len(rewards)})")
    if rewards:
        print(f"Average reward (pass^1 over trials): {sum(rewards) / len(rewards):.3f}")
    if durations:
        print(f"Avg duration: {sum(durations) / len(durations):.0f}s")
    print(f"Total tokens: {total_tokens:,}  (per run: {total_tokens / n:,.0f})")
    print(f"  agent: uncached in {tot['agent_in']:,} | cache read {tot['agent_cache_read']:,} | "
          f"cache write {tot['agent_cache_write']:,} | out {tot['agent_out']:,}")
    print(f"  user:  uncached in {tot['user_in']:,} | cache read {tot['user_cache_read']:,} | "
          f"cache write {tot['user_cache_write']:,} | out {tot['user_out']:,}")
    print(f"Cost (LiteLLM per-message): ${tot['cost']:.3f}  (per run: ${tot['cost'] / n:.3f})")
    print(f"Cost (token cross-check):   ${tot['token_cost']:.3f}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python scripts/run_cost.py <run folder>")
    main(sys.argv[1])
