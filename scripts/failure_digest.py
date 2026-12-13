"""Side-by-side digest of failed runs: expected vs actual write actions,
plus the customer's goal and the last few turns. Extraction only; no judgement.

Usage: python scripts/failure_digest.py runs/01-baseline-dev > runs/01-baseline-dev/failures.md
"""
import json, sys
from pathlib import Path

WRITE = {"cancel_pending_order","modify_pending_order_address","modify_pending_order_items",
         "modify_pending_order_payment","return_delivered_order_items","exchange_delivered_order_items",
         "modify_user_address","transfer_to_human_agents"}

def short(x, n=300):
    s = x if isinstance(x, str) else json.dumps(x)
    return s if len(s) <= n else s[:n] + "..."

data = json.loads((Path(sys.argv[1]) / "results.json").read_text())
tasks = {t["id"]: t for t in data["tasks"]}
for sim in sorted(data["simulations"], key=lambda s: (int(s["task_id"]), s["trial"])):
    ri = sim.get("reward_info") or {}
    if ri.get("reward") == 1.0:
        continue
    t = tasks[sim["task_id"]]
    ins = t["user_scenario"]["instructions"]
    print(f"## Task {sim['task_id']} trial {sim['trial']}  (reward {ri.get('reward')}, end: {sim.get('termination_reason')})\n")
    print(f"**Customer goal:** {ins.get('reason_for_call')}\n")
    if ins.get("task_instructions"):
        print(f"**Customer behaviour:** {ins['task_instructions']}\n")
    print(f"**Reward breakdown:** {ri.get('reward_breakdown')}\n")
    exp = [a for a in t["evaluation_criteria"].get("actions") or [] if a["name"] in WRITE]
    print("**Expected writes:**")
    for a in exp: print(f"- `{a['name']}` {short(a['arguments'])}")
    print("\n**Actual writes:**")
    act = [tc for m in sim["messages"] if m.get("role") == "assistant" for tc in (m.get("tool_calls") or []) if tc["name"] in WRITE]
    for tc in act: print(f"- `{tc['name']}` {short(tc['arguments'])}")
    if not act: print("- (none)")
    for chk in ri.get("nl_assertions") or []:
        if not chk.get("met"): print(f"\n**Unmet NL assertion:** {short(chk.get('nl_assertion'))} ({short(chk.get('justification',''),200)})")
    for chk in ri.get("communicate_checks") or []:
        if not chk.get("met"): print(f"\n**Unmet communicate check:** {short(chk)}")
    print("\n**Last turns:**")
    for m in [m for m in sim["messages"] if m.get("role") in ("user","assistant") and m.get("content")][-4:]:
        print(f"- *{m['role']}*: {short(m['content'], 400)}")
    print("\n**Tag:** \n\n---\n")
