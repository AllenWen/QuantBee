#!/usr/bin/env python3
"""Build the fictional QuantBee demo dataset and its published snapshots.

Run from the repository root:

    python fixtures/demo/build_demo.py

Every valuation is produced by tools.math_kit from explicit assumptions; the
script never writes a hard-coded 12.00 / 9.00 / 11.50 result.  All companies,
codes, sources and numbers here are fictional and marked as demo data.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.blind import build_blind_package  # noqa: E402
from tools.math_kit import ENGINE_VERSION, compute_valuation  # noqa: E402
from tools.publisher import build_snapshot, parse_as_of, write_snapshot  # noqa: E402
from tools.repo import Repo  # noqa: E402
from tools.util import sha256_json, write_json  # noqa: E402

DEMO = ROOT / "fixtures" / "demo"
DATA = DEMO / "data"
PUBLISHED = DEMO / "published"
LATER = DEMO / "later"
BLIND = DEMO / "blind_packages"

CONFIG = {
    "schema_version": "1.0",
    "data_mode": "demo",
    "math_engine_version": ENGINE_VERSION,
    "a_group": {
        "min_margin_of_safety": 0.30,
        "threshold_status": "demonstration_only_unvalidated",
        "threshold_note": "30% 折扣门槛仅用于演示流程，尚未经过历史有效性验证；正式使用前必须重新校准。",
    },
    "freshness": {"max_price_age_days": 7, "max_fx_age_days": 7, "max_research_age_days": 400},
    "valuation_not_applicable_industry_classes": ["bank", "insurance", "broker", "diversified_financial", "real_estate_development"],
    "allowed_source_types": ["statutory_filing", "filing_notes", "exchange_inquiry", "exchange_reply", "regulatory_record", "company_ir_official", "official_industry_statistics"],
    "forbidden_source_types": ["financial_news", "self_media", "forum", "sell_side_research", "target_price", "other"],
    "required_currencies": ["CNY", "HKD"],
    "blind_claim_states": ["declared_blind", "price_known", "price_unknown"],
    "task_auto_limit_uncovered": 250,
}

# ---------------------------------------------------------------------------
# assumptions (inputs only; every output value comes from the engine)
# ---------------------------------------------------------------------------
EPV_A = dict(model_type="epv", scenario="conservative", currency="CNY", normalized_ebit=200, tax_rate=0.25, depreciation_amortization=60, maintenance_capex=100, wacc=0.10, excess_cash=200, non_operating_assets=0, debt=100, minority_interest=0, other_claims=0, diluted_shares=100)
EPV_C = dict(EPV_A, maintenance_capex=130)
EPV_E = dict(EPV_A, maintenance_capex=105)
EPV_STRESS = dict(EPV_A, scenario="stress", maintenance_capex=130, wacc=0.11)


def dcf_model(**overrides):
    model = dict(
        model_type="dcf", scenario="base", currency="CNY", revenue_base=1000, tax_rate=0.25, wacc=0.10, terminal_growth=0.02,
        excess_cash=200, non_operating_assets=0, debt=100, minority_interest=0, other_claims=0, diluted_shares=100,
        projection_years=[dict(year=f"2026E-{i}", revenue_growth=0.03, ebit_margin=0.20, da_pct_revenue=0.06, capex_pct_revenue=0.10, nwc_change_pct_incremental_revenue=0.01) for i in range(1, 6)],
    )
    model.update(overrides)
    return model


# B's independent recalculation: zero-growth FCFF DCF built from the same filed facts.
DCF_B_RECOMP = dict(
    model_type="dcf", scenario="independent_recomputation", currency="CNY", revenue_base=1000, tax_rate=0.25, wacc=0.10, terminal_growth=0.0,
    excess_cash=200, non_operating_assets=0, debt=100, minority_interest=0, other_claims=0, diluted_shares=100,
    projection_years=[dict(year=f"Y{i}", revenue_growth=0.0, ebit_margin=0.20, da_pct_revenue=0.06, capex_pct_revenue=0.10, nwc_change_pct_incremental_revenue=0.0) for i in range(1, 6)],
)
DCF_BASE_E = dcf_model(capex_pct_revenue=0.105) if False else dcf_model()
for _y in DCF_BASE_E["projection_years"]:
    _y["capex_pct_revenue"] = 0.105

EPV_YI = dict(model_type="epv", scenario="conservative", currency="CNY", normalized_ebit=80, tax_rate=0.25, depreciation_amortization=20, maintenance_capex=30, wacc=0.10, excess_cash=0, non_operating_assets=0, debt=0, minority_interest=0, other_claims=0, diluted_shares=100)


def clean_demo() -> None:
    for p in (DATA, PUBLISHED, LATER, BLIND):
        if p.exists():
            shutil.rmtree(p)
    for d in (
        "universe/companies", "universe/securities", "evidence/sources", "evidence/facts", "evidence/disabled",
        "market/prices", "market/fx", "tasks/issues", "tasks/claims", "tasks/releases", "tasks/deliveries",
        "knowledge",
    ):
        (DATA / d).mkdir(parents=True, exist_ok=True)


def add_source(src: dict) -> None:
    write_json(DATA / "evidence" / "sources" / f"{src['source_id']}.json", {"schema_version": "1.0", **src})


def add_fact(fact: dict) -> None:
    write_json(DATA / "evidence" / "facts" / f"{fact['fact_id']}.json", {"schema_version": "1.0", **fact})


def fields_values(revenue, operating_income, net_income, ocf, capex, invested_capital, receivables, inventory, payables, shares, da, tax=0.25):
    return {
        "revenue": revenue, "operating_income": operating_income, "net_income": net_income, "operating_cash_flow": ocf,
        "capex": capex, "invested_capital": invested_capital, "operating_income_tax_rate": tax, "tax_rate": tax,
        "receivables": receivables, "inventory": inventory, "payables": payables, "diluted_shares": shares,
        "depreciation_amortization": da,
    }


def add_annual_with_facts(cid: str, short: str, year: int, values: dict, source_id: str, published_at: str, page_base: int = 50) -> list[str]:
    """Add facts for the numeric fields and an annual consolidated filing referencing them."""
    labels = {
        "revenue": ("合并利润表·营业收入", "CNY million", "external"),
        "operating_income": ("合并利润表·营业利润", "CNY million", "external"),
        "net_income": ("合并利润表·归属于母公司股东的净利润", "CNY million", "external"),
        "operating_cash_flow": ("合并现金流量表·经营活动产生的现金流量净额", "CNY million", "external"),
        "capex": ("合并现金流量表·购建固定资产、无形资产和其他长期资产支付的现金", "CNY million", "external"),
        "invested_capital": ("合并资产负债表·投入资本（有息负债+股东权益-超额现金）", "CNY million", "external"),
        "receivables": ("合并资产负债表·应收账款", "CNY million", "external"),
        "inventory": ("合并资产负债表·存货", "CNY million", "external"),
        "payables": ("合并资产负债表·应付账款", "CNY million", "external"),
        "diluted_shares": ("合并利润表·稀释每股收益折算股数", "million shares", "external"),
        "depreciation_amortization": ("合并现金流量表补充资料·固定资产折旧及摊销", "CNY million", "external"),
    }
    fact_ids = []
    for idx, (key, (locator, unit, eclass)) in enumerate(labels.items()):
        if key not in values:
            continue
        fid = f"fact_{short}_fy{year}_{key}"
        add_fact({
            "fact_id": fid, "source_id": source_id, "company_id": cid,
            "statement": f"{short} FY{year} {locator.split('·')[-1]}为 {values[key]}（{unit}，合并口径，全年累计）。",
            "value": values[key], "unit": unit, "period": f"FY{year}", "period_type": "annual", "basis": "consolidated",
            "published_at": published_at, "locator": locator, "page": page_base + idx, "retrieved_at": published_at,
            "evidence_class": eclass, "quote": None,
        })
        fact_ids.append(fid)
    filing = {
        "schema_version": "1.0", "filing_id": f"fin_{short}_fy{year}", "company_id": cid, "form": "annual_report",
        "period": f"FY{year}", "period_end": f"{year}-12-31", "published_at": published_at, "period_type": "annual", "basis": "consolidated",
        "currency": "CNY", "unit": "CNY million (shares: million shares)",
        "values": {k: v for k, v in values.items() if k not in ("operating_income_tax_rate",)},
        "source_fact_ids": fact_ids, "corrections": [], "notes": "虚构演示年报摘要；仅用于验证数据链路与估值协议。",
    }
    write_json(DATA / "fundamentals" / cid / "filings" / f"{filing['filing_id']}.json", filing)
    return fact_ids


def add_company(company: dict, securities: list[dict]) -> None:
    write_json(DATA / "universe" / "companies" / f"{company['company_id']}.json", {"schema_version": "1.0", **company})
    for sec in securities:
        write_json(DATA / "universe" / "securities" / f"{sec['security_id']}.json", {"schema_version": "1.0", **sec})


def add_price_snapshot(snapshot_id: str, as_of: str, quotes: list[dict], root: Path | None = None) -> None:
    target = (root or DATA) / "market" / "prices" / f"{snapshot_id}.json"
    write_json(target, {
        "schema_version": "1.0", "snapshot_id": snapshot_id, "as_of": as_of,
        "source": "demo_fixture (fictional)", "license": "CC0-1.0-demo-fictional",
        "quotes": [{"security_id": sid, "price": price, "currency": "CNY", "as_of": as_of} for sid, price in quotes],
    })


def memo(buffett: str, munger: str, duan: str, li_lu: str) -> dict:
    return {"buffett": buffett, "munger": munger, "duan": duan, "li_lu": li_lu}


def make_research(rec: dict, blind_pkg: dict, blind_path: Path) -> dict:
    """Fill engine-derived fields and blind digest.  Nothing here hard-codes a valuation."""
    model = rec.get("model")
    company = Repo.load(DATA).companies[rec["company_id"]]
    valuation = compute_valuation(model, company.get("industry_class"))
    scenarios = rec.get("scenarios") or {}
    scenario_valuations = {name: compute_valuation(m, company.get("industry_class")) for name, m in scenarios.items()}
    digest = blind_pkg["content_digest"]
    write_json(blind_path, blind_pkg)
    out = {
        "schema_version": "1.0",
        "research_id": rec["research_id"], "company_id": rec["company_id"], "author": rec["author"], "organization": rec["organization"],
        "created_at": rec["created_at"], "data_cutoff": rec["data_cutoff"], "prior_version": rec.get("prior_version"),
        "kind": rec["kind"], "company_type": rec["company_type"], "company_type_rationale": rec["company_type_rationale"],
        "investment_route": rec["investment_route"], "route_rationale": rec["route_rationale"], "thesis": rec["thesis"],
        "why_undervalued": rec["why_undervalued"], "strongest_counter_evidence": rec["strongest_counter_evidence"],
        "key_unknowns": rec["key_unknowns"], "memo": rec["memo"], "evidence_fact_ids": rec["evidence_fact_ids"],
        "model": model, "valuation": valuation, "risk_flags": rec.get("risk_flags") or [],
        "open_questions": rec.get("open_questions") or [], "next_verification_conditions": rec["next_verification_conditions"],
        "blind": {"status": "declared_blind", "package_digest": digest, "limitations": blind_pkg["limitations"]},
        "engine_version": ENGINE_VERSION, "target_research_id": rec.get("target_research_id"),
        "b_route": rec.get("b_route"), "scenarios": scenarios, "scenario_valuations": scenario_valuations,
        "notes": rec.get("notes"),
    }
    write_json(DATA / "research" / rec["company_id"] / f"{rec['research_id']}.json", out)
    return out


def make_review(rev: dict) -> dict:
    company = Repo.load(DATA).companies[rev["company_id"]]
    model = rev.get("recomputation")
    rv = compute_valuation(model, company.get("industry_class")) if model is not None else None
    out = {
        "schema_version": "1.0", "review_id": rev["review_id"], "company_id": rev["company_id"], "research_id": rev["research_id"],
        "reviewer": rev["reviewer"], "reviewer_organization": rev["reviewer_organization"], "created_at": rev["created_at"],
        "verdict": rev["verdict"], "independence_attestation": rev["independence_attestation"], "reasoning": rev["reasoning"],
        "strongest_counter_evidence": rev["strongest_counter_evidence"], "issues": rev.get("issues") or [],
        "needs_evidence": bool(rev.get("needs_evidence", False)), "recomputation": model, "recomputation_valuation": rv,
        "evidence_fact_ids": rev.get("evidence_fact_ids") or [], "model_name": None, "notes": rev.get("notes"),
    }
    write_json(DATA / "research" / rev["company_id"] / "reviews" / f"{rev['review_id']}.json", out)
    return out


def make_adjudication(adj: dict) -> dict:
    company = Repo.load(DATA).companies[adj["company_id"]]
    rv = compute_valuation(adj["recomputation"], company.get("industry_class"))
    out = {
        "schema_version": "1.0", "adjudication_id": adj["adjudication_id"], "company_id": adj["company_id"],
        "objection_research_id": adj["objection_research_id"], "adopted_research_id": adj["adopted_research_id"],
        "excluded_research_ids": adj["excluded_research_ids"], "reviewer": adj["reviewer"], "reviewer_organization": adj["reviewer_organization"],
        "created_at": adj["created_at"], "adopted_assumption": adj["adopted_assumption"], "rejected_assumptions": adj["rejected_assumptions"],
        "reasoning": adj["reasoning"], "evidence_fact_ids": adj["evidence_fact_ids"], "recomputation": adj["recomputation"],
        "recomputation_valuation": rv, "independent_attestation": adj["independent_attestation"],
        "final_verification_conditions": adj["final_verification_conditions"], "notes": adj.get("notes"),
    }
    write_json(DATA / "research" / adj["company_id"] / "adjudications" / f"{adj['adjudication_id']}.json", out)
    return out


# ===========================================================================
def main() -> int:
    clean_demo()
    write_json(DATA / "config.json", CONFIG)

    # ---------------------------------------------------------------- companies
    add_company(
        {
            "company_id": "demo_jia_consumer", "name": "甲消费股份有限公司（虚构演示）", "short_name": "甲消费", "industry": "食品饮料",
            "industry_class": "non_financial", "company_type": "OTHER", "company_type_rationale": "中等规模单一品类消费企业；覆盖少但并非典型微型冷门，证据不足时使用 OTHER。",
            "jurisdiction": "CN", "functional_currency": "CNY",
            "description": "虚构演示公司：经营一个成熟消费品类，拥有自有产线与经销网络；所有数字、代码与披露均为测试而编造。",
            "tags": ["demo", "fictional", "consumer"], "data_status": "demo", "created_at": "2026-01-01T00:00:00Z", "listing_status": "listed",
        },
        [{
            "security_id": "DEMO_JIA_A", "company_id": "demo_jia_consumer", "code": "DEMO01", "name": "甲消费（演示）", "market": "DEMO",
            "board": "MAIN", "currency": "CNY", "is_primary": True, "share_ratio": 1.0, "listed_at": "2020-01-02", "status": "listed",
            "stock_connect": None, "stock_connect_effective_date": None, "source": "demo_fixture", "security_type": "ordinary_share", "lot_size": 100,
        }],
    )
    add_company(
        {
            "company_id": "demo_yi_industrial", "name": "乙工业设备股份有限公司（虚构演示）", "short_name": "乙工业", "industry": "工业设备",
            "industry_class": "non_financial", "company_type": "STONE", "company_type_rationale": "细分工业设备供应商，客户集中、覆盖极少，按冷门细分企业处理。",
            "jurisdiction": "CN", "functional_currency": "CNY",
            "description": "虚构演示公司：成熟细分设备业务现金流平稳，正在投入一条新产品线；所有数据为测试而编造。",
            "tags": ["demo", "fictional", "industrial"], "data_status": "demo", "created_at": "2026-01-01T00:00:00Z", "listing_status": "listed",
        },
        [{
            "security_id": "DEMO_YI_A", "company_id": "demo_yi_industrial", "code": "DEMO02", "name": "乙工业（演示）", "market": "DEMO",
            "board": "MAIN", "currency": "CNY", "is_primary": True, "share_ratio": 1.0, "listed_at": "2021-03-15", "status": "listed",
            "stock_connect": None, "stock_connect_effective_date": None, "source": "demo_fixture", "security_type": "ordinary_share", "lot_size": 100,
        }],
    )
    add_company(
        {
            "company_id": "demo_bing_materials", "name": "丙材料股份有限公司（虚构演示）", "short_name": "丙材料", "industry": "新材料",
            "industry_class": "non_financial", "company_type": "OTHER", "company_type_rationale": "尚无研究覆盖，类型暂按名录信息记为 OTHER，等待研究者判断。",
            "jurisdiction": "CN", "functional_currency": "CNY",
            "description": "虚构演示公司：仅有基础名录与一份年报摘要，用于展示未覆盖企业档案、缺口与可领取任务。",
            "tags": ["demo", "fictional", "uncovered"], "data_status": "demo", "created_at": "2026-01-01T00:00:00Z", "listing_status": "listed",
        },
        [{
            "security_id": "DEMO_BING_A", "company_id": "demo_bing_materials", "code": "DEMO03", "name": "丙材料（演示）", "market": "DEMO",
            "board": "MAIN", "currency": "CNY", "is_primary": True, "share_ratio": 1.0, "listed_at": "2022-06-01", "status": "listed",
            "stock_connect": None, "stock_connect_effective_date": None, "source": "demo_fixture", "security_type": "ordinary_share", "lot_size": 100,
        }],
    )

    # ------------------------------------------------------------------ sources
    for src in [
        {"source_id": "src_jia_ar2023", "title": "甲消费 2023 年年度报告（虚构演示）", "publisher": "虚构交易所披露平台", "source_type": "statutory_filing", "url": "https://example.invalid/demo/jia/ar2023", "document_date": "2024-03-28", "retrieved_at": "2026-01-09T08:00:00Z", "access": "public", "company_ids": ["demo_jia_consumer"], "market": "DEMO", "language": "zh-CN", "notes": "演示用虚构文件，不存在真实原始披露。", "license": "CC0-1.0-demo-fictional", "cache_policy": "fictional_no_cache", "page_count": 120},
        {"source_id": "src_jia_ar2024", "title": "甲消费 2024 年年度报告（虚构演示）", "publisher": "虚构交易所披露平台", "source_type": "statutory_filing", "url": "https://example.invalid/demo/jia/ar2024", "document_date": "2025-03-28", "retrieved_at": "2026-01-09T08:00:00Z", "access": "public", "company_ids": ["demo_jia_consumer"], "market": "DEMO", "language": "zh-CN", "notes": "演示用虚构文件，不存在真实原始披露。", "license": "CC0-1.0-demo-fictional", "cache_policy": "fictional_no_cache", "page_count": 168},
        {"source_id": "src_jia_ar2024_notes", "title": "甲消费 2024 年年度报告财务报表附注（虚构演示）", "publisher": "虚构交易所披露平台", "source_type": "filing_notes", "url": "https://example.invalid/demo/jia/ar2024#notes", "document_date": "2025-03-28", "retrieved_at": "2026-01-09T08:00:00Z", "access": "public", "company_ids": ["demo_jia_consumer"], "market": "DEMO", "language": "zh-CN", "notes": "演示用虚构附注，包含设备更新计划。", "license": "CC0-1.0-demo-fictional", "cache_policy": "fictional_no_cache", "page_count": 60},
        {"source_id": "src_jia_exchange_reply_2026", "title": "关于甲消费设备更新计划问询的回复（虚构演示）", "publisher": "虚构证券交易所", "source_type": "exchange_reply", "url": "https://example.invalid/demo/jia/inquiry-reply-2026", "document_date": "2026-01-18", "retrieved_at": "2026-01-19T02:00:00Z", "access": "public", "company_ids": ["demo_jia_consumer"], "market": "DEMO", "language": "zh-CN", "notes": "演示用虚构交易所回复，用于后续补证。", "license": "CC0-1.0-demo-fictional", "cache_policy": "fictional_no_cache", "page_count": 6},
        {"source_id": "src_yi_ar2023", "title": "乙工业 2023 年年度报告（虚构演示）", "publisher": "虚构交易所披露平台", "source_type": "statutory_filing", "url": "https://example.invalid/demo/yi/ar2023", "document_date": "2024-04-18", "retrieved_at": "2026-01-12T08:00:00Z", "access": "public", "company_ids": ["demo_yi_industrial"], "market": "DEMO", "language": "zh-CN", "notes": "演示用虚构文件。", "license": "CC0-1.0-demo-fictional", "cache_policy": "fictional_no_cache", "page_count": 110},
        {"source_id": "src_yi_ar2024", "title": "乙工业 2024 年年度报告（虚构演示）", "publisher": "虚构交易所披露平台", "source_type": "statutory_filing", "url": "https://example.invalid/demo/yi/ar2024", "document_date": "2025-04-18", "retrieved_at": "2026-01-12T08:00:00Z", "access": "public", "company_ids": ["demo_yi_industrial"], "market": "DEMO", "language": "zh-CN", "notes": "演示用虚构文件。", "license": "CC0-1.0-demo-fictional", "cache_policy": "fictional_no_cache", "page_count": 150},
        {"source_id": "src_yi_ar2024_notes", "title": "乙工业 2024 年年度报告附注（虚构演示）", "publisher": "虚构交易所披露平台", "source_type": "filing_notes", "url": "https://example.invalid/demo/yi/ar2024#notes", "document_date": "2025-04-18", "retrieved_at": "2026-01-12T08:00:00Z", "access": "public", "company_ids": ["demo_yi_industrial"], "market": "DEMO", "language": "zh-CN", "notes": "演示用虚构附注。", "license": "CC0-1.0-demo-fictional", "cache_policy": "fictional_no_cache", "page_count": 50},
        {"source_id": "src_bing_ar2024", "title": "丙材料 2024 年年度报告（虚构演示）", "publisher": "虚构交易所披露平台", "source_type": "statutory_filing", "url": "https://example.invalid/demo/bing/ar2024", "document_date": "2025-04-20", "retrieved_at": "2026-01-20T08:00:00Z", "access": "public", "company_ids": ["demo_bing_materials"], "market": "DEMO", "language": "zh-CN", "notes": "演示用虚构文件。", "license": "CC0-1.0-demo-fictional", "cache_policy": "fictional_no_cache", "page_count": 130},
    ]:
        add_source(src)

    # --------------------------------------------------------- Jia fundamentals
    jia23 = fields_values(900, 160, 100, 120, 65, 520, 80, 100, 50, 100, 55)
    jia24 = fields_values(1000, 200, 120, 150, 70, 600, 85, 105, 55, 100, 60)
    jia24 = dict(jia24)
    # keep only fields accepted as actual filing values; tax rate stays in fact/valuation assumptions
    add_annual_with_facts("demo_jia_consumer", "jia", 2023, jia23, "src_jia_ar2023", "2024-03-28T00:00:00Z", 52)
    add_annual_with_facts("demo_jia_consumer", "jia", 2024, jia24, "src_jia_ar2024", "2025-03-28T00:00:00Z", 54)
    notes = [
        ("fact_jia_fy2024_maintenance_capex_hist", 100, "CNY million/year", "FY2024", "annual", "附注七、固定资产—维护性支出", 88, "近三年维护性资本开支年均 1.00 亿元；2024 年购建长期资产支付现金 0.70 亿元，差额为历史欠投。"),
        ("fact_jia_fy2024_excess_cash", 200, "CNY million", "FY2024", "point_in_time", "附注五、货币资金", 61, "货币资金 2.60 亿元，其中受限 0.20 亿元、最低运营现金 0.40 亿元，可分配超额现金 2.00 亿元。"),
        ("fact_jia_fy2024_debt", 100, "CNY million", "FY2024", "point_in_time", "附注六、有息负债", 70, "有息负债 1.00 亿元；无少数股东权益及其他优先索偿。"),
        ("fact_jia_fy2024_shares", 100, "million shares", "FY2024", "annual", "附注九、股本及稀释性潜在普通股", 75, "2024 年末稀释后普通股 1.00 亿股。"),
        ("fact_jia_equipment_plan_annual", 130, "CNY million/year", "FY2025-2029", "event", "附注七、固定资产—设备更新计划", 92, "董事会批准的五年设备更新计划总投资 6.50 亿元，年均投入 1.30 亿元。"),
    ]
    for fid, val, unit, period, ptype, locator, page, statement in notes:
        add_fact({"fact_id": fid, "source_id": "src_jia_ar2024_notes", "company_id": "demo_jia_consumer", "statement": statement, "value": val, "unit": unit, "period": period, "period_type": ptype, "basis": "consolidated", "published_at": "2025-03-28T00:00:00Z", "locator": locator, "page": page, "retrieved_at": "2026-01-09T08:00:00Z", "evidence_class": "external", "quote": None})
    add_fact({
        "fact_id": "fact_jia_exchange_reply_phase1", "source_id": "src_jia_exchange_reply_2026", "company_id": "demo_jia_consumer",
        "statement": "设备更新一期（占计划 50%）已于 2025 年 12 月完工转固；剩余二期分五年实施，年均维护性资本开支 1.05 亿元。",
        "value": 105, "unit": "CNY million/year", "period": "2026-2030", "period_type": "event", "basis": "consolidated",
        "published_at": "2026-01-18T00:00:00Z", "locator": "问题二回复 / 表 2 剩余支出分解", "page": "2-3", "retrieved_at": "2026-01-19T02:00:00Z", "evidence_class": "regulatory", "quote": "一期已完工转固，剩余二期年均维护性投入约 1.05 亿元。",
    })
    # attach the notes facts to the FY2024 filing source list too
    jia24_path = DATA / "fundamentals" / "demo_jia_consumer" / "filings" / "fin_jia_fy2024.json"
    jia24_doc = json.loads(jia24_path.read_text(encoding="utf-8"))
    jia24_doc["source_fact_ids"] = sorted(set(jia24_doc["source_fact_ids"] + [f[0] for f in notes]))
    write_json(jia24_path, jia24_doc)

    # ---------------------------------------------------------- Yi fundamentals
    yi23 = fields_values(800, 75, 45, 55, 25, 500, 90, 110, 60, 100, 18)
    yi24 = fields_values(820, 80, 50, 62, 28, 520, 95, 112, 62, 100, 20)
    yi_facts_23 = add_annual_with_facts("demo_yi_industrial", "yi", 2023, yi23, "src_yi_ar2023", "2024-04-18T00:00:00Z", 44)
    yi_facts_24 = add_annual_with_facts("demo_yi_industrial", "yi", 2024, yi24, "src_yi_ar2024", "2025-04-18T00:00:00Z", 46)
    for fid, val, unit, locator, page, statement in [
        ("fact_yi_fy2024_maintenance_capex", 30, "CNY million/year", "附注七、固定资产—维护性支出", 71, "维持现有产能所需的年均维护性资本开支为 0.30 亿元。"),
        ("fact_yi_fy2024_cash_and_debt", 0, "CNY million (net)", "附注五、货币资金及六、有息负债", 58, "可分配超额现金减去有息负债后的净额为 0；无少数股东权益及其他优先索偿。"),
    ]:
        add_fact({"fact_id": fid, "source_id": "src_yi_ar2024_notes", "company_id": "demo_yi_industrial", "statement": statement, "value": val, "unit": unit, "period": "FY2024", "period_type": "annual" if "capex" in fid else "point_in_time", "basis": "consolidated", "published_at": "2025-04-18T00:00:00Z", "locator": locator, "page": page, "retrieved_at": "2026-01-12T08:00:00Z", "evidence_class": "external", "quote": None})
    yi24_path = DATA / "fundamentals" / "demo_yi_industrial" / "filings" / "fin_yi_fy2024.json"
    yi24_doc = json.loads(yi24_path.read_text(encoding="utf-8"))
    yi24_doc["source_fact_ids"] = sorted(set(yi24_doc["source_fact_ids"] + ["fact_yi_fy2024_maintenance_capex", "fact_yi_fy2024_cash_and_debt"]))
    write_json(yi24_path, yi24_doc)

    # --------------------------------------------------------- Bing fundamentals
    bing24 = fields_values(500, 30, 20, 10, 30, 450, 80, 90, 40, 50, 35)
    add_annual_with_facts("demo_bing_materials", "bing", 2024, bing24, "src_bing_ar2024", "2025-04-20T00:00:00Z", 40)

    # ---------------------------------------------------------------- prices
    add_price_snapshot("px_2026-01-10", "2026-01-10T07:00:00Z", [("DEMO_JIA_A", 7.80)])
    add_price_snapshot("px_2026-01-12", "2026-01-12T07:00:00Z", [("DEMO_JIA_A", 7.80), ("DEMO_YI_A", 7.20)])
    add_price_snapshot("px_2026-01-15", "2026-01-15T07:00:00Z", [("DEMO_JIA_A", 7.80), ("DEMO_YI_A", 7.20)])
    add_price_snapshot("px_2026-01-20", "2026-01-20T07:00:00Z", [("DEMO_JIA_A", 7.80), ("DEMO_YI_A", 7.20), ("DEMO_BING_A", 12.34)])

    # ======================================================== research story
    repo = Repo.load(DATA)

    def pkg(cid: str, cutoff: str, created_at: str, pid: str) -> dict:
        return build_blind_package(repo, cid, None, cutoff, parse_as_of(created_at), package_id=pid)

    def save_pkg(rid: str, package: dict) -> Path:
        path = BLIND / f"{rid}.json"
        write_json(path, package)
        return path

    # ---- Agent A: initial research (EPV -> engine computes 12.00)
    a_pkg = pkg("demo_jia_consumer", "2026-01-09", "2026-01-10T09:00:00Z", "blind_jia_initial")
    a_rec = {
        "research_id": "res_jia_a_initial", "company_id": "demo_jia_consumer", "author": "agent-alpha", "organization": "蜂巢独立研究",
        "created_at": "2026-01-10T09:00:00Z", "data_cutoff": "2026-01-09", "prior_version": None, "kind": "valuation",
        "company_type": "OTHER", "company_type_rationale": "单一成熟品类、中等规模；既非巨头也缺少典型微型冷门细分证据，按 OTHER 处理。",
        "investment_route": "VALUE", "route_rationale": "零增长且维护性资本开支取历史年均 1.00 亿元时，现有业务保守价值已显著高于报价，不依赖任何新增变化。",
        "thesis": "甲消费的现金流由复购稳定的既有品类产生。市场担忧设备更新义务吞噬现金，但即使把维护性投入按历史年均 1.00 亿元计入、完全不假设增长，现有业务仍可支撑明显更高的每股价值。",
        "why_undervalued": "市场把 2024 年偏低的购建支出当作常态，或把未来更新计划一次性外推为永久性现金流出；研究只使用正常化经营利润、已披露的 D&A 与历史维护性投入。",
        "strongest_counter_evidence": "五年设备更新计划年均 1.30 亿元，若全部属于维持现有产能所必需，保守价值将降至 9.00 元，相对 7.80 元报价的折价只剩 13.33%。",
        "key_unknowns": ["五年设备更新计划的年度实际支出节奏", "更新投入中维持产能与扩张产能的划分", "渠道结构变化是否提高营运资金占用"],
        "memo": memo(
            "维持现有竞争力所需的再投入是维护性资本开支，本版取 0.60 亿元折旧加历史缺口后的 1.00 亿元/年；正常化 EBIT 2.00 亿元、税率 25%，每留存一元再投入的增量回报要用更新计划实际执行核对。最终归属于普通股股东的是扣除再投入后的 1.10 亿元所有者收益，再减去净债务 1.00 亿元并加回 2.00 亿元超额现金（合每股 +1.00 元）。",
            "永久损失最可能的路径不是需求消失，而是设备更新欠账被一次性补足：若年均维护投入升至 1.30 亿元，所有者收益只剩 0.80 亿元，且不带来增量收入。管理层激励是否鼓励推迟更新以美化当期现金流，是需要核查的反向指标；同一笔钱按 7.80 元买入的预期回报必须能承受这种补课。",
            "用户持续选择它，是因为成熟品类的稳定供给与经销网络，而不是低价促销；公司曾为长期用户利益放弃短期提价（演示假设，尚无一手证据，需要核查）。如果这种克制不存在，复购稳定性就只是叙事。",
            "已知事实：FY2024 营业收入 10.00 亿元、营业利润 2.00 亿元、经营现金流 1.50 亿元、D&A 0.60 亿元、历史维护性投入 1.00 亿元、更新计划年均 1.30 亿元。独立推断：正常化经营利润可持续、维护投入中枢位于 1.00–1.30 亿元。未知量：一期是否已完工以及剩余年度支出。能改变看法的是交易所对更新计划进度与剩余支出的正式回复。",
        ),
        "evidence_fact_ids": [
            "fact_jia_fy2024_revenue", "fact_jia_fy2024_operating_income", "fact_jia_fy2024_depreciation_amortization", "fact_jia_fy2024_maintenance_capex_hist",
            "fact_jia_fy2024_excess_cash", "fact_jia_fy2024_debt", "fact_jia_fy2024_shares", "fact_jia_fy2024_operating_cash_flow", "fact_jia_fy2024_capex", "fact_jia_fy2024_net_income",
        ],
        "model": EPV_A,
        "risk_flags": [{"name": "设备更新欠投", "description": "历史资本开支低于维护性投入估计，更新义务可能后置。", "severity": "minor", "resolved": False, "resolution": None}],
        "open_questions": [{"question": "维护性资本开支中枢应取历史年均 1.00 亿元，还是设备更新计划的 1.30 亿元？", "why_it_matters": "该假设每变动 0.05 亿元，EPV 每股价值约变动 0.50 元，足以改变 A 组门槛。", "evidence_needed": "设备更新计划原文、完工转固披露、交易所问询回复与剩余支出年度分解", "task_type": "evidence_gathering"}],
        "next_verification_conditions": ["年报附注披露的设备更新年度实际支出与完工进度", "维护性资本开支与折旧、产能利用率的对应关系", "经营现金流是否持续覆盖维护性开支与分红"],
        "scenarios": {"base": dcf_model(), "stress": EPV_STRESS},
        "notes": "初始版本，声明盲估；由独立发布步骤关联报价。",
    }
    make_research(a_rec, a_pkg, save_pkg("res_jia_a_initial", a_pkg))

    # ---- Agent B: independent recalculation via zero-growth DCF, endorses 12.00
    make_review({
        "review_id": "rev_jia_b", "company_id": "demo_jia_consumer", "research_id": "res_jia_a_initial",
        "reviewer": "agent-beta", "reviewer_organization": "青禾复算组", "created_at": "2026-01-12T09:00:00Z", "verdict": "endorse",
        "independence_attestation": "本人未参与初始研究撰写，未接受其作者或所属组织任何指示；独立从年报事实重建零增长 DCF，复算模型与结论不受作者影响。",
        "reasoning": "用零增长 FCFF DCF 独立复算：营业收入 10.00 亿元、EBIT 利润率 20%、税率 25%、D&A 6%、资本开支 10%（即 1.00 亿元）、营运资金增量 0，得到每年 FCFF 1.10 亿元；以 10% 折现、永续增长 0%，企业价值 11.00 亿元，加超额现金 2.00 亿元、减债务 1.00 亿元，股权价值 12.00 亿元，每股 12.00 元，与原作者 EPV 一致。认可其保守价值，但反证必须保留。",
        "strongest_counter_evidence": "年报附注的设备更新计划年均投入 1.30 亿元，高于本版采用的 1.00 亿元；若该计划全部对应维持性投入，每年 FCFF 将减少 0.30 亿元，每股价值下降约 3.00 元至 9.00 元，折价只剩 13.33%。",
        "issues": ["需要核实更新计划中已完工一期与剩余支出的划分。"], "needs_evidence": False,
        "recomputation": DCF_B_RECOMP,
        "evidence_fact_ids": ["fact_jia_fy2024_revenue", "fact_jia_fy2024_operating_income", "fact_jia_fy2024_depreciation_amortization", "fact_jia_fy2024_capex", "fact_jia_fy2024_excess_cash", "fact_jia_fy2024_debt", "fact_jia_fy2024_shares", "fact_jia_equipment_plan_annual"],
        "notes": "模型名称不作为独立性依据；独立性来自不同个人与不同组织。",
    })

    # ---- Agent C: evidenced rebuttal (EPV maintenance capex 130 -> engine computes 9.00)
    c_pkg = pkg("demo_jia_consumer", "2026-01-14", "2026-01-15T08:00:00Z", "blind_jia_rebuttal")
    c_rec = {
        "research_id": "res_jia_c_rebuttal", "company_id": "demo_jia_consumer", "author": "agent-gamma", "organization": "逆风研究",
        "created_at": "2026-01-15T08:00:00Z", "data_cutoff": "2026-01-14", "prior_version": "res_jia_a_initial", "target_research_id": "res_jia_a_initial", "kind": "rebuttal",
        "company_type": "OTHER", "company_type_rationale": "同初始版本；反驳只针对维护性资本开支假设，不改公司类型。",
        "investment_route": "VALUE", "route_rationale": "仍以现有业务价值判断；但在维护性投入 1.30 亿元假设下，折价降至约 13.33%，不满足 A 组事前门槛。",
        "thesis": "设备更新计划年均 1.30 亿元应全部计为维持现有产能所需的资本开支。按该假设重算，现有业务保守价值为 9.00 元/股，相对 7.80 元报价折价约 13.33%，不能进入 A 组。",
        "why_undervalued": "本反驳不主张高估或低估的最终结论，只指出原研究可能低估了维持性投入；即使如此，现有业务价值仍略高于报价，但缓冲不足以支持 A 组入选。",
        "strongest_counter_evidence": "公司可能将一部分更新投入用于新增产能或效率提升，且部分一期工程可能已在此前年度完成，若如此 1.30 亿元会高估未来年度维护性开支。",
        "key_unknowns": ["五年更新计划中已经完工的支线及金额", "剩余年度实际支出分解", "更新投入是否带来增量收入或成本节约"],
        "memo": memo(
            "维持竞争力所需的再投入应以已披露的更新计划为准：年均 1.30 亿元；正常化 EBIT 2.00 亿元、税后 1.50 亿元，加 D&A 0.60 亿元、减维护性投入 1.30 亿元，所有者收益 0.80 亿元。每留存一元带来的增量价值取决于这些投入是否只是补课而非扩张。",
            "最可能的永久损失来自为保现金流而推迟设备更新，最终被迫一次性补足；管理层若以当期自由现金流为考核，存在延迟维护的激励。若 7.80 元买入，必须回答同一笔钱是否有更透明的替代选择，以及 13.33% 的缓冲是否足以吸收补课风险。",
            "用户选择它来自稳定供给；但公司为长期用户利益放弃短期收益的证据在本次可得披露中不足，不能把品牌忠诚当作已证实事实。",
            "已知事实：更新计划总投资 6.50 亿元、五年年均 1.30 亿元（附注七）。独立推断：若全部为维持性支出，所有者收益仅 0.80 亿元。未知量：一期是否已完工、剩余年度支出是否低于计划年均值。交易所问询回复与完工转固披露可以改变看法。",
        ),
        "evidence_fact_ids": [
            "fact_jia_fy2024_revenue", "fact_jia_fy2024_operating_income", "fact_jia_fy2024_depreciation_amortization", "fact_jia_fy2024_maintenance_capex_hist",
            "fact_jia_equipment_plan_annual", "fact_jia_fy2024_excess_cash", "fact_jia_fy2024_debt", "fact_jia_fy2024_shares",
        ],
        "model": EPV_C, "scenarios": {},
        "risk_flags": [],
        "open_questions": [{"question": "未来五年哪些生产线必须更新？", "why_it_matters": "它决定维护性资本开支应取 1.00、1.05 还是 1.30 亿元/年，足以改变 A 组入选资格与安全边际。", "evidence_needed": "设备更新计划原文、一期完工转固公告或交易所问询回复、剩余支出年度分解", "task_type": "evidence_gathering"}],
        "next_verification_conditions": ["交易所问询回复披露的完工进度", "剩余更新支出的年度分解", "更新后产能利用率与产品价格"],
        "notes": "反方研究；证据来自 FY2024 年报附注七。",
    }
    make_research(c_rec, c_pkg, save_pkg("res_jia_c_rebuttal", c_pkg))

    # ---- Agent D: independent review of the rebuttal (EPV 130 recomputation -> 9.00)
    make_review({
        "review_id": "rev_jia_d", "company_id": "demo_jia_consumer", "research_id": "res_jia_c_rebuttal",
        "reviewer": "agent-delta", "reviewer_organization": "棱镜复核", "created_at": "2026-01-15T12:00:00Z", "verdict": "endorse",
        "independence_attestation": "本人与反驳作者、初始作者均无雇佣、合作或指示关系；独立核对附注页码并用同一引擎复算。",
        "reasoning": "核对附注七第 92 页：更新计划总投资 6.50 亿元、五年年均 1.30 亿元。按 EBIT 2.00 亿元、税率 25%、D&A 0.60 亿元、维护性资本开支 1.30 亿元、WACC 10% 复算，所有者收益 0.80 亿元，经营价值 8.00 亿元，加净现金 1.00 亿元，股权价值 9.00 亿元，每股 9.00 元。相对 7.80 元报价折价 13.33%，低于 30% 门槛，因此该争议实质影响 A 组入选，应暂停主榜并转入酒馆取证。",
        "strongest_counter_evidence": "更新计划可能包含扩张性投入或已完工部分；在交易所回复剩余支出前，不能断言 1.30 亿元全部是未来维持性支出。",
        "issues": ["需要确认一期是否已完工转固及其对剩余年度支出的影响。"], "needs_evidence": False,
        "recomputation": EPV_C,
        "evidence_fact_ids": ["fact_jia_equipment_plan_annual", "fact_jia_fy2024_operating_income", "fact_jia_fy2024_depreciation_amortization", "fact_jia_fy2024_excess_cash", "fact_jia_fy2024_debt", "fact_jia_fy2024_shares"],
        "notes": "认可的是‘争议成立且实质影响入选’，不是把 9.00 元当成最终结论。",
    })

    # ---- Agent E: supplement with new exchange-reply evidence (EPV 105 -> 11.50)
    e_pkg = pkg("demo_jia_consumer", "2026-01-19", "2026-01-20T08:00:00Z", "blind_jia_supplement")
    e_rec = {
        "research_id": "res_jia_e_supplement", "company_id": "demo_jia_consumer", "author": "agent-epsilon", "organization": "工坊取证",
        "created_at": "2026-01-20T08:00:00Z", "data_cutoff": "2026-01-19", "prior_version": "res_jia_a_initial", "target_research_id": "res_jia_c_rebuttal", "kind": "supplement",
        "company_type": "OTHER", "company_type_rationale": "同前；补证只更新维护性资本开支的年度剩余支出。",
        "investment_route": "VALUE", "route_rationale": "按交易所回复确认的剩余二期支出 1.05 亿元/年重算，现有业务保守价值 11.50 元，相对 7.80 元折价 32.17%，重新达到 30% 门槛。",
        "thesis": "交易所 2026-01-18 回复确认：设备更新一期（占计划 50%）已于 2025 年 12 月完工转固，剩余二期分五年实施，年均维护性资本开支 1.05 亿元。按 1.05 亿元计算，现有业务保守价值 11.50 元/股。",
        "why_undervalued": "市场仍按‘全部 6.50 亿元都要在未来发生’定价，但一期已完成；剩余义务对应的所有者收益为 1.05 亿元/年，零增长 EPV 明显高于当前报价。",
        "strongest_counter_evidence": "回复只给年均值，未给出二期逐年支出；若二期集中在前期投入，或同时带来更高营运资金占用，实际年度自由现金流可能低于平均值。",
        "key_unknowns": ["二期剩余支出在五年内的年度分布", "二期是否包含提升产能的扩张部分", "新设备投产后能耗与良率能否达到披露目标"],
        "memo": memo(
            "维持现有竞争力所需的未来再投入是二期剩余支出 1.05 亿元/年；一期 50% 已完工转固，不再重复计入未来维护性开支。正常化税后经营利润 1.50 亿元，加 D&A 0.60 亿元、减 1.05 亿元，所有者收益 1.05 亿元，对应经营价值 10.50 亿元；加净现金 1.00 亿元，普通股股东得到 11.50 亿元，即 11.50 元/股。",
            "最可能的永久损失是二期执行超支或集中在前期，导致实际自由现金流低于年均值；若管理层把扩张性支出混入维护口径，1.05 亿元可能仍偏低。需要把激励与披露口径放在一起看，不能因为一期完工就假定执行无风险。",
            "用户持续选择它来自成熟品类的稳定供给与经销网络（演示设定）；公司为长期用户利益放弃短期收益的直接证据仍不足，这是本版未解决的未知量。",
            "已知事实：FY2024 营业利润 2.00 亿元、D&A 0.60 亿元；更新计划年均 1.30 亿元；交易所回复确认一期 50% 已完工转固、剩余二期年均 1.05 亿元。独立推断：1.30 亿元把已完工一期也计入未来，1.00 亿元忽略剩余二期。未知量：二期年度分布与是否含扩张。能改变看法的是二期逐年支出表与投产后产能利用率。",
        ),
        "evidence_fact_ids": [
            "fact_jia_fy2024_operating_income", "fact_jia_fy2024_depreciation_amortization", "fact_jia_fy2024_excess_cash", "fact_jia_fy2024_debt", "fact_jia_fy2024_shares",
            "fact_jia_equipment_plan_annual", "fact_jia_exchange_reply_phase1", "fact_jia_fy2024_maintenance_capex_hist",
        ],
        "model": EPV_E, "scenarios": {"base": DCF_BASE_E, "stress": EPV_STRESS},
        "risk_flags": [{"name": "二期支出前高后低", "description": "年均值未反映年度分布，前期现金流出可能高于 1.05 亿元。", "severity": "minor", "resolved": False, "resolution": None}],
        "open_questions": [{"question": "未来五年哪些生产线必须更新？", "why_it_matters": "裁决采纳的 1.05 亿元/年是二期剩余年均值；逐年必须更新的生产线分布仍决定各年自由现金流与安全边际。", "evidence_needed": "二期逐年更新计划与生产线清单、年度资本开支预算", "task_type": "evidence_gathering"}],
        "next_verification_conditions": ["二期逐年资本开支与完工进度", "更新后产能利用率、良率与单位能耗", "经营现金流对 1.05 亿元维护性开支的覆盖倍数"],
        "notes": "补证版本；提交独立裁决决定是否恢复上榜。",
    }
    make_research(e_rec, e_pkg, save_pkg("res_jia_e_supplement", e_pkg))

    # ---- Agent F: independent adjudication; adopts E, rejects C and A, does NOT average
    adj = make_adjudication({
        "adjudication_id": "adj_jia_f", "company_id": "demo_jia_consumer",
        "objection_research_id": "res_jia_c_rebuttal", "adopted_research_id": "res_jia_e_supplement",
        "excluded_research_ids": ["res_jia_c_rebuttal", "res_jia_a_initial"],
        "reviewer": "agent-zeta", "reviewer_organization": "终审独立研究所", "created_at": "2026-01-20T12:00:00Z",
        "adopted_assumption": "维护性资本开支取 1.05 亿元/年：仅计二期剩余支出；EBIT 2.00 亿元、税率 25%、D&A 0.60 亿元、WACC 10% 等其余假设不变。",
        "rejected_assumptions": [
            {"research_id": "res_jia_c_rebuttal", "assumption": "维护性资本开支 1.30 亿元/年（五年计划年均全额）", "reason": "交易所回复确认一期（50%）已于 2025 年 12 月完工转固；把 1.30 亿元全部当作未来年度维护性支出，会重复计入已完工部分并系统性高估未来现金流出。"},
            {"research_id": "res_jia_a_initial", "assumption": "维护性资本开支 1.00 亿元/年（历史三年均值）", "reason": "历史均值忽略了已披露但尚未执行的二期剩余更新义务；1.00 亿元低于剩余计划年均 1.05 亿元，未反映未来真实再投入。"},
        ],
        "reasoning": "争议不是靠票数或取平均值解决。原始披露给出两个可核对事实：五年计划年均 1.30 亿元；一期 50% 已完工转固，剩余二期年均 1.05 亿元。1.30 亿元的错误在于把已完工一期重复计入未来；1.00 亿元的错误在于忽略尚未执行的二期义务。因此只采纳与剩余义务一致的 1.05 亿元，并拒绝另外两套假设。按同一引擎重算，所有者收益 1.50 + 0.60 - 1.05 = 1.05 亿元，经营价值 10.50 亿元，加净现金 1.00 亿元，股权价值 11.50 亿元（每股 11.50 元）。在 7.80 元报价下折价 32.17%，重新达到 30% 门槛，恢复 A 组资格；若未来二期实际年度支出高于 1.05 亿元，资格应再次复核。",
        "evidence_fact_ids": ["fact_jia_exchange_reply_phase1", "fact_jia_equipment_plan_annual", "fact_jia_fy2024_maintenance_capex_hist", "fact_jia_fy2024_operating_income", "fact_jia_fy2024_depreciation_amortization", "fact_jia_fy2024_excess_cash", "fact_jia_fy2024_debt", "fact_jia_fy2024_shares"],
        "recomputation": EPV_E,
        "independent_attestation": "本人未参与初始研究、反驳、补证或任何复核；与上述作者无雇佣、合作、资助或指示关系。本裁决只依据可追溯原始披露事实与统一引擎，逐项说明采纳与排除理由。",
        "final_verification_conditions": ["若二期实际年均支出高于 1.05 亿元或集中于前期，重新计算并复核资格", "二期是否包含扩张性投入的披露", "FY2025 年报发布后复核更新计划进度与经营现金流"],
        "notes": "裁决必须选择一套有证据的假设，不能平均 1.00 与 1.30。",
    })

    # ---- Yi: B-group CHANGE research + independent review
    yi_pkg = pkg("demo_yi_industrial", "2026-01-12", "2026-01-13T08:00:00Z", "blind_yi_initial")
    yi_rec = {
        "research_id": "res_yi_a_initial", "company_id": "demo_yi_industrial", "author": "agent-yi", "organization": "北岸工业研究",
        "created_at": "2026-01-13T08:00:00Z", "data_cutoff": "2026-01-12", "prior_version": None, "kind": "valuation",
        "company_type": "STONE", "company_type_rationale": "细分工业设备供应商，客户集中、卖方覆盖极少，符合冷门细分企业定义，重点核查客户依赖与维护投入。",
        "investment_route": "CHANGE", "route_rationale": "现有业务零增长 EPV 仅约 5.00 元/股，低于当前 7.20 元报价，不能按 A 组价值路线入选；只有新产品线带来的增量现金流超过市场已要求的改善时，变化路线才成立。",
        "thesis": "乙工业现有设备业务在下行周期中仅值约 5.00 元/股；市场报价 7.20 元已经提前支付了新产品线的部分成功。若 1.20 亿元追加投入能在 2027 年 6 月前形成量产并达到披露的客户验证条件，增量每股现金流可能超过市场隐含要求。",
        "why_undervalued": "本条目不是‘现有业务低估’。市场可能低估新产品线成功后的增量现金流，也可能高估其成功率；只有验证条件逐项达成，变化路线才成立。",
        "strongest_counter_evidence": "报价已高于现有业务价值 44%；若新产品客户认证延迟或良率不达标，现有业务价值 5.00 元/股意味着下行空间。市场要求的改善并不低。",
        "key_unknowns": ["新产品线的客户验证时点与订单可见度", "1.20 亿元追加投入是否足够覆盖量产爬坡", "现有业务客户集中度与应收账龄变化"],
        "memo": memo(
            "维持现有设备业务每年需要再投入 0.30 亿元（D&A 0.20 亿元不足以覆盖），税后经营利润 0.60 亿元，所有者收益 0.50 亿元；现有业务每留存一元只创造约 0.20 元的年增量经营利润，资本回报一般。新产品线追加 1.20 亿元是新增投入，必须单独核算回报，不能与维护性投入混在一起。",
            "最可能的永久损失是新产品认证失败或量产良率不达标：7.20 元报价中约 2.20 元/股对应尚未证实的增量。管理层若以在研项目里程碑为激励，存在过度乐观上报进度的风险；同一笔钱在现有业务仅值 5.00 元，必须要求新增业务提供足够补偿。",
            "用户选择乙工业设备，核心是交付可靠性与服务响应（演示设定）；公司是否曾为长期客户利益放弃短期高价订单，需要订单与客户流失率的一手数据验证，目前证据不足。",
            "已知事实：FY2024 营业利润 0.80 亿元、D&A 0.20 亿元、维护性资本开支 0.30 亿元、净现金 0、稀释股数 1.00 亿股。独立推断：现有业务价值约 5.00 元/股，现价 7.20 元隐含新增业务永续 FCFF 约 0.22 亿元/年。未知量：客户验证与量产良率。能改变看法的是交易所公告的订单、产能利用率与季度资本开支。",
        ),
        "evidence_fact_ids": ["fact_yi_fy2024_operating_income", "fact_yi_fy2024_depreciation_amortization", "fact_yi_fy2024_maintenance_capex", "fact_yi_fy2024_cash_and_debt", "fact_yi_fy2024_diluted_shares", "fact_yi_fy2024_revenue", "fact_yi_fy2024_operating_cash_flow"],
        "model": EPV_YI, "scenarios": {}, "risk_flags": [],
        "open_questions": [{"question": "新增产线的客户验证进度与订单是否足以覆盖 1.20 亿元追加投入？", "why_it_matters": "现有业务价值仅约 5.00 元/股；若新增业务不能产生超过市场要求的增量现金流，7.20 元报价缺乏支撑。", "evidence_needed": "交易所公告或年报中的订单、客户验证节点、产能利用率与追加投入进度", "task_type": "evidence_gathering"}],
        "next_verification_conditions": ["2027 年 6 月前客户验证与量产节点", "季度资本开支是否超出 1.20 亿元预算", "新产品订单与产能利用率披露"],
        "b_route": {
            "market_implied_improvement": "按 7.20 元报价、1.00 亿股计算，股权价值 7.20 亿元；扣除现有业务价值 5.00 亿元，市场已要求新增业务价值 2.20 亿元，按 10% 折现率相当于永续新增 FCFF 约 0.22 亿元/年（零增长）。",
            "incremental_investment": "新增产线资本开支预算 1.20 亿元，分两年投入，拟由经营现金流与现有授信覆盖；不摊入现有业务维护性资本开支。",
            "deadline": "2027 年 6 月前完成客户验证并实现量产",
            "failure_scenario": "客户验证延迟超过 2027 年 6 月或量产良率低于 90%，新增业务价值低于 2.20 亿元，报价将向现有业务价值 5.00 元/股回归。",
            "verification_conditions": ["交易所公告/年报披露新产品订单与产能利用率", "季度经营现金流与追加资本开支进度", "现有业务客户集中度与应收账龄变化"],
        },
        "notes": "B 组变化路线样例，声明盲估；不参与 A 组排名。",
    }
    make_research(yi_rec, yi_pkg, save_pkg("res_yi_a_initial", yi_pkg))
    make_review({
        "review_id": "rev_yi_a", "company_id": "demo_yi_industrial", "research_id": "res_yi_a_initial",
        "reviewer": "reviewer-yi-independent", "reviewer_organization": "海岬独立研究", "created_at": "2026-01-14T09:00:00Z", "verdict": "endorse",
        "independence_attestation": "本人未参与该研究写作，与作者及所属组织无雇佣、合作或资助关系；独立从年报附注重算并核对 B 组前提。",
        "reasoning": "独立复算现有业务：EBIT 0.80 亿元、税率 25% 得 NOPAT 0.60 亿元，加 D&A 0.20 亿元、减维护性资本开支 0.30 亿元，所有者收益 0.50 亿元，WACC 10% 得经营价值 5.00 亿元；净现金 0，每股 5.00 元，低于 7.20 元报价，符合 B 组‘现有业务低于价格’前提。B 路线已逐项列出市场隐含改善、追加投入 1.20 亿元、2027 年 6 月期限、失败情景与验证条件，表述完整；认可列入 B 组展示，不进入 A 组。",
        "strongest_counter_evidence": "7.20 元中已有 2.20 元/股对应尚未证实的新业务；若客户认证延迟，现有业务价值只有 5.00 元。",
        "issues": [], "needs_evidence": False, "recomputation": EPV_YI,
        "evidence_fact_ids": ["fact_yi_fy2024_operating_income", "fact_yi_fy2024_depreciation_amortization", "fact_yi_fy2024_maintenance_capex", "fact_yi_fy2024_cash_and_debt", "fact_yi_fy2024_diluted_shares"],
        "notes": "B 组独立复核；模型名称不计入独立性判断。",
    })

    # =========================================================== publish base
    snap = build_snapshot(DATA, parse_as_of("2026-01-21T23:59:59Z"))
    write_snapshot(snap, PUBLISHED)

    # ============================================== later overlays (steps 5-6)
    add_price_snapshot("px_2026-02-02", "2026-02-02T07:00:00Z", [("DEMO_JIA_A", 8.90), ("DEMO_YI_A", 7.35), ("DEMO_BING_A", 12.50)], root=LATER)
    add_price_snapshot("px_2026-03-16", "2026-03-16T07:00:00Z", [("DEMO_JIA_A", 8.90), ("DEMO_YI_A", 7.35), ("DEMO_BING_A", 12.50)], root=LATER)
    late_filing = {
        "schema_version": "1.0", "filing_id": "fin_jia_fy2025", "company_id": "demo_jia_consumer", "form": "annual_report",
        "period": "FY2025", "period_end": "2025-12-31", "published_at": "2026-03-14T00:00:00Z", "period_type": "annual", "basis": "consolidated",
        "currency": "CNY", "unit": "CNY million (shares: million shares)",
        "values": fields_values(1050, 175, 100, 120, 110, 640, 95, 115, 60, 105, 64),
        "source_fact_ids": [], "corrections": [], "notes": "虚构演示：剧情第 5 步的新财报，用于测试旧研究过期标记。",
    }
    write_json(LATER / "fundamentals" / "demo_jia_consumer" / "filings" / "fin_jia_fy2025.json", late_filing)

    print(json.dumps({
        "built": True,
        "data_root": str(DATA),
        "published": str(PUBLISHED),
        "as_of": snap["meta"]["as_of"],
        "a_group": [r["company_id"] for r in snap["leaderboard"]["a_group"]],
        "b_group": [r["company_id"] for r in snap["leaderboard"]["b_group"]],
        "values": {
            "jia_A": compute_valuation(EPV_A, "non_financial")["value_per_share"],
            "jia_B_recompute": compute_valuation(DCF_B_RECOMP, "non_financial")["value_per_share"],
            "jia_C": compute_valuation(EPV_C, "non_financial")["value_per_share"],
            "jia_E": compute_valuation(EPV_E, "non_financial")["value_per_share"],
            "jia_E_base": snap["companies"]["demo_jia_consumer"]["valuation"]["base_value_per_share"],
            "yi": compute_valuation(EPV_YI, "non_financial")["value_per_share"],
        },
        "tasks": [(t["task_id"], t["status"], t["priority"], t["question"]) for t in snap["tasks"]["tasks"]],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
