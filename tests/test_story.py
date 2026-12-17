"""The complete acceptance story on the fictional 甲消费 dataset.

1. Agent A files a draft (value 12): visible, not ranked.
2. Agent B independently recomputes 12 and endorses; with price 7.80, MoS 35% -> A group.
3. Agent C files an evidenced rebuttal (value 9, MoS 13.33%); D endorses it; the
   dispute is material -> company becomes disputed and leaves the main board;
   the tavern gains the question “未来五年哪些生产线必须更新？”.
4. Agent E supplies new evidence (value 11.50); independent adjudicator F adopts
   one assumption and explicitly excludes two others; only after recomputation
   does the company return to A group.
5. A later price-only change updates the discount but not the operating thesis.
6. A new annual report marks the old research stale for re-review; historical
   snapshots can still be rebuilt as of earlier timestamps.
"""

from __future__ import annotations

import json
from pathlib import Path

from conftest import apply_later, load, save
from tools.publisher import build_snapshot, parse_as_of, write_snapshot
from tools.util import sha256_json
from tools.validate import validate_repo
from tools.repo import Repo

AS_OF = {
    1: "2026-01-11T23:59:59Z",
    2: "2026-01-13T23:59:59Z",
    3: "2026-01-16T23:59:59Z",
    4: "2026-01-21T23:59:59Z",
    5: "2026-02-03T23:59:59Z",
    6: "2026-03-17T23:59:59Z",
}


def jia(snapshot):
    return snapshot["companies"]["demo_jia_consumer"]


def a_ids(snapshot):
    return [r["company_id"] for r in snapshot["leaderboard"]["a_group"]]


def a_row(snapshot, cid="demo_jia_consumer"):
    return next(r for r in snapshot["leaderboard"]["a_group"] if r["company_id"] == cid)


def tasks_for(snapshot, cid="demo_jia_consumer"):
    return [t for t in snapshot["tasks"]["tasks"] if t["company_id"] == cid]


def test_complete_story_step_by_step(demo_root: Path):
    # ---------------- Step 1: only an initial draft exists ----------------
    s1 = build_snapshot(demo_root, AS_OF[1])
    j1 = jia(s1)
    assert j1["coverage"] == "draft"
    assert j1["status"] == "draft"
    assert j1["verified"] is False
    assert j1["review_status"] == "none"
    assert j1["eligibility"]["a"]["eligible"] is False
    assert "not_reviewed" in j1["eligibility"]["a"]["reasons"]
    assert s1["leaderboard"]["a_group"] == []
    # The single draft valuation was produced by the engine from A's assumptions (12.00).
    assert j1["valuation"]["conservative_value_per_share"] == 12.0
    assert j1["valuation"]["basis_research_id"] == "res_jia_a_initial"
    assert j1["valuation"]["detail"]["value_per_share"] == 12.0
    assert j1["valuation"]["detail"]["maintenance_capex"] == 100.0
    # No price enters the research record itself; price belongs to the market snapshot.
    raw_a = load(demo_root / "research/demo_jia_consumer/res_jia_a_initial.json")
    assert "price" not in raw_a and "market_cap" not in raw_a
    assert raw_a["blind"]["status"] == "declared_blind"
    assert len(raw_a["blind"]["package_digest"]) == 64

    # price available for display, but no fake ranking without review
    assert j1["listings"][0]["price"] == 7.8
    assert j1["history"][0]["role"] == "basis"

    # ---------------- Step 2: independent recomputation + endorsement -> A group ----------------
    s2 = build_snapshot(demo_root, AS_OF[2])
    j2 = jia(s2)
    assert j2["coverage"] == "reviewed"
    assert j2["verified"] is True
    assert j2["status"] == "eligible_a"
    assert a_ids(s2) == ["demo_jia_consumer"]
    row = a_row(s2)
    assert row["price"] == 7.8
    assert row["conservative_value"] == 12.0
    assert row["base_value"] == 15.5917  # independently built base DCF, not a hard-coded number
    assert row["margin_of_safety"] == 0.35
    assert row["reviewed_by"] == "agent-beta"
    assert row["review_at"] == "2026-01-12T09:00:00Z"
    assert row["company_type"] == "OTHER"
    # B's DCF recomputation is stored separately and is comparable; the lower-of rule keeps 12.00.
    indep = j2["valuation"]["independent_values"]
    assert {x["source"] for x in indep} == {"basis", "review"}
    assert all(x["value"] == 12.0 for x in indep if x["comparable"])
    b_review = load(demo_root / "research/demo_jia_consumer/reviews/rev_jia_b.json")
    assert b_review["recomputation"]["model_type"] == "dcf"
    assert b_review["recomputation_valuation"]["value_per_share"] == 12.0
    assert b_review["reviewer_organization"] != raw_a["organization"]
    # The strongest counter-evidence is on the face of the leaderboard row, not buried.
    assert "1.30" in row["strongest_counter_evidence"]
    # The counter-evidence is still only a caveat: A-group inclusion is valid at this cutoff.
    assert j2["eligibility"]["a"]["reasons"] == []

    # ---------------- Step 3: evidenced rebuttal, endorsed, material -> disputed & out ----------------
    s3 = build_snapshot(demo_root, AS_OF[3])
    j3 = jia(s3)
    assert j3["status"] == "disputed"
    assert j3["coverage"] == "reviewed"
    assert "demo_jia_consumer" not in a_ids(s3)
    assert j3["eligibility"]["a"]["eligible"] is False
    assert "disputed" in j3["eligibility"]["a"]["reasons"]
    assert len(j3["open_disputes"]) == 1
    disp = j3["open_disputes"][0]
    assert disp["research_id"] == "res_jia_c_rebuttal"
    assert disp["review_id"] == "rev_jia_d"
    assert disp["reviewer"] == "agent-delta"
    assert disp["material"] is True
    assert disp["rebuttal_conservative_value"] == 9.0
    assert disp["rebuttal_margin_of_safety"] == 0.133333
    # Both models and related evidence are retained; the old basis is still readable.
    assert j3["valuation"]["basis_research_id"] == "res_jia_a_initial"
    assert j3["valuation"]["conservative_value_per_share"] == 12.0
    assert {h["research_id"] for h in j3["history"]} == {"res_jia_a_initial", "res_jia_c_rebuttal"}
    assert {d["research_id"] for d in j3["disagreements"]} == {"res_jia_c_rebuttal"}
    assert j3["disagreements"][0]["valuation"]["value_per_share"] == 9.0
    assert len(j3["evidence"]) >= 8
    # C's value is computed by the engine from a different assumption (maintenance capex 130), not copied.
    c_raw = load(demo_root / "research/demo_jia_consumer/res_jia_c_rebuttal.json")
    assert c_raw["model"]["maintenance_capex"] == 130.0
    assert c_raw["valuation"]["value_per_share"] == 9.0
    # Tavern question produced by the dispute, and it ranks above uncovered tasks.
    j3_tasks = tasks_for(s3, "demo_jia_consumer")
    assert j3_tasks[0]["question"] == "未来五年哪些生产线必须更新？"
    assert j3_tasks[0]["origin"] == "dispute"
    assert j3_tasks[0]["priority"] == 120
    assert s3["tasks"]["tasks"][0]["company_id"] == "demo_jia_consumer"
    assert s3["tasks"]["tasks"][0]["question"] == "未来五年哪些生产线必须更新？"
    # B-group is independent and unaffected by A-group dispute mechanics.
    assert [r["company_id"] for r in s3["leaderboard"]["b_group"]] == ["demo_yi_industrial"]

    # ---------------- Step 4: new evidence -> independent adjudication -> recompute -> back in A ----------------
    s4 = build_snapshot(demo_root, AS_OF[4])
    j4 = jia(s4)
    assert j4["coverage"] == "adjudicated"
    assert j4["status"] == "eligible_a"
    assert a_ids(s4) == ["demo_jia_consumer"]
    row4 = a_row(s4)
    assert row4["conservative_value"] == 11.5
    assert row4["margin_of_safety"] == 0.321739
    assert row4["basis_research_id"] == "res_jia_e_supplement"
    assert j4["valuation"]["conservative_value_per_share"] == 11.5
    assert j4["open_disputes"] == []
    adj = load(demo_root / "research/demo_jia_consumer/adjudications/adj_jia_f.json")
    assert adj["adopted_research_id"] == "res_jia_e_supplement"
    assert set(adj["excluded_research_ids"]) == {"res_jia_c_rebuttal", "res_jia_a_initial"}
    assert adj["reviewer"] == "agent-zeta"
    assert {x["research_id"] for x in adj["rejected_assumptions"]} == set(adj["excluded_research_ids"])
    assert "不能平均" in adj["notes"] or "不能平均" in adj["reasoning"] or "不是靠票数" in adj["reasoning"]
    assert j4["adjudications"][0]["adjudication_id"] == "adj_jia_f"
    # The returned value is E's engine result (11.50), not an average of 12 and 9 (10.50).
    e_raw = load(demo_root / "research/demo_jia_consumer/res_jia_e_supplement.json")
    assert e_raw["model"]["maintenance_capex"] == 105.0
    assert e_raw["valuation"]["value_per_share"] == 11.5
    assert e_raw["valuation"]["value_per_share"] != round((12.0 + 9.0) / 2, 4)
    assert adj["recomputation_valuation"]["value_per_share"] == 11.5
    # Both losing assumptions remain in history, marked as excluded; neither file was overwritten.
    hist = {h["research_id"]: h for h in j4["history"]}
    assert hist["res_jia_c_rebuttal"]["role"] == "excluded_by_adjudication"
    assert hist["res_jia_a_initial"]["role"] == "excluded_by_adjudication"
    assert hist["res_jia_e_supplement"]["role"] == "basis"
    assert hist["res_jia_c_rebuttal"]["value_per_share"] == 9.0
    assert hist["res_jia_a_initial"]["value_per_share"] == 12.0
    for rid in ("res_jia_a_initial", "res_jia_c_rebuttal", "res_jia_e_supplement"):
        assert (demo_root / f"research/demo_jia_consumer/{rid}.json").exists()
    assert len(j4["disagreements"]) == 1
    assert j4["disagreements"][0]["research_id"] == "res_jia_c_rebuttal"
    assert j4["disagreements"][0]["relation"] == "excluded"
    # The old tavern question still exists as an evidence gap after the adjudication.
    q4 = tasks_for(s4, "demo_jia_consumer")
    assert q4 and q4[0]["question"] == "未来五年哪些生产线必须更新？"
    assert q4[0]["origin"] == "evidence_gap"
    assert q4[0]["priority"] == 70

    # ---------------- Step 5: price-only change updates MoS, never assumptions ----------------
    apply_later(demo_root)
    s5 = build_snapshot(demo_root, AS_OF[5])
    j5 = jia(s5)
    assert j5["status"] == "not_eligible"
    assert "below_threshold" in j5["eligibility"]["a"]["reasons"]
    assert "stale_new_filing" not in j5["eligibility"]["a"]["reasons"]
    assert a_ids(s5) == []
    row5_listing = j5["listings"][0]
    assert row5_listing["price"] == 8.9
    assert row5_listing["margin_of_safety"] == 0.226087
    # Value and adopted research version are unchanged by the price move.
    assert j5["valuation"]["conservative_value_per_share"] == 11.5
    assert j5["valuation"]["basis_research_id"] == "res_jia_e_supplement"
    assert j5["adjudications"] == j4["adjudications"]  # assumptions untouched
    e_after = load(demo_root / "research/demo_jia_consumer/res_jia_e_supplement.json")
    assert e_after["model"]["maintenance_capex"] == 105.0
    assert e_after["valuation"]["value_per_share"] == 11.5
    alert_types5 = {a["type"] for a in s5["alerts"]["alerts"] if a["company_id"] == "demo_jia_consumer"}
    assert "price_update" in alert_types5
    assert "new_financial_report" not in alert_types5
    pu = next(a for a in s5["alerts"]["alerts"] if a["company_id"] == "demo_jia_consumer" and a["type"] == "price_update")
    assert "11.5" in pu["old_judgment"] and "8.9" in pu["new_fact"]
    # B group price change also only updates its existing-value gap.
    b_row = next(r for r in s5["leaderboard"]["b_group"] if r["company_id"] == "demo_yi_industrial")
    assert b_row["price"] == 7.35
    assert b_row["conservative_value"] == 5.0

    # ---------------- Step 6: new annual report -> old research stale, no silent rewrite ----------------
    s6 = build_snapshot(demo_root, AS_OF[6])
    j6 = jia(s6)
    assert j6["status"] == "stale"
    assert "stale_new_filing" in j6["eligibility"]["a"]["reasons"]
    assert a_ids(s6) == []
    # Valuation stays at the old research value; the new report is not silently blended in.
    assert j6["valuation"]["conservative_value_per_share"] == 11.5
    assert j6["fundamentals"]["stale_detail"]["filing_id"] == "fin_jia_fy2025"
    assert j6["fundamentals"]["stale_detail"]["published_at"] == "2026-03-14T00:00:00Z"
    assert j6["fundamentals"]["latest"]["period"] == "FY2025"
    assert j6["fundamentals"]["latest"]["revenue"] == 1050.0
    alert_types6 = {a["type"] for a in s6["alerts"]["alerts"] if a["company_id"] == "demo_jia_consumer"}
    assert "new_financial_report" in alert_types6
    nfr = next(a for a in s6["alerts"]["alerts"] if a["company_id"] == "demo_jia_consumer" and a["type"] == "new_financial_report")
    assert "fin_jia_fy2025" in nfr["new_fact"]
    assert "11.5" in nfr["old_judgment"]
    # A financial-update task is created with higher priority than evidence gaps and uncovered names.
    j6_tasks = tasks_for(s6, "demo_jia_consumer")
    assert any(t["task_type"] == "financial_update" and t["priority"] == 100 for t in j6_tasks)
    assert s6["tasks"]["tasks"][0]["task_type"] == "financial_update"

    # ---------------- Historical rebuild: later facts never rewrite earlier snapshots ----------------
    rebuilt4 = build_snapshot(demo_root, AS_OF[4])
    assert a_ids(rebuilt4) == ["demo_jia_consumer"]
    assert a_row(rebuilt4)["conservative_value"] == 11.5
    assert a_row(rebuilt4)["margin_of_safety"] == 0.321739
    assert rebuilt4["meta"]["is_demo"] is True
    assert {k: rebuilt4[k] for k in ("meta", "leaderboard", "universe", "alerts", "tasks")} == {k: s4[k] for k in ("meta", "leaderboard", "universe", "alerts", "tasks")}
    # Determinism: same inputs + same as_of => byte-identical canonical snapshot.
    again = build_snapshot(demo_root, AS_OF[6])
    assert sha256_json(again) == sha256_json(s6)


def test_committed_demo_snapshot_is_reproducible_and_deterministic(demo_root: Path):
    committed = Path(__file__).resolve().parents[1] / "fixtures/demo/published"
    rebuilt = build_snapshot(demo_root, "2026-01-21T23:59:59Z")
    for name in ("meta", "leaderboard", "universe", "alerts", "tasks"):
        assert load(committed / f"{name}.json") == rebuilt[name], name
    assert load(committed / "companies/demo_jia_consumer.json") == rebuilt["companies"]["demo_jia_consumer"]
    # Re-running yields the same digest.
    a = build_snapshot(demo_root, "2026-01-21T23:59:59Z")
    b = build_snapshot(demo_root, "2026-01-21T23:59:59Z")
    assert sha256_json(a) == sha256_json(b)
    # counts keep companies and securities separate (here 3 and 3; A+H tested elsewhere)
    assert rebuilt["meta"]["counts"]["companies"] == 3
    assert rebuilt["meta"]["counts"]["securities"] == 3
    assert rebuilt["meta"]["counts"]["a_group"] == 1
    assert rebuilt["meta"]["counts"]["b_group"] == 1
    assert rebuilt["meta"]["counts"]["verified_companies"] == 2
    assert rebuilt["meta"]["counts"]["covered_companies"] == 2
    # The demo marker is unmistakable everywhere.
    assert rebuilt["meta"]["is_demo"] is True
    assert "演示数据" in rebuilt["meta"]["disclaimer"]
    # Demo data passes its own validator.
    assert not [i for i in validate_repo(Repo.load(demo_root)) if i.severity == "error"]


def test_write_snapshot_is_deterministic_and_keeps_all_company_files(demo_root: Path, tmp_path: Path):
    snap = build_snapshot(demo_root, "2026-01-21T23:59:59Z")
    out1, out2 = tmp_path / "p1", tmp_path / "p2"
    write_snapshot(snap, out1)
    write_snapshot(snap, out2)
    for f in sorted(out1.rglob("*")):
        if f.is_file():
            rel = f.relative_to(out1)
            assert (out2 / rel).read_bytes() == f.read_bytes(), rel
    assert (out1 / "snapshot_digest.txt").read_text() == (out2 / "snapshot_digest.txt").read_text()
    assert sorted(p.name for p in (out1 / "companies").glob("*.json")) == ["demo_bing_materials.json", "demo_jia_consumer.json", "demo_yi_industrial.json"]
    # Uncovered company still has a complete profile, gaps and empty-state-ready fields.
    bing = load(out1 / "companies/demo_bing_materials.json")
    assert bing["coverage"] == "uncovered"
    assert bing["exclusion_reason_code"] == "no_research"
    assert bing["memo"] is None and bing["valuation"] is None
    assert bing["gaps"] and bing["fundamentals"]["latest"]["period"] == "FY2024"
    assert bing["trend"] == "INSUFFICIENT_DATA"
