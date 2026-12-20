#!/usr/bin/env python3
"""Generate publication-grade visuals (assets/*.png) from the committed, reproducible benchmark data.

Every number drawn here is read from results/benchmark_summary.json and the captured Sentry span
envelopes in results/{baseline,fixed}_traces.json. Nothing is hard-coded except labels and layout.

Usage:  python benchmark.py && python scripts/make_visuals.py
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
ASSETS = ROOT / "assets"
FONT_DIR = Path("/usr/share/fonts/truetype/sand-box/google")
INTER = FONT_DIR / "Inter" / "Inter-VariableFont_opsz,wght.ttf"
MONO = FONT_DIR / "JetBrains Mono" / "JetBrainsMono-VariableFont_wght.ttf"

# Palette (dark developer theme)
BG = "#0E1117"
PANEL = "#161B26"
PANEL2 = "#1C2333"
BORDER = "#2A3346"
TEXT = "#F2F4F8"
MUTED = "#9AA4B8"
PURPLE = "#8B7CF6"
RED = "#F0645A"
GREEN = "#3DD68C"
BLUE = "#5AA9FA"
AMBER = "#F5B942"


def font(size: int, weight: str = "Regular", mono: bool = False) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(MONO if mono else INTER), size)
    try:
        f.set_variation_by_name(weight)
    except Exception:
        pass
    return f


def attr(span: dict, key: str, default=None):
    raw = span.get("attributes", {}).get(key)
    val = raw.get("value") if isinstance(raw, dict) else raw
    return default if val is None else val


def load_spans(mode: str) -> list[dict]:
    spans: list[dict] = []
    for env in json.loads((RESULTS / f"{mode}_traces.json").read_text()):
        for item in env["items"]:
            if item["headers"].get("type") == "span":
                spans.extend(item["payload"].get("items", []))
    return spans


def conv_stats(spans: list[dict]) -> dict[str, dict]:
    out: dict[str, dict] = defaultdict(lambda: {"tokens": 0, "llm": 0, "tools": 0, "errors": 0, "turns": 0})
    for s in spans:
        c = attr(s, "gen_ai.conversation.id")
        op = attr(s, "sentry.op")
        if op == "gen_ai.chat":
            out[c]["tokens"] += int(attr(s, "gen_ai.usage.input_tokens", 0)) + int(attr(s, "gen_ai.usage.output_tokens", 0))
            out[c]["llm"] += 1
        elif op == "gen_ai.execute_tool":
            out[c]["tools"] += 1
            out[c]["errors"] += s.get("status") == "error"
        elif op == "gen_ai.invoke_agent":
            out[c]["turns"] += 1
    return dict(out)


def rrect(d, box, r, fill=None, outline=None, width=1):
    d.rounded_rectangle(box, radius=r, fill=fill, outline=outline, width=width)


def text(d, xy, s, f, fill=TEXT, anchor="la"):
    d.text(xy, s, font=f, fill=fill, anchor=anchor)


def tw(d, s, f) -> float:
    return d.textlength(s, font=f)


def arrow(d, p0, p1, color=MUTED, width=3, head=12):
    import math
    d.line([p0, p1], fill=color, width=width)
    ang = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
    for da in (2.6, -2.6):
        d.line([p1, (p1[0] + head * math.cos(ang + da), p1[1] + head * math.sin(ang + da))], fill=color, width=width)


# ----------------------------------------------------------------------------------------------
# Cover: 1000x420 (rendered at 2x and downsampled for crisp type)
# ----------------------------------------------------------------------------------------------
def make_cover(summary: dict, base_spans: list[dict], fixed_spans: list[dict]) -> Path:
    S = 2
    W, H = 1000 * S, 420 * S
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    # subtle grid
    for x in range(0, W, 40 * S):
        d.line([(x, 0), (x, H)], fill="#121722", width=1)
    for y in range(0, H, 40 * S):
        d.line([(0, y), (W, y)], fill="#121722", width=1)
    # purple glow accent bar
    d.rectangle([0, 0, 8 * S, H], fill=PURPLE)

    b, f = summary["baseline"], summary["fixed"]
    imp = summary["improvements"]

    x0 = 48 * S
    text(d, (x0, 44 * S), "DEV.TO  ·  SENTRY AGENT TRACING CHALLENGE", font(15 * S, "SemiBold"), PURPLE)
    text(d, (x0, 86 * S), "Debugging a Local", font(50 * S, "ExtraBold"), TEXT)
    text(d, (x0, 146 * S), "Research Agent", font(50 * S, "ExtraBold"), TEXT)
    text(d, (x0, 222 * S), "with Sentry AI Agent Tracing", font(28 * S, "Medium"), "#C9C3FB")
    text(d, (x0, 268 * S), "Finding silent tool errors and runaway context in", font(17 * S), MUTED)
    text(d, (x0, 292 * S), "multi-turn traces, then proving the fix with data.", font(17 * S), MUTED)

    # metric chips
    chips = [
        (f"{b['tool_errors']} → {f['tool_errors']}", "silent tool errors", RED),
        (f"−{imp['input_tokens_reduction_pct']}%", "input tokens", GREEN),
        (f"−{imp['mean_latency_reduction_pct']}%", "mean latency / query", BLUE),
    ]
    cx = x0
    for big, small, col in chips:
        fbig, fsmall = font(24 * S, "Bold"), font(13 * S, "Medium")
        w = max(tw(d, big, fbig), tw(d, small, fsmall)) + 28 * S
        rrect(d, [cx, 332 * S, cx + w, 394 * S], 10 * S, PANEL, BORDER, 2)
        text(d, (cx + 14 * S, 338 * S), big, fbig, col)
        text(d, (cx + 14 * S, 370 * S), small, fsmall, MUTED)
        cx += w + 12 * S

    # Right: two mini waterfalls built from the real first turn of conv_pricing_01 (baseline & fixed)
    def turn_rows(spans):
        agents = sorted([s for s in spans if attr(s, "sentry.op") == "gen_ai.invoke_agent"], key=lambda s: s["start_timestamp"])
        root = agents[0]
        kids = sorted([s for s in spans if s.get("parent_span_id") == root["span_id"]], key=lambda s: s["start_timestamp"])
        t0 = root["start_timestamp"]
        dur = root["end_timestamp"] - t0
        rows = []
        for k in kids:
            op = attr(k, "sentry.op")
            label = "chat" if op == "gen_ai.chat" else attr(k, "gen_ai.tool.name")
            rows.append((label, (k["start_timestamp"] - t0) / dur, (k["end_timestamp"] - t0) / dur, k.get("status") == "error", op))
        return rows, attr(root, "gen_ai.usage.total_tokens"), (root["end_timestamp"] - t0) * 1000

    px0, py0, px1, py1 = 600 * S, 36 * S, 968 * S, 394 * S
    rrect(d, [px0, py0, px1, py1], 16 * S, PANEL, BORDER, 2)
    text(d, (px0 + 18 * S, py0 + 12 * S), "Sentry Timeline", font(14 * S, "SemiBold"), MUTED)
    text(d, (px1 - 18 * S, py0 + 12 * S), "conv_pricing_01 · Turn 1", font(12 * S, mono=True), MUTED, anchor="ra")

    def draw_wf(top, title, rows, tokens, ms, accent):
        text(d, (px0 + 18 * S, top), title, font(15 * S, "Bold"), accent)
        text(d, (px1 - 18 * S, top), f"{int(tokens):,} tokens · {ms:.0f} ms", font(13 * S, "Medium"), TEXT, anchor="ra")
        lab_x = px0 + 18 * S
        bar_x0 = px0 + 128 * S
        bar_x1 = px1 - 18 * S
        rh = 13 * S
        y = top + 26 * S
        for label, a, bnd, err, op in rows:
            col = RED if err else (BLUE if op == "gen_ai.chat" else GREEN)
            text(d, (lab_x, y + rh / 2), label + (" ✕" if err else ""), font(11 * S, "Medium", mono=True), RED if err else MUTED, anchor="lm")
            xa = bar_x0 + a * (bar_x1 - bar_x0)
            xb = max(bar_x0 + bnd * (bar_x1 - bar_x0), xa + 4 * S)
            rrect(d, [xa, y + 3 * S, xb, y + rh - 3 * S], 3 * S, col)
            y += rh
        return y

    rb, tb, mb = turn_rows(base_spans)
    rf, tf, mf = turn_rows(fixed_spans)
    y_end = draw_wf(py0 + 40 * S, "baseline", rb, tb, mb, RED)
    d.line([(px0 + 18 * S, y_end + 8 * S), (px1 - 18 * S, y_end + 8 * S)], fill=BORDER, width=2)
    draw_wf(y_end + 18 * S, "fixed", rf, tf, mf, GREEN)

    img = img.resize((1000, 420), Image.LANCZOS)
    out = ASSETS / "cover.png"
    img.save(out, optimize=True)
    return out


# ----------------------------------------------------------------------------------------------
# Architecture + span hierarchy
# ----------------------------------------------------------------------------------------------
def make_architecture(base_spans: list[dict]) -> Path:
    S = 2
    W, H = 1600 * S, 980 * S
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    text(d, (60 * S, 44 * S), "Local Research Agent: Architecture and Sentry AI Agent Trace Hierarchy", font(38 * S, "ExtraBold"))
    text(d, (60 * S, 100 * S), "Python 3 · sentry-sdk 3.1.0 manual GenAI instrumentation · open-weight local model or deterministic $0 simulator", font(20 * S), MUTED)

    # ---------- Left: runtime architecture ----------
    lx0, ly0, lx1, ly1 = 60 * S, 160 * S, 760 * S, 920 * S
    rrect(d, [lx0, ly0, lx1, ly1], 18 * S, PANEL, BORDER, 2)
    text(d, (lx0 + 28 * S, ly0 + 22 * S), "1 · Runtime architecture", font(26 * S, "Bold"), PURPLE)

    def box(x0, y0, x1, y1, title, lines, accent, fill=PANEL2, tsize=21, lsize=16):
        rrect(d, [x0, y0, x1, y1], 12 * S, fill, accent, 3)
        text(d, ((x0 + x1) / 2, y0 + 14 * S), title, font(tsize * S, "Bold"), accent, anchor="ma")
        yy = y0 + 14 * S + (tsize + 12) * S
        for ln in lines:
            text(d, ((x0 + x1) / 2, yy), ln, font(lsize * S, mono=True), TEXT, anchor="ma")
            yy += (lsize + 8) * S

    cx = (lx0 + lx1) / 2
    # user
    box(cx - 200 * S, 230 * S, cx + 200 * S, 300 * S, "User · multi-turn research question", [], BLUE, tsize=20)
    arrow(d, (cx, 300 * S), (cx, 338 * S), width=3 * S, head=12 * S)
    # agent loop
    ax0, ay0, ax1, ay1 = lx0 + 40 * S, 340 * S, lx1 - 40 * S, 600 * S
    rrect(d, [ax0, ay0, ax1, ay1], 14 * S, "#1A1F2E", PURPLE, 3)
    text(d, (ax0 + 22 * S, ay0 + 16 * S), "LocalResearchAgent.run()  ·  src/agent.py", font(22 * S, "Bold"), PURPLE)
    steps = [
        ("1", "Build messages: system prompt + history + user turn"),
        ("2", "LLM chat  →  tool_calls?  (loop, max 8 steps)"),
        ("3", "Execute each tool, append result to messages"),
        ("4", "Final answer  →  return updated history"),
    ]
    yy = ay0 + 62 * S
    for n, s in steps:
        d.ellipse([ax0 + 24 * S, yy, ax0 + 52 * S, yy + 28 * S], fill=PURPLE)
        text(d, (ax0 + 38 * S, yy + 14 * S), n, font(16 * S, "Bold"), BG, anchor="mm")
        text(d, (ax0 + 66 * S, yy + 14 * S), s, font(18 * S), TEXT, anchor="lm")
        yy += 44 * S
    text(d, (ax0 + 24 * S, ay1 - 30 * S), "modes: baseline (buggy contracts, bloated context)  |  fixed", font(15 * S, "Medium"), MUTED)

    # LLM + tools row
    # branch from the agent loop to the LLM backend and the toolbox
    lcx = (ax0 + ax0 + 290 * S) / 2
    tcx = (ax0 + 320 * S + ax1) / 2
    yb = ay1 + 20 * S
    d.line([(cx, ay1), (cx, yb)], fill=MUTED, width=3 * S)
    d.line([(lcx, yb), (tcx, yb)], fill=MUTED, width=3 * S)
    arrow(d, (lcx, yb), (lcx, ay1 + 40 * S), width=3 * S, head=12 * S)
    arrow(d, (tcx, yb), (tcx, ay1 + 40 * S), width=3 * S, head=12 * S)
    row_y0, row_y1 = ay1 + 42 * S, ay1 + 172 * S
    box(ax0, row_y0, ax0 + 290 * S, row_y1, "LLM backend", ["Ollama qwen2.5:7b", "or deterministic", "qwen2.5:7b-local-sim"], AMBER, tsize=20, lsize=16)
    box(ax0 + 320 * S, row_y0, ax1, row_y1, "ResearchToolbox · src/tools.py", ["search_docs(query)", "read_doc(doc_id, section)", "calculate(expression)"], GREEN, tsize=20, lsize=16)
    arrow(d, ((ax0 + 320 * S + ax1) / 2, row_y1), ((ax0 + 320 * S + ax1) / 2, row_y1 + 36 * S), width=3 * S, head=12 * S)
    box(ax0 + 320 * S, row_y1 + 38 * S, ax1, row_y1 + 88 * S, "docs_corpus/  ·  6 Markdown docs", [], MUTED, tsize=18)

    # ---------- Right: trace hierarchy ----------
    rx0, ry0, rx1, ry1 = 800 * S, 160 * S, 1540 * S, 920 * S
    rrect(d, [rx0, ry0, rx1, ry1], 18 * S, PANEL, BORDER, 2)
    text(d, (rx0 + 28 * S, ry0 + 22 * S), "2 · Sentry trace hierarchy (baseline, Turn 1)", font(26 * S, "Bold"), PURPLE)

    # Conversation wrapper
    wx0, wy0, wx1, wy1 = rx0 + 28 * S, 232 * S, rx1 - 28 * S, 800 * S
    rrect(d, [wx0, wy0, wx1, wy1], 14 * S, "#141926", BLUE, 3)
    text(d, (wx0 + 20 * S, wy0 + 14 * S), "Conversation  conv_pricing_01_baseline", font(20 * S, "Bold", mono=True), BLUE)
    text(d, (wx0 + 20 * S, wy0 + 44 * S), "sentry_sdk.ai.set_conversation_id()  ·  groups every turn of one session", font(15 * S), MUTED)

    # Real span tree of the first baseline turn
    agents = sorted([s for s in base_spans if attr(s, "sentry.op") == "gen_ai.invoke_agent"], key=lambda s: s["start_timestamp"])
    root = agents[0]
    kids = sorted([s for s in base_spans if s.get("parent_span_id") == root["span_id"]], key=lambda s: s["start_timestamp"])

    tx = wx0 + 24 * S
    ty = wy0 + 84 * S
    rh = 40 * S
    # root row
    rrect(d, [tx, ty, wx1 - 24 * S, ty + rh - 6 * S], 8 * S, "#2A2447", PURPLE, 2)
    text(d, (tx + 14 * S, ty + (rh - 6 * S) / 2), "invoke_agent  Local Research Agent (baseline)", font(17 * S, "SemiBold", mono=True), TEXT, anchor="lm")
    rt = int(attr(root, "gen_ai.usage.total_tokens", 0))
    text(d, (wx1 - 38 * S, ty + (rh - 6 * S) / 2), f"{rt:,} tok", font(14 * S, mono=True), "#C9C3FB", anchor="rm")
    root_y = ty
    ty += rh + 4 * S
    child_x = tx + 44 * S
    line_x = tx + 22 * S
    ys = []
    for k in kids:
        op = attr(k, "sentry.op")
        err = k.get("status") == "error"
        if op == "gen_ai.chat":
            label = f"chat  {attr(k, 'gen_ai.request.model')}"
            extra = f"in {int(attr(k, 'gen_ai.usage.input_tokens', 0)):,} · out {int(attr(k, 'gen_ai.usage.output_tokens', 0)):,} tok"
            col, fill = BLUE, "#16243A"
            args_txt = ""
        else:
            args = attr(k, "gen_ai.tool.call.arguments", "")
            try:
                a = json.loads(args)
                argtxt = ", ".join(f'{kk}="{vv}"' for kk, vv in a.items() if kk in ("doc_id", "expression"))
            except Exception:
                argtxt = ""
            label = f"execute_tool  {attr(k, 'gen_ai.tool.name')}"
            extra = "error" if err else "ok"
            args_txt = argtxt
            col, fill = (RED, "#3A1D22") if err else (GREEN, "#142A22")
        # connector
        mid = ty + (rh - 8 * S) / 2
        d.line([(line_x, mid), (child_x, mid)], fill=BORDER, width=2 * S)
        ys.append(mid)
        rrect(d, [child_x, ty, wx1 - 24 * S, ty + rh - 8 * S], 8 * S, fill, col, 2)
        lf = font(15 * S, "Medium", mono=True)
        text(d, (child_x + 14 * S, mid), label, lf, TEXT, anchor="lm")
        if args_txt:
            text(d, (child_x + 14 * S + tw(d, label, lf) + 18 * S, mid), args_txt, font(14 * S, mono=True), "#F3B3AE" if err else MUTED, anchor="lm")
        text(d, (wx1 - 38 * S, mid), extra, font(14 * S, "SemiBold", mono=True), RED if err else MUTED, anchor="rm")
        ty += rh
    d.line([(line_x, root_y + rh - 6 * S), (line_x, ys[-1])], fill=BORDER, width=2 * S)

    # legend / notes
    ny = wy1 + 18 * S
    notes = [
        (PURPLE, "invoke_agent: one span per user turn; carries total token usage and output messages"),
        (BLUE, "chat: one span per LLM call; model, system instructions, input/output tokens"),
        (GREEN, "execute_tool: one span per tool call; arguments and result"),
        (RED, "status=error + error.type marks failed tool calls that retries would otherwise hide"),
    ]
    for col, s in notes:
        d.rounded_rectangle([rx0 + 32 * S, ny + 5 * S, rx0 + 50 * S, ny + 19 * S], radius=4 * S, fill=col)
        text(d, (rx0 + 62 * S, ny + 12 * S), s, font(15 * S), MUTED, anchor="lm")
        ny += 26 * S

    img = img.resize((1600, 980), Image.LANCZOS)
    out = ASSETS / "architecture.png"
    img.save(out, optimize=True)
    return out


# ----------------------------------------------------------------------------------------------
# Benchmark results (real data)
# ----------------------------------------------------------------------------------------------
def make_benchmark(summary: dict, base_spans: list[dict], fixed_spans: list[dict]) -> Path:
    S = 2
    W, H = 1800 * S, 1120 * S
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    b, f, imp = dict(summary["baseline"]), dict(summary["fixed"]), summary["improvements"]
    b.setdefault("total_spans", len(base_spans))
    f.setdefault("total_spans", len(fixed_spans))

    text(d, (60 * S, 40 * S), "Baseline vs Fixed: Measured from Captured Sentry Span Envelopes", font(40 * S, "ExtraBold"))
    text(d, (60 * S, 98 * S), f"{b['queries_run']} multi-turn queries · {b['conversations']} conversations per mode · sentry-sdk 3.1.0 · deterministic local model · $0.00 run cost", font(21 * S), MUTED)

    # legend
    lx = 60 * S
    for col, lab in ((RED, "Baseline"), (GREEN, "Fixed")):
        d.rounded_rectangle([lx, 146 * S, lx + 26 * S, 166 * S], radius=5 * S, fill=col)
        text(d, (lx + 36 * S, 156 * S), lab, font(20 * S, "SemiBold"), TEXT, anchor="lm")
        lx += 150 * S

    def panel(x0, y0, x1, y1, title, sub=""):
        rrect(d, [x0, y0, x1, y1], 18 * S, PANEL, BORDER, 2)
        text(d, (x0 + 28 * S, y0 + 22 * S), title, font(25 * S, "Bold"))
        if sub:
            text(d, (x0 + 28 * S, y0 + 58 * S), sub, font(16 * S), MUTED)

    # ---- Panel A: headline metrics (horizontal paired bars, each metric normalized to its own baseline) ----
    ax0, ay0, ax1, ay1 = 60 * S, 190 * S, 880 * S, 1080 * S
    panel(ax0, ay0, ax1, ay1, "A · Headline metrics", "Bars scaled per metric (baseline = 100%)")
    metrics = [
        ("Total spans", b["total_spans"], f["total_spans"], "{:,.0f}"),
        ("LLM calls (gen_ai.chat)", b["llm_calls"], f["llm_calls"], "{:,.0f}"),
        ("Tool calls (execute_tool)", b["tool_calls"], f["tool_calls"], "{:,.0f}"),
        ("Tool errors (status=error)", b["tool_errors"], f["tool_errors"], "{:,.0f}"),
        ("Input tokens", b["input_tokens"], f["input_tokens"], "{:,.0f}"),
        ("Total tokens", b["total_tokens"], f["total_tokens"], "{:,.0f}"),
        ("Mean latency / query (ms)", b["mean_latency_ms"], f["mean_latency_ms"], "{:,.2f}"),
    ]
    lab_x = ax0 + 28 * S
    bx0 = ax0 + 290 * S
    bx1 = ax1 - 250 * S
    y = ay0 + 104 * S
    grp_h = 104 * S
    for name, bv, fv, fmt in metrics:
        text(d, (lab_x, y + 30 * S), name, font(19 * S, "SemiBold"), TEXT, anchor="lm")
        for i, (val, col) in enumerate(((bv, RED), (fv, GREEN))):
            yy = y + i * 34 * S
            w = (val / bv) * (bx1 - bx0) if bv else 0
            if val > 0:
                rrect(d, [bx0, yy + 4 * S, bx0 + max(w, 6 * S), yy + 28 * S], 6 * S, col)
            else:
                d.line([(bx0, yy + 4 * S), (bx0, yy + 28 * S)], fill=col, width=4 * S)
            text(d, (bx0 + max(w, 0 if val > 0 else 4 * S) + 12 * S, yy + 16 * S), fmt.format(val), font(18 * S, "Bold"), col, anchor="lm")
        pct = (fv - bv) / bv * 100 if bv else 0
        text(d, (ax1 - 28 * S, y + 30 * S), f"{pct:+.1f}%", font(20 * S, "Bold"), GREEN, anchor="rm")
        y += grp_h
        if name != metrics[-1][0]:
            d.line([(lab_x, y - 18 * S), (ax1 - 28 * S, y - 18 * S)], fill="#20283A", width=2)

    # ---- Panel B: per-turn tokens in conv_pricing_01 ----
    bx0p, by0, bx1p, by1 = 920 * S, 190 * S, 1740 * S, 620 * S
    panel(bx0p, by0, bx1p, by1, "B · Multi-turn context growth", "Total tokens per turn in conv_pricing_01 (baseline climbs, fixed stays flat)")
    pb = [q for q in summary["per_query_baseline"] if q["conversation_id"].startswith("conv_pricing_01")]
    pf = [q for q in summary["per_query_fixed"] if q["conversation_id"].startswith("conv_pricing_01")]
    px0, px1 = bx0p + 90 * S, bx1p - 40 * S
    py0, py1 = by0 + 110 * S, by1 - 70 * S
    ymax = 45000
    for g in range(0, ymax + 1, 10000):
        gy = py1 - g / ymax * (py1 - py0)
        d.line([(px0, gy), (px1, gy)], fill="#222A3B", width=2)
        text(d, (px0 - 12 * S, gy), f"{g // 1000}K" if g else "0", font(15 * S), MUTED, anchor="rm")
    n = len(pb)
    def xpos(i):
        return px0 + (i + 0.5) * (px1 - px0) / n
    for series, col, dy in ((pb, RED, -16), (pf, GREEN, 18)):
        pts = [(xpos(i), py1 - q["total_tokens"] / ymax * (py1 - py0)) for i, q in enumerate(series)]
        d.line(pts, fill=col, width=4 * S)
        for (x, yy), q in zip(pts, series):
            r = 8 * S
            d.ellipse([x - r, yy - r, x + r, yy + r], fill=col, outline=BG, width=3)
            text(d, (x, yy + dy * S), f"{q['total_tokens']:,}", font(16 * S, "Bold"), col, anchor="mm")
    for i in range(n):
        text(d, (xpos(i), py1 + 26 * S), f"Turn {i + 1}", font(17 * S, "Medium"), MUTED, anchor="mm")

    # ---- Panel C: per-conversation tokens ----
    cx0, cy0, cx1, cy1 = 920 * S, 650 * S, 1740 * S, 1080 * S
    panel(cx0, cy0, cx1, cy1, "C · Tokens per conversation", "Sum of gen_ai.chat input + output tokens, grouped by gen_ai.conversation.id")
    cb, cf = conv_stats(base_spans), conv_stats(fixed_spans)
    convs = ["conv_pricing_01", "conv_reliability_02", "conv_security_limits_03"]
    gx0, gx1 = cx0 + 90 * S, cx1 - 40 * S
    gy0, gy1 = cy0 + 110 * S, cy1 - 80 * S
    ymax = 120000
    for g in range(0, ymax + 1, 30000):
        gy = gy1 - g / ymax * (gy1 - gy0)
        d.line([(gx0, gy), (gx1, gy)], fill="#222A3B", width=2)
        text(d, (gx0 - 12 * S, gy), f"{g // 1000}K" if g else "0", font(15 * S), MUTED, anchor="rm")
    gw = (gx1 - gx0) / len(convs)
    bw = 70 * S
    for i, c in enumerate(convs):
        mid = gx0 + (i + 0.5) * gw
        vb, vf = cb[c + "_baseline"], cf[c + "_fixed"]
        for j, (st, col) in enumerate(((vb, RED), (vf, GREEN))):
            x = mid - bw - 8 * S + j * (bw + 16 * S)
            top = gy1 - st["tokens"] / ymax * (gy1 - gy0)
            rrect(d, [x, top, x + bw, gy1], 8 * S, col)
            text(d, (x + bw / 2, top - 16 * S), f"{st['tokens']:,}", font(16 * S, "Bold"), col, anchor="mm")
            text(d, (x + bw / 2, gy1 + 48 * S), f"{st['errors']} err", font(15 * S, "SemiBold"), RED if st["errors"] else GREEN, anchor="mm")
        text(d, (mid, gy1 + 24 * S), c, font(16 * S, "Medium", mono=True), TEXT, anchor="mm")

    img = img.resize((1800, 1120), Image.LANCZOS)
    out = ASSETS / "benchmark_results.png"
    img.save(out, optimize=True)
    return out


def main() -> None:
    ASSETS.mkdir(exist_ok=True)
    summary = json.loads((RESULTS / "benchmark_summary.json").read_text())
    bs, fs = load_spans("baseline"), load_spans("fixed")
    for p in (make_cover(summary, bs, fs), make_architecture(bs), make_benchmark(summary, bs, fs)):
        im = Image.open(p)
        print(p.relative_to(ROOT), im.size, im.mode, p.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
