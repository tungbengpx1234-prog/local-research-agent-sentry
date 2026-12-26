# Local Research Agent: Debugging with Sentry AI Agent Tracing

[![DEV.to article](https://img.shields.io/badge/DEV.to-Sentry%20Agent%20Tracing%20Challenge-8B7CF6)](https://dev.to/tungluuvn/debugging-a-local-research-agent-with-sentry-agent-tracing-eliminating-14-silent-tool-errors-and-4bbh)
![sentry-sdk](https://img.shields.io/badge/sentry--sdk-3.1.0-362D59)
![Cost](https://img.shields.io/badge/run%20cost-%240.00-3DD68C)

![Debugging a Local Research Agent with Sentry AI Agent Tracing](assets/cover.png)

**Article:** [Debugging a Local Research Agent with Sentry Agent Tracing: Eliminating 14 Silent Tool Errors and 75.4% Wasted Input Tokens](https://dev.to/tungluuvn/debugging-a-local-research-agent-with-sentry-agent-tracing-eliminating-14-silent-tool-errors-and-4bbh), a submission for the [Sentry Agent Tracing Challenge on DEV.to](https://dev.to/challenges/sentry-2026-12-02).

A zero-cost ($0) Python AI research agent instrumented with **Sentry Python SDK 3.x Agent Tracing** (`gen_ai.invoke_agent`, `gen_ai.chat`, `gen_ai.execute_tool`, and `sentry_sdk.ai.set_conversation_id`).

> **Read this first.** The headline numbers in the next sections (14 tool errors, -75.4% input tokens) come from a scripted stand-in for the model, not from a real model. The live `gpt-4o-mini` results are smaller and tell a different story:
>
> - v3.1 silently deleted the `section` argument that the model sent to `read_doc`. The `gen_ai.chat` span shows the request and the `gen_ai.execute_tool` span shows it missing (`results/heldout/`).
> - v3.2 passes the request through and lists omitted sections. It got 5 of 5 on the tuning questions, 5 of 5 on the first held-out set and 4 of 5 on the second, in every repeat. The baseline got 5 of 5 on all three (`results/v3.2/`).
> - Reproduce with `live_openai_benchmark.py`, `heldout_benchmark.py` and `heldout2_benchmark.py`.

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

## Live OpenAI Validation Mode: Validating and Tuning the Fixes on Live OpenAI gpt-4o-mini

The benchmark above uses a deterministic simulator, so I re-ran the same baseline-vs-hardened comparison against a **real model**: `gpt-4o-mini` (`gpt-4o-mini-2024-07-18`), through the official `openai` Python SDK with real tool calling, `temperature=0`, and `max_tokens=400`. I used 5 research queries in 3 multi-turn conversations, covering multi-step tool use, the two baseline tool-contract traps, multi-turn follow-ups, and a rate calculation from an incident report, and repeated the full suite 3 times. Token counts are the **billed** tokens from the API `usage` object. Each 3-repeat validation cost about **$0.013**.

This became a real two-iteration debugging loop, driven by the Sentry spans.

**First live pass (hardened v3).** The token savings carried over (**-47.4%** billed input tokens, **-25.7%** estimated cost), but the spans showed two regressions that the final answers hid:

- **Follow-up turns got slower.** On L2 and L3 the hardened agent made **4 LLM calls vs 2** for the baseline, because history compaction dropped the earlier `read_doc` results and the hardened prompt said "Call search_docs first" on every turn. Mean latency per query rose **15.1%** in repeat 1 (4,080 → 4,697 ms) and **18.6%** on the 3-repeat means.
- **One answer lost a derived number.** On L4, the hardened agent read the incident *Root Cause* and *Summary* sections, which contain "18,400 requests" and "37 minutes", but skipped `calculate` and never reported the ≈497 failed requests per minute. Hardened accuracy was **4/5, 4/5, 5/5** across repeats (baseline: 5/5 every time).

**Span-driven fix (hardened v3.1).** Reading the `gen_ai.chat` and `gen_ai.execute_tool` spans of those turns led to three targeted changes that apply only to live LLM backends, so the $0 deterministic benchmark stays exactly reproducible:

1. **Fact-preserving compaction.** Earlier `search_docs` results (bulky, no longer needed) are dropped, but the compact `read_doc` results and `calculate` results stay in the conversation.
2. **Reuse before searching.** The live hardened prompt now says to check earlier turns and reuse facts already retrieved, and to search and read only when the facts are not there.
3. **Complete reads plus mandatory `calculate` for derived numbers.** Live `read_doc` calls return the compact document without appendices instead of a single section, and the prompt requires `calculate` whenever a question asks for a rate or any arithmetic across retrieved numbers, with consistent units.

**Second live pass (hardened v3.1), sent to Sentry.**

![Live gpt-4o-mini validation after the span-driven fix: headline metrics, input tokens per query, and stability across 3 repeats](assets/live_openai_validation.png)
*A: headline metrics for repeat 1. B: billed input tokens per query. C: means across 3 repeats. Every value is read from `results/live_openai_benchmark.json`.*

| Metric (repeat 1) | Baseline | Hardened v3.1 | Change |
| --- | ---: | ---: | ---: |
| Correct answers (of 5) | 5 | 5 | 5 → 5 |
| LLM calls (`gen_ai.chat`) | 15 | 15 | 0.0% |
| Tool calls (`gen_ai.execute_tool`) | 15 | 13 | -13.3% |
| Tool errors (`status="error"`) | 0 | 0 | 0 → 0 |
| Input tokens (API `usage.prompt_tokens`) | 18,961 | 13,870 | -26.8% |
| of which cached input tokens | 13,184 | 3,072 | 13,184 → 3,072 |
| Output tokens | 697 | 587 | -15.8% |
| Total tokens | 19,658 | 14,457 | -26.5% |
| `read_doc` payload returned (chars) | 6,795 | 5,064 | -25.5% |
| Mean latency per query (wall clock) | 3,967.92 ms | 3,727.03 ms | -6.1% |
| Estimated cost per 1,000 queries | $0.4547 | $0.4405 | -3.1% |

| Metric (mean of 3 repeats, min–max) | Baseline | Hardened v3.1 | Change of means |
| --- | ---: | ---: | ---: |
| Input tokens | 18,918 (18,897–18,961) | 13,870 (13,870–13,870) | -26.7% |
| Total tokens | 19,617 (19,596–19,658) | 14,454 (14,448–14,457) | -26.3% |
| LLM calls | 15 | 15 | 0.0% |
| Tool errors | 0 | 0 | 0 → 0 |
| Correct answers (of 5) | 5.00 | 5.00 | 5 → 5 |
| Mean latency per query (ms) | 3,958 (3,831–4,076) | 3,705 (3,570–3,817) | -6.4% |
| Estimated cost per 1,000 queries | $0.466 ($0.451–$0.491) | $0.408 ($0.382–$0.441) | -12.4% |

| Live `gpt-4o-mini`, hardened | First pass (v3) | After span-driven fix (v3.1) |
| --- | --- | --- |
| Correct answers, repeats 1 / 2 / 3 | 4/5, 4/5, 5/5 | **5/5, 5/5, 5/5** |
| LLM calls on follow-ups L2, L3 | 4, 4 (baseline 2, 2) | **2, 2** (baseline 2, 2) |
| Mean latency vs baseline (repeat 1) | +15.1% | **-6.1%** |
| Mean latency vs baseline (3-repeat means) | +18.6% | **-6.4%** |
| Input tokens vs baseline (repeat 1) | -47.4% | -26.8% |
| Estimated cost per 1,000 queries vs baseline (repeat 1) | -25.7% | -3.1% |
| Live traces delivered to Sentry | no (local capture only) | **yes** (`--send-to-sentry`) |

**What the second pass shows**

- **Accuracy is back to 5/5 on all 3 repeats.** On L4 the hardened agent now reads the full incident report (without the appendix), calls `calculate` with `18400 / 37`, and reports ≈497 failed requests per minute.
- **Follow-up turns no longer repeat work.** On L2 and L3 the hardened agent reuses the pricing table kept in the conversation and only calls `calculate` (2 LLM calls, 1 tool call each), the same as the baseline.
- **Latency improved instead of regressing.** Mean latency per query fell **6.1%** in repeat 1 (3,968 → 3,727 ms) and **6.4%** on the 3-repeat means.
- **The trade-off is honest.** Keeping retrieved facts and returning full documents (minus appendices) costs some tokens: the input-token saving went from 47.4% to **26.8%**, and the `read_doc` payload saving from 55.0% to 25.5%. Cost per 1,000 queries still fell, by 3.1% in repeat 1 and 12.4% on the means. OpenAI prompt caching favors the baseline, which re-sends a long system prompt: 13,184 of its 18,961 input tokens were cached in repeat 1, versus 3,072 for the hardened run.
- **No silent tool errors on this model.** `gpt-4o-mini` avoided both baseline traps: it passed `doc_id="pricing_and_quotas"` without the `.md` suffix and wrote `299 * 12 * (1 - 0.15)` instead of `"$299 * 12 * (1 - 15%)"`. Tool errors were **0 in both modes**. The 14 errors in the $0 benchmark come from the deterministic simulator, which copies the `file_name` returned by `search_docs` and the `$`/`%` table formatting verbatim, the way a smaller local model tends to.

**Sent to Sentry.** This run used `--send-to-sentry` with the DSN of project `local-research-agent` (org `tungluuvn`). The same `sentry-sdk 3.1.0` span envelopes were kept locally (`results/live_openai_*_traces*.json`) and forwarded to Sentry; all **36 envelope uploads were accepted with HTTP 200**. All spans of the run share trace ID `14562dbf8ff64aaf9450fb8a15f52076`. The hardened agent runs of repeat 1 are `invoke_agent` span IDs `ba3b517f5e2316dc` (L1), `bba5136cf9096670` (L2), `bad8df214ae7b477` (L3), `8ba85d6daac60168` (L4), and `ab090b84d49b1a32` (L5); the baseline runs are `8592fbdcff19ccca`, `9c61eaadad038b97`, `b699a49ca0902c99`, `8b81f789c5e09f7c`, and `94cda0c21a572bfb`.

**Reproduce it**

```bash
pip install -r requirements-live.txt
export OPENAI_API_KEY=...   # optional mode; the default benchmark stays $0
python live_openai_benchmark.py --repeats 3 --send-to-sentry   # needs SENTRY_DSN in .env
python scripts/make_live_visual.py
```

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
