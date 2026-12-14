"""Run tau2-bench with my settings and agents.

Usage (from the repo root, tau-support-agent/):
    uv run --project tau2-bench python run.py run --domain retail ... [same flags as `tau2 run`]

What it does before handing over to the normal tau2 CLI:
1. Swaps the NL-assertion judge from tau2's default OpenAI model
   (gpt-5.4-mini) to a Claude model, so runs only need an Anthropic key.
   Override with the NL_JUDGE_MODEL environment variable.
2. Registers my own agents (when their files exist), so `--agent guarded_agent`
   works without editing the tau2 clone.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

NL_JUDGE_MODEL = os.environ.get("NL_JUDGE_MODEL", "anthropic/claude-haiku-5-5")


def patch_nl_assertion_judge() -> None:
    import tau2.evaluator.evaluator_nl_assertions as nl
    from tau2.utils.llm_utils import extract_json_from_llm_response

    nl.DEFAULT_LLM_NL_ASSERTIONS = NL_JUDGE_MODEL
    nl.DEFAULT_LLM_NL_ASSERTIONS_ARGS = {}

    original_generate = nl.generate

    def generate_json(*args, **kwargs):
        # The evaluator calls json.loads on the reply; Claude sometimes wraps
        # JSON in a code fence, so strip it to just the JSON object.
        message = original_generate(*args, **kwargs)
        if message.content:
            message.content = extract_json_from_llm_response(message.content)
        return message

    nl.generate = generate_json


def register_agents() -> None:
    from tau2.registry import registry

    try:
        from agent.guarded_agent import create_guarded_agent, create_guarded_agent_v1_1
    except ImportError:
        return  # agent not written yet; built-in agents still work
    registry.register_agent_factory(create_guarded_agent, "guarded_agent")
    registry.register_agent_factory(create_guarded_agent_v1_1, "guarded_agent_v1_1")


if __name__ == "__main__":
    patch_nl_assertion_judge()
    register_agents()
    from tau2.cli import main

    main()
