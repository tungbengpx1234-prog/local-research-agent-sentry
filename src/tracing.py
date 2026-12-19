"""Sentry SDK 3.x Agent Tracing helpers + LocalCaptureTransport for $0 offline verification."""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from typing import Any, Iterator

import sentry_sdk
import sentry_sdk.ai
from sentry_sdk.transport import Transport


class LocalCaptureTransport(Transport):
    """Captures real Sentry v2 span envelopes in memory when no SENTRY_DSN is configured."""

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        super().__init__(options)
        self.envelopes: list[dict[str, Any]] = []

    def capture_envelope(self, envelope: Any) -> None:
        items: list[dict[str, Any]] = []
        for item in envelope.items:
            raw = item.get_bytes()
            try:
                payload = json.loads(raw.decode("utf-8"))
            except Exception:
                payload = raw.decode("utf-8", errors="replace")
            items.append({"headers": dict(item.headers), "payload": payload})
        self.envelopes.append({"headers": dict(envelope.headers), "items": items})

    def get_spans(self) -> list[dict[str, Any]]:
        """Flatten all captured v2 span items from envelopes."""
        spans: list[dict[str, Any]] = []
        for env in self.envelopes:
            for item in env["items"]:
                if item["headers"].get("type") == "span" and isinstance(item["payload"], dict):
                    spans.extend(item["payload"].get("items", []))
        return spans

    def clear(self) -> None:
        self.envelopes.clear()


_LOCAL_TRANSPORT: LocalCaptureTransport | None = None


def init_tracing(
    dsn: str | None = None,
    environment: str | None = None,
    traces_sample_rate: float = 1.0,
    force_local_capture: bool = False,
) -> LocalCaptureTransport | None:
    """Initialize sentry-sdk 3.x for AI Agent Tracing.

    If SENTRY_DSN is provided (and force_local_capture is False), traces are sent
    directly to Sentry. Otherwise, a LocalCaptureTransport captures the exact
    Sentry span envelopes locally for offline inspection and benchmarking.
    """
    global _LOCAL_TRANSPORT

    resolved_dsn = dsn if dsn is not None else os.getenv("SENTRY_DSN", "").strip()
    resolved_env = environment or os.getenv("SENTRY_ENVIRONMENT", "development")

    if resolved_dsn and not force_local_capture:
        _LOCAL_TRANSPORT = None
        sentry_sdk.init(
            dsn=resolved_dsn,
            environment=resolved_env,
            traces_sample_rate=traces_sample_rate,
        )
        return None

    _LOCAL_TRANSPORT = LocalCaptureTransport()
    sentry_sdk.init(
        dsn="https://local-capture@example.ingest.sentry.io/0",
        transport=_LOCAL_TRANSPORT,
        environment=resolved_env,
        traces_sample_rate=traces_sample_rate,
    )
    return _LOCAL_TRANSPORT


def get_local_transport() -> LocalCaptureTransport | None:
    return _LOCAL_TRANSPORT


def set_conversation_context(
    conversation_id: str | None,
    user: dict[str, str] | None = None,
) -> None:
    """Bind conversation ID and optional user to the current Sentry scope."""
    if user:
        sentry_sdk.set_user(user)
    if conversation_id:
        sentry_sdk.ai.set_conversation_id(conversation_id)


def to_sentry_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert internal OpenAI-style chat messages to Sentry GenAI message parts schema."""
    converted: list[dict[str, Any]] = []
    for msg in messages:
        role = msg.get("role", "user")
        if role == "system":
            continue
        if role == "assistant" and msg.get("tool_calls"):
            parts = []
            if msg.get("content"):
                parts.append({"type": "text", "content": str(msg["content"])})
            for tc in msg["tool_calls"]:
                parts.append(
                    {
                        "type": "tool_call",
                        "id": tc["id"],
                        "name": tc["name"],
                        "arguments": tc["arguments"],
                    }
                )
            converted.append({"role": "assistant", "parts": parts})
        elif role == "tool":
            converted.append(
                {
                    "role": "tool",
                    "parts": [
                        {
                            "type": "tool_call_response",
                            "id": msg.get("tool_call_id", ""),
                            "name": msg.get("name", ""),
                            "content": str(msg.get("content", "")),
                        }
                    ],
                }
            )
        else:
            converted.append(
                {
                    "role": role,
                    "parts": [{"type": "text", "content": str(msg.get("content", ""))}],
                }
            )
    return converted


@contextmanager
def start_agent_span(
    agent_name: str,
    input_messages: list[dict[str, Any]],
    system_instructions: str,
    tools: list[dict[str, Any]],
    conversation_id: str | None = None,
    pipeline_name: str = "local-research-pipeline",
) -> Iterator[Any]:
    """Start a gen_ai.invoke_agent root/parent span."""
    attrs: dict[str, Any] = {
        "sentry.op": "gen_ai.invoke_agent",
        "gen_ai.operation.name": "invoke_agent",
        "gen_ai.agent.name": agent_name,
        "gen_ai.pipeline.name": pipeline_name,
        "gen_ai.system_instructions": system_instructions,
        "gen_ai.tool.definitions": json.dumps(tools),
        "gen_ai.input.messages": json.dumps(to_sentry_messages(input_messages)),
    }
    if conversation_id:
        attrs["gen_ai.conversation.id"] = conversation_id

    with sentry_sdk.start_span(name=f"invoke_agent {agent_name}", attributes=attrs) as span:
        yield span


@contextmanager
def start_chat_span(
    model: str,
    provider: str,
    agent_name: str,
    input_messages: list[dict[str, Any]],
    system_instructions: str,
    tools: list[dict[str, Any]],
    conversation_id: str | None = None,
) -> Iterator[Any]:
    """Start a gen_ai.chat child span for a single LLM request."""
    attrs: dict[str, Any] = {
        "sentry.op": "gen_ai.chat",
        "gen_ai.operation.name": "chat",
        "gen_ai.request.model": model,
        "gen_ai.provider.name": provider,
        "gen_ai.agent.name": agent_name,
        "gen_ai.system_instructions": system_instructions,
        "gen_ai.tool.definitions": json.dumps(tools),
        "gen_ai.input.messages": json.dumps(to_sentry_messages(input_messages)),
    }
    if conversation_id:
        attrs["gen_ai.conversation.id"] = conversation_id

    with sentry_sdk.start_span(name=f"chat {model}", attributes=attrs) as span:
        yield span


@contextmanager
def start_tool_span(
    tool_name: str,
    agent_name: str,
    arguments: dict[str, Any],
    description: str,
    conversation_id: str | None = None,
) -> Iterator[Any]:
    """Start a gen_ai.execute_tool child span for a single tool execution."""
    attrs: dict[str, Any] = {
        "sentry.op": "gen_ai.execute_tool",
        "gen_ai.operation.name": "execute_tool",
        "gen_ai.agent.name": agent_name,
        "gen_ai.tool.name": tool_name,
        "gen_ai.tool.description": description,
        "gen_ai.tool.call.arguments": json.dumps(arguments),
    }
    if conversation_id:
        attrs["gen_ai.conversation.id"] = conversation_id

    with sentry_sdk.start_span(name=f"execute_tool {tool_name}", attributes=attrs) as span:
        yield span
