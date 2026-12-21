"""Tests for curated Buffett/Munger/Duan Yongping qb-build-v1 valuations."""

from __future__ import annotations

import json
from pathlib import Path

from analysis.run_maogugu_dcf import (
    CGB_10Y_YIELD,
    CURATED_CASES,
    load_company_securities,
    run_case_for_security,
)


def test_curated_maogugu_cases_all_valid():
    assert len(CURATED_CASES) == 16
    for case in CURATED_CASES:
        secs = load_company_securities(case["issuer_id"])
        assert secs, f"missing securities for {case['issuer_id']}"
        for sec in secs:
            res = run_case_for_security(case, sec, CGB_10Y_YIELD)
            assert res["valuation_status"] == "OK", (
                f"{sec['ticker']} failed: {res.get('valuation_reason')}"
            )
            assert res["discount_rate"] == CGB_10Y_YIELD
            assert len(res["yearly_schedule"]) == 10
            assert res["intrinsic_value_per_share"] > 0


def test_generated_maogugu_artifacts_match_curated_count():
    repo_root = Path(__file__).resolve().parent.parent
    results = json.loads((repo_root / "analysis/buffett_maogugu_results.json").read_text(encoding="utf-8"))
    assert len(results) == len(CURATED_CASES)
    md_text = (repo_root / "analysis/buffett_maogugu_summary.md").read_text(encoding="utf-8")
    assert "605305.SH" in md_text
    assert "1.5033%" in md_text
