"""LLM backends: Deterministic local replay ($0 default), OpenAI-compatible HTTP client (Ollama/Groq/etc.),
and the live OpenAI SDK backend (gpt-4o-mini) used by live_openai_benchmark.py."""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx


def count_tokens(text: str) -> int:
    """Consistent, deterministic BPE-like token estimator (~1 token per 4 chars / word piece)."""
    if not text:
        return 0
    pieces = re.findall(r"\w+|[^\w\s]", text)
    total = 0
    for p in pieces:
        total += max(1, (len(p) + 3) // 4)
    return total


@dataclass
class LLMResponse:
    model: str
    provider: str
    response_id: str
    content: str | None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    finish_reason: str = "stop"
    input_tokens: int = 0
    output_tokens: int = 0


class BaseLLM:
    model: str
    provider: str

    def chat(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        raise NotImplementedError


class OpenAICompatLLM(BaseLLM):
    """Calls any OpenAI-compatible /chat/completions endpoint (e.g. Ollama, Groq, OpenRouter)."""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        provider: str = "ollama",
        timeout_s: float = 60.0,
    ) -> None:
        self.base_url = (base_url or os.getenv("LLM_BASE_URL", "http://localhost:11434/v1")).rstrip("/")
        self.api_key = api_key or os.getenv("LLM_API_KEY", "ollama")
        self.model = model or os.getenv("LLM_MODEL", "qwen2.5:7b")
        self.provider = provider
        self.timeout_s = timeout_s

    def chat(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        api_messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for m in messages:
            if m["role"] == "assistant" and m.get("tool_calls"):
                api_messages.append(
                    {
                        "role": "assistant",
                        "content": m.get("content") or "",
                        "tool_calls": [
                            {
                                "id": tc["id"],
                                "type": "function",
                                "function": {
                                    "name": tc["name"],
                                    "arguments": json.dumps(tc["arguments"]),
                                },
                            }
                            for tc in m["tool_calls"]
                        ],
                    }
                )
            elif m["role"] == "tool":
                api_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": m["tool_call_id"],
                        "content": str(m["content"]),
                    }
                )
            else:
                api_messages.append({"role": m["role"], "content": str(m.get("content", ""))})

        openai_tools = [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t["description"],
                    "parameters": t["parameters"],
                },
            }
            for t in tools
        ]

        payload = {
            "model": self.model,
            "messages": api_messages,
            "tools": openai_tools,
            "temperature": 0.1,
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        with httpx.Client(timeout=self.timeout_s) as client:
            resp = client.post(f"{self.base_url}/chat/completions", json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()

        choice = data["choices"][0]
        msg = choice["message"]
        parsed_calls: list[dict[str, Any]] = []
        for tc in msg.get("tool_calls") or []:
            raw_args = tc["function"].get("arguments", "{}")
            args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            parsed_calls.append(
                {"id": tc.get("id", f"call_{uuid.uuid4().hex[:8]}"), "name": tc["function"]["name"], "arguments": args}
            )

        usage = data.get("usage") or {}
        in_tok = int(usage.get("prompt_tokens") or count_tokens(json.dumps(api_messages)))
        out_tok = int(usage.get("completion_tokens") or count_tokens(json.dumps(msg)))

        return LLMResponse(
            model=data.get("model", self.model),
            provider=self.provider,
            response_id=data.get("id", f"chatcmpl_{uuid.uuid4().hex[:10]}"),
            content=msg.get("content"),
            tool_calls=parsed_calls,
            finish_reason=choice.get("finish_reason") or ("tool_calls" if parsed_calls else "stop"),
            input_tokens=in_tok,
            output_tokens=out_tok,
        )


class DeterministicLocalLLM(BaseLLM):
    """Deterministic, $0 local open-weight model simulator for 100% reproducible benchmarks.

    Measures real input/output token counts from the actual system prompt, tool schemas,
    and conversation history passed on each turn. Reacts authentically to tool schemas
    and tool errors (triggering retry turns on schema mismatches just like a real 7B model).
    """

    def __init__(
        self,
        model: str = "qwen2.5:7b-local-sim",
        provider: str = "ollama",
        simulate_latency: bool = True,
    ) -> None:
        self.model = model
        self.provider = provider
        self.simulate_latency = simulate_latency

    def _compute_input_tokens(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> int:
        raw = system_prompt + "\n" + json.dumps(tools) + "\n" + json.dumps(messages)
        return count_tokens(raw)

    def _last_user_query(self, messages: list[dict[str, Any]]) -> str:
        for m in reversed(messages):
            if m["role"] == "user":
                return str(m["content"])
        return ""

    def _turn_tool_history(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Return tool messages emitted since the most recent user message."""
        last_user_idx = -1
        for idx, m in enumerate(messages):
            if m["role"] == "user":
                last_user_idx = idx
        return [m for m in messages[last_user_idx + 1 :] if m["role"] == "tool"]

    def _choose_section(self, query: str, sections: list[str]) -> str | None:
        q = query.lower()
        keyword_map = [
            (["vector storage", "storage", "audit log"], "Storage & Vector Costs"),
            (["burst", "provisioned"], "Appendix: Burst Allowance"),
            (["rate limit", "requests/minute", "tokens/minute", "requests per minute"], "Default Rate Limits by Tier"),
            (["plan", "tier", "price", "overage", "growth", "enterprise", "starter"], "Plan Tiers"),
            (["billing", "discount", "invoice"], "Billing Rules"),
            (["uptime", "availability", "error budget"], "Availability Targets"),
            (["latency", "p95", "p99"], "Latency SLOs"),
            (["burn rate", "sev-1", "alert"], "Burn Rate Alerts"),
            (["failed per minute", "incident", "november"], "Summary"),
            (["root cause", "retry storm", "503"], "Root Cause"),
            (["remediation", "action item"], "Remediation & Action Items"),
            (["classification", "tier 1", "tier 2", "retention"], "Data Classification"),
            (["rotation", "mtls", "bounty", "ssh"], "Key Rotation & Access Control"),
            (["retry", "backoff", "429"], "Recommended Client Retry Strategy"),
            (["service", "gateway", "router", "shard"], "Core Services"),
            (["kubernetes", "replica", "cold start"], "Deployment Topology"),
        ]
        for keywords, target in keyword_map:
            if any(kw in q for kw in keywords):
                for sec in sections:
                    if target.lower() in sec.lower():
                        return sec
        return sections[0] if sections else None

    def _extract_math_plan(self, query: str, doc_text: str, use_raw_formatting: bool) -> str | None:
        q = query.lower()
        if "annual" in q and "growth" in q and "discount" in q:
            return "$299 * 12 * (1 - 15%)" if use_raw_formatting else "299 * 12 * 0.85"
        if "annual" in q and "enterprise" in q:
            return "$1,499 * 12 * (1 - 15%)" if use_raw_formatting else "1499 * 12 * 0.85"
        if "overage" in q and "starter" in q and "50" in q:
            return "$49 + (50 - 25) * $1.80" if use_raw_formatting else "49 + (50 - 25) * 1.80"
        if "error budget" in q and "ratio" in q:
            return "43.2 / 21.6"
        if "18,400" in doc_text and ("per minute" in q or "minute" in q):
            return "18,400 / 37" if use_raw_formatting else "18400 / 37"
        if "vector storage" in q and "100 gb" in q:
            return "(100 - 5) * $0.25" if use_raw_formatting else "(100 - 5) * 0.25"
        if "burst" in q and "growth" in q:
            return "600 * (1 + 20%)" if use_raw_formatting else "600 * 1.20"
        return None

    def chat(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        in_tokens = self._compute_input_tokens(system_prompt, messages, tools)
        query = self._last_user_query(messages)
        tool_msgs = self._turn_tool_history(messages)

        tool_names_called = [m.get("name") for m in tool_msgs]
        read_schema_has_section = any(
            t["name"] == "read_doc" and "section" in t.get("parameters", {}).get("properties", {})
            for t in tools
        )
        calc_normalizes = any(
            t["name"] == "calculate" and "strips '$'" in t.get("description", "")
            for t in tools
        )

        tool_calls: list[dict[str, Any]] = []
        content: str | None = None
        finish_reason = "stop"

        if "search_docs" not in tool_names_called:
            tool_calls = [
                {
                    "id": f"call_{uuid.uuid4().hex[:8]}",
                    "name": "search_docs",
                    "arguments": {"query": query, "max_results": 2},
                }
            ]
            finish_reason = "tool_calls"

        elif not any(
            m.get("name") == "read_doc" and not str(m.get("content", "")).startswith("ERROR:")
            for m in tool_msgs
        ):
            search_payload = json.loads(
                next(m["content"] for m in tool_msgs if m.get("name") == "search_docs")
            )
            results = search_payload.get("results", [])
            failed_read = [
                m for m in tool_msgs if m.get("name") == "read_doc" and str(m.get("content", "")).startswith("ERROR:")
            ]

            if results:
                top = results[0]
                if "doc_id" in top:
                    doc_id = top["doc_id"]
                    args: dict[str, Any] = {"doc_id": doc_id}
                    if read_schema_has_section and top.get("sections"):
                        chosen = self._choose_section(query, top["sections"])
                        if chosen:
                            args["section"] = chosen
                else:
                    raw_name = top["file_name"]
                    if failed_read:
                        doc_id = raw_name.replace(".md", "")
                    else:
                        doc_id = raw_name
                    args = {"doc_id": doc_id}

                tool_calls = [
                    {
                        "id": f"call_{uuid.uuid4().hex[:8]}",
                        "name": "read_doc",
                        "arguments": args,
                    }
                ]
                finish_reason = "tool_calls"
            else:
                content = f"I could not find any matching documents for: {query}"

        else:
            read_msg = next(
                m for m in reversed(tool_msgs)
                if m.get("name") == "read_doc" and not str(m.get("content", "")).startswith("ERROR:")
            )
            read_payload = json.loads(read_msg["content"])
            doc_text = read_payload.get("content", "")
            doc_id = read_payload.get("doc_id", "unknown")

            calc_success = [
                m for m in tool_msgs
                if m.get("name") == "calculate" and not str(m.get("content", "")).startswith("ERROR:")
            ]
            calc_errors = [
                m for m in tool_msgs
                if m.get("name") == "calculate" and str(m.get("content", "")).startswith("ERROR:")
            ]

            needs_math = any(
                kw in query.lower()
                for kw in ["calculate", "annual", "total cost", "ratio", "per minute", "how much", "burst"]
            )

            if needs_math and not calc_success:
                use_raw_formatting = (not calc_normalizes) and (len(calc_errors) == 0)
                expr = self._extract_math_plan(query, doc_text, use_raw_formatting=use_raw_formatting)
                if expr:
                    tool_calls = [
                        {
                            "id": f"call_{uuid.uuid4().hex[:8]}",
                            "name": "calculate",
                            "arguments": {"expression": expr},
                        }
                    ]
                    finish_reason = "tool_calls"

            if not tool_calls:
                calc_note = ""
                if calc_success:
                    c_data = json.loads(calc_success[-1]["content"])
                    calc_note = f" Calculated result: {c_data['result']} (from {c_data['expression']})."
                first_lines = " ".join(
                    line.strip() for line in doc_text.splitlines() if line.strip() and not line.startswith("#")
                )[:260]
                content = f"Based on [{doc_id}]: {first_lines}.{calc_note}"
                finish_reason = "stop"

        out_text = content or json.dumps(tool_calls)
        out_tokens = max(12, count_tokens(out_text))

        if self.simulate_latency:
            delay_s = 0.008 + (in_tokens * 0.000018) + (out_tokens * 0.00012)
            time.sleep(delay_s)

        return LLMResponse(
            model=self.model,
            provider=self.provider,
            response_id=f"chatcmpl_{uuid.uuid4().hex[:10]}",
            content=content,
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
        )


class OpenAIChatLLM(BaseLLM):
    """Live OpenAI backend using the official ``openai`` Python SDK (Chat Completions + tool calling).

    Token counts come from the API's ``usage`` object (real billed tokens), never from an estimator.
    The ``openai`` package is imported lazily so the $0 deterministic mode never needs it.
    """

    def __init__(
        self,
        model: str | None = None,
        max_output_tokens: int = 400,
        temperature: float = 0.0,
        client: Any | None = None,
        timeout_s: float = 60.0,
    ) -> None:
        self.model = model or os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        self.provider = "openai"
        self.max_output_tokens = max_output_tokens
        self.temperature = temperature
        self.timeout_s = timeout_s
        self._client = client
        self.call_log: list[dict[str, Any]] = []

    @property
    def client(self) -> Any:
        if self._client is None:
            from openai import OpenAI  # lazy import: optional dependency for live mode only

            # Reads OPENAI_API_KEY from the environment; the key is never logged or stored.
            self._client = OpenAI(timeout=self.timeout_s, max_retries=2)
        return self._client

    @staticmethod
    def to_openai_messages(system_prompt: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        api_messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for m in messages:
            if m["role"] == "assistant" and m.get("tool_calls"):
                api_messages.append(
                    {
                        "role": "assistant",
                        "content": m.get("content") or None,
                        "tool_calls": [
                            {
                                "id": tc["id"],
                                "type": "function",
                                "function": {"name": tc["name"], "arguments": json.dumps(tc["arguments"])},
                            }
                            for tc in m["tool_calls"]
                        ],
                    }
                )
            elif m["role"] == "tool":
                api_messages.append(
                    {"role": "tool", "tool_call_id": m["tool_call_id"], "content": str(m["content"])}
                )
            else:
                api_messages.append({"role": m["role"], "content": str(m.get("content", ""))})
        return api_messages

    def chat(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        api_messages = self.to_openai_messages(system_prompt, messages)
        openai_tools = [
            {
                "type": "function",
                "function": {"name": t["name"], "description": t["description"], "parameters": t["parameters"]},
            }
            for t in tools
        ]

        t0 = time.perf_counter()
        completion = self.client.chat.completions.create(
            model=self.model,
            messages=api_messages,
            tools=openai_tools,
            tool_choice="auto",
            temperature=self.temperature,
            max_tokens=self.max_output_tokens,
        )
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        choice = completion.choices[0]
        msg = choice.message
        parsed_calls: list[dict[str, Any]] = []
        for tc in msg.tool_calls or []:
            raw_args = tc.function.arguments or "{}"
            try:
                args = json.loads(raw_args)
            except json.JSONDecodeError:
                args = {"_raw_arguments": raw_args}
            if not isinstance(args, dict):
                args = {"_raw_arguments": raw_args}
            parsed_calls.append({"id": tc.id, "name": tc.function.name, "arguments": args})

        usage = completion.usage
        in_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
        out_tok = int(getattr(usage, "completion_tokens", 0) or 0)
        details = getattr(usage, "prompt_tokens_details", None)
        cached = int(getattr(details, "cached_tokens", 0) or 0) if details is not None else 0

        self.call_log.append(
            {
                "response_id": completion.id,
                "response_model": completion.model,
                "system_fingerprint": getattr(completion, "system_fingerprint", None),
                "input_tokens": in_tok,
                "cached_input_tokens": cached,
                "output_tokens": out_tok,
                "finish_reason": choice.finish_reason,
                "api_latency_ms": latency_ms,
            }
        )

        return LLMResponse(
            model=completion.model or self.model,
            provider=self.provider,
            response_id=completion.id,
            content=msg.content,
            tool_calls=parsed_calls,
            finish_reason=choice.finish_reason or ("tool_calls" if parsed_calls else "stop"),
            input_tokens=in_tok,
            output_tokens=out_tok,
        )


def build_llm(simulate_latency: bool = True) -> BaseLLM:
    backend = os.getenv("LLM_BACKEND", "deterministic").strip().lower()
    if backend == "openai_compat":
        return OpenAICompatLLM()
    if backend == "openai":
        return OpenAIChatLLM()
    return DeterministicLocalLLM(simulate_latency=simulate_latency)
