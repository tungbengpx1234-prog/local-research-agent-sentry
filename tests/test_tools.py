"""Unit tests for ResearchToolbox baseline vs fixed behavior."""

from pathlib import Path
import pytest

from src.tools import ResearchToolbox

CORPUS_DIR = Path(__file__).resolve().parent.parent / "docs_corpus"


def test_baseline_search_and_read_schema_mismatch() -> None:
    tb = ResearchToolbox(CORPUS_DIR, mode="baseline")
    search_res = tb.search_docs("Growth plan annual discount")
    assert search_res["results"]
    top = search_res["results"][0]
    assert "file_name" in top
    assert top["file_name"].endswith(".md")

    # Passing search_docs's returned file_name directly to read_doc raises FileNotFoundError
    with pytest.raises(FileNotFoundError):
        tb.read_doc(top["file_name"])


def test_fixed_search_and_read_section_scoping() -> None:
    tb = ResearchToolbox(CORPUS_DIR, mode="fixed")
    search_res = tb.search_docs("Growth plan annual discount")
    assert search_res["results"]
    top = search_res["results"][0]
    assert top["doc_id"] == "pricing_and_quotas"
    assert "Plan Tiers" in top["sections"]

    # Accepts both bare doc_id and .md suffix
    scoped = tb.read_doc("pricing_and_quotas.md", section="Plan Tiers")
    full_baseline = ResearchToolbox(CORPUS_DIR, mode="baseline").read_doc("pricing_and_quotas")
    assert scoped["chars"] < full_baseline["chars"]
    assert "Growth" in scoped["content"]


def test_calculate_baseline_error_vs_fixed_normalization() -> None:
    tb_base = ResearchToolbox(CORPUS_DIR, mode="baseline")
    with pytest.raises(ValueError):
        tb_base.calculate("$299 * 12 * (1 - 15%)")

    tb_fixed = ResearchToolbox(CORPUS_DIR, mode="fixed")
    res = tb_fixed.calculate("$299 * 12 * (1 - 15%)")
    assert res["result"] == pytest.approx(3049.8, rel=1e-4)


def test_search_ranks_expected_doc_across_corpus() -> None:
    tb = ResearchToolbox(CORPUS_DIR, mode="fixed")
    cases = [
        ("What is the annual cost of the Growth plan with the 15% annual prepaid discount?", "pricing_and_quotas"),
        ("How much does 100 GB of vector storage cost per month?", "pricing_and_quotas"),
        ("What is the error budget ratio between Fast Path Inference and Gateway API?", "slo_metrics"),
        ("What caused the November 2026 incident and how many requests failed per minute?", "incident_2026_11"),
        ("What is the maximum burst requests per minute on the Growth tier?", "api_rate_limits"),
        ("How often do service-to-service mTLS certificates rotate and what is the max security bounty?", "security_policy"),
    ]
    for query, expected_doc in cases:
        res = tb.search_docs(query)
        assert res["results"], f"No results for: {query}"
        assert res["results"][0]["doc_id"] == expected_doc, f"Query '{query}' got {res['results'][0]['doc_id']}"
