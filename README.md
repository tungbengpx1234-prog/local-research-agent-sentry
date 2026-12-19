# Local Research Agent — Sentry Agent Tracing Demo

A zero-cost ($0) Python AI research agent instrumented with **Sentry Python SDK 3.x Agent Tracing** (`gen_ai.invoke_agent`, `gen_ai.chat`, `gen_ai.execute_tool`, and `sentry_sdk.ai.set_conversation_id`).

Built for the [Sentry Agent Tracing Challenge on DEV.to](https://dev.to/challenges/sentry-2026-12-02), this repository demonstrates how Sentry's AI Agents dashboard, AI Spans waterfall, Tool Errors widget, and Conversations view uncover two costly production bugs in a multi-turn tool-calling agent:

1. **Silent Tool-Schema Mismatches Causing Retry Loops** — `search_docs` returned `file_name` with a `.md` suffix while `read_doc` rejected `.md` suffixes, and `calculate` rejected `$`, `,`, and `%` formatting. Every query silently suffered 1–2 failed tool spans and extra LLM retry turns.
2. **Unbounded Multi-Turn Context Bloat** — a verbose system prompt (~700+ tokens), full-document dumps (including appendices), and uncompacted raw tool outputs in conversation history caused token usage to balloon from 12,450 to 41,907 tokens across a 4-turn conversation.

---

## Measured Results (Baseline vs. Fixed)

Measured directly from captured `sentry-sdk 3.1.0` v2 span envelopes across **8 multi-turn queries in 3 Conversations** (`$0.00` run cost):

| Metric | Baseline | Fixed | Improvement |
| --- | ---: | ---: | ---: |
| Total Sentry Spans | 90 | 62 | -31.1% |
| LLM Calls (`gen_ai.chat`) | 45 | 31 | **-31.1%** (-14 calls) |
| Tool Calls (`gen_ai.execute_tool`) | 37 | 23 | **-37.8%** (-14 calls) |
| Tool Errors (`status="error"`) | 14 (`read_doc`: 8, `calculate`: 6) | **0** | **-100.0%** |
| Input Tokens (`gen_ai.usage.input_tokens`) | 161,524 | 39,660 | **-75.4%** (-121,864) |
| Output Tokens (`gen_ai.usage.output_tokens`) | 2,954 | 2,309 | -21.8% |
| Total Tokens | 164,478 | 41,969 | **-74.5%** (-122,509) |
| Mean Latency per Query | 461.21 ms | 159.16 ms | **-65.5%** |

![Baseline vs Fixed Comparison](results/comparison_chart.png)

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
   - **Dashboards → AI Agents → Overview / Models / Tools** (see `read_doc` and `calculate` errors drop from 14 to 0)
   - **Traces → AI Spans** (compare the 6-turn baseline waterfall against the clean 4-turn fixed waterfall)
   - **AI Agents → Conversations** (replay `conv_pricing_01_baseline` vs `conv_pricing_01_fixed`)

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

## Project Structure

```text
.
├── docs_corpus/          # 6 technical Markdown documents (architecture, pricing, SLOs, incident, security, rate limits)
├── src/
│   ├── tracing.py        # Sentry SDK 3.x manual GenAI spans + LocalCaptureTransport
│   ├── tools.py          # search_docs, read_doc, calculate (baseline buggy vs fixed)
│   ├── llm.py            # OpenAI-compatible client (Ollama/free APIs) + deterministic local simulator
│   └── agent.py          # Multi-turn LocalResearchAgent loop
├── tests/                # pytest suite verifying tools, agent loop, and Sentry span attributes
├── run_demo.py           # CLI demo for single/multi-turn runs
├── benchmark.py          # End-to-end benchmark + Sentry span aggregator + PNG chart generator
└── results/              # Benchmark JSON outputs, captured Sentry envelopes, comparison chart
```
