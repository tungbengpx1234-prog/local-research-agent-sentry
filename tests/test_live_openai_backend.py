"""Unit tests for the live OpenAI backend, fully mocked: no network, no API key, $0."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import sentry_sdk

from src.agent import LocalResearchAgent
from src.llm import OpenAIChatLLM, build_llm, DeterministicLocalLLM
from src.tracing import init_tracing

CORPUS_DIR = Path(__file__).resolve().parent.parent / "docs_corpus"


def _completion(tool_calls=None, content=None, prompt=100, completion=20, cached=0):
    calls = [
        SimpleNamespace(id=f"call_{i}", function=SimpleNamespace(name=n, arguments=json.dumps(a)))
        for i, (n, a) in enumerate(tool_calls or [])
    ]
    return SimpleNamespace(
        id=f"chatcmpl_mock_{prompt}",
        model="gpt-4o-mini-2024-07-18",
        system_fingerprint="fp_mock",
        choices=[SimpleNamespace(
            message=SimpleNamespace(content=content, tool_calls=calls or None),
            finish_reason="tool_calls" if calls else "stop",
        )],
        usage=SimpleNamespace(
            prompt_tokens=prompt,
            completion_tokens=completion,
            prompt_tokens_details=SimpleNamespace(cached_tokens=cached),
        ),
    )


class FakeClient:
    """Scripted stand-in for openai.OpenAI that records every request."""

    def __init__(self, script):
        self.script = list(script)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        return self.script.pop(0)


def test_openai_backend_maps_tool_calls_and_uses_api_usage() -> None:
    fake = FakeClient([_completion(tool_calls=[("search_docs", {"query": "growth"})], prompt=321, completion=17, cached=64)])
    llm = OpenAIChatLLM(client=fake, max_output_tokens=400)
    resp = llm.chat("sys", [{"role": "user", "content": "hi"}], [{"name": "search_docs", "description": "d", "parameters": {"type": "object"}}])

    assert resp.tool_calls == [{"id": "call_0", "name": "search_docs", "arguments": {"query": "growth"}}]
    assert (resp.input_tokens, resp.output_tokens) == (321, 17)
    assert resp.provider == "openai"
    req = fake.requests[0]
    assert req["model"] == "gpt-4o-mini"
    assert req["max_tokens"] == 400
    assert req["messages"][0] == {"role": "system", "content": "sys"}
    assert req["tools"][0]["type"] == "function"
    assert llm.call_log[0]["cached_input_tokens"] == 64


def test_openai_backend_serializes_tool_history() -> None:
    history = [
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "name": "read_doc", "arguments": {"doc_id": "x.md"}}]},
        {"role": "tool", "tool_call_id": "c1", "name": "read_doc", "content": "ERROR: FileNotFoundError"},
    ]
    msgs = OpenAIChatLLM.to_openai_messages("sys", history)
    assert msgs[2]["tool_calls"][0]["function"]["arguments"] == json.dumps({"doc_id": "x.md"})
    assert msgs[3] == {"role": "tool", "tool_call_id": "c1", "content": "ERROR: FileNotFoundError"}


def test_live_tool_errors_are_marked_on_sentry_tool_spans() -> None:
    transport = init_tracing(force_local_capture=True)
    script = [
        _completion(tool_calls=[("search_docs", {"query": "Growth plan annual discount"})]),
        _completion(tool_calls=[("read_doc", {"doc_id": "pricing_and_quotas.md"})]),
        _completion(tool_calls=[("read_doc", {"doc_id": "pricing_and_quotas"})]),
        _completion(tool_calls=[("calculate", {"expression": "$299 * 12 * (1 - 15%)"})]),
        _completion(tool_calls=[("calculate", {"expression": "299 * 12 * 0.85"})]),
        _completion(content="The annual cost is $3,049.80 [pricing_and_quotas]."),
    ]
    agent = LocalResearchAgent(CORPUS_DIR, mode="baseline", llm=OpenAIChatLLM(client=FakeClient(script)))
    res, _ = agent.run("What is the annual cost of the Growth plan?", conversation_id="conv_mock_live")
    sentry_sdk.flush(timeout=5)

    assert res.tool_errors == 2
    assert res.trace_id and len(res.trace_id) == 32
    assert res.agent_span_id and len(res.agent_span_id) == 16
    spans = transport.get_spans()
    errors = [s for s in spans if s.get("status") == "error"]
    assert len(errors) == 2
    chat = [s for s in spans if s["attributes"].get("sentry.op", {}).get("value") == "gen_ai.chat"]
    assert chat and all(s["attributes"]["gen_ai.provider.name"]["value"] == "openai" for s in chat)


def test_default_backend_stays_deterministic_and_needs_no_openai(monkeypatch) -> None:
    monkeypatch.delenv("LLM_BACKEND", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert isinstance(build_llm(simulate_latency=False), DeterministicLocalLLM)
    monkeypatch.setenv("LLM_BACKEND", "openai")
    assert isinstance(build_llm(), OpenAIChatLLM)
