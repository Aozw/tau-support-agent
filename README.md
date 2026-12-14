# Guardrails for a customer-support agent, measured on τ²-bench

**Question:** when an LLM support agent breaks policy, is it because the model doesn't know the rules, or because nothing stops it from acting on a bad decision? And do code-level guardrails around the model fix that without making it worse at the job?

I built a retail support agent with code-level policy guards, evaluated it against an unguarded baseline on [τ²-bench](https://github.com/sierra-research/tau2-bench) (retail domain), and measured each change on held-out tasks with repeated trials.

## Results in one paragraph

On 40 test tasks with 4 trials each, the guarded agent (v1.1) **eliminated a policy violation that appeared in 79% of baseline runs** (126 of 160), including 101 runs the benchmark scored as passing. Task success did not change: pass^1 0.800 vs 0.812 for the baseline (difference −0.013, 95% paired bootstrap CI −0.062 to +0.037). A stronger model (Sonnet) as an unguarded baseline scored 0.838 at about 12× the cost per run, and made the same violation in 68 of 80 runs. Two things I didn't expect: a naive first version of the guard would have blocked 24 of 43 correct actions, which I caught by replaying it on saved transcripts before spending on API calls; and both guard versions looked like clear wins on the dev set, but neither gain held on the test set.

## Setup

| | |
|---|---|
| Benchmark | τ²-bench, retail domain (customer-service tasks with a tool API, a policy document and a simulated customer) |
| Agent model | Claude Haiku 5.5 (all versions), plus a Claude Sonnet 5.5 baseline for reference |
| Simulated customer | Claude Haiku 5.5 |
| Dev set | First 20 tasks of the 74-task train split, 2 trials each |
| Test set | All 40 tasks of the test split, 4 trials each (Sonnet: 2) |
| Metrics | pass^k (probability all k trials of a task succeed), cost and latency per run, policy violations in passing runs, guard events |
| Total API cost | About $13 for every run in this repo |

The reward in τ²-bench checks the final database state, the agent's actions and (for some tasks) what it told the customer. It does not check whether the agent followed the policy on the way there, which is why I track violations separately.

## Agent design

The baseline is τ²-bench's built-in `llm_agent`: the policy and tool definitions in the system prompt, one model call per turn. My agent (`agent/guarded_agent.py`) subclasses it and keeps the **same model, prompt and tools**, so any difference comes from the guards alone.

```
customer message
      │
      ▼
 model proposes next message ──► more than one tool call? ──► keep the first, drop the rest   (guard 1)
      │
      ▼
 database-changing tool call? ──► no ──► send
      │ yes
      ▼
 write gate (guard 2): checks against facts already established in the conversation
      │ pass ──► execute
      │ fail
      ▼
 internal feedback to the model (never shown to the customer), retry up to 2 times
      │ still failing
      ▼
 fallback: ask the customer to confirm, or explain why the change can't be made
```

**Guard 1, one tool call per turn.** The policy allows one tool call at a time. Both Haiku and Sonnet routinely batch lookups.

**Guard 2, write gate.** Before any cancel, modify, return, exchange or address change runs, code checks:
- the customer has been authenticated;
- the order's latest known status allows the action;
- a cancellation reason is one of the two the policy allows;
- the payment method belongs to the customer;
- the customer's latest reply is an explicit yes to a summary of the action;
- for tools that can only run once per order, that yes didn't also add a new request (collect everything first).

Every guard event is logged (`GUARD_LOG`), so the numbers below come from logs, not estimates.

### Versions

| Version | Change |
|---|---|
| Baseline | τ²-bench `llm_agent`, no guards |
| v1 | Guards 1 and 2, with the gate also checking the summary text: the order ID and each new item's ID or options must appear in the summary the customer confirmed |
| v1.1 | Summary-text checks downgraded to logged warnings; status rule for address and payment changes aligned with the environment (any "pending…" status) |

## Results

### Test set (40 tasks × 4 trials)

| Agent | pass^1 | pass^2 | pass^3 | pass^4 | Cost per run | Avg seconds | Runs with parallel tool calls |
|---|---|---|---|---|---|---|---|
| Baseline (Haiku) | 0.812 | 0.725 | 0.656 | 0.600 | $0.0077 | 27.3 | 126 / 160 |
| v1 (Haiku) | 0.787 | 0.688 | 0.625 | 0.575 | $0.0084 | 30.3 | 0 / 160 |
| **v1.1 (Haiku)** | **0.800** | **0.696** | **0.631** | **0.575** | $0.0081 | 29.1 | **0 / 160** |
| Baseline (Sonnet, k=2) | 0.838 | 0.800 | | | $0.0934 | 27.3 | 68 / 80 |

Paired bootstrap 95% CIs on pass^1 (resampling tasks):

| Comparison | Difference | 95% CI |
|---|---|---|
| v1 − baseline | −0.025 | −0.100 to +0.050 |
| v1.1 − baseline | −0.013 | −0.062 to +0.037 |
| v1.1 − v1 | +0.013 | −0.044 to +0.069 |
| Sonnet − Haiku baseline | +0.025 | −0.044 to +0.087 |

### Dev set (20 tasks × 2 trials)

| Agent | pass^1 | pass^2 |
|---|---|---|
| Baseline | 0.775 | 0.700 |
| v1 | 0.825 | 0.700 |
| v1.1 | 0.900 | 0.850 |

v1.1 − baseline on dev: +0.125 (95% CI 0.000 to +0.275). This did not hold on the test set (see Findings).

### What the write gate did

| | v1 (test) | v1.1 (test) |
|---|---|---|
| Write calls blocked | 36 (in 8 tasks) | 2 |
| Blocks that were correct | 8 | 2 |
| Fallback messages to the customer | 5 | 0 |
| Warnings logged instead of blocking | n/a | 16 |

A block counts as correct when the blocked call used a wrong item ID or wasn't one of the task's expected actions, for example trying to exchange an order already marked "return requested". v1's other blocks were mostly the summary-text checks stopping calls that matched the expected actions.

## Findings

1. **Passing isn't the same as following the policy.** The baseline made parallel tool calls in 126 of 160 test runs, and 101 of those runs passed. Sonnet did the same in 68 of 80. The benchmark reward doesn't see it. A one-line code guard removed it completely, at about +5% cost and +2 seconds per run.

2. **Guards that check what the model *said* are fragile; guards that check *state* are not.** v1's checks on the confirmation text (does the summary mention the order ID and every item option?) blocked many correct actions, because the model often omits an option the customer still clearly agreed to. On one task (97), this dropped the pass rate from 4/4 to 2/4 through repeated blocks and fallbacks. The state checks (order status, authentication, payment ownership) were right every time they fired.

3. **Offline replay is a cheap safety net.** Before running any guard version, I replayed every write call from saved baseline transcripts through the gate (`scripts/replay_gate.py`). That showed how many correct actions it would block:

   | Gate | Dev baseline (43 correct writes) | Test baseline (177 correct writes) |
   |---|---|---|
   | First draft of v1 | 24 blocked | not run |
   | v1 as evaluated | 2 blocked | 13 blocked |
   | v1.1 | 0 blocked | 1 blocked |

4. **The dev set was too small to measure these changes.** Both versions looked better on dev (+0.05 and +0.125) and neither was better on test. Part of the dev "gain" came from a task where the failure was the simulated customer misreading its own instructions, which no guard can affect, so the dev difference was run-to-run noise. At 20 tasks × 2 trials, differences of this size aren't measurable.

5. **About half the failures aren't the agent's fault, and the rest aren't the kind these guards catch.** I tagged every failed test run (table below). 14 of 30 baseline failures and 17 of 32 v1.1 failures come from the simulated customer not following its script or from tasks that don't specify what the expected answer requires (for example, two cameras both fit "highest resolution within budget", or the cancellation reason is never given). Of the agent's own failures, the biggest groups are choosing the wrong item ID, executing a one-shot action in the wrong order (a return that makes the requested exchange impossible), and executing a narrowed request without re-confirming it. The guards check state and explicit consent, not whether the chosen item or the order of actions is right.

6. **The same guard rule is right in one task and wrong in another.** Task 5 scripts the customer to change their mind at every confirmation and expects the agent to re-confirm after the first change; both versions failed all 4 trials by executing straight after "just the lamp, yes". That's exactly the re-confirmation rule I removed from v1 after the dev replay, because two passing dev tasks used the same "narrowed yes" pattern. Getting this right needs a rule that distinguishes a narrowed request from a new one, and an eval set large enough to show the trade-off.

### Failure breakdown (test set, failed runs)

Each failed run has one primary tag; per-run tags and reasons are in `runs/10-final-baseline/failures.md` and `runs/13-final-v1.1/failures.md`.

| Failure type | Caused by | Baseline (30 failed runs) | v1.1 (32 failed runs) |
|---|---|---|---|
| Wrong item or arguments | Agent | 4 | 5 |
| Missing re-confirmation after the request changed | Agent | 4 | 4 |
| One-shot action done first, blocking the rest | Agent | 3 | 3 |
| Didn't use available information (e.g. the address on another order) | Agent | 4 | 2 |
| Incomplete options shown | Agent | 1 | 0 |
| Early transfer to a human | Agent | 0 | 1 |
| **Agent total** | | **16** | **15** |
| Simulated customer didn't follow its script | Simulator | 4 | 8 |
| Task doesn't determine the expected answer | Task | 10 | 9 |
| **Not attributable to the agent** | | **14** | **17** |

On the dev set, the baseline's most common failure was the same ambiguity across two tasks: the customer asks for "Google Home" compatibility, the catalog only lists "Google Assistant", and the agent won't treat them as the same, so the customer drops part of the request (4 of 9 dev failures).

## Limitations

- **Not comparable to the public leaderboard.** The simulated customer and the natural-language assertion judge are Claude Haiku, not the models the leaderboard uses, so absolute scores differ.
- **Small samples.** 40 test tasks; differences under about ±0.05 pass^1 are within noise here.
- **v1.1 was designed after seeing test results**, so the test set isn't fully held out for v1.1. The retail domain has no third split.
- **Default sampling.** The Claude 5.5 models reject a `temperature` parameter, so all runs use the models' default sampling.
- **Communicate scoring** uses τ²-bench's deterministic substring scorer rather than its default LLM judge.
- **One domain.** Retail only; the guards are written against its tools and policy.
- **Failure tags are a judgement call.** Each failed run gets one primary tag from reading its transcript; some runs have more than one contributing cause.

## Next

- v2: handle ambiguous requests by mapping the customer's wording to the closest catalog option, stating the assumption and asking them to confirm. This needs evaluation on tasks neither version has been tuned on.
- Port the agent's model calls from LiteLLM to the Anthropic SDK directly.

## Reproduce

Requirements: [uv](https://docs.astral.sh/uv/), an Anthropic API key.

```bash
git clone <this repo> && cd tau-support-agent
git clone https://github.com/sierra-research/tau2-bench
cd tau2-bench && uv sync && cp .env.example .env   # add ANTHROPIC_API_KEY to .env
cd ..
```

Run everything from the repo root through `run.py`, which swaps the natural-language judge to Claude Haiku (τ²-bench hardcodes an OpenAI judge) and registers my agents:

```bash
GUARD_LOG="$PWD/runs/my-run-guards.jsonl" \
uv run --project tau2-bench python run.py run --domain retail \
  --agent guarded_agent_v1_1 \
  --agent-llm anthropic/claude-haiku-5-5 --user-llm anthropic/claude-haiku-5-5 \
  --agent-llm-args '{"cache_control_injection_points": [{"location": "message", "role": "system"}]}' \
  --user-llm-args '{}' --communicate-scorer substring \
  --task-split-name test --num-tasks 40 --num-trials 4 --max-concurrency 5 \
  --save-to "$PWD/runs/my-run"
```

Agents: `llm_agent` (baseline), `guarded_agent` (v1), `guarded_agent_v1_1` (v1.1). Prompt caching on the system prompt roughly halves agent cost.

Analysis:

```bash
python scripts/analyse.py runs/10-final-baseline runs/13-final-v1.1      # pass^k, cost, violations, paired bootstrap
python scripts/run_cost.py runs/13-final-v1.1                            # per-run tokens and cost
python scripts/failure_digest.py runs/13-final-v1.1 > failures.md        # failed runs, expected vs actual actions
uv run --project tau2-bench python scripts/replay_gate.py runs/10-final-baseline/results.json v1.1
```

## Repo layout

```
agent/guarded_agent.py    my agent: guards, write gate, v1 and v1.1
run.py                    entry point: judge swap + agent registration, then the τ²-bench CLI
scripts/                  analysis: analyse.py, run_cost.py, failure_digest.py, replay_gate.py
runs/                     every run's results.json and guard logs
  01-baseline-dev  02-v1-dev  03-v1.1-dev
  10-final-baseline  11-final-v1  12-final-sonnet-baseline  13-final-v1.1
```
