from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import load, save
from tools import research as research_cli
from tools.blind import verify_package_digest
from tools.publisher import build_snapshot
from tools.repo import Repo
from tools.util import keys_present, sha256_json
from tools.validate import BLIND_FORBIDDEN_KEYS, Validator, validate_repo

TASK_JIA = "task_auto_c512914235"


def _draft_from_a(record_path: Path, new_id="res_test_blind", status=None, **overrides) -> dict:
    rec = load(record_path)
    keep = [
        "company_id", "author", "organization", "kind", "prior_version", "target_research_id", "company_type",
        "company_type_rationale", "investment_route", "route_rationale", "thesis", "why_undervalued",
        "strongest_counter_evidence", "key_unknowns", "memo", "evidence_fact_ids", "model", "scenarios", "risk_flags",
        "open_questions", "next_verification_conditions", "b_route", "notes",
    ]
    draft = {k: rec.get(k) for k in keep}
    draft["research_id"] = new_id
    draft["author"] = "agent-new"
    draft["organization"] = "新加入独立研究者"
    draft["kind"] = "valuation"
    draft["prior_version"] = None
    draft["target_research_id"] = None
    if status:
        draft["blind_status"] = status
    draft.update(overrides)
    return draft


def test_prepare_builds_blind_package_without_any_price_or_prior_valuation(demo_root: Path, tmp_path: Path):
    blind = tmp_path / "blind.json"
    rc = research_cli.main([
        "prepare", "--root", str(demo_root), "--company-id", "demo_jia_consumer", "--task-id", TASK_JIA,
        "--data-cutoff", "2026-01-19", "--as-of", "2026-01-21T12:00:00Z", "--out", str(blind),
    ])
    assert rc == 0
    pkg = load(blind)
    assert pkg["package_type"] == "blind_research_package"
    assert pkg["company_id"] == "demo_jia_consumer"
    assert pkg["task"]["task_id"] == TASK_JIA
    assert pkg["task"]["question"] == "未来五年哪些生产线必须更新？"
    # No price, market cap, MoS, valuation, target price, or prior research keys anywhere.
    assert keys_present(pkg, BLIND_FORBIDDEN_KEYS) == []
    text = blind.read_text(encoding="utf-8")
    for forbidden_text in ("7.80", "7.8", "margin_of_safety", "res_jia_a_initial", "res_jia_e_supplement", "12.00", "11.50"):
        assert forbidden_text not in text
    assert verify_package_digest(pkg)
    # Manifest only covers whitelisted input domains and actually-included files.
    for item in pkg["input_manifest"]:
        p = item["path"]
        assert not (p.startswith("market/") or p.startswith("published/") or p.startswith("research/"))
        assert item["sha256"]
    # Facts available at the cutoff: the 2026-01-18 exchange reply is included, nothing later.
    fact_ids = {f["fact_id"] for f in pkg["evidence"]["facts"]}
    assert "fact_jia_exchange_reply_phase1" in fact_ids
    assert all(f.get("published_at", "") <= "2026-01-19T23:59:59Z" for f in pkg["evidence"]["facts"])
    # Package contains no effective 2025 annual report (published 2026-03-14).
    assert all(f["period"] != "FY2025" for f in pkg["fundamentals"])
    # Limits are stated explicitly; no claim of absolute isolation.
    assert "公开仓库无法证明" in pkg["limitations"]
    # Schema + semantic validation passes.
    v = Validator(Repo.load(demo_root))
    v.validate_blind_package(pkg, path=str(blind))
    assert not [i for i in v.issues if i.severity == "error"]
    # Earlier cutoff excludes the Jan 18 exchange reply.
    blind_old = tmp_path / "blind_old.json"
    assert research_cli.main([
        "prepare", "--root", str(demo_root), "--company-id", "demo_jia_consumer", "--data-cutoff", "2026-01-14",
        "--as-of", "2026-01-14T12:00:00Z", "--out", str(blind_old),
    ]) == 0
    old_facts = {f["fact_id"] for f in load(blind_old)["evidence"]["facts"]}
    assert "fact_jia_exchange_reply_phase1" not in old_facts
    assert "fact_jia_equipment_plan_annual" in old_facts


def test_freeze_computes_valuation_and_refuses_price_or_valuation_anchors(demo_root: Path, tmp_path: Path):
    blind = tmp_path / "blind.json"
    assert research_cli.main([
        "prepare", "--root", str(demo_root), "--company-id", "demo_jia_consumer", "--task-id", TASK_JIA,
        "--data-cutoff", "2026-01-19", "--as-of", "2026-01-21T12:00:00Z", "--out", str(blind),
    ]) == 0
    pkg = load(blind)
    draft = _draft_from_a(demo_root / "research/demo_jia_consumer/res_jia_a_initial.json")
    draft_file = tmp_path / "draft.json"
    save(draft_file, draft)
    out = tmp_path / "record.json"
    rc = research_cli.main([
        "freeze", "--root", str(demo_root), "--package", str(blind), "--draft", str(draft_file),
        "--created-at", "2026-01-21T13:00:00Z", "--out", str(out),
    ])
    assert rc == 0
    rec = load(out)
    assert rec["valuation"]["value_per_share"] == 12.0  # computed by engine, not present in draft
    assert rec["valuation"]["engine_version"] == rec["engine_version"]
    assert set(rec["scenario_valuations"]) == {"base", "stress"}
    assert rec["scenario_valuations"]["base"]["value_per_share"] == pytest.approx(15.591654)
    assert rec["blind"]["status"] == "declared_blind"
    assert rec["blind"]["package_digest"] == pkg["content_digest"]
    assert rec["data_cutoff"] == "2026-01-19"
    assert "valuation" not in draft

    # A draft that smuggles in a target price or valuation is rejected.
    for bad_key, bad_value in (("price", 7.8), ("target_price", 13.0), ("valuation", {"value_per_share": 20}), ("margin_of_safety", 0.5)):
        bad = dict(draft)
        bad[bad_key] = bad_value
        bad_file = tmp_path / f"bad_{bad_key}.json"
        save(bad_file, bad)
        bad_out = tmp_path / f"bad_{bad_key}_out.json"
        assert research_cli.main([
            "freeze", "--root", str(demo_root), "--package", str(blind), "--draft", str(bad_file),
            "--created-at", "2026-01-21T13:00:00Z", "--out", str(bad_out),
        ]) != 0
        assert not bad_out.exists()

    # Tampering with package contents invalidates the digest -> freeze refuses.
    tampered = load(blind)
    tampered["fundamentals"][0]["values"]["revenue"] = 9999
    tampered_file = tmp_path / "tampered.json"
    save(tampered_file, tampered)
    assert not verify_package_digest(tampered)
    assert research_cli.main([
        "freeze", "--root", str(demo_root), "--package", str(tampered_file), "--draft", str(draft_file),
        "--created-at", "2026-01-21T13:00:00Z", "--out", str(tmp_path / "never.json"),
    ]) != 0
    # Package with a removed forbidden key but updated digest (e.g. price injected) is rejected by schema/leak check.
    leak = load(blind)
    leak["price"] = 7.8
    leak["content_digest"] = sha256_json({k: v for k, v in leak.items() if k != "content_digest"})
    leak_file = tmp_path / "leak.json"
    save(leak_file, leak)
    assert research_cli.main([
        "freeze", "--root", str(demo_root), "--package", str(leak_file), "--draft", str(draft_file),
        "--created-at", "2026-01-21T13:00:00Z", "--out", str(tmp_path / "never2.json"),
    ]) != 0

    # Honest non-blind declarations are allowed and recorded.
    draft_known = _draft_from_a(demo_root / "research/demo_jia_consumer/res_jia_a_initial.json", new_id="res_test_known", status="price_known")
    known_file = tmp_path / "draft_known.json"
    save(known_file, draft_known)
    out_known = tmp_path / "record_known.json"
    assert research_cli.main([
        "freeze", "--root", str(demo_root), "--package", str(blind), "--draft", str(known_file),
        "--created-at", "2026-01-21T13:00:00Z", "--out", str(out_known),
    ]) == 0
    assert load(out_known)["blind"]["status"] == "price_known"


def test_submit_is_append_only_and_validates(demo_root: Path, tmp_path: Path):
    blind = tmp_path / "blind.json"
    assert research_cli.main([
        "prepare", "--root", str(demo_root), "--company-id", "demo_jia_consumer", "--task-id", TASK_JIA,
        "--data-cutoff", "2026-01-19", "--as-of", "2026-01-21T12:00:00Z", "--out", str(blind),
    ]) == 0
    draft = _draft_from_a(demo_root / "research/demo_jia_consumer/res_jia_a_initial.json", new_id="res_test_append")
    draft_file, out = tmp_path / "draft.json", tmp_path / "record.json"
    save(draft_file, draft)
    assert research_cli.main([
        "freeze", "--root", str(demo_root), "--package", str(blind), "--draft", str(draft_file),
        "--created-at", "2026-01-21T13:00:00Z", "--out", str(out),
    ]) == 0
    assert research_cli.main(["submit", "--root", str(demo_root), "--record", str(out)]) == 0
    dest = demo_root / "research/demo_jia_consumer/res_test_append.json"
    assert dest.exists()
    before = dest.read_bytes()
    # Second submit with same ID must refuse to overwrite the first version.
    assert research_cli.main(["submit", "--root", str(demo_root), "--record", str(out)]) != 0
    assert dest.read_bytes() == before
    # Existing history is untouched too.
    assert (demo_root / "research/demo_jia_consumer/res_jia_a_initial.json").exists()
    errors = [i for i in validate_repo(Repo.load(demo_root)) if i.severity == "error"]
    assert errors == []
    # Before any independent review, the newly submitted version is only a draft even though dated later.
    snap = build_snapshot(demo_root, "2026-01-21T23:59:59Z")
    j = snap["companies"]["demo_jia_consumer"]
    assert j["coverage"] == "draft"
    assert j["status"] == "draft"
    assert "demo_jia_consumer" not in [r["company_id"] for r in snap["leaderboard"]["a_group"]]


def test_blind_digest_is_deterministic(demo_root: Path, tmp_path: Path):
    outs = []
    for i in range(2):
        p = tmp_path / f"blind{i}.json"
        assert research_cli.main([
            "prepare", "--root", str(demo_root), "--company-id", "demo_jia_consumer", "--task-id", TASK_JIA,
            "--data-cutoff", "2026-01-19", "--as-of", "2026-01-21T12:00:00Z", "--package-id", "fixed", "--out", str(p),
        ]) == 0
        outs.append(load(p))
    assert outs[0]["content_digest"] == outs[1]["content_digest"]
