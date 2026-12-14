"""Replay every write call from a saved run through the v1 write gate.

Shows how many correct writes (in passing runs) the gate would block.
Usage: uv run --project tau2-bench python scripts/replay_gate.py runs/01-baseline-dev/results.json [v1|v1.1]
(second argument: which gate to replay; default v1)
"""
import json, sys, collections
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tau2.data_model.message import AssistantMessage, UserMessage, ToolMessage
from agent import guarded_agent as g
data = json.load(open(sys.argv[1]))
relaxed = len(sys.argv) > 2 and sys.argv[2] == "v1.1"
def conv(d):
    d = {k: v for k, v in d.items() if v is not None}
    return {"assistant": AssistantMessage, "user": UserMessage, "tool": ToolMessage}[d["role"]](**d)
stats = collections.Counter()
for sim in data["simulations"]:
    msgs = [conv(m) for m in sim["messages"] if m["role"] in ("assistant","user","tool")]
    rew = (sim.get("reward_info") or {}).get("reward")
    for i, m in enumerate(msgs):
        for tc in (m.tool_calls or []) if isinstance(m, AssistantMessage) else []:
            if tc.name in g.WRITE_TOOLS:
                r = g.check_write_call(tc.name, tc.arguments, msgs[:i], relaxed)
                key = ("pass" if rew == 1.0 else "fail", "blocked" if r else "allowed")
                stats[key] += 1
                if r: print(f"task {sim['task_id']} t{sim['trial']} reward {rew} {tc.name}: {r}")
print(dict(stats))
