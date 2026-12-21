"""批量 10 年 DCF 分析器测试：只分析质量与明细均过关的标的，跳过失效/畸变公司。"""

import json
from pathlib import Path

import pytest

from engine import analyze_dcf, publish, records


def write(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def test_batch_dcf_skips_bad_detail_companies_and_analyzes_passing_with_cgb_and_pe(tmp_path):
    # 1) 合格公司（中际风格成长 + 稳定 WC）
    write(tmp_path / "issuers" / "good.json", {
        "issuer_id": "good", "name": "合格机械", "name_en": None, "sector": "机械",
        "is_financial_or_reit": False, "ir_hosts": [], "total_shares": 100.0,
    })
    write(tmp_path / "securities" / "605305.SH.json", {
        "issuer_id": "good", "ticker": "605305.SH", "exchange": "SSE",
        "market": "A_SHARE", "currency": "CNY", "track": "STONE",
    })
    write(tmp_path / "financials" / "good.json", {
        "issuer_id": "good", "currency": "CNY", "unit": "UNIT",
        "financials": [
            {"year": 2023, "period_end": "2023-12-31", "available_on": "2024-04-20",
             "revenue": 1000.0, "ocf": 100.0, "capex": 20.0, "net_income": 200.0,
             "deduct_net_income": 190.0, "roic": 0.15, "net_cash": 100.0, "working_capital": 400.0},
            {"year": 2024, "period_end": "2024-12-31", "available_on": "2025-04-20",
             "revenue": 1200.0, "ocf": 250.0, "capex": 30.0, "net_income": 260.0,
             "deduct_net_income": 250.0, "roic": 0.18, "net_cash": 150.0, "working_capital": 480.0},
            {"year": 2025, "period_end": "2025-12-31", "available_on": "2026-04-20",
             "revenue": 1500.0, "ocf": 260.0, "capex": 20.0, "net_income": 350.0,
             "deduct_net_income": 340.0, "roic": 0.22, "net_cash": 200.0, "working_capital": 600.0},
        ],
        "data_quality": {"sources": ["test"], "synced_at": "2026-12-01T00:00:00Z"},
    })
    write(tmp_path / "prices" / "605305.SH" / "2026-12-21.json", {
        "ticker": "605305.SH", "currency": "CNY", "price_date": "2026-12-21",
        "price": 25.0, "shares_outstanding": 100.0, "total_shares": 100.0,
        "price_source": "test_qt", "price_unit": "PER_SHARE", "share_unit": "SHARE",
    })

    # 2) 明细畸变公司（WC 剧烈波动，应被跳过）
    write(tmp_path / "issuers" / "distorted.json", {
        "issuer_id": "distorted", "name": "畸变公司", "name_en": None, "sector": "汽车",
        "is_financial_or_reit": False, "ir_hosts": [], "total_shares": 100.0,
    })
    write(tmp_path / "securities" / "601127.SH.json", {
        "issuer_id": "distorted", "ticker": "601127.SH", "exchange": "SSE",
        "market": "A_SHARE", "currency": "CNY", "track": "OTHER",
    })
    write(tmp_path / "financials" / "distorted.json", {
        "issuer_id": "distorted", "currency": "CNY", "unit": "UNIT",
        "financials": [
            {"year": 2023, "period_end": "2023-12-31", "available_on": "2024-04-20",
             "revenue": 500.0, "ocf": 100.0, "capex": 10.0, "net_income": 50.0,
             "deduct_net_income": 50.0, "roic": 0.15, "net_cash": 100.0, "working_capital": -100.0},
            {"year": 2024, "period_end": "2024-12-31", "available_on": "2025-04-20",
             "revenue": 1000.0, "ocf": 200.0, "capex": 20.0, "net_income": 80.0,
             "deduct_net_income": 80.0, "roic": 0.20, "net_cash": 200.0, "working_capital": -200.0},
            {"year": 2025, "period_end": "2025-12-31", "available_on": "2026-04-20",
             "revenue": 1200.0, "ocf": 500.0, "capex": 20.0, "net_income": 100.0,
             "deduct_net_income": 100.0, "roic": 0.22, "net_cash": 300.0, "working_capital": -450.0},
        ],
        "data_quality": {"sources": ["test"], "synced_at": "2026-12-01T00:00:00Z"},
    })
    write(tmp_path / "prices" / "601127.SH" / "2026-12-21.json", {
        "ticker": "601127.SH", "currency": "CNY", "price_date": "2026-12-21",
        "price": 10.0, "shares_outstanding": 100.0, "total_shares": 100.0,
        "price_source": "test_qt", "price_unit": "PER_SHARE", "share_unit": "SHARE",
    })

    # 3) 质量闸门失败公司（银行，应被跳过）
    write(tmp_path / "issuers" / "bank.json", {
        "issuer_id": "bank", "name": "示例银行", "name_en": None, "sector": "银行",
        "is_financial_or_reit": True, "ir_hosts": [], "total_shares": 100.0,
    })
    write(tmp_path / "securities" / "600000.SH.json", {
        "issuer_id": "bank", "ticker": "600000.SH", "exchange": "SSE",
        "market": "A_SHARE", "currency": "CNY", "track": "GIANT",
    })
    write(tmp_path / "financials" / "bank.json", {
        "issuer_id": "bank", "currency": "CNY", "unit": "UNIT",
        "financials": [
            {"year": y, "period_end": f"{y}-12-31", "available_on": f"{y + 1}-04-20",
             "revenue": 1000.0, "ocf": 200.0, "capex": 10.0, "net_income": 100.0,
             "deduct_net_income": 100.0, "roic": 0.12}
            for y in (2023, 2024, 2025)
        ],
        "data_quality": {"sources": ["test"], "synced_at": "2026-12-01T00:00:00Z"},
    })
    write(tmp_path / "prices" / "600000.SH" / "2026-12-21.json", {
        "ticker": "600000.SH", "currency": "CNY", "price_date": "2026-12-21",
        "price": 10.0, "shares_outstanding": 100.0, "total_shares": 100.0,
        "price_source": "test_qt", "price_unit": "PER_SHARE", "share_unit": "SHARE",
    })

    for folder in ("tasks", "reports", "reviews", "sources"):
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)

    assert publish.main(["--data-dir", str(tmp_path)]) == 0
    out_dir = tmp_path / "analysis"
    json_path, md_path, report = analyze_dcf.write_analysis_outputs(tmp_path, out_dir)
    assert json_path.is_file() and md_path.is_file()
    assert report["funnel"]["total_issuers"] == 3
    assert report["funnel"]["analyzed_issuers"] == 1
    assert report["funnel"]["skipped_issuers_or_securities"]["quality_gate_failed"] == 1
    assert report["funnel"]["skipped_issuers_or_securities"]["WORKING_CAPITAL_DISTORTED"] == 1
    row = report["results"][0]
    assert row["ticker"] == "605305.SH"
    assert row["margin_of_safety"] == pytest.approx(1 - 25.0 / row["intrinsic_value_per_share"], abs=1e-4)
    assert "5.00%" in row["sensitivity"] and "9.00%" in row["sensitivity"]
    assert "合格机械" in md_path.read_text(encoding="utf-8")
