#!/usr/bin/env python3
"""Reproducible benchmark comparing baseline vs fixed LocalResearchAgent using real Sentry spans."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import sentry_sdk

from src.agent import LocalResearchAgent
from src.llm import DeterministicLocalLLM, build_llm
from src.tracing import init_tracing

REPO_ROOT = Path(__file__).resolve().parent
CORPUS_DIR = REPO_ROOT / "docs_corpus"
RESULTS_DIR = REPO_ROOT / "results"

# 8 realistic research queries grouped into 3 multi-turn Conversations
BENCHMARK_SESSIONS: list[tuple[str, list[str]]] = [
    (
        "conv_pricing_01",
        [
            "What is the annual cost of the Growth plan with the 15% annual prepaid discount?",
            "What is the annual cost of the Enterprise plan with the 15% annual prepaid discount?",
            "Calculate the total monthly cost on Starter if we use 50 million tokens (including overage).",
            "How much does 100 GB of vector storage cost per month?",
        ],
    ),
    (
        "conv_reliability_02",
        [
            "What is the error budget ratio between Fast Path Inference and Gateway API?",
            "What caused the November 2026 incident and how many requests failed per minute?",
        ],
    ),
    (
        "conv_security_limits_03",
        [
            "What is the maximum burst requests per minute on the Growth tier?",
            "How often do service-to-service mTLS certificates rotate and what is the max security bounty?",
        ],
    ),
]


def _attr_val(span: dict[str, Any], key: str, default: Any = None) -> Any:
    raw = span.get("attributes", {}).get(key)
    if isinstance(raw, dict) and "value" in raw:
        return raw["value"]
    return raw if raw is not None else default


def summarize_spans(spans: list[dict[str, Any]]) -> dict[str, Any]:
    agent_spans = [s for s in spans if _attr_val(s, "sentry.op") == "gen_ai.invoke_agent"]
    chat_spans = [s for s in spans if _attr_val(s, "sentry.op") == "gen_ai.chat"]
    tool_spans = [s for s in spans if _attr_val(s, "sentry.op") == "gen_ai.execute_tool"]

    failed_tools = [s for s in tool_spans if s.get("status") == "error"]
    errors_by_tool: dict[str, int] = {}
    for s in failed_tools:
        tname = str(_attr_val(s, "gen_ai.tool.name", "unknown"))
        errors_by_tool[tname] = errors_by_tool.get(tname, 0) + 1

    total_in = sum(int(_attr_val(s, "gen_ai.usage.input_tokens", 0)) for s in chat_spans)
    total_out = sum(int(_attr_val(s, "gen_ai.usage.output_tokens", 0)) for s in chat_spans)
    total_tokens = total_in + total_out

    agent_durations_ms = [
        round((float(s["end_timestamp"]) - float(s["start_timestamp"])) * 1000.0, 2)
        for s in agent_spans
        if "start_timestamp" in s and "end_timestamp" in s
    ]
    total_latency_ms = round(sum(agent_durations_ms), 2)
    mean_latency_ms = round(total_latency_ms / len(agent_durations_ms), 2) if agent_durations_ms else 0.0

    conversations = sorted(
        {str(_attr_val(s, "gen_ai.conversation.id")) for s in agent_spans if _attr_val(s, "gen_ai.conversation.id")}
    )

    return {
        "queries_run": len(agent_spans),
        "conversations": len(conversations),
        "conversation_ids": conversations,
        "total_spans": len(spans),
        "llm_calls": len(chat_spans),
        "tool_calls": len(tool_spans),
        "tool_errors": len(failed_tools),
        "tool_errors_by_name": errors_by_tool,
        "input_tokens": total_in,
        "output_tokens": total_out,
        "total_tokens": total_tokens,
        "mean_tokens_per_query": round(total_tokens / len(agent_spans), 1) if agent_spans else 0.0,
        "total_latency_ms": total_latency_ms,
        "mean_latency_ms": mean_latency_ms,
    }


def run_suite(mode: str, send_to_sentry: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    transport = init_tracing(force_local_capture=not send_to_sentry)
    llm = build_llm(simulate_latency=True) if send_to_sentry else DeterministicLocalLLM(simulate_latency=True)
    agent = LocalResearchAgent(corpus_dir=CORPUS_DIR, mode=mode, llm=llm)

    per_query: list[dict[str, Any]] = []
    for conv_base, questions in BENCHMARK_SESSIONS:
        conv_id = f"{conv_base}_{mode}"
        history: list[dict[str, Any]] = []
        for q in questions:
            t0 = time.perf_counter()
            res, history = agent.run(q, history=history, conversation_id=conv_id)
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            per_query.append(
                {
                    "conversation_id": conv_id,
                    "query": q,
                    "answer": res.answer,
                    "llm_calls": res.turns,
                    "tool_calls": res.tool_calls,
                    "tool_errors": res.tool_errors,
                    "input_tokens": res.input_tokens,
                    "output_tokens": res.output_tokens,
                    "total_tokens": res.input_tokens + res.output_tokens,
                    "wall_latency_ms": elapsed_ms,
                }
            )

    sentry_sdk.flush(timeout=5)
    envelopes = transport.envelopes if transport is not None else []
    spans = transport.get_spans() if transport is not None else []

    if spans:
        summary = summarize_spans(spans)
    else:
        # When streaming directly to Sentry without local transport, aggregate from agent results
        summary = {
            "queries_run": len(per_query),
            "conversations": len(BENCHMARK_SESSIONS),
            "llm_calls": sum(r["llm_calls"] for r in per_query),
            "tool_calls": sum(r["tool_calls"] for r in per_query),
            "tool_errors": sum(r["tool_errors"] for r in per_query),
            "input_tokens": sum(r["input_tokens"] for r in per_query),
            "output_tokens": sum(r["output_tokens"] for r in per_query),
            "total_tokens": sum(r["total_tokens"] for r in per_query),
            "mean_tokens_per_query": round(sum(r["total_tokens"] for r in per_query) / len(per_query), 1),
            "total_latency_ms": round(sum(r["wall_latency_ms"] for r in per_query), 2),
            "mean_latency_ms": round(sum(r["wall_latency_ms"] for r in per_query) / len(per_query), 2),
        }

    return summary, per_query, envelopes


def pct_reduction(before: float, after: float) -> float:
    if before == 0:
        return 0.0
    return round(((before - after) / before) * 100.0, 1)


def generate_chart(baseline: dict[str, Any], fixed: dict[str, Any], out_path: Path) -> None:
    plt.style.use("seaborn-v0_8-whitegrid")
    fig, axes = plt.subplots(1, 3, figsize=(13.5, 4.4), dpi=150)
    fig.suptitle(
        "Sentry Agent Tracing Benchmark: Baseline vs Fixed (8 Multi-Turn Queries)",
        fontsize=13,
        fontweight="bold",
        y=0.98,
    )

    colors = ["#D9534F", "#2E8B57"]
    labels = ["Baseline", "Fixed"]

    # Panel 1: Token Usage
    ax1 = axes[0]
    in_vals = [baseline["input_tokens"], fixed["input_tokens"]]
    out_vals = [baseline["output_tokens"], fixed["output_tokens"]]
    x = [0, 1]
    ax1.bar(x, in_vals, width=0.5, label="Input Tokens", color=["#E06666", "#3CB371"])
    ax1.bar(x, out_vals, width=0.5, bottom=in_vals, label="Output Tokens", color=["#990000", "#1E6B45"])
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontweight="bold")
    ax1.set_title("Total Tokens (Input + Output)")
    ax1.set_ylabel("Tokens")
    ax1.legend(loc="upper right", fontsize=8)
    for i, (iv, ov) in enumerate(zip(in_vals, out_vals)):
        tot = iv + ov
        ax1.text(i, tot + max(in_vals) * 0.02, f"{tot:,}", ha="center", va="bottom", fontweight="bold", fontsize=9)

    # Panel 2: LLM Calls, Tool Calls & Tool Errors
    ax2 = axes[1]
    metrics = ["LLM Calls", "Tool Calls", "Tool Errors"]
    b_counts = [baseline["llm_calls"], baseline["tool_calls"], baseline["tool_errors"]]
    f_counts = [fixed["llm_calls"], fixed["tool_calls"], fixed["tool_errors"]]
    idx = [0, 1, 2]
    width = 0.34
    bars_b = ax2.bar([i - width / 2 for i in idx], b_counts, width=width, label="Baseline", color=colors[0])
    bars_f = ax2.bar([i + width / 2 for i in idx], f_counts, width=width, label="Fixed", color=colors[1])
    ax2.set_xticks(idx)
    ax2.set_xticklabels(metrics, fontweight="bold")
    ax2.set_title("Execution Steps & Tool Errors")
    ax2.set_ylabel("Count")
    ax2.legend(loc="upper right", fontsize=8)
    for bar in list(bars_b) + list(bars_f):
        h = bar.get_height()
        ax2.text(bar.get_x() + bar.get_width() / 2, h + 0.6, f"{int(h)}", ha="center", va="bottom", fontsize=9, fontweight="bold")

    # Panel 3: Mean Latency per Query
    ax3 = axes[2]
    lat_vals = [baseline["mean_latency_ms"], fixed["mean_latency_ms"]]
    bars_l = ax3.bar(x, lat_vals, width=0.5, color=colors)
    ax3.set_xticks(x)
    ax3.set_xticklabels(labels, fontweight="bold")
    ax3.set_title("Mean Latency per Query (ms)")
    ax3.set_ylabel("Milliseconds")
    for bar in bars_l:
        h = bar.get_height()
        ax3.text(bar.get_x() + bar.get_width() / 2, h + max(lat_vals) * 0.02, f"{h:.1f} ms", ha="center", va="bottom", fontsize=9, fontweight="bold")

    plt.tight_layout(rect=[0, 0, 1, 0.93])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path)
    plt.close(fig)


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Benchmark baseline vs fixed LocalResearchAgent")
    parser.add_argument("--send-to-sentry", action="store_true", help="Send traces to live SENTRY_DSN instead of local capture")
    args = parser.parse_args()

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    b_summary, b_queries, b_envelopes = run_suite("baseline", send_to_sentry=args.send_to_sentry)
    f_summary, f_queries, f_envelopes = run_suite("fixed", send_to_sentry=args.send_to_sentry)

    deltas = {
        "input_tokens_saved": b_summary["input_tokens"] - f_summary["input_tokens"],
        "input_tokens_reduction_pct": pct_reduction(b_summary["input_tokens"], f_summary["input_tokens"]),
        "total_tokens_saved": b_summary["total_tokens"] - f_summary["total_tokens"],
        "total_tokens_reduction_pct": pct_reduction(b_summary["total_tokens"], f_summary["total_tokens"]),
        "llm_calls_saved": b_summary["llm_calls"] - f_summary["llm_calls"],
        "llm_calls_reduction_pct": pct_reduction(b_summary["llm_calls"], f_summary["llm_calls"]),
        "tool_calls_saved": b_summary["tool_calls"] - f_summary["tool_calls"],
        "tool_errors_eliminated": b_summary["tool_errors"] - f_summary["tool_errors"],
        "tool_errors_reduction_pct": pct_reduction(b_summary["tool_errors"], f_summary["tool_errors"]),
        "mean_latency_reduction_pct": pct_reduction(b_summary["mean_latency_ms"], f_summary["mean_latency_ms"]),
    }

    report = {
        "model": "qwen2.5:7b-local-sim",
        "cost_usd": 0.0,
        "baseline": b_summary,
        "fixed": f_summary,
        "improvements": deltas,
        "per_query_baseline": b_queries,
        "per_query_fixed": f_queries,
    }

    (RESULTS_DIR / "benchmark_summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    if b_envelopes:
        (RESULTS_DIR / "baseline_traces.json").write_text(json.dumps(b_envelopes, indent=2), encoding="utf-8")
    if f_envelopes:
        (RESULTS_DIR / "fixed_traces.json").write_text(json.dumps(f_envelopes, indent=2), encoding="utf-8")

    generate_chart(b_summary, f_summary, RESULTS_DIR / "comparison_chart.png")

    print("=== BENCHMARK SUMMARY ===")
    print(json.dumps({"baseline": b_summary, "fixed": f_summary, "improvements": deltas}, indent=2))


if __name__ == "__main__":
    main()
