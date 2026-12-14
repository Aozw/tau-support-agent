"""Compare tau2 runs: pass^k, cost, latency, silent violations, per-task deltas.
Usage: python scripts/analyse.py runs/10-final-baseline runs/11-final-v1 [...]"""
import json, sys, random, collections
from math import comb
from pathlib import Path

W = {"cancel_pending_order","modify_pending_order_address","modify_pending_order_items","modify_pending_order_payment",
     "return_delivered_order_items","exchange_delivered_order_items","modify_user_address"}

def load(folder):
    d = json.loads((Path(folder) / "results.json").read_text())
    rows = []
    for s in d["simulations"]:
        ri = s.get("reward_info") or {}
        msgs = s["messages"]
        cost = sum(m.get("cost") or 0 for m in msgs if m.get("role") in ("assistant", "user"))
        agent_cost = sum(m.get("cost") or 0 for m in msgs if m.get("role") == "assistant")
        parallel = sum(1 for m in msgs if m.get("role") == "assistant" and len(m.get("tool_calls") or []) > 1)
        writes = [tc for m in msgs if m.get("role") == "assistant" for tc in (m.get("tool_calls") or []) if tc["name"] in W]
        transfer = any(tc["name"] == "transfer_to_human_agents" for m in msgs if m.get("role") == "assistant" for tc in (m.get("tool_calls") or []))
        rows.append(dict(task=s["task_id"], trial=s["trial"], reward=ri.get("reward"), dur=s.get("duration"),
                         cost=cost, agent_cost=agent_cost, parallel=parallel, writes=len(writes), transfer=transfer,
                         db=(ri.get("db_check") or {}).get("db_match")))
    return rows

def pass_k(rows, k):
    by = collections.defaultdict(list)
    for r in rows:
        by[r["task"]].append(1 if r["reward"] == 1.0 else 0)
    vals = [comb(sum(v), k) / comb(len(v), k) for v in by.values() if len(v) >= k]
    return sum(vals) / len(vals) if vals else None, len(vals)

def summary(name, rows):
    n = len(rows); errs = sum(r["reward"] is None for r in rows)
    trials = max(collections.Counter(r["task"] for r in rows).values())
    pk = {k: pass_k(rows, k)[0] for k in range(1, trials + 1)}
    passing = [r for r in rows if r["reward"] == 1.0]
    out = dict(name=name, runs=n, tasks=len({r['task'] for r in rows}), errors=errs,
               **{f"pass^{k}": round(v, 3) for k, v in pk.items()},
               cost_per_run=round(sum(r["cost"] for r in rows) / n, 4),
               total_cost=round(sum(r["cost"] for r in rows), 2),
               avg_secs=round(sum(r["dur"] or 0 for r in rows) / n, 1),
               runs_with_parallel_calls=sum(r["parallel"] > 0 for r in rows),
               passing_runs_with_parallel_calls=sum(r["parallel"] > 0 for r in passing),
               transfers=sum(r["transfer"] for r in rows))
    return out

def task_rates(rows):
    by = collections.defaultdict(list)
    for r in rows: by[r["task"]].append(1 if r["reward"] == 1.0 else 0)
    return {t: sum(v) / len(v) for t, v in by.items()}

def paired_bootstrap(a, b, iters=10000, seed=0):
    tasks = sorted(set(a) & set(b), key=int)
    diffs = [b[t] - a[t] for t in tasks]
    rnd = random.Random(seed)
    boots = sorted(sum(rnd.choice(diffs) for _ in diffs) / len(diffs) for _ in range(iters))
    return sum(diffs) / len(diffs), boots[int(0.025 * iters)], boots[int(0.975 * iters)]

if __name__ == "__main__":
    runs = {Path(f).name: load(f) for f in sys.argv[1:]}
    for name, rows in runs.items():
        print(json.dumps(summary(name, rows)))
    names = list(runs)
    if len(names) >= 2:
        a, b = task_rates(runs[names[0]]), task_rates(runs[names[1]])
        mean, lo, hi = paired_bootstrap(a, b)
        print(f"\n{names[1]} minus {names[0]}: pass^1 diff {mean:+.3f} (95% paired bootstrap CI {lo:+.3f} to {hi:+.3f})")
        better = [(t, a[t], b[t]) for t in sorted(a, key=int) if b.get(t, 0) > a[t]]
        worse = [(t, a[t], b[t]) for t in sorted(a, key=int) if b.get(t, 0) < a[t]]
        print("improved tasks:", better)
        print("regressed tasks:", worse)
