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

## Quick Start: $0 Deterministic Mode (No API Keys Required)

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

## Live OpenAI Validation Mode (`gpt-4o-mini`)

The same baseline-vs-hardened comparison, run against a **real OpenAI model** with real tool calling (`openai` Python SDK, Chat Completions API). This mode is optional: it needs `OPENAI_API_KEY`, and the default `$0 Deterministic Mode` above is unchanged.

![Live gpt-4o-mini validation: headline metrics, input tokens per query, and stability across 3 repeats](assets/live_openai_validation.png)

**Setup and run**

```bash
pip install -r requirements-live.txt      # adds the official openai SDK
export OPENAI_API_KEY=...                 # read from the environment, never logged or committed
python live_openai_benchmark.py --repeats 3
python scripts/make_live_visual.py        # rebuilds assets/live_openai_validation.png from the JSON
```

To also forward the live traces to Sentry, put `SENTRY_DSN` in `.env` and add `--send-to-sentry`. The script always keeps a local copy of the real `sentry-sdk` span envelopes.

**What is measured.** 5 research queries in 3 multi-turn conversations, `temperature=0`, `max_tokens=400`. Tokens are the **billed** counts returned by the API (`usage.prompt_tokens` / `usage.completion_tokens`). Cost uses the gpt-4o-mini Standard list price ($0.15 / 1M input, $0.075 / 1M cached input, $0.60 / 1M output). Latency is wall-clock time per agent turn, network included. The committed run (`results/live_openai_benchmark.json`, 2026-12-20T13:20:33 UTC) used `gpt-4o-mini-2024-07-18` and cost about $0.0132 for all 3 repeats.

| Metric (repeat 1) | Baseline | Hardened | Change |
| --- | ---: | ---: | ---: |
| Correct answers (of 5) | 5 | 4 | 5 → 4 |
| LLM calls (`gen_ai.chat`) | 15 | 18 | +20.0% |
| Tool calls (`gen_ai.execute_tool`) | 15 | 15 | 0.0% |
| Tool errors (`status="error"`) | 0 | 0 | 0 → 0 |
| Input tokens (API `usage.prompt_tokens`) | 18,897 | 9,938 | -47.4% |
| of which cached input tokens | 9,856 | 0 | 9,856 → 0 |
| Output tokens | 702 | 632 | -10.0% |
| Total tokens | 19,599 | 10,570 | -46.1% |
| `read_doc` payload returned (chars) | 6,795 | 3,060 | -55.0% |
| Mean latency per query (wall clock) | 4,080.41 ms | 4,696.97 ms | +15.1% |
| Estimated cost per 1,000 queries | $0.5033 | $0.3740 | -25.7% |

| Metric (mean of 3 repeats, min–max) | Baseline | Hardened | Change of means |
| --- | ---: | ---: | ---: |
| Input tokens | 18,903 (18,850–18,961) | 10,202 (9,938–10,729) | -46.0% |
| Total tokens | 19,587 (19,510–19,653) | 10,837 (10,566–11,375) | -44.7% |
| LLM calls | 15 | 18 (18–19) | +22.2% |
| Tool errors | 0 | 0 | 0 → 0 |
| Correct answers (of 5) | 5.00 | 4.33 (4.00–5.00) | 5 → 4.33 |
| Mean latency per query (ms) | 4,015 (3,749–4,216) | 4,763 (4,697–4,803) | +18.6% |
| Estimated cost per 1,000 queries | $0.496 ($0.471–$0.514) | $0.382 ($0.373–$0.399) | -23.0% |

### Per-Query Detail (Repeat 1)

| # | Scenario | Baseline (LLM calls / input tokens / correct) | Hardened (LLM calls / input tokens / correct) | Hardened agent span ID |
| --- | --- | --- | --- | --- |
| L1 | multi-step tool use + retry trap (read_doc .md suffix, calculate $ / %) | 4 / 4,166 / yes | 4 / 2,071 / yes | `b58983b601697ebd` |
| L2 | multi-turn follow-up (history replay / context growth) | 2 / 2,948 / yes | 4 / 2,302 / yes | `a2b2677975e11302` |
| L3 | oversized tool payload (full document + appendix) + overage arithmetic | 2 / 3,371 / yes | 4 / 2,668 / yes | `90e7c53e4ddbc5a6` |
| L4 | multi-step reasoning + rate calculation from an incident report | 4 / 5,016 / yes | 3 / 1,465 / no | `930ab7afb3072fb0` |
| L5 | two-fact lookup across one security document | 3 / 3,396 / yes | 3 / 1,432 / yes | `822acc0cf3f0b681` |

### What the Live Run Confirms, and What It Does Not

- **Confirmed: the context fixes cut real billed tokens and cost.** Input tokens fell 47.4% in repeat 1 (18,897 → 9,938), and the `read_doc` payload shrank 55.0% (6,795 → 3,060 chars) because the hardened `read_doc` returns one section. Estimated cost per 1,000 queries fell 25.7%.
- **Not reproduced: the silent tool errors.** `gpt-4o-mini` did not fall into the baseline traps: it passed `doc_id="pricing_and_quotas"` without the `.md` suffix and wrote `299 * 12 * (1 - 0.15)` instead of `"$299 * 12 * (1 - 15%)"`. Tool errors were **0 in both modes** in all 3 repeats. The 14 silent errors in the $0 benchmark come from the deterministic simulator, which copies the `file_name` returned by `search_docs` and the `$`/`%` formatting from tables verbatim. Whether a given model triggers the trap is visible in the `gen_ai.tool.call.arguments` attribute of each `execute_tool` span.
- **Not reproduced: the latency win.** The hardened agent made more LLM calls on live follow-up turns (L2, L3: 4 vs 2), because compacting history drops earlier tool results, and `gpt-4o-mini` also re-ran `search_docs` every turn as the hardened prompt asks. With network round trips dominating, mean latency rose 15.1% in repeat 1 (18.6% on the 3-repeat means). The -65.4% latency in the $0 benchmark comes from the simulator's token-proportional delay.
- **A quality trade-off surfaced by the traces.** On L4 (repeat 1) the hardened agent read the incident *Root Cause* and *Summary* sections, saw "18,400 requests" and "37 minutes", but answered with the 6.4% HTTP 503 rate instead of computing ≈497 failed requests per minute. It was correct on repeat 3 (4/5, 4/5, 5/5 across repeats). The span tree shows exactly which sections were read, which is how this gap was found.
- **Prompt caching favored the baseline on cost.** The baseline re-sent a long system prompt and full documents, so OpenAI cached 9,856 of its 18,897 input tokens (billed at half price); the hardened run had 0 cached tokens. Cost therefore fell less (-25.7%) than input tokens (-47.4%).

**Sentry trace IDs.** No `SENTRY_DSN` was configured for the committed run, so the live spans were captured locally (`results/live_openai_baseline_traces*.json`, `results/live_openai_fixed_traces*.json`). All captured spans share the process trace ID `3b28ab782a964cf2aa5efaa4853c05d8`; each agent run is identified by its `invoke_agent` span ID (table above). With `--send-to-sentry`, the same IDs are the ones Sentry stores.

---

## Project Structure

```text
.
├── assets/               # cover.png, architecture.png, benchmark_results.png (generated by scripts/make_visuals.py)
├── docs_corpus/          # 6 technical Markdown documents (architecture, pricing, SLOs, incident, security, rate limits)
├── scripts/
│   ├── make_visuals.py   # Builds the PNG visuals from results/*.json (no hard-coded metrics)
│   └── make_live_visual.py  # Builds assets/live_openai_validation.png from results/live_openai_benchmark.json
├── src/
│   ├── tracing.py        # Sentry SDK 3.x manual GenAI spans + LocalCaptureTransport
│   ├── tools.py          # search_docs, read_doc, calculate (baseline buggy vs fixed)
│   ├── llm.py            # Deterministic local simulator + OpenAI-compatible client (Ollama) + live OpenAI SDK backend
│   └── agent.py          # Multi-turn LocalResearchAgent loop
├── tests/                # pytest suite verifying tools, agent loop, and Sentry span attributes
├── run_demo.py           # CLI demo for single/multi-turn runs
├── live_openai_benchmark.py  # Live gpt-4o-mini validation (optional, needs OPENAI_API_KEY)
├── requirements-live.txt # requirements.txt + openai SDK
├── benchmark.py          # End-to-end benchmark + Sentry span aggregator + PNG chart generator
└── results/              # Benchmark JSON outputs, captured Sentry envelopes, comparison chart, Sentry UI screenshots
```

---

## Article

Read the full debugging walkthrough on DEV.to: [Debugging a Local Research Agent with Sentry Agent Tracing](https://dev.to/tungluuvn/debugging-a-local-research-agent-with-sentry-agent-tracing-eliminating-14-silent-tool-errors-and-4bbh).
