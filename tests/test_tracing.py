"""Unit tests verifying Sentry SDK 3.x AI Agent span hierarchy and attributes."""

from pathlib import Path
import sentry_sdk

from src.agent import LocalResearchAgent
from src.llm import DeterministicLocalLLM
from src.tracing import init_tracing

CORPUS_DIR = Path(__file__).resolve().parent.parent / "docs_corpus"


def _attr(span: dict, key: str):
    val = span.get("attributes", {}).get(key)
    return val["value"] if isinstance(val, dict) and "value" in val else val


def test_sentry_genai_spans_and_conversation_id() -> None:
    transport = init_tracing(force_local_capture=True)
    assert transport is not None

    agent = LocalResearchAgent(CORPUS_DIR, mode="baseline", llm=DeterministicLocalLLM(simulate_latency=False))
    agent.run(
        "How much does 100 GB of vector storage cost per month?",
        conversation_id="conv_unit_test_42",
    )
    sentry_sdk.flush(timeout=5)

    spans = transport.get_spans()
    ops = [_attr(s, "sentry.op") for s in spans]

    assert "gen_ai.invoke_agent" in ops
    assert "gen_ai.chat" in ops
    assert "gen_ai.execute_tool" in ops

    # Verify conversation ID propagates to AI spans
    agent_spans = [s for s in spans if _attr(s, "sentry.op") == "gen_ai.invoke_agent"]
    assert _attr(agent_spans[0], "gen_ai.conversation.id") == "conv_unit_test_42"

    # Verify token usage attributes are recorded on chat spans
    chat_spans = [s for s in spans if _attr(s, "sentry.op") == "gen_ai.chat"]
    assert all(_attr(s, "gen_ai.usage.input_tokens") > 0 for s in chat_spans)
    assert all(_attr(s, "gen_ai.usage.output_tokens") > 0 for s in chat_spans)

    # Verify baseline tool errors set span status = "error" and error.type
    error_tools = [s for s in spans if _attr(s, "sentry.op") == "gen_ai.execute_tool" and s.get("status") == "error"]
    assert len(error_tools) >= 1
    assert _attr(error_tools[0], "error.type") in {"FileNotFoundError", "ValueError"}
