# Local Research Agent: Debugging with Sentry AI Agent Tracing

[![DEV.to article](https://img.shields.io/badge/DEV.to-Sentry%20Agent%20Tracing%20Challenge-8B7CF6)](https://dev.to/tungluuvn/debugging-a-local-research-agent-with-sentry-agent-tracing-eliminating-14-silent-tool-errors-and-4bbh)
![sentry-sdk](https://img.shields.io/badge/sentry--sdk-3.1.0-362D59)
![Cost](https://img.shields.io/badge/run%20cost-%240.00-3DD68C)

![Debugging a Local Research Agent with Sentry AI Agent Tracing](assets/cover.png)

**Article:** [Debugging a Local Research Agent with Sentry Agent Tracing: Eliminating 14 Silent Tool Errors and 75.4% Wasted Input Tokens](https://dev.to/tungluuvn/debugging-a-local-research-agent-with-sentry-agent-tracing-eliminating-14-silent-tool-errors-and-4bbh), a submission for the [Sentry Agent Tracing Challenge on DEV.to](https://dev.to/challenges/sentry-2026-12-02).

A zero-cost ($0) Python AI research agent instrumented with **Sentry Python SDK 3.x Agent Tracing** (`gen_ai.invoke_agent`, `gen_ai.chat`, `gen_ai.execute_tool`, and `sentry_sdk.ai.set_conversation_id`).

---

## The Problem

Tool-calling agents can look healthy from the outside while quietly burning tokens, latency, and money. This agent answers multi-step questions over a local Markdown corpus (`docs_corpus/`, 6 documents) with three tools: `search_docs`, `read_doc`, and `calculate`. In `baseline` mode it returns the correct answer to every benchmark question, because the model retries after each failed tool call. Those retries hide two real bugs:

1. **Silent tool-schema mismatches causing retry loops.** `search_docs` returned `file_name` with a `.md` suffix, while `read_doc` rejected `.md` suffixes (`FileNotFoundError`). `calculate` rejected `$`, `,`, and `%` formatting copied from Markdown tables (`ValueError`). Across 8 queries this produced **14 failed tool spans** and 14 extra LLM retry calls.
2. **Runaway multi-turn context growth.** A verbose system prompt (**901 tokens**, vs **105** after the fix, measured with the repo's `count_tokens`), full-document dumps including appendices, and raw tool outputs kept verbatim in history made `conv_pricing_01` grow from **12,450** to **41,907** tokens over 4 turns.

Without tracing, the only visible signal is the final answer. With Sentry's **Explore → Agents** view, the **Conversations** list, and each conversation's **Transcript** and **Timeline**, both bugs are visible in the span tree, and the fix can be proven with measured before/after numbers.

| | Baseline | Fixed |
| --- | --- | --- |
| Tool errors | 14 (`read_doc`: 8 `FileNotFoundError`, `calculate`: 6 `ValueError`) | 0 |
| Input tokens | 161,524 | 39,660 (**-75.4%**) |
| Mean latency per query | 461.67 ms | 159.65 ms (**-65.4%**) |

---

## Architecture and Trace Hierarchy

![Runtime architecture of the Local Research Agent and the Sentry AI Agent span hierarchy for baseline Turn 1](assets/architecture.png)

Each user turn opens one `gen_ai.invoke_agent` span. Inside it, every LLM request is a `gen_ai.chat` span and every tool execution is a `gen_ai.execute_tool` span, recorded as siblings so model time never includes tool time. Failed tools set `status="error"` and `error.type`. `sentry_sdk.ai.set_conversation_id()` groups the turns of one multi-turn session into a single Sentry conversation.

The tree on the right is drawn from the real captured spans of baseline Turn 1 in `results/baseline_traces.json`: `read_doc` fails on `doc_id="pricing_and_quotas.md"`, `calculate` fails on `expression="$299 * 12 * (1 - 15%)"`, and each failure is followed by a retry `chat` span.

---

## Measured Results (Baseline vs. Fixed)

![Baseline vs fixed benchmark: headline metrics, per-turn context growth in conv_pricing_01, and tokens per conversation](assets/benchmark_results.png)

Measured directly from captured `sentry-sdk 3.1.0` v2 span envelopes across **8 multi-turn queries in 3 conversations per mode** (`$0.00` run cost):

| Metric | Baseline | Fixed | Change |
| --- | ---: | ---: | ---: |
| Total Sentry spans | 90 | 62 | -31.1% |
| LLM calls (`gen_ai.chat`) | 45 | 31 | **-31.1%** (-14 calls) |
| Tool calls (`gen_ai.execute_tool`) | 37 | 23 | **-37.8%** (-14 calls) |
| Tool errors (`status="error"`) | 14 (`read_doc`: 8, `calculate`: 6) | **0** | **-100.0%** |
| Input tokens (`gen_ai.usage.input_tokens`) | 161,524 | 39,660 | **-75.4%** (-121,864) |
| Output tokens (`gen_ai.usage.output_tokens`) | 2,954 | 2,309 | -21.8% |
| Total tokens | 164,478 | 41,969 | **-74.5%** (-122,509) |
| Mean tokens per query | 20,559.8 | 5,246.1 | **-74.5%** |
| Total latency (8 queries) | 3,693.35 ms | 1,277.17 ms | **-65.4%** |
| Mean latency per query | 461.67 ms | 159.65 ms | **-65.4%** |

### Per-Query Breakdown

| # | Conversation | Baseline (LLM calls / tool errors / tokens / latency) | Fixed (LLM calls / tool errors / tokens / latency) |
| --- | --- | --- | --- |
| Q1 | `conv_pricing_01` | 6 / 2 / 12,450 / 320.95 ms | 4 / 0 / 4,782 / 155.19 ms |
| Q2 | `conv_pricing_01` | 6 / 2 / 22,247 / 498.57 ms | 4 / 0 / 5,587 / 169.61 ms |
| Q3 | `conv_pricing_01` | 6 / 2 / 32,172 / 681.13 ms | 4 / 0 / 6,460 / 186.41 ms |
| Q4 | `conv_pricing_01` | 6 / 2 / 41,907 / 855.88 ms | 4 / 0 / 6,919 / 190.20 ms |
| Q5 | `conv_reliability_02` | 5 / 1 / 9,569 / 252.69 ms | 4 / 0 / 4,606 / 149.82 ms |
| Q6 | `conv_reliability_02` | 6 / 2 / 20,733 / 467.38 ms | 4 / 0 / 5,310 / 160.51 ms |
| Q7 | `conv_security_limits_03` | 6 / 2 / 12,162 / 313.33 ms | 4 / 0 / 4,655 / 148.91 ms |
| Q8 | `conv_security_limits_03` | 4 / 1 / 13,238 / 303.42 ms | 3 / 0 / 3,650 / 116.52 ms |

### Tokens per Conversation

| Conversation | Baseline tokens / LLM calls / errors | Fixed tokens / LLM calls / errors |
| --- | --- | --- |
| `conv_pricing_01` | 108,776 / 24 / 8 | 23,748 / 16 / 0 |
| `conv_reliability_02` | 30,302 / 11 / 3 | 9,916 / 8 / 0 |
| `conv_security_limits_03` | 25,400 / 10 / 3 | 8,305 / 7 / 0 |

**Reproducibility note.** Token counts, LLM calls, tool calls, and tool errors are deterministic and reproduce exactly on every run of `python benchmark.py`. Latency uses the deterministic simulator's token-proportional delay (`0.008 s + input_tokens × 0.000018 s + output_tokens × 0.00012 s` per LLM call) plus real execution overhead, so latency varies by about 1 ms between runs. The latency values above come from the committed `results/benchmark_summary.json`.

---

## Sentry UI Screenshots (Live Traces on the Free Developer Plan)

All 8 queries were sent to Sentry in both `baseline` and `fixed` modes (16 agent runs in total). These screenshots were captured from the real Sentry UI.

**Sentry → Explore → Agents:** 16 Agent Runs and 60 Tool Calls (37 baseline + 23 fixed). The Conversations list compares each session: `conv_pricing_01_baseline` shows 24 LLM calls and 8 errors, while `conv_pricing_01_fixed` shows 16 LLM calls and 0 errors.

![Sentry Explore → Agents: 16 Agent Runs, 60 Tool Calls, and 6 conversations comparing baseline vs fixed](results/sentry_agents_conversations.png)

**Conversation Transcript — `conv_pricing_01_baseline`:** 24 LLM calls, 108K tokens, 8 errors. Each of the 4 turns shows *5 tool calls, 2 errors*.

![Sentry Conversation Transcript for conv_pricing_01_baseline: 24 LLM calls, 108K tokens, 8 errors](results/sentry_conversation_baseline.png)

**Timeline Waterfall — `conv_pricing_01_baseline`:** red error spans on `read_doc` (called with the `.md` suffix, e.g. `doc_id: "pricing_and_quotas.md"`) and on `calculate` (called with `$`/`%` symbols, e.g. `"$299 * 12 * (1 - 15%)"`). Turn 1 uses 12K tokens / 320 ms and Turn 2 uses 22K tokens / 498 ms; the first `chat` span on Turn 1 already carries 1.2K input tokens because of the verbose system prompt.

![Sentry Timeline Waterfall for conv_pricing_01_baseline with red error spans on read_doc and calculate](results/sentry_timeline_baseline.png)

**Timeline Waterfall — `conv_pricing_01_fixed`:** 16 LLM calls, 23K tokens, 0 errors, a 78.7% token reduction for this single conversation (108,776 → 23,748 total tokens). Clean spans: Turn 1 uses 4.7K tokens / 154 ms and Turn 2 uses 5.5K tokens / 169 ms; the first `chat` span on Turn 1 carries only 607 input tokens.

![Sentry Timeline Waterfall for conv_pricing_01_fixed: 16 LLM calls, 23K tokens, 0 errors](results/sentry_timeline_fixed.png)

**Benchmark comparison across all 8 queries:** total tokens 164,478 → 41,969, tool errors 14 → 0, mean latency 461.7 ms → 159.7 ms.

![Baseline vs Fixed comparison chart across all 8 queries](results/comparison_chart.png)

---

## Quick Start ($0, No API Keys Required)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 1. Run Unit Tests
```bash
pytest -v
```

### 2. Run the Reproducible Benchmark (Offline Local Capture)
```bash
python benchmark.py
```
This runs all 8 multi-turn queries in both `baseline` and `fixed` modes using Sentry's real span pipeline via `LocalCaptureTransport`, writing:
- `results/benchmark_summary.json`
- `results/baseline_traces.json` (real Sentry v2 span envelopes)
- `results/fixed_traces.json`
- `results/comparison_chart.png`

### 2b. Regenerate the Publication Visuals
```bash
python scripts/make_visuals.py   # needs Pillow (installed with matplotlib)
```
Reads `results/benchmark_summary.json` and the captured span envelopes, then writes `assets/cover.png`, `assets/architecture.png`, and `assets/benchmark_results.png`. Every number in those images is read from the benchmark output.

### 3. Send Live Traces to Your Free Sentry Dashboard
1. Create a free Developer account at [sentry.io](https://sentry.io) and create a Python project to get your **DSN**.
2. Copy `.env.example` to `.env` and set `SENTRY_DSN`:
   ```bash
   cp .env.example .env
   # Edit .env and paste your SENTRY_DSN=...
   ```
3. Send both baseline and fixed traces to Sentry:
   ```bash
   python benchmark.py --send-to-sentry
   ```
4. Open Sentry and inspect:
   - **Explore → Agents** (Agent Runs, Tool Calls, and the Conversations list; see errors drop from 14 to 0)
   - **Explore → Agents → Conversation → Timeline** (compare the baseline waterfall, with red error spans, against the clean fixed waterfall)
   - **Explore → Agents → Conversations** (open `conv_pricing_01_baseline` vs `conv_pricing_01_fixed` and switch between Transcript and Timeline)

### 4. Optional: Run Against a Live Open-Weight Model (Ollama)
```bash
ollama pull qwen2.5:7b
# In .env:
# LLM_BACKEND=openai_compat
# LLM_BASE_URL=http://localhost:11434/v1
# LLM_MODEL=qwen2.5:7b
python run_demo.py --mode both
```

---

---

## Project Structure

```text
.
├── assets/               # cover.png, architecture.png, benchmark_results.png (generated by scripts/make_visuals.py)
├── docs_corpus/          # 6 technical Markdown documents (architecture, pricing, SLOs, incident, security, rate limits)
├── scripts/
│   └── make_visuals.py   # Builds the PNG visuals from results/*.json (no hard-coded metrics)
├── src/
│   ├── tracing.py        # Sentry SDK 3.x manual GenAI spans + LocalCaptureTransport
│   ├── tools.py          # search_docs, read_doc, calculate (baseline buggy vs fixed)
│   ├── llm.py            # OpenAI-compatible client (Ollama/free APIs) + deterministic local simulator
│   └── agent.py          # Multi-turn LocalResearchAgent loop
├── tests/                # pytest suite verifying tools, agent loop, and Sentry span attributes
├── run_demo.py           # CLI demo for single/multi-turn runs
├── benchmark.py          # End-to-end benchmark + Sentry span aggregator + PNG chart generator
└── results/              # Benchmark JSON outputs, captured Sentry envelopes, comparison chart, Sentry UI screenshots
```

---

## Article

Read the full debugging walkthrough on DEV.to: [Debugging a Local Research Agent with Sentry Agent Tracing](https://dev.to/tungluuvn/debugging-a-local-research-agent-with-sentry-agent-tracing-eliminating-14-silent-tool-errors-and-4bbh).
