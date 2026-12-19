"""Unit tests for LocalResearchAgent end-to-end execution."""

from pathlib import Path

from src.agent import LocalResearchAgent
from src.llm import DeterministicLocalLLM
from src.tracing import init_tracing

CORPUS_DIR = Path(__file__).resolve().parent.parent / "docs_corpus"


def test_baseline_triggers_tool_errors_and_fixed_eliminates_them() -> None:
    init_tracing(force_local_capture=True)
    query = "What is the annual cost of the Growth plan with the 15% annual prepaid discount?"

    base_agent = LocalResearchAgent(CORPUS_DIR, mode="baseline", llm=DeterministicLocalLLM(simulate_latency=False))
    base_res, _ = base_agent.run(query, conversation_id="test_conv_base")

    fixed_agent = LocalResearchAgent(CORPUS_DIR, mode="fixed", llm=DeterministicLocalLLM(simulate_latency=False))
    fixed_res, _ = fixed_agent.run(query, conversation_id="test_conv_fixed")

    assert base_res.tool_errors >= 2
    assert fixed_res.tool_errors == 0
    assert fixed_res.turns < base_res.turns
    assert fixed_res.input_tokens < base_res.input_tokens
    assert "3049.8" in fixed_res.answer
