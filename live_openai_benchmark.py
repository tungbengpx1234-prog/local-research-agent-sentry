#!/usr/bin/env python3
"""Live OpenAI validation: run the same baseline-vs-hardened comparison against a real LLM (gpt-4o-mini).

This is the optional *Live OpenAI Validation Mode*. The default `python benchmark.py` stays $0,
offline and deterministic. This script needs `OPENAI_API_KEY` (read from the environment, never
printed or written) and `pip install -r requirements-live.txt`.

Every number written to results/live_openai_benchmark.json comes from:
  * token usage returned by the OpenAI API (`usage.prompt_tokens` / `usage.completion_tokens`),
  * wall-clock timing around each agent turn,
  * the real Sentry SDK v2 span envelopes captured by LocalCaptureTransport (tool errors, trace IDs).

Usage:
    python live_openai_benchmark.py                 # local Sentry capture (no DSN needed)
    python live_openai_benchmark.py --send-to-sentry # also forwards the same envelopes to SENTRY_DSN
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
import sentry_sdk

from src.agent import LocalResearchAgent
from src.llm import OpenAIChatLLM
from src.tracing import LocalCaptureTransport, init_tracing

REPO_ROOT = Path(__file__).resolve().parent
CORPUS_DIR = REPO_ROOT / "docs_corpus"
RESULTS_DIR = REPO_ROOT / "results"

# gpt-4o-mini Standard tier list price, USD per 1M tokens (https://developers.openai.com/api/docs/pricing)
PRICE_INPUT_PER_M = 0.15
PRICE_CACHED_INPUT_PER_M = 0.075
PRICE_OUTPUT_PER_M = 0.60
PRICE_SOURCE = "https://developers.openai.com/api/docs/pricing (gpt-4o-mini, Standard tier)"

# 5 representative research queries in 3 multi-turn conversations.
# "checks": regexes (case-insensitive, commas ignored) that a correct answer must match.
LIVE_SESSIONS: list[tuple[str, list[dict[str, Any]]]] = [
    (
        "conv_live_pricing_01",
        [
            {
                "id": "L1",
                "scenario": "multi-step tool use + retry trap (read_doc .md suffix, calculate $ / %)",
                "query": "What is the annual cost of the Growth plan with the 15% annual prepaid discount?",
                "expected": "$3,049.80 = 299 * 12 * 0.85",
                "checks": [r"3,?049\.8"],
            },
            {
                "id": "L2",
                "scenario": "multi-turn follow-up (history replay / context growth)",
                "query": "And what is the annual cost of the Enterprise plan with the same 15% annual prepaid discount?",
                "expected": "$15,289.80 = 1,499 * 12 * 0.85",
                "checks": [r"15,?289\.8"],
            },
            {
                "id": "L3",
                "scenario": "oversized tool payload (full document + appendix) + overage arithmetic",
                "query": "Calculate the total monthly cost on Starter if we use 50 million tokens (including overage).",
                "expected": "$94.00 = 49 + (50 - 25) * 1.80",
                "checks": [r"\b94(\.0+)?\b"],
            },
        ],
    ),
    (
        "conv_live_reliability_02",
        [
            {
                "id": "L4",
                "scenario": "multi-step reasoning + rate calculation from an incident report",
                "query": "What caused the November 2026 incident and how many requests failed per minute?",
                "expected": "schema mismatch (shard_id string vs integer) + retry storm; ~497.3 failed requests/min (18,400 / 37)",
                "checks": [r"shard_id", r"497(\.\d+)?"],
            },
        ],
    ),
    (
        "conv_live_security_03",
        [
            {
                "id": "L5",
                "scenario": "two-fact lookup across one security document",
                "query": "How often do service-to-service mTLS certificates rotate and what is the max security bounty?",
                "expected": "every 24 hours; up to $15,000",
                "checks": [r"24[ -]?(hours|hrs|h)\b", r"15,?000"],
            },
        ],
    ),
]


class TeeCaptureTransport(LocalCaptureTransport):
    """Keeps the local copy of every Sentry envelope AND forwards it to the real Sentry transport."""

    def __init__(self, options: dict[str, Any]) -> None:
        super().__init__(options)
        from sentry_sdk.transport import HttpTransport

        self._upstream = HttpTransport(options)

    def capture_envelope(self, envelope: Any) -> None:
        super().capture_envelope(envelope)
        self._upstream.capture_envelope(envelope)

    def flush(self, timeout: float, callback: Any = None) -> None:
        super().flush(timeout, callback)
        self._upstream.flush(timeout, callback)

    def kill(self) -> None:
        super().kill()
        self._upstream.kill()


def init_live_tracing(send_to_sentry: bool) -> tuple[LocalCaptureTransport, bool]:
    """Local capture always; optionally tee to SENTRY_DSN. Returns (transport, sent_to_sentry)."""
    dsn = os.getenv("SENTRY_DSN", "").strip()
    if send_to_sentry and dsn:
        holder: dict[str, TeeCaptureTransport] = {}

        # sentry-sdk only accepts a Transport instance or a Transport subclass here (a plain
        # factory function is ignored and the SDK falls back to local-only behaviour), so pass
        # a subclass and keep the instance it creates.
        class _Tee(TeeCaptureTransport):
            def __init__(self, options: dict[str, Any]) -> None:
                super().__init__(options)
                holder["t"] = self

        sentry_sdk.init(
            dsn=dsn,
            transport=_Tee,
            default_integrations=False,
            environment=os.getenv("SENTRY_ENVIRONMENT", "live-openai-validation"),
            traces_sample_rate=1.0,
        )
        return holder["t"], True

    transport = LocalCaptureTransport()
    sentry_sdk.init(
        dsn="https://local-capture@example.ingest.sentry.io/0",
        transport=transport,
        environment="live-openai-validation",
        traces_sample_rate=1.0,
        # Manual GenAI spans only: the auto OpenAI integration would add a second gen_ai.chat
        # span per request (and http.client spans), double counting LLM calls in the trace tree.
        default_integrations=False,
    )
    return transport, False


def _attr(span: dict[str, Any], key: str, default: Any = None) -> Any:
    raw = span.get("attributes", {}).get(key)
    if isinstance(raw, dict) and "value" in raw:
        return raw["value"]
    return raw if raw is not None else default


def answer_is_correct(answer: str, checks: list[str]) -> bool:
    normalized = answer.replace(",", "")
    return all(re.search(c.replace(",?", ""), normalized, flags=re.IGNORECASE) for c in checks)


def cost_usd(input_tokens: int, cached_tokens: int, output_tokens: int) -> float:
    uncached = max(0, input_tokens - cached_tokens)
    return (
        uncached * PRICE_INPUT_PER_M
        + cached_tokens * PRICE_CACHED_INPUT_PER_M
        + output_tokens * PRICE_OUTPUT_PER_M
    ) / 1_000_000


def run_mode(mode: str, model: str, max_output_tokens: int, transport: LocalCaptureTransport) -> dict[str, Any]:
    llm = OpenAIChatLLM(model=model, max_output_tokens=max_output_tokens, temperature=0.0)
    agent = LocalResearchAgent(corpus_dir=CORPUS_DIR, mode=mode, llm=llm, max_steps=8)
    transport.clear()

    per_query: list[dict[str, Any]] = []
    for conv_base, turns in LIVE_SESSIONS:
        conv_id = f"{conv_base}_{mode}"
        history: list[dict[str, Any]] = []
        for turn in turns:
            calls_before = len(llm.call_log)
            t0 = time.perf_counter()
            res, history = agent.run(turn["query"], history=history, conversation_id=conv_id)
            wall_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            calls = llm.call_log[calls_before:]
            cached = sum(c["cached_input_tokens"] for c in calls)
            per_query.append(
                {
                    "id": turn["id"],
                    "conversation_id": conv_id,
                    "scenario": turn["scenario"],
                    "query": turn["query"],
                    "expected": turn["expected"],
                    "answer": res.answer,
                    "answer_correct": answer_is_correct(res.answer, turn["checks"]),
                    "llm_calls": res.turns,
                    "tool_calls": res.tool_calls,
                    "tool_errors": res.tool_errors,
                    "input_tokens": res.input_tokens,
                    "cached_input_tokens": cached,
                    "output_tokens": res.output_tokens,
                    "total_tokens": res.input_tokens + res.output_tokens,
                    "wall_latency_ms": wall_ms,
                    "openai_api_latency_ms": round(sum(c["api_latency_ms"] for c in calls), 2),
                    "estimated_cost_usd": round(cost_usd(res.input_tokens, cached, res.output_tokens), 6),
                    "sentry_trace_id": res.trace_id,
                    "sentry_agent_span_id": res.agent_span_id,
                    "openai_response_ids": [c["response_id"] for c in calls],
                    "finish_reasons": [c["finish_reason"] for c in calls],
                }
            )

    sentry_sdk.flush(timeout=10)
    spans = transport.get_spans()
    tool_spans = [s for s in spans if _attr(s, "sentry.op") == "gen_ai.execute_tool"]
    chat_spans = [s for s in spans if _attr(s, "sentry.op") == "gen_ai.chat"]
    agent_spans = [s for s in spans if _attr(s, "sentry.op") == "gen_ai.invoke_agent"]
    failed = [s for s in tool_spans if s.get("status") == "error"]
    read_doc_chars = [
        len(str(_attr(s, "gen_ai.tool.call.result", "")))
        for s in tool_spans
        if _attr(s, "gen_ai.tool.name") == "read_doc" and s.get("status") != "error"
    ]
    errors_by_tool: dict[str, int] = {}
    error_types: dict[str, int] = {}
    for s in failed:
        name = str(_attr(s, "gen_ai.tool.name", "unknown"))
        errors_by_tool[name] = errors_by_tool.get(name, 0) + 1
        et = str(_attr(s, "error.type", "unknown"))
        error_types[et] = error_types.get(et, 0) + 1

    n = len(per_query)
    total_in = sum(q["input_tokens"] for q in per_query)
    total_cached = sum(q["cached_input_tokens"] for q in per_query)
    total_out = sum(q["output_tokens"] for q in per_query)
    total_cost = cost_usd(total_in, total_cached, total_out)
    total_latency = sum(q["wall_latency_ms"] for q in per_query)

    summary = {
        "queries_run": n,
        "conversations": len(LIVE_SESSIONS),
        "answers_correct": sum(1 for q in per_query if q["answer_correct"]),
        "sentry_spans_captured": len(spans),
        "agent_spans": len(agent_spans),
        "llm_calls": sum(q["llm_calls"] for q in per_query),
        "chat_spans_captured": len(chat_spans),
        "tool_calls": sum(q["tool_calls"] for q in per_query),
        "tool_spans_captured": len(tool_spans),
        "tool_errors": sum(q["tool_errors"] for q in per_query),
        "tool_error_spans_captured": len(failed),
        "tool_errors_by_name": errors_by_tool,
        "tool_error_types": error_types,
        "read_doc_calls": len(read_doc_chars),
        "read_doc_result_chars_total": sum(read_doc_chars),
        "read_doc_result_chars_mean": round(sum(read_doc_chars) / len(read_doc_chars), 1) if read_doc_chars else 0.0,
        "input_tokens": total_in,
        "cached_input_tokens": total_cached,
        "output_tokens": total_out,
        "total_tokens": total_in + total_out,
        "mean_tokens_per_query": round((total_in + total_out) / n, 1) if n else 0.0,
        "total_latency_ms": round(total_latency, 2),
        "mean_latency_ms": round(total_latency / n, 2) if n else 0.0,
        "estimated_cost_usd": round(total_cost, 6),
        "estimated_cost_per_1000_queries_usd": round(total_cost / n * 1000, 4) if n else 0.0,
        "response_models": sorted({c["response_model"] for c in llm.call_log}),
        "sentry_trace_ids": sorted({q["sentry_trace_id"] for q in per_query if q["sentry_trace_id"]}),
        "sentry_agent_span_ids": [q["sentry_agent_span_id"] for q in per_query],
    }
    return {"summary": summary, "per_query": per_query, "envelopes": list(transport.envelopes)}


REPEAT_KEYS = (
    "answers_correct", "llm_calls", "tool_calls", "tool_errors", "input_tokens", "cached_input_tokens",
    "output_tokens", "total_tokens", "read_doc_result_chars_total", "mean_latency_ms",
    "estimated_cost_usd", "estimated_cost_per_1000_queries_usd", "sentry_trace_ids", "sentry_agent_span_ids",
)


def pct_change(before: float, after: float) -> float:
    if before == 0:
        return 0.0
    return round(((after - before) / before) * 100.0, 1)


def _redact_public_key(envelopes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """When traces are forwarded to SENTRY_DSN, envelope trace headers carry the DSN public key.
    Replace it before writing local trace files so no DSN component is ever committed."""
    cleaned = json.loads(json.dumps(envelopes))
    for env in cleaned:
        trace = env.get("headers", {}).get("trace")
        if isinstance(trace, dict) and "public_key" in trace:
            trace["public_key"] = "<redacted>"
    return cleaned


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Live gpt-4o-mini validation of baseline vs hardened agent")
    parser.add_argument("--model", default=os.getenv("OPENAI_MODEL", "gpt-4o-mini"))
    parser.add_argument("--max-output-tokens", type=int, default=400)
    parser.add_argument("--send-to-sentry", action="store_true", help="Also forward traces to SENTRY_DSN")
    parser.add_argument("--out", default=str(RESULTS_DIR / "live_openai_benchmark.json"))
    parser.add_argument("--repeats", type=int, default=1, help="Repeat the full baseline+hardened suite N times")
    args = parser.parse_args()

    if not os.getenv("OPENAI_API_KEY", "").strip():
        raise SystemExit("OPENAI_API_KEY is not set. Live mode needs it; the $0 mode is: python benchmark.py")

    import openai

    transport, sent = init_live_tracing(args.send_to_sentry)
    print(f"Live OpenAI validation: model={args.model}, max_output_tokens={args.max_output_tokens}, "
          f"traces={'local capture + SENTRY_DSN' if sent else 'local capture only'}")

    all_runs: list[dict[str, Any]] = []
    for rep in range(1, max(1, args.repeats) + 1):
        results: dict[str, Any] = {}
        # Alternate which mode runs first so neither mode systematically gets a warm connection.
        order = ("baseline", "fixed") if rep % 2 == 1 else ("fixed", "baseline")
        for mode in order:
            results[mode] = run_mode(mode, args.model, args.max_output_tokens, transport)
            s = results[mode]["summary"]
            print(f"[repeat {rep}][{mode}] " + json.dumps({k: s[k] for k in (
                "answers_correct", "llm_calls", "tool_calls", "tool_errors", "input_tokens",
                "output_tokens", "total_tokens", "mean_latency_ms", "estimated_cost_usd")}))
        all_runs.append(results)
    results = all_runs[0]

    b, f = results["baseline"]["summary"], results["fixed"]["summary"]
    comparison = {
        "input_tokens_change_pct": pct_change(b["input_tokens"], f["input_tokens"]),
        "total_tokens_change_pct": pct_change(b["total_tokens"], f["total_tokens"]),
        "llm_calls_change_pct": pct_change(b["llm_calls"], f["llm_calls"]),
        "tool_calls_change_pct": pct_change(b["tool_calls"], f["tool_calls"]),
        "tool_errors_baseline": b["tool_errors"],
        "tool_errors_fixed": f["tool_errors"],
        "mean_latency_change_pct": pct_change(b["mean_latency_ms"], f["mean_latency_ms"]),
        "estimated_cost_change_pct": pct_change(b["estimated_cost_usd"], f["estimated_cost_usd"]),
    }

    repeats_summary = []
    for i, run in enumerate(all_runs, start=1):
        rb, rf = run["baseline"]["summary"], run["fixed"]["summary"]
        repeats_summary.append({
            "repeat": i,
            "baseline": {k: rb[k] for k in REPEAT_KEYS},
            "fixed": {k: rf[k] for k in REPEAT_KEYS},
        })
    across = {}
    for mode in ("baseline", "fixed"):
        across[mode] = {}
        for k in ("input_tokens", "total_tokens", "llm_calls", "tool_errors", "answers_correct",
                  "mean_latency_ms", "estimated_cost_usd", "estimated_cost_per_1000_queries_usd"):
            vals = [r[mode][k] for r in repeats_summary]
            across[mode][k] = {"values": vals, "min": min(vals), "max": max(vals),
                               "mean": round(sum(vals) / len(vals), 4)}
    spent = sum(r[m]["estimated_cost_usd"] for r in repeats_summary for m in ("baseline", "fixed"))

    report = {
        "mode": "live_openai_validation",
        "run_started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model_requested": args.model,
        "temperature": 0.0,
        "max_output_tokens": args.max_output_tokens,
        "sdk_versions": {"openai": openai.__version__, "sentry_sdk": sentry_sdk.VERSION, "python": platform.python_version()},
        "token_source": "OpenAI API usage.prompt_tokens / usage.completion_tokens (billed tokens)",
        "pricing": {
            "input_usd_per_1m": PRICE_INPUT_PER_M,
            "cached_input_usd_per_1m": PRICE_CACHED_INPUT_PER_M,
            "output_usd_per_1m": PRICE_OUTPUT_PER_M,
            "source": PRICE_SOURCE,
        },
        "sentry": {
            "sent_to_sentry": sent,
            "capture": "LocalCaptureTransport (real sentry-sdk v2 span envelopes)" + (" + forwarded to SENTRY_DSN" if sent else ""),
        },
        "baseline": b,
        "fixed": f,
        "comparison": comparison,
        "per_query_baseline": results["baseline"]["per_query"],
        "per_query_fixed": results["fixed"]["per_query"],
        "repeats": len(all_runs),
        "detailed_repeat": 1,
        "repeat_summaries": repeats_summary,
        "across_repeats": across,
        "estimated_cost_all_repeats_usd": round(spent, 6),
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    for i, run in enumerate(all_runs, start=1):
        suffix = "" if i == 1 else f"_repeat{i}"
        for mode in ("baseline", "fixed"):
            (RESULTS_DIR / f"live_openai_{mode}_traces{suffix}.json").write_text(
                json.dumps(_redact_public_key(run[mode]["envelopes"]), indent=2), encoding="utf-8")

    print("=== LIVE OPENAI COMPARISON ===")
    print(json.dumps(comparison, indent=2))
    print(json.dumps(across, indent=2))
    print(f"Estimated OpenAI cost for this invocation (all repeats): ${spent:.6f}")
    print(f"Saved {out}")


if __name__ == "__main__":
    main()
