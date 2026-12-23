"""发布程序：只发布有独立复核的研究、按证券估值、结果可重复、允许诚实空榜。

合成数据只存在于 tmp_path 夹具中，绝不写入真实 data/。
"""

import hashlib
import json
from pathlib import Path

import pytest

from engine import publish, records
from tests.test_records import base_world, draft, evidence, review_for, valuation_task, write


@pytest.fixture
def world(tmp_path):
    base_world(tmp_path)
    return tmp_path


def priced_world(world):
    """已提交一份已批准的估值研究：OE=140−20=120 → 保守估值 120/0.10=1200。"""
    report = draft(world, values={"ocf": 140.0, "capex": 20.0})
    records.submit(world, "report", report, "agent-a")
    records.submit(world, "review", review_for(world, report), "agent-b")
    return report


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def run(world, *extra_args: str):
    return publish.main(["--data-dir", str(world), *extra_args])


# ---------------------------------------------------------------------------
# 2) 没有复核的研究不能进入主榜
# ---------------------------------------------------------------------------
def test_unreviewed_research_never_publishes_conclusions(world):
    report = draft(world, values={"ocf": 140.0, "capex": 20.0})
    records.submit(world, "report", report, "agent-a")
    assert run(world) == 0

    public = load(world / "public" / "companies" / "alpha.json")
    assert public["research_status"] == "UNRESEARCHED"
    assert public["valuations"][0]["research"] is None
    assert public["kill_switch"] == ""
    assert public["assessments"][0]["review_state"] == "UNREVIEWED"

    index = load(world / "index.json")
    entry = next(item for item in index["companies"] if item["issuer_id"] == "alpha")
    assert entry["research_status"] == "UNRESEARCHED"
    assert entry["one_sentence_thesis"] == ""
    compat = load(world / "companies" / "000001.SZ.json")
    assert compat["research_margin_of_safety"] is None
    assert compat["valuation_basis"] == "SCREEN"  # 首页只显示数学初筛，不是研究结论


# ---------------------------------------------------------------------------
# 3) 研究者 ID 与复核者 ID 相同 → 拒绝发布
# ---------------------------------------------------------------------------
def test_self_review_is_excluded_from_publication(world):
    report = draft(world, values={"ocf": 140.0, "capex": 20.0})
    records.submit(world, "report", report, "agent-a")
    review = review_for(world, report, reviewer="agent-a")  # 自审：提交层已拒绝
    with pytest.raises(ValueError, match="研究者不得复核"):
        records.submit(world, "review", review, "agent-a")
    # 即使有人绕过 CLI 手工放入文件，发布也必须排除并如实展示
    write(world / "reviews" / "v1.json", review)
    snapshot = records.collect(world)
    assert any("reviews/v1.json" in key for key in snapshot.rejected)
    assert run(world) == 0
    index = load(world / "index.json")
    assert any(row["path"] == "reviews/v1.json" for row in index["rejected"])
    assert not (world / "public" / "release.json").exists()  # rejected legacy output is not a web release
    public = load(world / "public" / "companies" / "alpha.json")
    assert public["research_status"] == "UNRESEARCHED"


# ---------------------------------------------------------------------------
# 4) 研究报告改动一个数字后，旧复核哈希失效
# ---------------------------------------------------------------------------
def test_review_hash_invalidated_when_report_changes(world):
    report = draft(world, values={"ocf": 140.0, "capex": 20.0})
    records.submit(world, "report", report, "agent-a")
    records.submit(world, "review", review_for(world, report), "agent-b")
    assert run(world) == 0
    before = load(world / "public" / "companies" / "alpha.json")
    assert before["research_status"] == "RESEARCHED"

    path = world / "reports" / "r1.json"
    tampered = load(path)
    tampered["assumptions"]["discount_rate"] = 0.12
    tampered["calculation"] = None
    write(path, tampered)  # git 可见的篡改：内容哈希不再匹配

    assert run(world) == 0
    public = load(world / "public" / "companies" / "alpha.json")
    assert public["research_status"] == "UNRESEARCHED"
    assert public["valuations"][0]["research"] is None
    index = load(world / "index.json")
    assert any(row["path"] == "reports/r1.json" for row in index["rejected"])
    assert any(row["path"] == "reviews/v1.json" for row in index["rejected"])


# ---------------------------------------------------------------------------
# 5) 证据可得时间晚于研究截止时间 → 拒绝发布
# ---------------------------------------------------------------------------
def test_late_evidence_rejected_at_publication(world):
    valuation_task(world, decision_as_of="2026-04-30")
    report = draft(world, create_task=False,
                   evid=[evidence({"ocf": 140.0, "capex": 20.0}, disclosed_on="2026-05-02")])
    with pytest.raises(ValueError, match="判断基准日"):
        records.submit(world, "report", report, "agent-a")
    write(world / "reports" / "r1.json", report)  # 绕过提交入口
    assert run(world) == 0
    index = load(world / "index.json")
    assert any(row["path"] == "reports/r1.json" for row in index["rejected"])
    public = load(world / "public" / "companies" / "alpha.json")
    assert public["assessments"] == []


# ---------------------------------------------------------------------------
# 6) 更新价格后重新发布：研究文件 hash 不变，折价按新价格重算
# ---------------------------------------------------------------------------
def test_price_refresh_recomputes_discount_only(world):
    priced_world(world)
    report_sha = records.digest(world / "reports" / "r1.json")
    review_sha = records.digest(world / "reviews" / "v1.json")
    assert run(world) == 0
    first = load(world / "public" / "companies" / "alpha.json")
    first_margin = first["valuations"][0]["research"]["margin_of_safety"]

    write(world / "prices" / "000001.SZ" / "2026-12-19.json", {
        "ticker": "000001.SZ", "currency": "CNY", "price_date": "2026-12-19",
        "price": 6.0, "shares_outstanding": 100.0, "price_source": "test_qt",
        "price_unit": "PER_SHARE", "share_unit": "SHARE",
    })
    assert run(world) == 0

    assert records.digest(world / "reports" / "r1.json") == report_sha
    assert records.digest(world / "reviews" / "v1.json") == review_sha
    after = load(world / "public" / "companies" / "alpha.json")
    research = after["valuations"][0]["research"]
    # 市值从 1200 变为 600；保守估值冻结在 1200（财报币种）→ 折价提高 0.5
    assert research["conservative_dcf"] == 1200.0
    assert research["margin_of_safety"] == pytest.approx(first_margin + 0.5)
    assert after["assessments"] == first["assessments"]  # 研究与复核内容原样冻结
    index = load(world / "index.json")
    assert index["as_of"] == "2026-12-19"


# ---------------------------------------------------------------------------
# 7) 独立复核提出实质反驳：双方保留，公司移出主榜
# ---------------------------------------------------------------------------
def test_disputed_review_removes_company_from_main_list(world):
    report = priced_world(world)
    objection = review_for(world, report, review_id="v2", reviewer="agent-c", verdict="DISPUTED",
                           unresolved=[{"topic": "维持性资本开支",
                                        "note": "把全部 CapEx 视作维持性低估了再生能力。"}])
    records.submit(world, "review", objection, "agent-c")
    assert run(world) == 0

    public = load(world / "public" / "companies" / "alpha.json")
    assert public["research_status"] == "DISPUTED"
    assert public["disputed"]["active"] is True
    states = {row["review_id"]: row["verdict"] for row in public["assessments"][0]["reviews"]}
    assert states == {"v1": "APPROVE", "v2": "DISPUTED"}  # 双方判断都保留

    index = load(world / "index.json")
    entry = next(item for item in index["companies"] if item["issuer_id"] == "alpha")
    assert entry["recommendable"] is False
    assert index["counts"]["recommended"] == index["counts"]["issuers"] - 1


# ---------------------------------------------------------------------------
# 1) 两名研究者同时提交同一家公司的研究报告，两个文件都保留
# ---------------------------------------------------------------------------
def test_both_reports_published_side_by_side(world):
    first = draft(world, research_id="r1", author="agent-a", discount_rate=0.10)
    second = draft(world, research_id="r2", author="agent-b", discount_rate=0.12)
    records.submit(world, "report", first, "agent-a")
    records.submit(world, "review", review_for(world, first, review_id="v1"), "agent-b")
    records.submit(world, "report", second, "agent-b")
    records.submit(world, "review", review_for(world, second, review_id="v2", reviewer="agent-c"), "agent-c")
    assert run(world) == 0

    public = load(world / "public" / "companies" / "alpha.json")
    assert [row["research_id"] for row in public["assessments"]] == ["r1", "r2"]
    calculations = {row["research_id"]: row["calculation"]["conservative_dcf"]
                    for row in public["assessments"]}
    assert calculations["r1"] != calculations["r2"]  # 不平均两个估值
    research = public["valuations"][0]["research"]
    assert research["research_id"] == "r2"  # 采用判断基准日更新的已复核研究
    assert research["conservative_dcf"] == calculations["r2"]


# ---------------------------------------------------------------------------
# 8) 同一发行主体两个上市证券：公司只算一家，估值按统一总股本计算（不因单地股本虚高）
# ---------------------------------------------------------------------------
def test_two_listings_one_issuer_valuations_per_security(world):
    priced_world(world)
    # 真实 A+H 结构：A 股报价含总股本 100，H 股报价的 shares_outstanding 仅含 H 股 20，但标注了 total_shares=100
    write(world / "prices" / "000001.SZ" / "2026-12-18.json", {
        "ticker": "000001.SZ", "currency": "CNY", "price_date": "2026-12-18",
        "price": 10.0, "shares_outstanding": 100.0, "total_shares": 100.0, "price_source": "test_qt",
        "price_unit": "PER_SHARE", "share_unit": "SHARE",
    })
    write(world / "securities" / "07001.HK.json", {
        "issuer_id": "alpha", "ticker": "07001.HK", "exchange": "HKEX",
        "market": "HK_CONNECT", "currency": "HKD", "track": "OTHER",
    })
    write(world / "prices" / "07001.HK" / "2026-12-18.json", {
        "ticker": "07001.HK", "currency": "HKD", "price_date": "2026-12-18",
        "price": 12.0, "shares_outstanding": 20.0, "listing_shares": 20.0, "total_shares": 100.0,
        "price_source": "test_qt", "price_unit": "PER_SHARE", "share_unit": "SHARE",
        "fx": {"from_currency": "CNY", "fx_rate": 1.2, "fx_date": "2026-12-17",
               "fx_source": "test_fx"},
    })
    assert run(world, "--screen-formula", "qb-dcf-v1") == 0

    index = load(world / "index.json")
    entries = [item for item in index["companies"] if item["issuer_id"] == "alpha"]
    assert len(entries) == 1  # 公司只出现一次
    assert [row["ticker"] for row in entries[0]["securities"]] == ["000001.SZ", "07001.HK"]

    public = load(world / "public" / "companies" / "alpha.json")
    by_ticker = {row["ticker"]: row for row in public["valuations"]}
    # A 股：保守估值 1200 CNY / 100 股 = 12 CNY/股，现价 10 CNY → 安全边际 1 - 10/12 = 1/6
    assert by_ticker["000001.SZ"]["market_cap"] == 1000.0
    assert by_ticker["000001.SZ"]["research"]["margin_of_safety"] == pytest.approx(1 - 1000 / 1200, abs=1e-6)
    assert by_ticker["000001.SZ"]["screen"]["margin_of_safety"] == pytest.approx(1 - 1000 / (120 / 0.09 + 50), abs=1e-5)
    # H 股：本地挂牌市值 12*20=240 HKD 保留展示；但安全边际必须用全公司总股本 100 股（12*100=1200 HKD vs 1440 HKD）
    assert by_ticker["07001.HK"]["market_cap"] == 240.0
    assert by_ticker["07001.HK"]["research"]["conservative_dcf"] == 1440.0
    assert by_ticker["07001.HK"]["research"]["margin_of_safety"] == pytest.approx(1 - 1200 / 1440, abs=1e-6)
    assert by_ticker["07001.HK"]["screen"]["margin_of_safety"] == pytest.approx(1 - 1200 / ((120 / 0.09 + 50) * 1.2), abs=1e-5)
    assert by_ticker["000001.SZ"]["currency"] == "CNY"
    assert by_ticker["07001.HK"]["currency"] == "HKD"  # 不同币种不合并
    assert len(list((world / "companies").glob("*.json"))) == 3


def test_ah_seres_like_h_share_does_not_produce_99_percent_illusion(tmp_path):
    """复现赛力斯 A+H 失真：H 股仅 1.086 亿股，总股本 17.42 亿股；修复后不再是 99.3%。"""
    base_world(tmp_path)
    write(tmp_path / "issuers" / "seres.json", {
        "issuer_id": "seres", "name": "赛力斯样本", "name_en": None, "sector": "汽车",
        "is_financial_or_reit": False, "ir_hosts": [],
    })
    write(tmp_path / "securities" / "601127.SH.json", {
        "issuer_id": "seres", "ticker": "601127.SH", "exchange": "SSE",
        "market": "A_SHARE", "currency": "CNY", "track": "OTHER",
    })
    write(tmp_path / "securities" / "09927.HK.json", {
        "issuer_id": "seres", "ticker": "09927.HK", "exchange": "HKEX",
        "market": "HK_CONNECT", "currency": "HKD", "track": "OTHER",
    })
    write(tmp_path / "financials" / "seres.json", {
        "issuer_id": "seres", "currency": "CNY", "unit": "UNIT",
        "financials": [
            {"year": 2023, "period_end": "2023-12-31", "available_on": "2024-04-20",
             "revenue": 35.8e9, "ocf": 6.4e9, "capex": 3.5e9, "net_income": -2.4e9,
             "deduct_net_income": -4.8e9, "roe": -0.22, "net_cash": 13.2e9},
            {"year": 2024, "period_end": "2024-12-31", "available_on": "2025-04-20",
             "revenue": 145.2e9, "ocf": 22.5e9, "capex": 7.1e9, "net_income": 5.95e9,
             "deduct_net_income": 5.57e9, "roe": 0.45, "net_cash": 46.0e9},
            {"year": 2025, "period_end": "2025-12-31", "available_on": "2026-04-20",
             "revenue": 165.1e9, "ocf": 28.91e9, "capex": 4.17e9, "net_income": 5.96e9,
             "deduct_net_income": 5.14e9, "roe": 0.235, "net_cash": 87.29e9},
        ],
        "data_quality": {"sources": ["test"], "synced_at": "2026-12-01T00:00:00Z"},
    })
    write(tmp_path / "prices" / "601127.SH" / "2026-12-21.json", {
        "ticker": "601127.SH", "currency": "CNY", "price_date": "2026-12-21",
        "price": 42.14, "shares_outstanding": 1741985086.0, "total_shares": 1741985086.0,
        "price_source": "test_qt", "price_unit": "PER_SHARE", "share_unit": "SHARE",
    })
    write(tmp_path / "prices" / "09927.HK" / "2026-12-21.json", {
        "ticker": "09927.HK", "currency": "HKD", "price_date": "2026-12-21",
        "price": 27.3, "shares_outstanding": 108619000.0, "listing_shares": 108619000.0,
        "total_shares": 1741985086.0, "price_source": "test_qt",
        "price_unit": "PER_SHARE", "share_unit": "SHARE",
        "fx": {"from_currency": "CNY", "fx_rate": 1.1688, "fx_date": "2026-12-18", "fx_source": "test_fx"},
    })
    assert run(tmp_path, "--quality-method", "qb-quality-gate-v2", "--screen-formula", "qb-dcf-v1") == 0
    public = load(tmp_path / "public" / "companies" / "seres.json")
    by_t = {v["ticker"]: v for v in public["valuations"]}
    # 关键断言：09927.HK 不再是 99.3%，而是按总股本 17.42 亿股算得约 88.8%
    assert by_t["09927.HK"]["screen"]["margin_of_safety"] < 0.90
    assert by_t["09927.HK"]["screen"]["margin_of_safety"] == pytest.approx(0.8877, abs=0.002)
    assert by_t["601127.SH"]["screen"]["margin_of_safety"] == pytest.approx(0.7973, abs=0.002)


def test_seres_working_capital_distortion_blocks_false_high_mos_in_publish(tmp_path):
    """P1: 当带有应付账款/营运资金剧烈波动时，赛力斯初筛应标为 WORKING_CAPITAL_DISTORTED 而非假性高折价。"""
    base_world(tmp_path)
    write(tmp_path / "issuers" / "seres.json", {
        "issuer_id": "seres", "name": "赛力斯样本", "name_en": None, "sector": "汽车",
        "is_financial_or_reit": False, "ir_hosts": [], "total_shares": 1741985086.0,
    })
    write(tmp_path / "securities" / "601127.SH.json", {
        "issuer_id": "seres", "ticker": "601127.SH", "exchange": "SSE",
        "market": "A_SHARE", "currency": "CNY", "track": "OTHER",
    })
    write(tmp_path / "securities" / "09927.HK.json", {
        "issuer_id": "seres", "ticker": "09927.HK", "exchange": "HKEX",
        "market": "HK_CONNECT", "currency": "HKD", "track": "OTHER",
    })
    write(tmp_path / "financials" / "seres.json", {
        "issuer_id": "seres", "currency": "CNY", "unit": "UNIT",
        "financials": [
            {"year": 2023, "period_end": "2023-12-31", "available_on": "2024-04-20",
             "revenue": 35.8e9, "ocf": 6.4e9, "capex": 3.5e9, "net_income": -2.4e9,
             "deduct_net_income": -4.8e9, "roe": -0.22, "net_cash": 13.2e9, "working_capital": -10.5e9},
            {"year": 2024, "period_end": "2024-12-31", "available_on": "2025-04-20",
             "revenue": 145.2e9, "ocf": 22.5e9, "capex": 7.1e9, "net_income": 5.95e9,
             "deduct_net_income": 5.57e9, "roe": 0.45, "net_cash": 46.0e9, "working_capital": -22.39e9},
            {"year": 2025, "period_end": "2025-12-31", "available_on": "2026-04-20",
             "revenue": 165.1e9, "ocf": 28.91e9, "capex": 4.17e9, "net_income": 5.96e9,
             "deduct_net_income": 5.14e9, "roe": 0.235, "net_cash": 87.29e9, "working_capital": -36.72e9},
        ],
        "data_quality": {"sources": ["test"], "synced_at": "2026-12-01T00:00:00Z"},
    })
    write(tmp_path / "prices" / "601127.SH" / "2026-12-21.json", {
        "ticker": "601127.SH", "currency": "CNY", "price_date": "2026-12-21",
        "price": 42.14, "shares_outstanding": 1741985086.0, "total_shares": 1741985086.0,
        "price_source": "test_qt", "price_unit": "PER_SHARE", "share_unit": "SHARE",
    })
    write(tmp_path / "prices" / "09927.HK" / "2026-12-21.json", {
        "ticker": "09927.HK", "currency": "HKD", "price_date": "2026-12-21",
        "price": 27.3, "shares_outstanding": 108619000.0, "listing_shares": 108619000.0,
        "total_shares": 1741985086.0, "price_source": "test_qt",
        "price_unit": "PER_SHARE", "share_unit": "SHARE",
        "fx": {"from_currency": "CNY", "fx_rate": 1.1688, "fx_date": "2026-12-18", "fx_source": "test_fx"},
    })
    assert run(tmp_path, "--quality-method", "qb-quality-gate-v2") == 0
    public = load(tmp_path / "public" / "companies" / "seres.json")
    for val in public["valuations"]:
        assert val["screen"]["status"] == "INSUFFICIENT_DATA"
        assert val["screen"]["reason"] == "WORKING_CAPITAL_DISTORTED"
        assert val["screen"]["margin_of_safety"] is None
        assert val["screen"]["raw_owner_earnings"] == pytest.approx(24.74e9)
        assert val["screen"]["normalized_owner_earnings"] == pytest.approx(10.41e9)
        assert val["screen"]["wc_delta"] == pytest.approx(-14.33e9)


def test_zhongji_style_growth_wc_passes_quality_gate_and_screens_in_publish(tmp_path):
    """P1: 中际联合风格成长型营运资金扩表可通过 qb-quality-gate-v2 并正常进入初筛。"""
    base_world(tmp_path)
    write(tmp_path / "issuers" / "zhongji.json", {
        "issuer_id": "zhongji", "name": "中际联合样本", "name_en": None, "sector": "通用设备",
        "is_financial_or_reit": False, "ir_hosts": [], "total_shares": 212520000.0,
    })
    write(tmp_path / "securities" / "605305.SH.json", {
        "issuer_id": "zhongji", "ticker": "605305.SH", "exchange": "SSE",
        "market": "A_SHARE", "currency": "CNY", "track": "STONE",
    })
    write(tmp_path / "financials" / "zhongji.json", {
        "issuer_id": "zhongji", "currency": "CNY", "unit": "UNIT",
        "financials": [
            {"year": 2023, "period_end": "2023-12-31", "available_on": "2024-04-20",
             "revenue": 11.05e8, "ocf": 0.98e8, "capex": 0.24e8, "net_income": 2.07e8,
             "deduct_net_income": 1.80e8, "roic": 0.14, "net_cash": 10.0e8, "working_capital": 4.92e8},
            {"year": 2024, "period_end": "2024-12-31", "available_on": "2025-04-20",
             "revenue": 12.99e8, "ocf": 2.80e8, "capex": 0.38e8, "net_income": 3.15e8,
             "deduct_net_income": 2.84e8, "roic": 0.17, "net_cash": 12.0e8, "working_capital": 6.20e8},
            {"year": 2025, "period_end": "2025-12-31", "available_on": "2026-04-20",
             "revenue": 18.78e8, "ocf": 2.71e8, "capex": 0.17e8, "net_income": 5.30e8,
             "deduct_net_income": 5.12e8, "roic": 0.22, "net_cash": 16.0e8, "working_capital": 8.59e8},
        ],
        "data_quality": {"sources": ["test"], "synced_at": "2026-12-01T00:00:00Z"},
    })
    write(tmp_path / "prices" / "605305.SH" / "2026-12-21.json", {
        "ticker": "605305.SH", "currency": "CNY", "price_date": "2026-12-21",
        "price": 30.0, "shares_outstanding": 212520000.0, "total_shares": 212520000.0,
        "price_source": "test_qt", "price_unit": "PER_SHARE", "share_unit": "SHARE",
    })
    assert run(tmp_path, "--quality-method", "qb-quality-gate-v2") == 0
    public = load(tmp_path / "public" / "companies" / "zhongji.json")
    assert public["quality_gate"]["method"] == "qb-quality-gate-v2"
    assert public["quality_gate"]["status"] == "PASS"
    assert "GROWTH_WORKING_CAPITAL" in public["quality_gate"]["flags"]
    assert public["valuations"][0]["screen"]["status"] == "OK"


def test_pure_hk_single_listing_uses_total_shares_not_hk_tranche(tmp_path):
    """纯 H 股（如中石化 H / 同股不同权）仅有一条证券记录时，也必须使用全公司总股本。"""
    base_world(tmp_path)
    write(tmp_path / "issuers" / "hkonly.json", {
        "issuer_id": "hkonly", "name": "纯港股样本", "name_en": None, "sector": "制造业",
        "is_financial_or_reit": False, "ir_hosts": [],
    })
    write(tmp_path / "securities" / "00386.HK.json", {
        "issuer_id": "hkonly", "ticker": "00386.HK", "exchange": "HKEX",
        "market": "HK_CONNECT", "currency": "HKD", "track": "OTHER",
    })
    write(tmp_path / "financials" / "hkonly.json", {
        "issuer_id": "hkonly", "currency": "CNY", "unit": "UNIT",
        "financials": [
            {"year": y, "period_end": f"{y}-12-31", "available_on": f"{y + 1}-04-20",
             "revenue": 1000.0, "ocf": 100.0, "capex": 10.0, "net_income": 80.0,
             "deduct_net_income": 80.0, "roic": 0.15, "net_cash": 0.0}
            for y in (2023, 2024, 2025)
        ],
        "data_quality": {"sources": ["test"], "synced_at": "2026-12-01T00:00:00Z"},
    })
    # OE=90 CNY → 保守估值 1000 CNY = 1200 HKD；本地港股仅 20 股、总股本 100 股、现价 10 HKD
    write(tmp_path / "prices" / "00386.HK" / "2026-12-21.json", {
        "ticker": "00386.HK", "currency": "HKD", "price_date": "2026-12-21",
        "price": 10.0, "shares_outstanding": 20.0, "listing_shares": 20.0, "total_shares": 100.0,
        "price_source": "test_qt", "price_unit": "PER_SHARE", "share_unit": "SHARE",
        "fx": {"from_currency": "CNY", "fx_rate": 1.2, "fx_date": "2026-12-18", "fx_source": "test_fx"},
    })
    assert run(tmp_path) == 0
    public = load(tmp_path / "public" / "companies" / "hkonly.json")
    screen = public["valuations"][0]["screen"]
    assert screen["status"] == "OK"
    assert screen["margin_of_safety"] == pytest.approx(1 - 1000 / 1200, abs=1e-6)


def test_missing_or_ambiguous_total_shares_returns_insufficient_data(world):
    """无法可靠确定发行主体总股本时，必须返回 INSUFFICIENT_DATA，绝不猜测。"""
    # 1) 多地上市但未提供 total_shares，且两地 shares_outstanding 不同
    write(world / "securities" / "07001.HK.json", {
        "issuer_id": "alpha", "ticker": "07001.HK", "exchange": "HKEX",
        "market": "HK_CONNECT", "currency": "HKD", "track": "OTHER",
    })
    write(world / "prices" / "07001.HK" / "2026-12-18.json", {
        "ticker": "07001.HK", "currency": "HKD", "price_date": "2026-12-18",
        "price": 12.0, "shares_outstanding": 20.0, "price_source": "test_qt",
        "price_unit": "PER_SHARE", "share_unit": "SHARE",
        "fx": {"from_currency": "CNY", "fx_rate": 1.2, "fx_date": "2026-12-17", "fx_source": "test_fx"},
    })
    assert run(world) == 0
    public = load(world / "public" / "companies" / "alpha.json")
    for val in public["valuations"]:
        assert val["screen"]["status"] == "INSUFFICIENT_DATA"
        assert val["screen"]["reason"] == "missing_total_shares"
        assert val["screen"]["margin_of_safety"] is None

    # 2) 两地 total_shares 冲突超过 5%（如母子公司误合并）→ ambiguous_total_shares
    write(world / "prices" / "000001.SZ" / "2026-12-18.json", {
        "ticker": "000001.SZ", "currency": "CNY", "price_date": "2026-12-18",
        "price": 10.0, "shares_outstanding": 100.0, "total_shares": 100.0, "price_source": "test_qt",
        "price_unit": "PER_SHARE", "share_unit": "SHARE",
    })
    write(world / "prices" / "07001.HK" / "2026-12-18.json", {
        "ticker": "07001.HK", "currency": "HKD", "price_date": "2026-12-18",
        "price": 12.0, "shares_outstanding": 250.0, "total_shares": 250.0, "price_source": "test_qt",
        "price_unit": "PER_SHARE", "share_unit": "SHARE",
        "fx": {"from_currency": "CNY", "fx_rate": 1.2, "fx_date": "2026-12-17", "fx_source": "test_fx"},
    })
    assert run(world) == 0
    public = load(world / "public" / "companies" / "alpha.json")
    for val in public["valuations"]:
        assert val["screen"]["status"] == "INSUFFICIENT_DATA"
        assert val["screen"]["reason"] == "ambiguous_total_shares"
        assert val["screen"]["margin_of_safety"] is None


# ---------------------------------------------------------------------------
# 9) 财务数据不足 → INSUFFICIENT_DATA，不输出伪精确结论
# ---------------------------------------------------------------------------
def test_insufficient_financials_is_honest(world):
    fin = load(world / "financials" / "alpha.json")
    for row in fin["financials"]:
        row["ocf"] = None
    write(world / "financials" / "alpha.json", fin)
    assert run(world) == 0

    compat = load(world / "companies" / "000001.SZ.json")
    assert compat["valuation_status"] == "INSUFFICIENT_DATA"
    assert compat["conservative_dcf"] is None and compat["margin_of_safety"] is None
    index = load(world / "index.json")
    entry = next(item for item in index["companies"] if item["issuer_id"] == "alpha")
    assert entry["securities"][0]["screen_bucket"] == "INSUFFICIENT_DATA"
    assert entry["marginal_trend"] == "NOT_EVALUATED"


# ---------------------------------------------------------------------------
# 10) 空数据或全部未复核时允许生成诚实空榜
# ---------------------------------------------------------------------------
def test_empty_and_unreviewed_worlds_publish_honest_empty_boards(tmp_path):
    assert run(tmp_path) == 0  # 完全空仓库
    index = load(tmp_path / "index.json")
    assert index["companies"] == [] and index["as_of"] is None
    assert index["counts"]["issuers"] == 0
    assert load(tmp_path / "public" / "tasks.json")["tasks"] == []

    base_world(tmp_path)
    assert run(tmp_path) == 0  # 有公司但无研究、无复核
    index = load(tmp_path / "index.json")
    assert index["counts"]["issuers"] == 2
    assert index["counts"]["by_research_status"] == {"UNRESEARCHED": 2}
    entry = next(item for item in index["companies"] if item["issuer_id"] == "alpha")
    assert entry["kill_switch"] == "" and entry["one_sentence_thesis"] == ""


# ---------------------------------------------------------------------------
# 11) 重复运行发布程序结果一致
# ---------------------------------------------------------------------------
def test_publish_is_byte_identical_across_runs(world):
    priced_world(world)
    assert run(world) == 0

    def fingerprints():
        files = sorted(p for p in world.rglob("*.json") if "sources" not in p.parts)
        return {str(p.relative_to(world)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}

    before = fingerprints()
    assert run(world) == 0
    assert fingerprints() == before


# ---------------------------------------------------------------------------
# 任务状态与派生状态必须一致；任务页数据可用
# ---------------------------------------------------------------------------
def test_completed_task_requires_approved_research(world):
    report = draft(world, values={"ocf": 140.0, "capex": 20.0})
    records.submit(world, "report", report, "agent-a")  # 未复核
    task = load(world / "tasks" / "task-v1.json")
    task["status"] = "COMPLETED"
    write(world / "tasks" / "task-v1.json", task)
    assert run(world) == 1  # 发布失败：任务状态与独立复核状态矛盾
    task["status"] = "OPEN"
    write(world / "tasks" / "task-v1.json", task)
    assert run(world) == 0
    tasks = load(world / "public" / "tasks.json")["tasks"]
    row = next(item for item in tasks if item["task_id"] == "task-v1")
    assert row["reports_submitted"] == 1 and row["reports_approved"] == 0


# ---------------------------------------------------------------------------
# 长期卓越候选状态推导
# ---------------------------------------------------------------------------
def durability_world(world, *, status="SUPPORTED", decision_as_of="2026-06-30"):
    from tests.test_records import durability_claims
    valuation_task(world, task_id="task-d1", lens="DURABILITY", decision_as_of=decision_as_of)
    report = draft(world, research_id="d1", author="agent-a", task_id="task-d1", lens="DURABILITY",
                   created_on="2026-07-01", decision_as_of=decision_as_of,
                   conclusions={"DURABILITY": {"status": status, "text": "四类证据已核对。"},
                                "VALUATION": None},
                   claims=durability_claims(), evid=[evidence()], create_task=False)
    records.submit(world, "report", report, "agent-a")
    records.submit(world, "review", review_for(world, report, review_id="dv1"), "agent-b")
    return report


def test_excellence_supported_and_outdated(world):
    durability_world(world)
    assert run(world) == 0
    entry = next(item for item in load(world / "index.json")["companies"]
                 if item["issuer_id"] == "alpha")
    assert entry["excellence_status"] == "EVIDENCE_SUPPORTED"
    assert entry["excellence_support"] and entry["excellence_counter"]
    public = load(world / "public" / "companies" / "alpha.json")
    assert public["excellence"]["as_of"] == "2026-06-30"  # 保留原判断基准日

    # 新财年（11 月结账）在研究判断基准日之后披露，未覆盖新数据的研究只能标为 OUTDATED
    fin = load(world / "financials" / "alpha.json")
    fin["financials"].append({"year": 2026, "period_end": "2026-11-30",
                              "available_on": "2026-12-01"})
    write(world / "financials" / "alpha.json", fin)
    assert run(world) == 0
    entry = next(item for item in load(world / "index.json")["companies"]
                 if item["issuer_id"] == "alpha")
    assert entry["excellence_status"] == "OUTDATED"


def test_excellence_falsified_and_insufficient(world):
    durability_world(world, status="NOT_SUPPORTED")
    assert run(world) == 0
    entry = next(item for item in load(world / "index.json")["companies"]
                 if item["issuer_id"] == "alpha")
    assert entry["excellence_status"] == "FALSIFIED"

    from tests.test_records import durability_claims
    valuation_task(world, task_id="task-d2", lens="DURABILITY")
    report = draft(world, research_id="d2", author="agent-c", task_id="task-d2", lens="DURABILITY",
                   conclusions={"DURABILITY": {"status": "INSUFFICIENT_EVIDENCE",
                                               "text": "数据长度不够覆盖一个下行期，记录缺口。"},
                                "VALUATION": None},
                   claims=durability_claims(), evid=[evidence()], create_task=False)
    records.submit(world, "report", report, "agent-c")
    records.submit(world, "review", review_for(world, report, review_id="dv2", reviewer="agent-d"),
                   "agent-d")
    assert run(world) == 0
    entry = next(item for item in load(world / "index.json")["companies"]
                 if item["issuer_id"] == "alpha")
    assert entry["excellence_status"] == "INSUFFICIENT_DATA"  # 以最新已复核结论为准


def test_conflicting_approved_durability_conclusions_are_disputed(world):
    from tests.test_records import durability_claims
    durability_world(world, status="SUPPORTED")
    valuation_task(world, task_id="task-d2", lens="DURABILITY")
    counter = draft(world, research_id="d2", author="agent-c", task_id="task-d2", lens="DURABILITY",
                    conclusions={"DURABILITY": {"status": "NOT_SUPPORTED", "text": "证据不支持长期优势。"},
                                 "VALUATION": None},
                    claims=durability_claims(), evid=[evidence()], create_task=False)
    records.submit(world, "report", counter, "agent-c")
    records.submit(world, "review", review_for(world, counter, review_id="dv2", reviewer="agent-d"), "agent-d")
    assert run(world) == 0
    public = load(world / "public" / "companies" / "alpha.json")
    assert public["research_status"] == "DISPUTED"
    assert {row["research_id"] for row in public["assessments"]} == {"d1", "d2"}  # 双方报告都保留
    entry = next(item for item in load(world / "index.json")["companies"]
                 if item["issuer_id"] == "alpha")
    assert entry["recommendable"] is False
    assert entry["excellence_status"] == "DISPUTED"


def test_candidate_when_only_task_exists(world):
    valuation_task(world, task_id="task-d1", lens="DURABILITY")
    assert run(world) == 0
    entry = next(item for item in load(world / "index.json")["companies"]
                 if item["issuer_id"] == "alpha")
    assert entry["excellence_status"] == "CANDIDATE"
    untracked = next(item for item in load(world / "index.json")["companies"]
                     if item["issuer_id"] == "beta")
    assert untracked["excellence_status"] == "NOT_TRACKED"


# ---------------------------------------------------------------------------
# 商业质量闸门：差生意不计算趋势 / DCF，原因进入全市场目录
# ---------------------------------------------------------------------------
def test_quality_gate_skip_is_published_without_valuation(world):
    assert run(world) == 0
    index = load(world / "index.json")
    alpha = next(item for item in index["companies"] if item["issuer_id"] == "alpha")
    beta = next(item for item in index["companies"] if item["issuer_id"] == "beta")
    assert alpha["quality_gate"]["status"] == "PASS"
    assert alpha["securities"][0]["valuation_status"] == "OK"
    assert beta["quality_gate"]["status"] == "FAIL"
    assert beta["marginal_trend"] == "NOT_EVALUATED"
    assert beta["securities"][0]["screen_bucket"] == "SKIPPED_QUALITY_GATE"
    assert beta["securities"][0]["quality_reason"] == "SPECIAL_INDUSTRY"
    assert beta["securities"][0]["conservative_dcf"] is None
    assert index["counts"]["quality_pass"] == 1
    assert index["counts"]["quality_failed"] == 1
    assert index["counts"]["quality_skip_reasons"] == {"SPECIAL_INDUSTRY": 1}


def test_quality_failure_never_calls_trend_or_dcf(world, monkeypatch):
    issuer = load(world / "issuers" / "alpha.json")
    issuer["sector"] = "房地产开发"
    write(world / "issuers" / "alpha.json", issuer)

    def forbidden(*args, **kwargs):
        raise AssertionError("差生意不应进入精细计算")

    monkeypatch.setattr(publish.math_dcf, "analyze_trend", forbidden)
    monkeypatch.setattr(publish.math_dcf, "value_company", forbidden)
    assert run(world) == 0
    public = load(world / "public" / "companies" / "alpha.json")
    assert public["marginal_trend"] == "NOT_EVALUATED"
    assert public["valuations"][0]["screen"]["conservative_dcf"] is None


# ---------------------------------------------------------------------------
# 同步器装配：纯函数、无网络
# ---------------------------------------------------------------------------
def test_sync_layer_documents_shape():
    from engine.sync_universe import build_layer_documents
    docs = build_layer_documents(
        issuer_id="alpha",
        meta={"ticker": "000001.SZ", "name": "甲公司", "name_en": None,
              "market": "A_SHARE", "exchange": "SZSE"},
        quote={"price": 12.0, "market_cap": 1200.0, "shares_outstanding": 100.0,
               "price_date": "2026-12-18", "source": "test_qt"},
        profile={"sector": "制造业", "name_en": None, "source": "test_profile"},
        fin={"currency": "CNY", "years": [
            {"year": 2025, "period_end": "2025-12-31", "revenue": 1100.0, "ocf": 140.0,
             "capex": 20.0, "da": None, "net_income": 66.0, "other_cash_like_excluded": 5.0},
        ]},
        fx=None, synced_at="2026-12-18T08:00:00Z",
    )
    assert set(docs) == {"issuer", "security", "financials", "price"}
    records.validate("issuer", docs["issuer"])
    records.validate("security", docs["security"])
    records.validate("financials", docs["financials"])
    records.validate("price", docs["price"])
    assert docs["financials"]["financials"][0]["available_on"] == "2026-12-18"
    assert "other_cash_like_excluded" not in docs["financials"]["financials"][0]
    assert docs["price"]["price_unit"] == "PER_SHARE"
    assert docs["issuer"]["ir_hosts"] == []


def test_publish_qb_build_v1_research_valuation_and_idempotency(world):
    """P2: qb-build-v1 已复核研究进入 publish，A+H 均按总股本重算折价且发布幂等。"""
    write(world / "prices" / "000001.SZ" / "2026-12-18.json", {
        "ticker": "000001.SZ", "currency": "CNY", "price_date": "2026-12-18",
        "price": 6.0, "shares_outstanding": 100.0, "total_shares": 100.0, "price_source": "test_qt",
        "price_unit": "PER_SHARE", "share_unit": "SHARE",
    })
    write(world / "securities" / "07001.HK.json", {
        "issuer_id": "alpha", "ticker": "07001.HK", "exchange": "HKEX",
        "market": "HK_CONNECT", "currency": "HKD", "track": "OTHER",
    })
    write(world / "prices" / "07001.HK" / "2026-12-18.json", {
        "ticker": "07001.HK", "currency": "HKD", "price_date": "2026-12-18",
        "price": 7.2, "shares_outstanding": 20.0, "listing_shares": 20.0, "total_shares": 100.0,
        "price_source": "test_qt", "price_unit": "PER_SHARE", "share_unit": "SHARE",
        "fx": {"from_currency": "CNY", "fx_rate": 1.2, "fx_date": "2026-12-17", "fx_source": "test_fx"},
    })
    # 移除默认 qb-dcf-v1 报告，替换为 qb-build-v1 报告与复核
    for p in (world / "reports").glob("*.json"):
        p.unlink()
    for p in (world / "reviews").glob("*.json"):
        p.unlink()

    build_assumptions = {
        "method": "segmented_build",
        "base_year": 2025,
        "horizon_years": 3,
        "discount_rate": 0.10,
        "net_cash_policy": "REPORTED",
        "total_shares": 100.0,
        "segments": [
            {"name": "设备", "mode": "unit_economics", "market_units": 100.0,
             "market_share": 0.5, "unit_price": 4.0, "net_margin": 0.25, "fcf_conversion": 1.0}
        ],
        "terminal": {"method": "terminal_multiple", "metric": "net_profit", "multiple": 10.0},
        "rationale": "分段预测 3 年并按 10x 终局 PE 折现。",
    }
    raw_report = draft(
        world, research_id="r-build-pub", values={"net_cash": 50.0},
        assumptions=build_assumptions, calc=None, create_task=True,
    )
    calc = records.calculate(records.collect(world), raw_report)
    report = {**raw_report, "calculation": calc}
    records.submit(world, "report", report, "agent-a")
    records.submit(world, "review", review_for(world, report, review_id="rev-build-pub"), "agent-b")

    assert run(world) == 0
    first_bytes = (world / "public" / "companies" / "alpha.json").read_bytes()
    assert run(world) == 0
    second_bytes = (world / "public" / "companies" / "alpha.json").read_bytes()
    assert first_bytes == second_bytes  # 幂等性

    pub = json.loads(first_bytes.decode("utf-8"))
    by_t = {v["ticker"]: v for v in pub["valuations"]}
    assert by_t["000001.SZ"]["research"]["formula"] == "qb-build-v1"
    assert by_t["07001.HK"]["research"]["formula"] == "qb-build-v1"
    # 两地汇率后同等价格（6 CNY vs 7.2 HKD @ 1.2），安全边际应相等
    assert by_t["000001.SZ"]["research"]["margin_of_safety"] == pytest.approx(
        by_t["07001.HK"]["research"]["margin_of_safety"], abs=1e-6
    )


def test_p0_great_wall_motor_style_blocked_and_screen_profit_cap_applied(tmp_path):
    """P0: 长城汽车式薄净利率/负营运资本占款/扣非塌陷不得进入 DEEP_VALUE；温和现金流溢价按 1.25x 利润锚封顶。"""
    base_world(tmp_path)
    # 1) 长城汽车样本：FY2025 营收 2228.2 亿、归母 98.65 亿、扣非 60.59 亿 (2.7%)、OCF 403.6 亿、CapEx 115.1 亿、WC -101.3 亿
    write(tmp_path / "issuers" / "601633-sh.json", {
        "issuer_id": "601633-sh", "name": "长城汽车样本", "name_en": None, "sector": "汽车",
        "is_financial_or_reit": False, "ir_hosts": [], "total_shares": 8578203824.0,
    })
    write(tmp_path / "securities" / "601633.SH.json", {
        "issuer_id": "601633-sh", "ticker": "601633.SH", "exchange": "SSE",
        "market": "A_SHARE", "currency": "CNY", "track": "GIANT",
    })
    write(tmp_path / "securities" / "02333.HK.json", {
        "issuer_id": "601633-sh", "ticker": "02333.HK", "exchange": "HKEX",
        "market": "HK_CONNECT", "currency": "HKD", "track": "GIANT",
    })
    write(tmp_path / "financials" / "601633-sh.json", {
        "issuer_id": "601633-sh", "currency": "CNY", "unit": "UNIT",
        "financials": [
            {"year": 2023, "period_end": "2023-12-31", "available_on": "2024-04-20",
             "revenue": 1732.1e8, "ocf": 177.5e8, "capex": 90.0e8, "net_income": 70.22e8,
             "deduct_net_income": 48.34e8, "roe": 0.105, "net_cash": 150.0e8, "working_capital": -120.0e8},
            {"year": 2024, "period_end": "2024-12-31", "available_on": "2025-04-20",
             "revenue": 2021.9e8, "ocf": 277.8e8, "capex": 102.0e8, "net_income": 126.92e8,
             "deduct_net_income": 97.06e8, "roe": 0.165, "net_cash": 210.0e8, "working_capital": -109.1e8},
            {"year": 2025, "period_end": "2025-12-31", "available_on": "2026-04-20",
             "revenue": 2228.2e8, "ocf": 403.6e8, "capex": 115.1e8, "net_income": 98.65e8,
             "deduct_net_income": 60.59e8, "roe": 0.132, "net_cash": 288.46e8, "working_capital": -101.3e8},
        ],
        "data_quality": {"sources": ["test"], "synced_at": "2026-12-01T00:00:00Z"},
    })
    write(tmp_path / "prices" / "601633.SH" / "2026-12-21.json", {
        "ticker": "601633.SH", "currency": "CNY", "price_date": "2026-12-21",
        "price": 12.18, "shares_outstanding": 8578203824.0, "total_shares": 8578203824.0,
        "price_source": "test_qt", "price_unit": "PER_SHARE", "share_unit": "SHARE",
    })
    write(tmp_path / "prices" / "02333.HK" / "2026-12-21.json", {
        "ticker": "02333.HK", "currency": "HKD", "price_date": "2026-12-21",
        "price": 5.785, "shares_outstanding": 2295000000.0, "listing_shares": 2295000000.0,
        "total_shares": 8578203824.0, "price_source": "test_qt", "price_unit": "PER_SHARE", "share_unit": "SHARE",
        "fx": {"from_currency": "CNY", "fx_rate": 1.1688, "fx_date": "2026-12-18", "fx_source": "test_fx"},
    })

    # 2) 优质但 OCF-CapEx 高于净利润 1.6x 的公司（如格力）：通过 v3 且初筛 OE 封顶于 1.25x 利润锚
    write(tmp_path / "issuers" / "quality-cap.json", {
        "issuer_id": "quality-cap", "name": "优质高分红样本", "name_en": None, "sector": "家电",
        "is_financial_or_reit": False, "ir_hosts": [], "total_shares": 1000.0,
    })
    write(tmp_path / "securities" / "000651.SZ.json", {
        "issuer_id": "quality-cap", "ticker": "000651.SZ", "exchange": "SZSE",
        "market": "A_SHARE", "currency": "CNY", "track": "GIANT",
    })
    write(tmp_path / "financials" / "quality-cap.json", {
        "issuer_id": "quality-cap", "currency": "CNY", "unit": "UNIT",
        "financials": [
            {"year": 2023, "period_end": "2023-12-31", "available_on": "2024-04-20",
             "revenue": 10000.0, "ocf": 1800.0, "capex": 100.0, "net_income": 1200.0,
             "deduct_net_income": 1150.0, "roic": 0.22, "net_cash": 1000.0, "working_capital": 200.0},
            {"year": 2024, "period_end": "2024-12-31", "available_on": "2025-04-20",
             "revenue": 10500.0, "ocf": 1900.0, "capex": 100.0, "net_income": 1250.0,
             "deduct_net_income": 1200.0, "roic": 0.22, "net_cash": 1100.0, "working_capital": 210.0},
            {"year": 2025, "period_end": "2025-12-31", "available_on": "2026-04-20",
             "revenue": 11000.0, "ocf": 2000.0, "capex": 100.0, "net_income": 1220.0,
             "deduct_net_income": 1160.0, "roic": 0.22, "net_cash": 1200.0, "working_capital": 220.0},
        ],
        "data_quality": {"sources": ["test"], "synced_at": "2026-12-01T00:00:00Z"},
    })
    write(tmp_path / "prices" / "000651.SZ" / "2026-12-21.json", {
        "ticker": "000651.SZ", "currency": "CNY", "price_date": "2026-12-21",
        "price": 10.0, "shares_outstanding": 1000.0, "total_shares": 1000.0,
        "price_source": "test_qt", "price_unit": "PER_SHARE", "share_unit": "SHARE",
    })

    assert run(tmp_path) == 0
    gwm_pub = load(tmp_path / "public" / "companies" / "601633-sh.json")
    assert gwm_pub["quality_gate"]["method"] == "qb-quality-gate-v3"
    assert gwm_pub["quality_gate"]["status"] == "FAIL"
    assert any(r["code"] == "THIN_CORE_MARGIN" for r in gwm_pub["quality_gate"]["reasons"])
    for val in gwm_pub["valuations"]:
        assert val["screen"]["status"] == "SKIPPED_QUALITY_GATE"
        assert val["screen"]["margin_of_safety"] is None

    cap_pub = load(tmp_path / "public" / "companies" / "quality-cap.json")
    assert cap_pub["quality_gate"]["status"] == "PASS"
    cap_screen = cap_pub["valuations"][0]["screen"]
    assert cap_screen["status"] == "OK"
    assert cap_screen["formula"] == "qb-dcf-v2"
    assert cap_screen["raw_owner_earnings"] == pytest.approx(1900.0)
    assert cap_screen["owner_earnings"] == pytest.approx(1.25 * 1160.0)
    assert cap_screen["profit_cap_applied"] is True


def test_p1_curated_cases_published_as_separate_layer_with_ah_currency_separation(tmp_path):
    """P1: analysis/buffett_maogugu_results.json 作为层 B 发布到 public/index，不伪装成已复核研究且 A/H 分币种。"""
    base_world(tmp_path)
    write(tmp_path / "issuers" / "601633-sh.json", {
        "issuer_id": "601633-sh", "name": "长城汽车", "name_en": None, "sector": "汽车",
        "is_financial_or_reit": False, "ir_hosts": [], "total_shares": 8578203824.0,
    })
    write(tmp_path / "securities" / "601633.SH.json", {
        "issuer_id": "601633-sh", "ticker": "601633.SH", "exchange": "SSE",
        "market": "A_SHARE", "currency": "CNY", "track": "GIANT",
    })
    write(tmp_path / "securities" / "02333.HK.json", {
        "issuer_id": "601633-sh", "ticker": "02333.HK", "exchange": "HKEX",
        "market": "HK_CONNECT", "currency": "HKD", "track": "GIANT",
    })
    write(tmp_path / "financials" / "601633-sh.json", {
        "issuer_id": "601633-sh", "currency": "CNY", "unit": "UNIT",
        "financials": [
            {"year": 2023, "period_end": "2023-12-31", "available_on": "2024-04-20",
             "revenue": 1732.1e8, "ocf": 177.5e8, "capex": 90.0e8, "net_income": 70.22e8,
             "deduct_net_income": 48.34e8, "roe": 0.105, "net_cash": 150.0e8, "working_capital": -120.0e8},
            {"year": 2024, "period_end": "2024-12-31", "available_on": "2025-04-20",
             "revenue": 2021.9e8, "ocf": 277.8e8, "capex": 102.0e8, "net_income": 126.92e8,
             "deduct_net_income": 97.06e8, "roe": 0.165, "net_cash": 210.0e8, "working_capital": -109.1e8},
            {"year": 2025, "period_end": "2025-12-31", "available_on": "2026-04-20",
             "revenue": 2228.2e8, "ocf": 403.6e8, "capex": 115.1e8, "net_income": 98.65e8,
             "deduct_net_income": 60.59e8, "roe": 0.132, "net_cash": 288.46e8, "working_capital": -101.3e8},
        ],
        "data_quality": {"sources": ["test"], "synced_at": "2026-12-01T00:00:00Z"},
    })
    write(tmp_path / "prices" / "601633.SH" / "2026-12-21.json", {
        "ticker": "601633.SH", "currency": "CNY", "price_date": "2026-12-21",
        "price": 12.18, "shares_outstanding": 8578203824.0, "total_shares": 8578203824.0,
        "price_source": "test_qt", "price_unit": "PER_SHARE", "share_unit": "SHARE",
    })
    write(tmp_path / "prices" / "02333.HK" / "2026-12-21.json", {
        "ticker": "02333.HK", "currency": "HKD", "price_date": "2026-12-21",
        "price": 5.785, "shares_outstanding": 2295000000.0, "listing_shares": 2295000000.0,
        "total_shares": 8578203824.0, "price_source": "test_qt", "price_unit": "PER_SHARE", "share_unit": "SHARE",
        "fx": {"from_currency": "CNY", "fx_rate": 1.1688, "fx_date": "2026-12-18", "fx_source": "test_fx"},
    })
    curated_file = Path(__file__).resolve().parents[1] / "analysis" / "buffett_maogugu_results.json"
    assert run(tmp_path, "--curated-path", str(curated_file)) == 0
    first_pub = (tmp_path / "public" / "companies" / "601633-sh.json").read_bytes()
    first_idx = (tmp_path / "index.json").read_bytes()
    assert run(tmp_path, "--curated-path", str(curated_file)) == 0
    assert (tmp_path / "public" / "companies" / "601633-sh.json").read_bytes() == first_pub
    assert (tmp_path / "index.json").read_bytes() == first_idx

    gwm = json.loads(first_pub.decode("utf-8"))
    assert gwm["research_status"] == "UNRESEARCHED"
    assert gwm["assessments"] == []
    curated = gwm["curated"]
    assert curated is not None
    assert curated["is_cautionary"] is True
    assert "未独立复核" in curated["disclaimer"]
    by_t = {v["ticker"]: v for v in curated["valuations"]}
    assert by_t["601633.SH"]["currency"] == "CNY"
    assert by_t["601633.SH"]["cgb_1_5pct"]["intrinsic_value_per_share"] == pytest.approx(8.7739, abs=1e-3)
    assert by_t["601633.SH"]["cgb_1_5pct"]["margin_of_safety"] == pytest.approx(-0.3882, abs=1e-3)
    assert by_t["601633.SH"]["stress_8pct"]["intrinsic_value_per_share"] == pytest.approx(6.3819, abs=1e-3)
    assert by_t["02333.HK"]["currency"] == "HKD"
    assert by_t["02333.HK"]["cgb_1_5pct"]["intrinsic_value_per_share"] == pytest.approx(10.2549, abs=1e-3)
    assert by_t["02333.HK"]["cgb_1_5pct"]["margin_of_safety"] == pytest.approx(0.4359, abs=1e-3)
    assert by_t["02333.HK"]["stress_8pct"]["intrinsic_value_per_share"] == pytest.approx(7.4592, abs=1e-3)

    idx = json.loads(first_idx.decode("utf-8"))
    assert idx["counts"]["curated_cases"] == 1
    assert idx["counts"]["curated_cautionary"] == 1
    gwm_idx = next(c for c in idx["companies"] if c["issuer_id"] == "601633-sh")
    assert gwm_idx["curated"]["is_cautionary"] is True
    assert gwm_idx["quality_gate"]["status"] == "FAIL"
    for row in gwm_idx["curated"]["securities"]:
        profile = by_t[row["ticker"]]
        assert profile["total_shares"] == 8578203824
        assert "pv_cash_flows" in profile["cgb_1_5pct"]
        assert row["cgb_1_5pct"] == {key: profile["cgb_1_5pct"][key] for key in (
            "discount_rate", "conservative_dcf", "intrinsic_value_per_share", "margin_of_safety"
        )}


def test_moat_and_valuation_judgements_separate_and_per_security_ah(world):
    from tests.test_records import durability_claims
    write(world / "securities" / "00001.HK.json", {
        "issuer_id": "alpha", "ticker": "00001.HK", "exchange": "HKEX",
        "market": "HK_CONNECT", "currency": "HKD", "track": "OTHER",
    })
    write(world / "prices" / "00001.HK" / "2026-12-18.json", {
        "ticker": "00001.HK", "currency": "HKD", "price_date": "2026-12-18",
        "price": 7.0, "shares_outstanding": 100.0, "total_shares": 100.0,
        "price_source": "test_qt", "price_unit": "PER_SHARE", "share_unit": "SHARE",
        "fx": {"from_currency": "CNY", "fx_rate": 1.1688, "fx_date": "2026-12-18", "fx_source": "test_fx"},
    })
    write(world / "prices" / "000001.SZ" / "2026-12-18.json", {
        "ticker": "000001.SZ", "currency": "CNY", "price_date": "2026-12-18",
        "price": 15.0, "shares_outstanding": 100.0, "total_shares": 100.0,
        "price_source": "test_qt", "price_unit": "PER_SHARE", "share_unit": "SHARE",
    })
    report = draft(
        world, lens="BOTH",
        values={"ocf": 140.0, "capex": 20.0},
        claims=durability_claims(),
        conclusions={
            "DURABILITY": {"status": "SUPPORTED", "text": "经复核确认客户留存高且现金流充沛。"},
            "VALUATION": {"status": "SUPPORTED", "text": "常态估值区间 1000–1300 元，存在显着 A/H 价差。"},
        },
    )
    report["moat_assessment"] = {
        "credibility": "CREDIBLE",
        "moat_trend": "STABLE",
        "why_customers_pay": "认证壁垒与停机损失极高，客户不因小幅折价切换。",
        "mechanism_framework": "工业品认证壁垒与非对称停机成本。",
        "competing_explanation": "已排除单纯周期顺风解释，下行期仍保持高回款。",
        "buffett_cash_test": "不依赖补贴和扩产即可稳定留下自由现金流。",
        "summary": "工业耗材认证壁垒支撑长期高回款；最强反证为下游大客户自建产能。",
    }
    report["valuation_range"] = {
        "reliability": "RELIABLE",
        "key_drivers": [
            {"name": "客户续约率", "link_to_moat": "直接由认证停机成本锁定", "sensitivity": "高"},
        ],
        "weak_case": {"equity_value_low": 750.0, "equity_value_high": 900.0, "owner_earnings": 90.0, "conditions": "下游需求偏弱"},
        "normal_case": {"equity_value_low": 1000.0, "equity_value_high": 1300.0, "owner_earnings": 120.0, "conditions": "维持常态盈利与资本开支"},
        "strong_case": {"equity_value_low": 1400.0, "equity_value_high": 1600.0, "owner_earnings": 145.0, "conditions": "出海放量且毛利率扩张"},
        "error_tolerance_note": "750 元以下市值可承受偏弱情景假设落空。",
        "summary": "常态估值区间 1,000–1,300 元。",
    }
    records.submit(world, "report", report, "agent-a")
    records.submit(world, "review", review_for(world, report), "agent-b")
    assert run(world) == 0

    pub = load(world / "public" / "companies" / "alpha.json")
    assert pub["moat_judgement"]["status"] == "CREDIBLE"
    assert pub["valuation_judgement"]["status"] == "RELIABLE"
    by_t = {row["ticker"]: row for row in pub["valuation_judgement"]["securities"]}
    assert by_t["00001.HK"]["verdict"] == "ATTRACTIVE_MARGIN"
    assert by_t["000001.SZ"]["verdict"] == "WATCH_EXPENSIVE"
    assert "生意好，但价格已经押注了好结局" in by_t["000001.SZ"]["implied_expectation_note"]


def test_verified_moat_with_unreliable_valuation_stays_separate(world):
    from tests.test_records import durability_claims
    report = draft(
        world, lens="BOTH",
        values={"ocf": 140.0, "capex": 20.0},
        claims=durability_claims(),
        conclusions={
            "DURABILITY": {"status": "SUPPORTED", "text": "护城河可信。"},
            "VALUATION": {"status": "INSUFFICIENT_EVIDENCE", "text": "商业模式转型期区间过宽，目前无法可靠估值。"},
        },
    )
    report["moat_assessment"] = {
        "credibility": "CREDIBLE",
        "moat_trend": "STABLE",
        "why_customers_pay": "习惯与渠道便利持续锁定终端复购。",
        "mechanism_framework": "高频日用消费品习惯与终端密度。",
        "competing_explanation": "已核对提价后销量未出现持续滑坡。",
        "buffett_cash_test": "无需额外补贴即可持续产出充沛现金流。",
        "summary": "护城河可信但估值区间过宽。",
    }
    report["valuation_range"] = {
        "reliability": "UNRELIABLE",
        "key_drivers": [
            {"name": "新业务资本开支", "link_to_moat": "决定扩张期现金留存", "sensitivity": "极高"},
        ],
        "weak_case": {"equity_value_low": None, "equity_value_high": None, "owner_earnings": None, "conditions": "区间过宽无法锚定"},
        "normal_case": {"equity_value_low": None, "equity_value_high": None, "owner_earnings": None, "conditions": "目前无法可靠估值"},
        "strong_case": {"equity_value_low": None, "equity_value_high": None, "owner_earnings": None, "conditions": "区间过宽无法锚定"},
        "error_tolerance_note": "区间跨度过大，不输出安全边际百分比。",
        "summary": "护城河已查实，但因关键再投资周期不确定，目前无法可靠估值。",
    }
    records.submit(world, "report", report, "agent-a")
    records.submit(world, "review", review_for(world, report), "agent-b")
    assert run(world) == 0

    pub = load(world / "public" / "companies" / "alpha.json")
    assert pub["moat_judgement"]["status"] == "CREDIBLE"
    assert pub["valuation_judgement"]["status"] == "UNRELIABLE"
    assert pub["valuation_judgement"]["securities"][0]["verdict"] == "UNRELIABLE"
    assert "目前无法可靠估值" in pub["valuation_judgement"]["securities"][0]["implied_expectation_note"]

