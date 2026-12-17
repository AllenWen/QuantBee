from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from conftest import apply_later, load, save
from tools.math_kit import compute_valuation
from tools.publisher import build_snapshot
from tools.repo import Repo
from tools.util import sha256_json, write_json
from tools.validate import validate_repo

AS_OF_2 = "2026-01-13T23:59:59Z"
AS_OF_4 = "2026-01-21T23:59:59Z"
JIA_A = "research/demo_jia_consumer/res_jia_a_initial.json"
B_REVIEW = "research/demo_jia_consumer/reviews/rev_jia_b.json"
C_REBUTTAL = "research/demo_jia_consumer/res_jia_c_rebuttal.json"
E_SUPPLEMENT = "research/demo_jia_consumer/res_jia_e_supplement.json"
ADJ = "research/demo_jia_consumer/adjudications/adj_jia_f.json"


def error_codes(root: Path) -> list[str]:
    return [i.code for i in validate_repo(Repo.load(root)) if i.severity == "error"]


def test_dual_listing_company_counted_once_securities_counted_separately_with_fx(demo_root: Path):
    # Add an H-share listing for the SAME company (A+H style), HKD quoted.
    h = {
        "schema_version": "1.0", "security_id": "DEMO_JIA_H", "company_id": "demo_jia_consumer", "code": "DEMO01H", "name": "甲消费 H（演示）",
        "market": "DEMO", "board": "MAIN", "currency": "HKD", "is_primary": False, "share_ratio": 1.0, "listed_at": "2021-05-01",
        "status": "listed", "stock_connect": "southbound", "stock_connect_effective_date": "2021-06-01", "source": "demo_fixture", "security_type": "ordinary_share",
    }
    save(demo_root / "universe/securities/DEMO_JIA_H.json", h)
    save(demo_root / "market/fx/fx_2026-01-20.json", {
        "schema_version": "1.0", "snapshot_id": "fx_2026-01-20", "as_of": "2026-01-20T00:00:00Z", "base": "CNY",
        "rates_to_cny": {"CNY": 1.0, "HKD": 0.92}, "source": "demo_fixture", "license": "CC0-1.0-demo-fictional",
    })
    save(demo_root / "market/prices/px_hkd_2026-01-20.json", {
        "schema_version": "1.0", "snapshot_id": "px_hkd_2026-01-20", "as_of": "2026-01-20T08:00:00Z", "source": "demo_fixture", "license": "CC0-1.0-demo-fictional",
        "quotes": [{"security_id": "DEMO_JIA_H", "price": 6.10, "currency": "HKD", "as_of": "2026-01-20T08:00:00Z"}],
    })
    assert error_codes(demo_root) == []
    snap = build_snapshot(demo_root, AS_OF_4)
    assert snap["meta"]["counts"]["companies"] == 3
    assert snap["meta"]["counts"]["securities"] == 4
    rows = [r for r in snap["leaderboard"]["a_group"] if r["company_id"] == "demo_jia_consumer"]
    assert len(rows) == 1  # one company, never double-counted
    row = rows[0]
    assert row["listings_count"] == 2
    assert row["security_id"] == "DEMO_JIA_A" and row["currency"] == "CNY"
    assert row["margin_of_safety"] == 0.321739  # ranking uses the primary listing
    j = snap["companies"]["demo_jia_consumer"]
    assert len(j["securities"]) == 2 and len(j["listings"]) == 2
    by_id = {x["security_id"]: x for x in j["listings"]}
    assert by_id["DEMO_JIA_A"]["price"] == 7.8 and by_id["DEMO_JIA_A"]["margin_of_safety"] == 0.321739
    # HKD listing: value 11.50 CNY / 0.92 = 12.50 HKD; price 6.10 HKD; MoS 51.2%.
    assert by_id["DEMO_JIA_H"]["currency"] == "HKD"
    assert by_id["DEMO_JIA_H"]["price"] == 6.10
    assert by_id["DEMO_JIA_H"]["conservative_value"] == 12.5
    assert by_id["DEMO_JIA_H"]["margin_of_safety"] == 0.512
    assert by_id["DEMO_JIA_H"]["stock_connect_effective_date"] == "2021-06-01"

    # Missing FX: no fake discount on the HKD listing; primary CNY listing unaffected.
    (demo_root / "market/fx/fx_2026-01-20.json").unlink()
    snap_no_fx = build_snapshot(demo_root, AS_OF_4)
    j2 = snap_no_fx["companies"]["demo_jia_consumer"]
    h2 = next(x for x in j2["listings"] if x["security_id"] == "DEMO_JIA_H")
    assert h2["conservative_value"] is None
    assert h2["margin_of_safety"] is None
    assert "fx_missing" in h2["reasons"]
    assert snap_no_fx["leaderboard"]["a_group"][0]["margin_of_safety"] == 0.321739

    # If the HKD listing is made primary, missing FX must exclude the company entirely.
    a = load(demo_root / "universe/securities/DEMO_JIA_A.json")
    h3 = load(demo_root / "universe/securities/DEMO_JIA_H.json")
    a["is_primary"] = False
    h3["is_primary"] = True
    save(demo_root / "universe/securities/DEMO_JIA_A.json", a)
    save(demo_root / "universe/securities/DEMO_JIA_H.json", h3)
    snap_h_primary = build_snapshot(demo_root, AS_OF_4)
    j3 = snap_h_primary["companies"]["demo_jia_consumer"]
    assert j3["in_a_group"] is False
    assert "fx_missing" in j3["eligibility"]["a"]["reasons"]
    assert "demo_jia_consumer" not in [r["company_id"] for r in snap_h_primary["leaderboard"]["a_group"]]
    assert j3["listings"][0]["security_id"] == "DEMO_JIA_H"


def test_stale_fx_rate_also_blocks_a_fake_discount(demo_root: Path):
    save(demo_root / "universe/securities/DEMO_JIA_H.json", {
        "schema_version": "1.0", "security_id": "DEMO_JIA_H", "company_id": "demo_jia_consumer", "code": "DEMO01H", "name": "甲消费 H（演示）",
        "market": "DEMO", "board": "MAIN", "currency": "HKD", "is_primary": True, "share_ratio": 1.0, "listed_at": "2021-05-01",
        "status": "listed", "stock_connect": None, "stock_connect_effective_date": None, "source": "demo_fixture", "security_type": "ordinary_share",
    })
    a = load(demo_root / "universe/securities/DEMO_JIA_A.json")
    a["is_primary"] = False
    save(demo_root / "universe/securities/DEMO_JIA_A.json", a)
    save(demo_root / "market/fx/fx_old.json", {
        "schema_version": "1.0", "snapshot_id": "fx_old", "as_of": "2026-01-01T00:00:00Z", "base": "CNY",
        "rates_to_cny": {"CNY": 1.0, "HKD": 0.92}, "source": "demo_fixture", "license": "CC0-1.0-demo-fictional",
    })
    save(demo_root / "market/prices/px_hkd_2026-01-20.json", {
        "schema_version": "1.0", "snapshot_id": "px_hkd_2026-01-20", "as_of": "2026-01-20T08:00:00Z", "source": "demo_fixture", "license": "CC0-1.0-demo-fictional",
        "quotes": [{"security_id": "DEMO_JIA_H", "price": 6.10, "currency": "HKD", "as_of": "2026-01-20T08:00:00Z"}],
    })
    snap = build_snapshot(demo_root, AS_OF_4)
    j = snap["companies"]["demo_jia_consumer"]
    assert "fx_stale" in j["eligibility"]["a"]["reasons"]
    assert j["listings"][0]["margin_of_safety"] is None
    assert "demo_jia_consumer" not in [r["company_id"] for r in snap["leaderboard"]["a_group"]]


def test_non_positive_or_meaningless_valuation_cannot_be_rescued_by_reviewer(demo_root: Path):
    rec = load(demo_root / JIA_A)
    rec["model"]["normalized_ebit"] = -150.0
    rec["valuation"] = compute_valuation(rec["model"], "non_financial")
    rec["scenario_valuations"] = {k: compute_valuation(m, "non_financial") for k, m in rec["scenarios"].items()}
    save(demo_root / JIA_A, rec)
    assert rec["valuation"]["applicable"] is False
    assert error_codes(demo_root) == []
    snap = build_snapshot(demo_root, AS_OF_2)
    j = snap["companies"]["demo_jia_consumer"]
    assert j["in_a_group"] is False
    assert j["valuation"]["conservative_value_per_share"] is None
    assert "valuation_not_meaningful" in j["eligibility"]["a"]["reasons"]
    review_entry = next(x for x in j["valuation"]["independent_values"] if x["source"] == "review")
    assert review_entry["reason"] == "basis_not_meaningful"
    assert review_entry["value"] == 12.0  # shown for transparency but NOT used to rescue the basis
    assert snap["leaderboard"]["a_group"] == []
    assert j["listings"][0]["margin_of_safety"] is None


def test_lower_of_independent_comparable_valuations_is_used(demo_root: Path):
    # B's independent recomputation is lower (11.25) than the author's 12.00.
    rev = load(demo_root / B_REVIEW)
    model = dict(
        model_type="epv", scenario="independent_recomputation", currency="CNY", normalized_ebit=190, tax_rate=0.25,
        depreciation_amortization=60, maintenance_capex=100, wacc=0.10, excess_cash=200, non_operating_assets=0,
        debt=100, minority_interest=0, other_claims=0, diluted_shares=100,
    )
    rev["recomputation"] = model
    rev["recomputation_valuation"] = compute_valuation(model, "non_financial")
    assert rev["recomputation_valuation"]["value_per_share"] == 11.25
    save(demo_root / B_REVIEW, rev)
    assert error_codes(demo_root) == []
    snap = build_snapshot(demo_root, AS_OF_2)
    row = snap["leaderboard"]["a_group"][0]
    assert row["conservative_value"] == 11.25
    assert row["margin_of_safety"] == round(1 - 7.8 / 11.25, 6)
    j = snap["companies"]["demo_jia_consumer"]
    vals = {(x["source"], x["value"]) for x in j["valuation"]["independent_values"] if x["comparable"]}
    assert ("basis", 12.0) in vals and ("review", 11.25) in vals
    assert "较低" in j["valuation"]["min_rule"] or "较低" in j["valuation"]["min_rule"]


def test_invalid_perpetuity_growth_is_rejected_and_excluded(demo_root: Path):
    bad = load(demo_root / JIA_A)
    new = copy.deepcopy(bad)
    new["research_id"] = "res_jia_bad_growth"
    new["kind"] = "update"
    new["prior_version"] = "res_jia_a_initial"
    new["created_at"] = "2026-01-12T10:00:00Z"
    new["model"] = {
        "model_type": "dcf", "currency": "CNY", "revenue_base": 1000, "tax_rate": 0.25, "wacc": 0.10, "terminal_growth": 0.10,
        "excess_cash": 200, "non_operating_assets": 0, "debt": 100, "minority_interest": 0, "other_claims": 0, "diluted_shares": 100,
        "projection_years": [dict(revenue_growth=0.0, ebit_margin=0.20, da_pct_revenue=0.06, capex_pct_revenue=0.10, nwc_change_pct_incremental_revenue=0.0)],
    }
    new["valuation"] = {"engine_version": "qb-math-1.0.0", "status": "BROKEN"}
    new["scenarios"] = {}
    new["scenario_valuations"] = {}
    save(demo_root / "research/demo_jia_consumer/res_jia_bad_growth.json", new)
    codes = error_codes(demo_root)
    assert "MATH_INVALID" in codes
    snap = build_snapshot(demo_root, AS_OF_2)
    assert snap["meta"]["validation"]["excluded_invalid_records"]["research"] == ["res_jia_bad_growth"]
    # The valid previous version still stands at this cutoff; the bad update did not enter valuation.
    j = snap["companies"]["demo_jia_consumer"]
    assert j["valuation"]["basis_research_id"] == "res_jia_a_initial"
    assert j["in_a_group"] is True
    assert snap["leaderboard"]["a_group"][0]["conservative_value"] == 12.0


def test_filing_corrections_apply_only_from_publication_and_never_rewrite_history(demo_root: Path):
    fpath = demo_root / "fundamentals/demo_jia_consumer/filings/fin_jia_fy2024.json"
    f = load(fpath)
    f["corrections"] = [{
        "published_at": "2026-02-10T00:00:00Z", "reason": "重述收入确认口径（虚构演示）", "fields": {"revenue": 900.0},
        "source_fact_id": "fact_jia_fy2024_revenue",
    }]
    save(fpath, f)
    assert error_codes(demo_root) == []
    # Before the correction's public date: original 1000 stands, snapshot unchanged.
    before = build_snapshot(demo_root, AS_OF_4)
    jb = before["companies"]["demo_jia_consumer"]
    fy24_b = next(x for x in jb["fundamentals"]["annual_series"] if x["period"] == "FY2024")
    assert fy24_b["revenue"] == 1000.0
    assert jb["in_a_group"] is True and jb["valuation"]["conservative_value_per_share"] == 11.5
    # After the correction's public date: effective data changes, old research becomes stale.
    apply_later(demo_root)
    after = build_snapshot(demo_root, "2026-02-20T23:59:59Z")
    ja = after["companies"]["demo_jia_consumer"]
    fy24_a = next(x for x in ja["fundamentals"]["annual_series"] if x["period"] == "FY2024")
    assert fy24_a["revenue"] == 900.0
    assert fy24_a["published_at"] == "2026-02-10T00:00:00Z"
    assert "stale_new_filing" in ja["eligibility"]["a"]["reasons"]
    assert ja["fundamentals"]["stale_detail"]["kind"] == "correction"
    assert ja["fundamentals"]["stale_detail"]["filing_id"] == "fin_jia_fy2024"
    # Old valuation is not silently rewritten; historical Jan-21 snapshot still sees 1000 and stays eligible.
    assert ja["valuation"]["conservative_value_per_share"] == 11.5
    rebuilt = build_snapshot(demo_root, AS_OF_4)
    fy24_r = next(x for x in rebuilt["companies"]["demo_jia_consumer"]["fundamentals"]["annual_series"] if x["period"] == "FY2024")
    assert fy24_r["revenue"] == 1000.0
    assert rebuilt["leaderboard"]["a_group"][0]["conservative_value"] == 11.5
    assert rebuilt["leaderboard"]["a_group"][0]["margin_of_safety"] == 0.321739


def test_demo_data_cannot_enter_real_published_board(demo_root: Path):
    cfg = load(demo_root / "config.json")
    cfg["data_mode"] = "real"
    save(demo_root / "config.json", cfg)
    codes = error_codes(demo_root)
    assert "DEMO_DATA_IN_REAL_ROOT" in codes
    # Even if someone flips data_status/tags, the DEMO market still reveals the fictional listing.
    comp = load(demo_root / "universe/companies/demo_jia_consumer.json")
    comp["data_status"] = "real"
    comp["tags"] = ["consumer"]
    save(demo_root / "universe/companies/demo_jia_consumer.json", comp)
    assert "DEMO_DATA_IN_REAL_ROOT" in error_codes(demo_root)
    snap = build_snapshot(demo_root, AS_OF_4)
    assert snap["leaderboard"]["a_group"] == []
    assert snap["leaderboard"]["b_group"] == []
    assert snap["meta"]["counts"]["companies"] == 0
    assert snap["meta"]["validation"]["blocked_companies"]
    # And the publish CLI (trusted path) refuses outright without explicitly ignoring invalid records.
    import tools.publish as publish_cli

    assert publish_cli.main(["--root", str(demo_root), "--out", str(demo_root.parent / "out")]) == 2


def test_empty_real_root_builds_clear_empty_state(demo_root: Path, tmp_path: Path):
    empty = tmp_path / "empty_real"
    write_json(empty / "config.json", {**load(demo_root / "config.json"), "data_mode": "real"})
    assert error_codes(empty) == []
    snap = build_snapshot(empty, "2026-01-21T23:59:59Z")
    assert snap["meta"]["is_demo"] is False
    assert snap["meta"]["counts"]["companies"] == 0 and snap["meta"]["counts"]["securities"] == 0
    assert snap["leaderboard"]["a_group"] == [] and snap["leaderboard"]["b_group"] == []
    assert snap["universe"]["entries"] == [] and snap["tasks"]["tasks"] == []
    assert "不构成投资建议" in snap["meta"]["disclaimer"]
    assert "演示数据" not in snap["meta"]["disclaimer"]


def test_disabled_source_is_detected_and_tainted_research_is_excluded(demo_root: Path):
    save(demo_root / "evidence/disabled/src_jia_ar2024_notes.json", {
        "schema_version": "1.0", "source_id": "src_jia_ar2024_notes", "disabled_at": "2026-01-21T00:00:00Z",
        "reason": "演示：发现来源文档与官方存档不一致", "disabled_by": "maintainer",
    })
    codes = error_codes(demo_root)
    assert "SOURCE_DISABLED" in codes
    snap = build_snapshot(demo_root, AS_OF_2)
    assert snap["leaderboard"]["a_group"] == []
    assert "res_jia_a_initial" in snap["meta"]["validation"]["excluded_invalid_records"]["research"]
    assert snap["companies"]["demo_jia_consumer"]["status"] == "uncovered"


def test_forbidden_source_type_is_detected_and_cannot_support_a_conclusion(demo_root: Path):
    src = load(demo_root / "evidence/sources/src_jia_ar2024_notes.json")
    src["source_type"] = "sell_side_research"
    save(demo_root / "evidence/sources/src_jia_ar2024_notes.json", src)
    codes = error_codes(demo_root)
    assert "FORBIDDEN_SOURCE_TYPE" in codes
    assert "FORBIDDEN_SOURCE" in codes
    snap = build_snapshot(demo_root, AS_OF_2)
    assert snap["leaderboard"]["a_group"] == []
    assert "res_jia_a_initial" in snap["meta"]["validation"]["excluded_invalid_records"]["research"]


def test_missing_citation_blocks_reliance_on_the_record(demo_root: Path):
    rec = load(demo_root / E_SUPPLEMENT)
    rec["evidence_fact_ids"] = [f for f in rec["evidence_fact_ids"] if f != "fact_jia_exchange_reply_phase1"]
    rec["evidence_fact_ids"].append("fact_does_not_exist")
    save(demo_root / E_SUPPLEMENT, rec)
    assert "MISSING_FACT" in error_codes(demo_root)
    snap = build_snapshot(demo_root, AS_OF_4)
    j = snap["companies"]["demo_jia_consumer"]
    assert "res_jia_e_supplement" in snap["meta"]["validation"]["excluded_invalid_records"]["research"]
    # Without E's valid evidence, F's adjudication cannot take effect; the C dispute remains open.
    assert j["status"] == "disputed"
    assert snap["leaderboard"]["a_group"] == []
    assert j["adjudications"] == []


def test_self_review_and_same_organization_are_detected(demo_root: Path):
    rev = load(demo_root / B_REVIEW)
    rev["reviewer"] = "agent-alpha"
    rev["reviewer_organization"] = "蜂巢独立研究"
    save(demo_root / B_REVIEW, rev)
    codes = error_codes(demo_root)
    assert "SELF_REVIEW" in codes
    assert "NOT_INDEPENDENT_SAME_ORGANIZATION" in codes
    snap = build_snapshot(demo_root, AS_OF_2)
    j = snap["companies"]["demo_jia_consumer"]
    assert j["coverage"] == "draft"
    assert j["in_a_group"] is False
    assert snap["leaderboard"]["a_group"] == []
    assert "rev_jia_b" in snap["meta"]["validation"]["excluded_invalid_records"]["reviews"]


def test_tampered_math_result_is_detected_and_excluded(demo_root: Path):
    rec = load(demo_root / JIA_A)
    rec["valuation"]["value_per_share"] = 15.0
    rec["valuation"]["equity_value"] = 1500.0
    save(demo_root / JIA_A, rec)
    codes = error_codes(demo_root)
    assert "MATH_TAMPERED" in codes
    snap = build_snapshot(demo_root, AS_OF_2)
    assert snap["leaderboard"]["a_group"] == []
    assert "res_jia_a_initial" in snap["meta"]["validation"]["excluded_invalid_records"]["research"]
    assert snap["companies"]["demo_jia_consumer"]["status"] == "uncovered"


def test_duplicate_citations_count_one_source_and_company_rules_hold(demo_root: Path):
    snap = build_snapshot(demo_root, AS_OF_4)
    j = snap["companies"]["demo_jia_consumer"]
    ev = j["evidence"]
    summary = j["evidence_summary"]
    assert summary["cited_fact_count"] == len(ev)
    assert summary["distinct_source_count"] == len({e["source"]["source_id"] for e in ev})
    assert summary["distinct_source_count"] < summary["cited_fact_count"]  # many facts, fewer sources
    assert set(summary["distinct_sources"]) == {e["source"]["source_id"] for e in ev}
    assert {e["source"]["source_type"] for e in ev} <= {"statutory_filing", "filing_notes", "exchange_reply"}
    assert "来源白名单只检查出处" in summary["note"]
    # Every key fact carries locator/unit/period/publication time.
    for e in ev:
        assert e["locator"] and e["unit"] and e["period"] and e["published_at"] and e["source"]["url"]
    memo = j["memo"]
    for k in ("buffett", "munger", "duan", "li_lu"):
        assert len(memo["memo"][k]) > 30
    assert memo["company_type"] == "OTHER"
    assert memo["investment_route"] == "VALUE"
    # A and B are separate dimensions, not collapsed into a score.
    assert "score" not in j and "rating" not in j
