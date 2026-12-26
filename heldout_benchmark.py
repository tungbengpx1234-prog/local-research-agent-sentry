#!/usr/bin/env python3
"""Run the live benchmark on questions that were NOT used to tune the v3.1 prompt.

Usage: python heldout_benchmark.py --repeats 3 --send-to-sentry
Results go to results/heldout/. Report them as they are, including failures.
"""
import live_openai_benchmark as lb


def q(id_, scenario, query, expected, check):
    return {"id": id_, "scenario": scenario, "query": query, "expected": expected, "checks": [check]}


lb.LIVE_SESSIONS = [
    ("conv_heldout_pricing_01", [
        q("H1", "overage arithmetic",
          "What is the monthly overage charge on Growth if we use 260 million tokens?",
          "$72 = (260 - 200) * 1.20", r"\$ ?72(\.0+)?\b"),
        q("H2", "follow-up on another tier",
          "And what would the same usage cost in total per month on Starter, base fee included?",
          "$472 = 49 + (260 - 25) * 1.80", r"\$ ?472(\.0+)?\b"),
        q("H3", "follow-up on another section",
          "How much does storing 130 GB of vectors cost per month?",
          "$31.25 = (130 - 5) * 0.25", r"31\.25"),
    ]),
    ("conv_heldout_limits_02", [
        q("H4", "derived ratio",
          "If a Growth tenant hits both rate limits at once, how many tokens is that per request on average?",
          "about 3,333 = 2,000,000 / 600", r"3333"),
    ]),
    ("conv_heldout_incident_03", [
        q("H5", "fact stored only in an appendix, which v3.1 leaves out by default",
          "In INC-2026-1104, how many minutes passed between the canary rollout and the start of the rollback?",
          "19 minutes (14:12 to 14:31 UTC)", r"\b19 ?-?minutes?\b"),
    ]),
]
lb.RESULTS_DIR = lb.REPO_ROOT / "results" / "heldout"

if __name__ == "__main__":
    lb.main()
