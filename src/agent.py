"""LocalResearchAgent with baseline vs fixed implementations and Sentry Agent Tracing."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .llm import BaseLLM, DeterministicLocalLLM, OpenAIChatLLM
from .tools import ResearchToolbox, _extract_sections
from .tracing import (
    set_conversation_context,
    start_agent_span,
    start_chat_span,
    start_tool_span,
)

BASELINE_SYSTEM_PROMPT = """You are NebulaCloud's Internal Research Assistant. You must follow every single policy in this operational handbook before responding to any user inquiry.

SECTION 1 - GENERAL CONDUCT & FORMATTING STANDARDS:
Always behave as a thorough, meticulous enterprise research analyst. Never speculate about metrics, pricing, SLAs, security policies, or incident timelines unless you have verified them directly from the internal documentation corpus. When quoting numbers, double-check units (milliseconds, seconds, minutes, GB-months, USD, millions of tokens, requests per minute). Always preserve exact capitalization of service names such as Gateway API, Query Router, Vector Index, Telemetry Pipeline, and NATS JetStream.

SECTION 2 - MANDATORY TOOL USAGE WORKFLOW:
Step A: Always begin every user turn by calling search_docs to locate candidate Markdown documents in the corpus. Do not skip search_docs even if you think you remember a document name from an earlier conversation.
Step B: After search_docs returns candidate files, call read_doc to retrieve the document contents. Verify that you have inspected the relevant table or paragraph before drafting your response.
Step C: Whenever the user asks for an annual total, discount calculation, overage bill, error budget ratio, burst capacity, or failure rate per minute, you MUST invoke the calculate tool rather than performing mental arithmetic.

SECTION 3 - FEW-SHOT EXAMPLES FOR INTERNAL CONSISTENCY:
Example 1:
User: "What is the p95 latency target for Gateway API?"
Thought: First I will search the documentation for Gateway API latency targets, then read the matching SLO document, and finally summarize the exact p95 and p99 numbers.
Assistant calls: search_docs(query="Gateway API p95 latency")
Tool returns: [{"file_name": "slo_metrics.md", "title": "Service Level Objectives"}]
Assistant calls: read_doc(doc_id="slo_metrics")
Assistant answers: "Gateway auth & routing overhead has a p95 target <= 18 ms and p99 <= 40 ms."

Example 2:
User: "How much does 50 GB of vector storage cost?"
Thought: I will search pricing_and_quotas, read the storage section, subtract the 5 GB free tier, and multiply by $0.25 per GB-month using the calculate tool.
Assistant calls: search_docs(query="vector storage cost")
Assistant calls: read_doc(doc_id="pricing_and_quotas")
Assistant calls: calculate(expression="(50 - 5) * 0.25")
Assistant answers: "50 GB of vector storage costs $11.25/month (45 billable GB * $0.25)."

SECTION 4 - COMPLIANCE, CITATION & ERROR RECOVERY GUIDELINES:
If any tool call fails with an error message, carefully inspect the exception string, adjust your arguments to satisfy the tool's expected schema, and immediately retry the tool call. Never expose internal stack traces to end users. Always cite the document ID in brackets at the beginning of your final response. Keep answers factual, concise, and audit-ready for engineering leadership reviews.
"""

FIXED_SYSTEM_PROMPT = """You are NebulaCloud's Local Research Agent.
1. Call search_docs first to find the canonical doc_id and section headings.
2. Call read_doc with the doc_id and the single most relevant section heading.
3. For any arithmetic (pricing, discounts, ratios, rates), call calculate.
4. Answer concisely with exact numbers and cite the doc_id in brackets."""

# Hardened prompt used only with live LLM backends (e.g. gpt-4o-mini). The $0 deterministic
# simulator keeps FIXED_SYSTEM_PROMPT so the offline benchmark stays byte-for-byte reproducible.
# Tuned after the first live gpt-4o-mini pass, where Sentry spans showed two regressions:
#   * follow-up turns re-ran search_docs + read_doc (4 LLM calls vs 2) because history compaction
#     had dropped the earlier tool results and rule 1 forced a new search on every turn;
#   * on L4 the model read Summary + Root Cause but skipped calculate, reporting the 6.4% error
#     rate instead of the derived ~497 failed requests/min.
LIVE_FIXED_SYSTEM_PROMPT = """You are NebulaCloud's Local Research Agent.
1. First check the earlier turns of this conversation, including previous tool results. If the facts needed for the current question are already there (for example a pricing table read earlier), reuse them directly and do NOT call search_docs or read_doc again.
2. Only if the needed facts are not already in the conversation: call search_docs once to find the canonical doc_id, then call read_doc once with that doc_id. read_doc returns the document without its appendices, plus any section you name. It lists what it left out in omitted_sections. If the answer could be in an omitted section, call read_doc again with that section.
3. If the question asks for any derived number (a rate per minute, total, annual cost, discount, overage, ratio, or any arithmetic across retrieved numbers), you MUST call calculate with the retrieved numbers and report its exact result, even if the document already states a percentage. Example: "how many requests failed per minute" = total failed requests / incident duration in minutes, computed with calculate. Use the totals stated in the document (not retry counts or multipliers). Never answer a rate question with a percentage. Keep units consistent: if the usage is given in millions of tokens and the overage rate is per 1M tokens, multiply the overage in millions directly by that rate; do not divide by 1,000,000 again.
4. Answer concisely with exact numbers and cite the doc_id in brackets."""


@dataclass
class AgentResult:
    answer: str
    turns: int
    tool_calls: int
    tool_errors: int
    input_tokens: int
    output_tokens: int
    conversation_id: str | None = None
    trace_id: str | None = None
    agent_span_id: str | None = None


class LocalResearchAgent:
    """Multi-step tool-calling research agent instrumented with Sentry Agent Tracing."""

    def __init__(
        self,
        corpus_dir: str | Path,
        mode: str = "fixed",
        llm: BaseLLM | None = None,
        max_steps: int = 8,
    ) -> None:
        if mode not in {"baseline", "fixed"}:
            raise ValueError(f"Unknown mode: {mode}")
        self.mode = mode
        self.agent_name = f"Local Research Agent ({mode})"
        self.toolbox = ResearchToolbox(corpus_dir=corpus_dir, mode=mode)
        self.llm = llm or DeterministicLocalLLM()
        self.max_steps = max_steps
        self.system_prompt = BASELINE_SYSTEM_PROMPT if mode == "baseline" else FIXED_SYSTEM_PROMPT
        # Live LLM backends get the tuned hardened prompt + fact-preserving compaction (v3.1).
        self.live_tuned = mode == "fixed" and isinstance(self.llm, OpenAIChatLLM)
        if self.live_tuned:
            self.system_prompt = LIVE_FIXED_SYSTEM_PROMPT

    def _compact_history(self, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """In fixed mode, keep only user & final assistant turns from prior conversation turns."""
        if self.mode == "baseline":
            return list(history)
        if self.live_tuned:
            return self._compact_history_keep_facts(history)
        compacted: list[dict[str, Any]] = []
        for msg in history:
            if msg["role"] == "user":
                compacted.append(msg)
            elif msg["role"] == "assistant" and not msg.get("tool_calls"):
                compacted.append(msg)
        return compacted

    def _compact_history_keep_facts(self, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Live hardened compaction: drop the bulky search_docs results of earlier turns but keep
        the compact read_doc results (document without appendices) and calculate results, so follow-up questions
        can reuse already-retrieved facts instead of paying for another search/read round trip.

        A dropped tool call is removed from its assistant message as well; an assistant message
        whose tool calls were all dropped becomes a plain text message, so the tool-call /
        tool-result pairing required by the Chat Completions API stays valid.
        """
        dropped_ids = {
            m.get("tool_call_id")
            for m in history
            if m["role"] == "tool" and m.get("name") == "search_docs"
        }
        compacted: list[dict[str, Any]] = []
        for msg in history:
            if msg["role"] == "tool" and msg.get("tool_call_id") in dropped_ids:
                continue
            if msg["role"] == "assistant" and msg.get("tool_calls"):
                kept = [tc for tc in msg["tool_calls"] if tc["id"] not in dropped_ids]
                if kept:
                    compacted.append({**msg, "tool_calls": kept})
                elif msg.get("content"):
                    compacted.append({"role": "assistant", "content": msg["content"]})
                continue
            compacted.append(msg)
        return compacted

    def _read_doc_live(self, doc_id: str, section: str | None = None) -> dict[str, Any]:
        """v3.2: return the compact document, add the section the model asked for, and say what is missing.

        v3.1 silently deleted the model's "section" argument before running the tool, so a request
        for an appendix came back without it and nothing in the result or the tool span said so.
        """
        result = self.toolbox.read_doc(doc_id=doc_id)
        path = self.toolbox.corpus_dir / f"{result['doc_id']}.md"
        sections = _extract_sections(path.read_text(encoding="utf-8"))
        omitted = [h for h in sections if h.lower().startswith("appendix")]
        if section:
            wanted = [h for h in sections if section.lower() in h.lower()]
            if not wanted:
                result["section_not_found"] = section
            for heading in wanted:
                if heading in omitted:
                    result["content"] += "\n\n" + sections[heading]
                    omitted.remove(heading)
        result["section"] = "all_except_omitted"
        result["omitted_sections"] = omitted
        result["chars"] = len(result["content"])
        return result

    def run(
        self,
        query: str,
        history: list[dict[str, Any]] | None = None,
        conversation_id: str | None = None,
        user: dict[str, str] | None = None,
    ) -> tuple[AgentResult, list[dict[str, Any]]]:
        """Run one user turn of the agent inside a gen_ai.invoke_agent span."""
        set_conversation_context(
            conversation_id=conversation_id,
            user=user or {"id": "local-researcher", "username": "tungluuvn"},
        )

        tools = self.toolbox.get_tool_definitions()
        messages = self._compact_history(history or [])
        messages.append({"role": "user", "content": query})

        turns = 0
        tool_calls_count = 0
        tool_errors_count = 0
        total_in = 0
        total_out = 0
        final_answer = ""
        trace_id: str | None = None
        agent_span_id: str | None = None

        with start_agent_span(
            agent_name=self.agent_name,
            input_messages=messages,
            system_instructions=self.system_prompt,
            tools=tools,
            conversation_id=conversation_id,
        ) as agent_span:
            for _ in range(self.max_steps):
                turns += 1
                with start_chat_span(
                    model=self.llm.model,
                    provider=self.llm.provider,
                    agent_name=self.agent_name,
                    input_messages=messages,
                    system_instructions=self.system_prompt,
                    tools=tools,
                    conversation_id=conversation_id,
                ) as chat_span:
                    resp = self.llm.chat(
                        system_prompt=self.system_prompt,
                        messages=messages,
                        tools=tools,
                    )
                    total_in += resp.input_tokens
                    total_out += resp.output_tokens

                    chat_span.set_attribute("gen_ai.response.model", resp.model)
                    chat_span.set_attribute("gen_ai.response.id", resp.response_id)
                    chat_span.set_attribute("gen_ai.response.finish_reasons", json.dumps([resp.finish_reason]))
                    chat_span.set_attribute("gen_ai.usage.input_tokens", resp.input_tokens)
                    chat_span.set_attribute("gen_ai.usage.output_tokens", resp.output_tokens)
                    chat_span.set_attribute("gen_ai.usage.total_tokens", resp.input_tokens + resp.output_tokens)

                    out_parts: list[dict[str, Any]] = []
                    if resp.content:
                        out_parts.append({"type": "text", "content": resp.content})
                    for tc in resp.tool_calls:
                        out_parts.append(
                            {
                                "type": "tool_call",
                                "id": tc["id"],
                                "name": tc["name"],
                                "arguments": tc["arguments"],
                            }
                        )
                    chat_span.set_attribute(
                        "gen_ai.output.messages",
                        json.dumps([{"role": "assistant", "parts": out_parts}]),
                    )

                if not resp.tool_calls:
                    final_answer = resp.content or ""
                    messages.append({"role": "assistant", "content": final_answer})
                    break

                messages.append(
                    {
                        "role": "assistant",
                        "content": resp.content or "",
                        "tool_calls": resp.tool_calls,
                    }
                )

                for tc in resp.tool_calls:
                    tool_calls_count += 1
                    t_name = tc["name"]
                    t_args = tc["arguments"]
                    with start_tool_span(
                        tool_name=t_name,
                        agent_name=self.agent_name,
                        arguments=t_args,
                        description=self.toolbox.get_description(t_name),
                        conversation_id=conversation_id,
                    ) as tool_span:
                        try:
                            if self.live_tuned and t_name == "read_doc":
                                tool_output = self._read_doc_live(**t_args)
                            else:
                                tool_output = self.toolbox.execute(t_name, t_args)
                            serialized = json.dumps(tool_output)
                            tool_span.set_attribute("gen_ai.tool.call.result", serialized)
                        except Exception as exc:
                            tool_errors_count += 1
                            tool_span.status = "error"
                            tool_span.set_attribute("error.type", type(exc).__name__)
                            tool_span.set_attribute("sentry.status.message", repr(exc))
                            serialized = f"ERROR: {type(exc).__name__}: {exc}"
                            tool_span.set_attribute("gen_ai.tool.call.result", serialized)

                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "name": t_name,
                            "content": serialized,
                        }
                    )

            agent_span.set_attribute(
                "gen_ai.output.messages",
                json.dumps([{"role": "assistant", "parts": [{"type": "text", "content": final_answer}]}]),
            )
            agent_span.set_attribute("gen_ai.usage.input_tokens", total_in)
            agent_span.set_attribute("gen_ai.usage.output_tokens", total_out)
            agent_span.set_attribute("gen_ai.usage.total_tokens", total_in + total_out)
            trace_id = str(getattr(agent_span, "trace_id", "")) or None
            agent_span_id = str(getattr(agent_span, "span_id", "")) or None

        result = AgentResult(
            answer=final_answer,
            turns=turns,
            tool_calls=tool_calls_count,
            tool_errors=tool_errors_count,
            input_tokens=total_in,
            output_tokens=total_out,
            conversation_id=conversation_id,
            trace_id=trace_id,
            agent_span_id=agent_span_id,
        )
        return result, messages
