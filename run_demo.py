#!/usr/bin/env python3
"""Run a quick interactive or scripted demo of LocalResearchAgent with Sentry Agent Tracing."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from dotenv import load_dotenv
import sentry_sdk

from src.agent import LocalResearchAgent
from src.llm import build_llm
from src.tracing import init_tracing

REPO_ROOT = Path(__file__).resolve().parent
CORPUS_DIR = REPO_ROOT / "docs_corpus"

DEMO_CONVERSATION = [
    "What is the annual cost of the Growth plan with the 15% annual prepaid discount?",
    "How much would 100 GB of vector storage cost per month?",
    "What caused the November 2026 incident and how many requests failed per minute?",
]


def run_mode(mode: str, conversation_prefix: str) -> None:
    llm = build_llm(simulate_latency=True)
    agent = LocalResearchAgent(corpus_dir=CORPUS_DIR, mode=mode, llm=llm)
    conv_id = f"{conversation_prefix}_{mode}"
    history: list[dict] = []

    print(f"\n=== Running Local Research Agent [{mode.upper()}] (conversation_id={conv_id}) ===")
    for idx, question in enumerate(DEMO_CONVERSATION, start=1):
        res, history = agent.run(question, history=history, conversation_id=conv_id)
        print(f"\n[Turn {idx}] Q: {question}")
        print(f"  A: {res.answer}")
        print(
            f"  Stats: llm_calls={res.turns}, tool_calls={res.tool_calls}, "
            f"tool_errors={res.tool_errors}, in_tokens={res.input_tokens}, out_tokens={res.output_tokens}"
        )


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Run Local Research Agent with Sentry Agent Tracing")
    parser.add_argument("--mode", choices=["baseline", "fixed", "both"], default="both")
    parser.add_argument("--conversation-id", default="conv_demo_research")
    parser.add_argument("--save-local-traces", default="", help="Optional path to save local capture JSON")
    args = parser.parse_args()

    transport = init_tracing()
    if transport is None:
        print("Sentry tracing active: sending live traces to SENTRY_DSN.")
    else:
        print("SENTRY_DSN not set: capturing real Sentry SDK v2 span envelopes locally ($0 offline mode).")

    if args.mode in {"baseline", "both"}:
        run_mode("baseline", args.conversation_id)
    if args.mode in {"fixed", "both"}:
        run_mode("fixed", args.conversation_id)

    sentry_sdk.flush(timeout=5)

    if transport is not None and args.save_local_traces:
        out_path = Path(args.save_local_traces)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(transport.envelopes, indent=2), encoding="utf-8")
        print(f"\nSaved {len(transport.get_spans())} captured spans to {out_path}")


if __name__ == "__main__":
    main()
