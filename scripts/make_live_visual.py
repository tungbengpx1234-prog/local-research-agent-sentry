#!/usr/bin/env python3
"""Generate the live OpenAI validation visual (assets/live_openai_validation.png).

Every number is read from results/live_openai_benchmark.json (written by live_openai_benchmark.py).
Uses the same dark palette and type as assets/cover.png and assets/benchmark_results.png.

Usage:  python live_openai_benchmark.py --repeats 3 && python scripts/make_live_visual.py
"""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw

from make_visuals import BG, PANEL, BORDER, TEXT, MUTED, PURPLE, RED, GREEN, AMBER, BLUE, font, rrect

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results" / "live_openai_benchmark.json"
OUT = ROOT / "assets" / "live_openai_validation.png"


def text(d, xy, s, f, fill=TEXT, anchor="la"):
    d.text(xy, s, font=f, fill=fill, anchor=anchor)


def tw(d, s, f):
    return d.textlength(s, font=f)


def main() -> None:
    S = 2
    W, H = 1800 * S, 1080 * S
    rep = json.loads(DATA.read_text())
    b, f = rep["baseline"], rep["fixed"]
    across = rep["across_repeats"]
    n_rep = rep["repeats"]
    model = b["response_models"][0] if b.get("response_models") else rep["model_requested"]

    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    for x in range(0, W, 40 * S):
        d.line([(x, 0), (x, H)], fill="#121722", width=1)
    for y in range(0, H, 40 * S):
        d.line([(0, y), (W, y)], fill="#121722", width=1)

    text(d, (60 * S, 38 * S), f"Live LLM Validation: Baseline vs Hardened on {rep['model_requested']}", font(40 * S, "ExtraBold"))
    sub = (f"{b['queries_run']} research queries · {b['conversations']} conversations per mode · {n_rep} repeats · "
           f"real OpenAI tool calling ({model}) · billed tokens from the API usage object · sentry-sdk {rep['sdk_versions']['sentry_sdk']}")
    text(d, (60 * S, 96 * S), sub, font(21 * S), MUTED)

    lx = 60 * S
    for col, lab in ((RED, "Baseline (unhardened)"), (GREEN, "Hardened (fixed)")):
        d.rounded_rectangle([lx, 142 * S, lx + 26 * S, 162 * S], radius=5 * S, fill=col)
        text(d, (lx + 36 * S, 152 * S), lab, font(20 * S, "SemiBold"), TEXT, anchor="lm")
        lx += int(tw(d, lab, font(20 * S, "SemiBold"))) + 80 * S
    text(d, (lx, 152 * S), f"Headline bars = repeat 1 (detailed in JSON) · Panel C = all {n_rep} repeats", font(18 * S), MUTED, anchor="lm")

    def panel(x0, y0, x1, y1, title, subtitle=""):
        rrect(d, [x0, y0, x1, y1], 18 * S, PANEL, BORDER, 2)
        text(d, (x0 + 28 * S, y0 + 22 * S), title, font(25 * S, "Bold"))
        if subtitle:
            text(d, (x0 + 28 * S, y0 + 58 * S), subtitle, font(16 * S), MUTED)

    def pct(bv, fv):
        return (fv - bv) / bv * 100 if bv else 0.0

    # ---------------- Panel A ----------------
    ax0, ay0, ax1, ay1 = 60 * S, 186 * S, 900 * S, 1040 * S
    panel(ax0, ay0, ax1, ay1, "A · Headline metrics (live gpt-4o-mini)", "Bars scaled per metric to the larger value")
    metrics = [
        ("Input tokens (billed)", b["input_tokens"], f["input_tokens"], "{:,.0f}", None),
        ("Total tokens", b["total_tokens"], f["total_tokens"], "{:,.0f}", None),
        ("read_doc payload (chars)", b["read_doc_result_chars_total"], f["read_doc_result_chars_total"], "{:,.0f}", None),
        ("LLM calls (gen_ai.chat)", b["llm_calls"], f["llm_calls"], "{:,.0f}", None),
        ("Tool errors (status=error)", b["tool_errors"], f["tool_errors"], "{:,.0f}", None),
        ("Mean latency / query (ms)", b["mean_latency_ms"], f["mean_latency_ms"], "{:,.0f}", None),
        ("Est. cost / 1,000 queries", b["estimated_cost_per_1000_queries_usd"], f["estimated_cost_per_1000_queries_usd"], "${:,.3f}", None),
    ]
    lab_x = ax0 + 28 * S
    bx0 = ax0 + 300 * S
    bx1 = ax1 - 250 * S
    y = ay0 + 104 * S
    grp_h = 104 * S
    for name, bv, fv, fmt, _ in metrics:
        text(d, (lab_x, y + 30 * S), name, font(19 * S, "SemiBold"), TEXT, anchor="lm")
        scale_max = max(bv, fv) or 1
        for i, (val, col) in enumerate(((bv, RED), (fv, GREEN))):
            yy = y + i * 34 * S
            w = (val / scale_max) * (bx1 - bx0) if scale_max else 0
            if val > 0:
                rrect(d, [bx0, yy + 4 * S, bx0 + max(w, 6 * S), yy + 28 * S], 6 * S, col)
            else:
                d.line([(bx0, yy + 4 * S), (bx0, yy + 28 * S)], fill=col, width=4 * S)
            text(d, (bx0 + max(w, 0 if val > 0 else 4 * S) + 12 * S, yy + 16 * S), fmt.format(val), font(18 * S, "Bold"), col, anchor="lm")
        p = pct(bv, fv)
        col = GREEN if p < 0 else (MUTED if p == 0 else AMBER)
        label = f"{p:+.1f}%" if bv else "0 → 0"
        text(d, (ax1 - 28 * S, y + 30 * S), label, font(20 * S, "Bold"), col, anchor="rm")
        y += grp_h
        if name != metrics[-1][0]:
            d.line([(lab_x, y - 18 * S), (ax1 - 28 * S, y - 18 * S)], fill="#20283A", width=2)

    # ---------------- Panel B: per-query input tokens ----------------
    qx0, qy0, qx1, qy1 = 940 * S, 186 * S, 1740 * S, 600 * S
    panel(qx0, qy0, qx1, qy1, "B · Input tokens per query (repeat 1)", "Billed prompt tokens summed over every LLM call of the turn · L2, L3 = multi-turn follow-ups")
    pb, pf = rep["per_query_baseline"], rep["per_query_fixed"]
    gx0, gx1 = qx0 + 80 * S, qx1 - 30 * S
    gy0, gy1 = qy0 + 110 * S, qy1 - 78 * S
    ymax = 6000
    for g in range(0, ymax + 1, 1500):
        gy = gy1 - g / ymax * (gy1 - gy0)
        d.line([(gx0, gy), (gx1, gy)], fill="#222A3B", width=2)
        text(d, (gx0 - 12 * S, gy), f"{g / 1000:g}K" if g else "0", font(15 * S), MUTED, anchor="rm")
    gw = (gx1 - gx0) / len(pb)
    bw = 46 * S
    for i, (qb, qf) in enumerate(zip(pb, pf)):
        mid = gx0 + (i + 0.5) * gw
        for j, (q, col) in enumerate(((qb, RED), (qf, GREEN))):
            x = mid - bw - 6 * S + j * (bw + 12 * S)
            top = gy1 - q["input_tokens"] / ymax * (gy1 - gy0)
            rrect(d, [x, top, x + bw, gy1], 6 * S, col)
            text(d, (x + bw / 2, top - 14 * S), f"{q['input_tokens']:,}", font(15 * S, "Bold"), col, anchor="mm")
        text(d, (mid, gy1 + 22 * S), qb["id"], font(17 * S, "Bold", mono=True), TEXT, anchor="mm")
        if not qf["answer_correct"]:
            text(d, (mid, gy1 + 48 * S), "hardened: incomplete", font(14 * S, "SemiBold"), AMBER, anchor="mm")
        elif not qb["answer_correct"]:
            text(d, (mid, gy1 + 48 * S), "baseline: incomplete", font(14 * S, "SemiBold"), AMBER, anchor="mm")

    # ---------------- Panel C: repeats ----------------
    cx0, cy0, cx1, cy1 = 940 * S, 626 * S, 1740 * S, 1040 * S
    panel(cx0, cy0, cx1, cy1, f"C · Stability across {n_rep} repeats", "Mean across repeats (min–max ranges in README) · gpt-4o-mini Standard list price")
    rows = [
        ("Input tokens", "input_tokens", "{:,.0f}"),
        ("Total tokens", "total_tokens", "{:,.0f}"),
        ("LLM calls", "llm_calls", "{:,.0f}"),
        ("Tool errors", "tool_errors", "{:,.0f}"),
        ("Correct answers (of 5)", "answers_correct", "{:,.0f}"),
        ("Mean latency / query, ms", "mean_latency_ms", "{:,.0f}"),
        ("Est. cost / 1,000 queries, USD", "estimated_cost_per_1000_queries_usd", "${:,.3f}"),
    ]
    headers = [(cx0 + 28 * S, "Metric", MUTED, "la"),
               (cx0 + 505 * S, "Baseline", RED, "ra"),
               (cx0 + 690 * S, "Hardened", GREEN, "ra"),
               (cx1 - 28 * S, "Change", MUTED, "ra")]
    hy = cy0 + 100 * S
    for x, lab, col, anc in headers:
        text(d, (x, hy), lab, font(16 * S, "SemiBold"), col, anchor=anc)
    ry = hy + 34 * S
    rh = 40 * S
    for name, key, fmt in rows:
        ab, af = across["baseline"][key], across["fixed"][key]
        text(d, (cols_x0 := cx0 + 28 * S, ry + rh / 2), name, font(18 * S, "Medium"), TEXT, anchor="lm")
        for xr, a, col in ((cx0 + 505 * S, ab, RED), (cx0 + 690 * S, af, GREEN)):
            cell = fmt.format(a['mean'])
            text(d, (xr, ry + rh / 2), cell, font(17 * S, "Bold"), col, anchor="rm")
        if key == "answers_correct":
            lab = f"{ab["mean"]:g} → {af["mean"]:.2f}"
            col = AMBER if af["mean"] < ab["mean"] else GREEN
        elif ab["mean"]:
            pv = pct(ab["mean"], af["mean"])
            col = GREEN if pv < 0 else (MUTED if pv == 0 else AMBER)
            lab = f"{pv:+.1f}%"
        else:
            lab, col = "0 → 0", MUTED
        text(d, (cx1 - 28 * S, ry + rh / 2), lab, font(18 * S, "Bold"), col, anchor="rm")
        ry += rh
        d.line([(cx0 + 28 * S, ry), (cx1 - 28 * S, ry)], fill="#20283A", width=2)

    img = img.resize((1800, 1080), Image.LANCZOS)
    OUT.parent.mkdir(exist_ok=True)
    img.save(OUT, optimize=True)
    print(OUT.relative_to(ROOT), img.size, OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
