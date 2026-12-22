"""研究事实层：追加式提交、身份约束、哈希绑定与任务校验。

合成数据只存在于本文件的 tmp_path 夹具中，绝不写入真实 data/。
"""

import hashlib
import json
from pathlib import Path

import pytest

from engine import records

#: 归档原文的 SHA-256，在 base_world 写入真实字节后填充
SOURCE_SHAS: list[str] = []


def write(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def base_world(root: Path) -> None:
    """两家发行主体、两只证券、两年财务与一份当日价格；无任务、无研究、无复核。"""
    global SOURCE_SHAS
    SOURCE_SHAS = []
    (root / "sources").mkdir(parents=True, exist_ok=True)
    for index, content in enumerate([
        b"%PDF-1.4 test fixture original disclosure\n",
        b"%PDF-1.4 test fixture interim disclosure\n",
    ]):
        sha = hashlib.sha256(content).hexdigest()
        (root / "sources" / f"{sha}.pdf").write_bytes(content)
        SOURCE_SHAS.append(sha)
    write(root / "issuers" / "alpha.json", {
        "issuer_id": "alpha", "name": "甲公司", "name_en": None, "sector": "制造业",
        "is_financial_or_reit": False, "ir_hosts": ["alpha-ir.example.com"],
    })
    write(root / "issuers" / "beta.json", {
        "issuer_id": "beta", "name": "乙银行", "name_en": None, "sector": "货币金融服务",
        "is_financial_or_reit": True, "ir_hosts": [],
    })
    write(root / "securities" / "000001.SZ.json", {
        "issuer_id": "alpha", "ticker": "000001.SZ", "exchange": "SZSE",
        "market": "A_SHARE", "currency": "CNY", "track": "OTHER",
    })
    write(root / "securities" / "000002.SZ.json", {
        "issuer_id": "beta", "ticker": "000002.SZ", "exchange": "SZSE",
        "market": "A_SHARE", "currency": "CNY", "track": "OTHER",
    })
    write(root / "financials" / "alpha.json", {
        "issuer_id": "alpha", "currency": "CNY", "unit": "UNIT",
        "financials": [
            {"year": 2023, "period_end": "2023-12-31", "available_on": "2024-04-20",
             "revenue": 900.0, "ocf": 100.0, "capex": 20.0, "ebit": 90.0, "tax_rate": 0.25,
             "da": 30.0, "net_cash": 30.0, "net_income": 54.0, "deduct_net_income": 54.0,
             "roic": 0.20, "roe": 0.18},
            {"year": 2024, "period_end": "2024-12-31", "available_on": "2025-04-20",
             "revenue": 1000.0, "ocf": 120.0, "capex": 20.0, "ebit": 100.0, "tax_rate": 0.25,
             "da": 30.0, "net_cash": 40.0, "net_income": 60.0, "deduct_net_income": 60.0,
             "roic": 0.20, "roe": 0.18},
            {"year": 2025, "period_end": "2025-12-31", "available_on": "2026-04-20",
             "revenue": 1100.0, "ocf": 140.0, "capex": 20.0, "ebit": 110.0, "tax_rate": 0.25,
             "da": 30.0, "net_cash": 50.0, "net_income": 66.0, "deduct_net_income": 66.0,
             "roic": 0.20, "roe": 0.18},
        ],
        "data_quality": {"sources": ["test"], "synced_at": "2026-12-01T00:00:00Z"},
    })
    write(root / "financials" / "beta.json", {
        "issuer_id": "beta", "currency": "CNY", "unit": "UNIT",
        "financials": [
            {"year": 2025, "period_end": "2025-12-31", "available_on": "2026-04-20",
             "revenue": 900.0, "ocf": 80.0, "capex": 10.0},
        ],
        "data_quality": {"sources": ["test"], "synced_at": "2026-12-01T00:00:00Z"},
    })
    write(root / "prices" / "000001.SZ" / "2026-12-18.json", {
        "ticker": "000001.SZ", "currency": "CNY", "price_date": "2026-12-18",
        "price": 12.0, "shares_outstanding": 100.0, "price_source": "test_qt",
        "price_unit": "PER_SHARE", "share_unit": "SHARE",
    })


def valuation_task(root: Path, issuer="alpha", task_id="task-v1", lens="VALUATION",
                   decision_as_of="2026-06-30", status="OPEN") -> Path:
    return write(root / "tasks" / f"{task_id}.json", {
        "task_id": task_id, "issuer_id": issuer,
        "question": "按保守假设折现后当前证券是否便宜？" if lens != "DURABILITY"
        else "公司是否已经形成长期经营优势，优势依靠什么维持？",
        "research_lens": lens, "decision_as_of": decision_as_of,
        "required_evidence": ["最近年度报告的现金流量表与附注"],
        "acceptance_criteria": ["每条判断可追溯证据编号"],
        "status": status, "created_on": "2026-06-01",
    })


def evidence(values=None, *, disclosed_on="2026-04-25", eid="e1", source=0) -> dict:
    return {
        "id": eid, "doc_type": "annual_report", "title": "甲公司 2025 年年度报告",
        "publisher": "甲公司", "url": f"https://static.cninfo.com.cn/finalpage/2026-04-25/{eid}.PDF",
        "sha256": SOURCE_SHAS[source], "disclosed_on": disclosed_on, "period": "FY2025",
        "locator": "第 10 页现金流量表", "note": "合并口径，单位为元。",
        "currency": "CNY", "unit": "UNIT", "values": values or {},
    }


_UNSET = object()


def draft(root: Path, *, research_id="r1", author="agent-a", task_id="task-v1",
          lens="VALUATION", created_on="2026-07-01", decision_as_of="2026-06-30",
          values=None, evid=None, conclusions=None, claims=None,
          discount_rate=0.10, growth=0.0, method="ocf_minus_capex", period_end="2025-12-31",
          parent=None, task_decision_as_of=None, issuer="alpha", create_task=True,
          assumptions=None, calc=_UNSET) -> dict:
    if values is None and lens in ("VALUATION", "BOTH"):
        values = {"ocf": 140.0, "capex": 20.0} if method == "ocf_minus_capex" else \
            {"ebit": 110.0, "da": 30.0, "capex": 20.0}
    evid = [evidence(values)] if evid is None else evid
    if assumptions is None:
        assumptions = {"method": method, "discount_rate": discount_rate, "base_growth_rate": growth,
                       "net_cash_policy": "EXCLUDE",
                       "rationale": "以最近年报经营现金净额扣全部购建付现；折现率为情景假设。"}
        if method == "epv_ebit":
            assumptions.update(tax_rate=0.25, maintenance_fraction=0.5)
    if calc is _UNSET:
        calc = None
        if lens in ("VALUATION", "BOTH"):
            from engine import math_dcf
            vals = values or {}
            if method == "ocf_minus_capex":
                oe = math_dcf.owner_earnings_from_ocf(vals["ocf"], vals["capex"])
            else:
                oe = math_dcf.owner_earnings_epv(vals["ebit"], 0.25, da=vals.get("da") or 0.0,
                                                 maintenance_capex=vals["capex"] * 0.5)
            calc = {"formula": "qb-dcf-v1", "currency": "CNY", "unit": "UNIT",
                    "owner_earnings": round(oe, 2),
                    "conservative_dcf": round(math_dcf.conservative_dcf(oe, discount_rate), 2),
                    "base_dcf": round(math_dcf.base_dcf(oe, discount_rate, growth), 2)}
    if conclusions is None:
        conclusions = {}
        if lens in ("DURABILITY", "BOTH"):
            conclusions["DURABILITY"] = {"status": "INSUFFICIENT_EVIDENCE",
                                         "text": "覆盖区间不足一个行业下行期，先记录缺口。"}
        if lens in ("VALUATION", "BOTH"):
            conclusions["VALUATION"] = {"status": "INSUFFICIENT_EVIDENCE",
                                        "text": "仅完成情景复算，尚不足以给出支持或否定的判断。"}
    if claims is None:
        claims = [{"claim_id": "c1", "kind": "HISTORICAL_FACT", "topic": "GENERAL",
                   "statement": "2025 年经营现金净额 140 元，购建付现 20 元，均来自年报现金流量表。",
                   "evidence_ids": [item["id"] for item in evid], "period": "FY2025"}]
    report = {
        "research_id": research_id, "task_id": task_id, "issuer_id": issuer,
        "author_agent": author, "parent_research_id": parent,
        "created_on": created_on, "decision_as_of": decision_as_of,
        "research_lens": lens,
        "question": "按保守假设折现后当前证券是否便宜？" if lens != "DURABILITY"
        else "公司是否已经形成长期经营优势，优势依靠什么维持？",
        "conclusions": conclusions,
        "claims": claims,
        "counter_evidence": (
            {"statement": "可观察的下行期样本只有一轮，且部分依据依赖公司自述，未独立证实。",
             "evidence_ids": [item["id"] for item in evid]}
            if lens in ("DURABILITY", "BOTH") else None),
        "falsification_conditions": [{"condition": "下一份年报经营现金净额转为负值，则推翻现金流假设。",
                                      "next_check": "下一份年度报告合并现金流量表。"}],
        "knowledge_scope": {"saw_price": None, "saw_prior_research": None, "saw_other_agents": None,
                            "statement": "程序无法保证隔离，作者自述未把价格输入判断，此声明不构成程序保证。"},
        "evidence": evid,
        "period_end": period_end,
        "assumptions": assumptions,
    }
    if calc is not None:
        report["calculation"] = calc
    if create_task:
        task_decision = task_decision_as_of or decision_as_of
        valuation_task(root, issuer=issuer, task_id=task_id,
                       lens=lens if lens != "BOTH" else "BOTH",
                       decision_as_of=task_decision)
    return report


def durability_claims(evid_ids=("e1",), *, both=True):
    """四类证据各有支持与相反事实的最小满足集。"""
    statements = {
        "OPERATING_QUALITY": "现金利润与利润转现金能力在两年间保持稳定。",
        "PER_SHARE_VALUE": "每股自由现金流为正且回购注销了部分股本。",
        "ADAPTATION": "新业务收入已形成规模并贡献正毛利。",
        "CAPITAL_GOVERNANCE": "募集资金投向与招股书用途一致，无控股股东占款。",
    }
    claims = []
    for topic, statement in statements.items():
        claims.append({"claim_id": f"s-{topic.lower()}", "topic": topic, "kind": "HISTORICAL_FACT",
                       "stance": "SUPPORT", "statement": statement, "evidence_ids": list(evid_ids),
                       "period": "2021-2025"})
        if both:
            claims.append({"claim_id": f"o-{topic.lower()}", "topic": topic, "kind": "HISTORICAL_FACT",
                           "stance": "OPPOSE", "statement": f"{statement}但下行期样本只有一次，结论稳健性有限。",
                           "evidence_ids": list(evid_ids), "period": "2021-2025"})
    return claims


@pytest.fixture
def world(tmp_path):
    base_world(tmp_path)
    return tmp_path


# ---------------------------------------------------------------------------
# 1) 两名研究者同时提交同一家公司的研究报告，两个文件都保留
# ---------------------------------------------------------------------------
def test_two_authors_same_issuer_both_reports_kept(world):
    first = draft(world, research_id="r1", author="agent-a")
    second = draft(world, research_id="r2", author="agent-b")
    records.submit(world, "report", first, "agent-a")
    records.submit(world, "report", second, "agent-b")
    snapshot = records.collect(world)
    assert set(snapshot.reports) == {"r1", "r2"}
    assert snapshot.reports["r1"]["author_agent"] == "agent-a"
    assert snapshot.reports["r2"]["author_agent"] == "agent-b"
    assert not snapshot.rejected


def test_same_research_id_is_append_only(world):
    records.submit(world, "report", draft(world, research_id="r1", author="agent-a"), "agent-a")
    tampered = draft(world, research_id="r1", author="agent-b")
    with pytest.raises((ValueError, OSError)):
        records.submit(world, "report", tampered, "agent-b")
    assert json.loads((world / "reports" / "r1.json").read_text(encoding="utf-8"))["author_agent"] == "agent-a"


# ---------------------------------------------------------------------------
# 3) 研究者 ID 与复核者 ID 相同 → 拒绝
# ---------------------------------------------------------------------------
def test_self_review_rejected(world):
    report = draft(world, values={"ocf": 140.0, "capex": 20.0})
    records.submit(world, "report", report, "agent-a")
    review = review_for(world, report, reviewer="agent-a")
    with pytest.raises(ValueError, match="研究者不得复核"):
        records.submit(world, "review", review, "agent-a")
    assert not list((world / "reviews").glob("*.json"))


def review_for(world, report, *, reviewer="agent-b", verdict="APPROVE", review_id="v1",
               unresolved=None, checked=None):
    path = world / "reports" / f"{report['research_id']}.json"
    recalculation = report["calculation"] if report["research_lens"] != "DURABILITY" else None
    checks = {
        "original": {"passed": True, "note": "已逐页核对年报原件与页码。"},
        "assumptions": {"passed": True, "note": "口径与假设依据充分，覆盖四类证据。"},
    }
    if recalculation is not None:
        checks["calculation"] = {"passed": True, "note": "已用引擎重算，结果一致。"}
    return {
        "review_id": review_id, "research_id": report["research_id"],
        "content_sha256": records.digest(path), "reviewer_agent": reviewer,
        "reviewed_on": "2026-07-05", "evidence_ids": checked or [item["id"] for item in report["evidence"]],
        "checks": checks, "recalculation": recalculation, "verdict": verdict,
        "judgement": "方法与证据核对一致，同意进入发布。" if verdict != "DISPUTED" else "对折现率与正常化口径存在实质分歧。",
        "unresolved": unresolved if unresolved is not None else (
            [{"topic": "折现率", "note": "9% 与 11% 的选择未达成一致。"}] if verdict == "DISPUTED" else []),
    }


# ---------------------------------------------------------------------------
# 4) 研究报告改动一个数字后，旧复核哈希失效
# ---------------------------------------------------------------------------
def test_report_edit_invalidates_review_hash(world):
    report = draft(world, values={"ocf": 140.0, "capex": 20.0})
    records.submit(world, "report", report, "agent-a")
    review = review_for(world, report)
    records.submit(world, "review", review, "agent-b")

    # 仓库内直接改研究文件属于 git 可见的篡改；旧复核必须自动失效。
    path = world / "reports" / "r1.json"
    tampered = json.loads(path.read_text(encoding="utf-8"))
    tampered["evidence"][0]["values"]["ocf"] = 141.0
    write(path, tampered)

    snapshot = records.collect(world)
    assert "reviews/v1.json" in snapshot.rejected
    assert "reports/r1.json" in snapshot.rejected  # 数字与原文/财务快照不再一致
    assert not snapshot.reviews


def test_research_change_requires_new_research_id(world):
    report = draft(world, values={"ocf": 140.0, "capex": 20.0})
    records.submit(world, "report", report, "agent-a")
    revised = draft(world, research_id="r2", author="agent-a", parent="r1", discount_rate=0.11)
    records.submit(world, "report", revised, "agent-a")
    snapshot = records.collect(world)
    assert set(snapshot.reports) == {"r1", "r2"}
    assert snapshot.reports["r2"]["parent_research_id"] == "r1"


# ---------------------------------------------------------------------------
# 5) 证据可得时间晚于研究截止时间 → 拒绝
# ---------------------------------------------------------------------------
def test_evidence_after_decision_deadline_rejected(world):
    report = draft(world, values={"ocf": 140.0, "capex": 20.0},
                   evid=[evidence({"ocf": 140.0, "capex": 20.0}, disclosed_on="2026-07-15")])
    with pytest.raises(ValueError, match="判断基准日"):
        records.submit(world, "report", report, "agent-a")


def test_report_after_task_deadline_rejected(world):
    report = draft(world, values={"ocf": 140.0, "capex": 20.0},
                   task_decision_as_of="2026-05-31")
    with pytest.raises(ValueError, match="研究截止时间"):
        records.submit(world, "report", report, "agent-a")


# ---------------------------------------------------------------------------
# 身份与任务一致性
# ---------------------------------------------------------------------------
def test_task_mismatch_rejected(world):
    report = draft(world, task_id="missing-task", create_task=False)
    with pytest.raises(ValueError, match="研究任务不存在"):
        records.submit(world, "report", report, "agent-a")


def test_task_outside_lens_rejected(world):
    valuation_task(world, task_id="task-dur", lens="DURABILITY")
    report = draft(world, task_id="task-dur", lens="VALUATION", create_task=False)
    with pytest.raises(ValueError, match="研究视角超出任务范围"):
        records.submit(world, "report", report, "agent-a")


def test_agent_identity_must_match_submitting_agent(world):
    report = draft(world, author="agent-a")
    with pytest.raises(ValueError, match="author_agent 与提交人不一致"):
        records.submit(world, "report", report, "agent-b")


# ---------------------------------------------------------------------------
# DURABILITY 覆盖规则：四类证据、双方事实、最强反证
# ---------------------------------------------------------------------------
def test_durability_requires_both_stances_and_all_topics(world):
    claims = durability_claims(both=False)
    report = draft(world, lens="DURABILITY", claims=claims, evid=[evidence()],
                   conclusions={"DURABILITY": {"status": "SUPPORTED", "text": "四类证据支持长期优势。"},
                                "VALUATION": None})
    with pytest.raises(ValueError, match="支持事实与相反事实"):
        records.submit(world, "report", report, "agent-a")


def test_durability_supported_needs_counter_fact_in_every_topic(world):
    claims = [c for c in durability_claims() if c["claim_id"] != "o-capital_governance"]
    report = draft(world, lens="DURABILITY", claims=claims, evid=[evidence()],
                   conclusions={"DURABILITY": {"status": "SUPPORTED", "text": "四类证据支持长期优势。"},
                                "VALUATION": None})
    with pytest.raises(ValueError, match="每一类证据都必须同时记录支持事实与"):
        records.submit(world, "report", report, "agent-a")


def test_durability_insufficient_evidence_may_skip_topics(world):
    claims = durability_claims()
    del claims[6:8]  # 资本配置一类数据缺口
    claims.append({"claim_id": "c-gap", "kind": "HISTORICAL_FACT", "topic": "CAPITAL_GOVERNANCE",
                   "stance": "OPPOSE", "statement": "缺少资本配置与治理的多年披露，本类证据不足。",
                   "evidence_ids": ["e1"], "period": None})
    report = draft(world, lens="DURABILITY", claims=claims, evid=[evidence()],
                   conclusions={"DURABILITY": {"status": "INSUFFICIENT_EVIDENCE",
                                               "text": "缺少资本配置与治理的多年披露，记录缺口。"},
                                "VALUATION": None})
    records.submit(world, "report", report, "agent-a")
    assert records.collect(world).reports["r1"]["conclusions"]["DURABILITY"]["status"] == "INSUFFICIENT_EVIDENCE"


# ---------------------------------------------------------------------------
# 复核结论约束
# ---------------------------------------------------------------------------
def test_disputed_review_requires_unresolved_items(world):
    report = draft(world, values={"ocf": 140.0, "capex": 20.0})
    records.submit(world, "report", report, "agent-a")
    review = review_for(world, report, verdict="DISPUTED", unresolved=[])
    with pytest.raises(ValueError, match="实质分歧必须写明"):
        records.submit(world, "review", review, "agent-b")


def test_approve_requires_recalculated_match(world):
    report = draft(world, values={"ocf": 140.0, "capex": 20.0})
    records.submit(world, "report", report, "agent-a")
    review = review_for(world, report)
    review["recalculation"]["conservative_dcf"] += 1
    with pytest.raises(ValueError, match="复核重算结果与研究不符"):
        records.submit(world, "review", review, "agent-b")


def test_review_must_check_every_evidence(world):
    report = draft(world, values={"ocf": 140.0, "capex": 20.0},
                   evid=[evidence({"ocf": 140.0, "capex": 20.0}), evidence(eid="e2", source=1)])
    records.submit(world, "report", report, "agent-a")
    review = review_for(world, report, checked=["e1"])
    with pytest.raises(ValueError, match="未逐份复核原文"):
        records.submit(world, "review", review, "agent-b")


def test_calculate_and_audit_qb_build_v1_report_and_legacy_compat(world):
    # 1) 旧版 qb-dcf-v1 报告依然合法且正常复算
    legacy = draft(world, research_id="r-legacy", values={"ocf": 140.0, "capex": 20.0})
    records.submit(world, "report", legacy, "agent-a")
    assert records.collect(world).reports["r-legacy"]["calculation"]["formula"] == "qb-dcf-v1"

    # 2) 新版 qb-build-v1（segmented_build）报告可由 engine.records calculate 自动复算并入库
    build_assumptions = {
        "method": "segmented_build",
        "base_year": 2025,
        "horizon_years": 3,
        "discount_rate": 0.10,
        "net_cash_policy": "REPORTED",
        "total_shares": 100.0,
        "segments": [
            {
                "name": "主业设备",
                "mode": "unit_economics",
                "market_units": 100.0,
                "market_share": 0.5,
                "unit_price": 4.0,
                "net_margin": 0.25,
                "fcf_conversion": 1.0,
            }
        ],
        "terminal": {"method": "terminal_multiple", "metric": "net_profit", "multiple": 10.0},
        "rationale": "基于年报披露在手规模与净现金，测试10年/3年分部估值复算路径。",
    }
    raw_draft = draft(
        world, research_id="r-build", values={"net_cash": 50.0, "revenue": 1100.0},
        assumptions=build_assumptions, calc=None,
    )
    snap = records.collect(world)
    calc = records.calculate(snap, raw_draft)
    assert calc["formula"] == "qb-build-v1"
    assert len(calc["yearly_schedule"]) == 3
    assert calc["net_cash"] == 50.0
    assert calc["conservative_dcf"] > 0

    full_report = {**raw_draft, "calculation": calc}
    records.submit(world, "report", full_report, "agent-a")
    review = review_for(world, full_report, review_id="rev-build")
    records.submit(world, "review", review, "agent-b")
    assert "r-build" in records.collect(world).reports

    # 禁止手写篡改：改动 calculation 中任何数字必须被 audit_report 拒绝
    tampered = {**full_report, "research_id": "r-build-bad",
                "calculation": {**calc, "conservative_dcf": calc["conservative_dcf"] + 1.0}}
    with pytest.raises(ValueError, match="与引擎复算不符"):
        records.submit(world, "report", tampered, "agent-a")


def test_qualitative_checklist_is_optional_and_validated(world):
    """P2: 扩展 report schema 的定性检查清单，旧 v2 报告保持合法，完整填写可提交、残缺结构被拒绝。"""
    base = draft(world, research_id="r-qual-ok", values={"ocf": 140.0, "capex": 20.0})
    with_checklist = {
        **base,
        "qualitative_checklist": {
            "business_model_unit_economics": "B 端大型风电整机厂付费，单台设备与存量维保双轮驱动。",
            "industry_structure_ceiling": "新增装机受年度并网容量上限约束，但存量风机台数随时间累计。",
            "moat_pricing_power": "整机认证周期长且安全事故惩罚高，高空作业设备客户粘性强。",
            "accounting_cash_quality": "应收随营收同步增长，无负营运资本占款或高折旧透支。",
            "capital_allocation_governance": "低 CapEx 维持运营，需重点核查高管与实控人减持公告。",
            "base_rate_counter_case": "海外高空作业设备同行在高景气末期易因产能扩张出现利润率回落。",
        },
    }
    records.submit(world, "report", with_checklist, "agent-a")
    assert "r-qual-ok" in records.collect(world).reports

    bad_checklist = {
        **base,
        "research_id": "r-qual-bad",
        "qualitative_checklist": {"business_model_unit_economics": "仅填写一项且缺其余五个维度"},
    }
    with pytest.raises(ValueError):
        records.submit(world, "report", bad_checklist, "agent-a")
