#!/usr/bin/env python3
"""Second held-out set, written after v3.2 was designed and before it was run.

The first held-out set exposed the bug that v3.2 fixes, so it no longer counts as unseen.
Usage: python heldout2_benchmark.py --repeats 3 --send-to-sentry
"""
import heldout_benchmark as h1

lb, q = h1.lb, h1.q
K4 = q("K4", "two facts in one section",
       "If the Retry-After header is missing, how many retries are allowed and what is the total time budget?",
       "3 retries, 15 seconds", r"\b(3|three)\b")
K4["checks"].append(r"\b15[ -]?(s|sec|second)")
lb.LIVE_SESSIONS = [
    ("conv_heldout2_incident_01", [
        q("K1", "appendix, not named in the question",
          "In INC-2026-1104, how many minutes after the error rate crossed 1% was the root cause isolated?",
          "9 minutes (14:15 to 14:24 UTC)", r"\b(9|nine) ?-?minutes?\b"),
    ]),
    ("conv_heldout2_pricing_02", [
        q("K2", "annual discount on an unused tier",
          "What does the Starter plan cost per year with the annual prepaid discount?",
          "$499.80 = 49 * 12 * 0.85", r"499\.8"),
        q("K3", "follow-up answered only in an appendix",
          "How many business days before go-live should an Enterprise customer who needs a single-tenant VPC contact you?",
          "14 business days", r"\b(14|fourteen)\b"),
    ]),
    ("conv_heldout2_limits_03", [
        K4,
        q("K5", "follow-up answered only in an appendix",
          "And what p95 latency is guaranteed with Provisioned Throughput Units?",
          "under 300 ms", r"300 ?-?ms|300 milliseconds"),
    ]),
]
lb.RESULTS_DIR = lb.REPO_ROOT / "results" / "heldout2"

if __name__ == "__main__":
    lb.main()
