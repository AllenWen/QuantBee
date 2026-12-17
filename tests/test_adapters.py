"""Offline tests for the real-data adapters (no network required)."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from tools.adapters import universe as uni
from tools.adapters.filings import PROFILES, extract_metric


def _utf16(text: str) -> bytes:
    return b"\xff\xfe" + text.encode("utf-16-le")


def test_limit_flag_is_required():
    with pytest.raises(SystemExit) as exc:
        uni.main([])
    assert exc.value.code == 2


def test_hkex_northbound_csv_parse_types_and_date():
    csv_text = (
        "List of SSE Securities/China Connect Securities (eligible for both buy and sell)\t\t\n"
        "\t\t\n"
        "Updated: 17 December 2026\t\t\n"
        "For the following Northbound trading day\t\t\n"
        "No.\tSSE Stock Code\tCCASS Stock Code\tName\tFace Value (RMB)\tInstrument Type\n"
        "1\t510050\t31000\tCHINAAMC SSE 50 ETF\t1\tTRST\n"
        "2\t600519\t90000\tKWEICHOW MOUTAI\t1\tEQTY\n"
    )
    date, rows = uni.parse_hkex_northbound_csv(_utf16(csv_text))
    assert date == "2026-12-17"
    assert [r["code"] for r in rows] == ["510050", "600519"]
    types = {r["code"]: r["instrument_type"] for r in rows}
    assert types["510050"] == "etf"
    assert types["600519"] == "ordinary_share"


def test_southbound_list_separates_etf_and_normalizes_names():
    rows = [
        {"SECURITY_CODE": "00700", "ABBR_CN": "腾讯控股\u3000\u3000", "ABBR_EN": "TENCENT", "SECURITY_TYPE": "股票", "UPDATE_DATE": "2026-12-17"},
        {"SECURITY_CODE": "03033", "ABBR_CN": "南方恒生科技\u3000", "ABBR_EN": "CSOP HS TECH", "SECURITY_TYPE": "ETF", "UPDATE_DATE": "2026-12-17"},
    ]
    stocks, etfs, meta = uni.normalize_southbound_list(rows, limit=10)
    assert len(stocks) == 1 and stocks[0]["name"] == "腾讯控股"
    assert len(etfs) == 1 and meta["etf_excluded"] == 1
    assert meta["stock_rows"] == 1 and meta["total_rows"] == 2


def test_latest_inclusion_dates_respects_as_of_and_direction():
    adjustments = [
        {"code": "00700", "adjust_type": "调进", "valid_date": "2014-11-17"},
        {"code": "00700", "adjust_type": "调出", "valid_date": "2020-01-01"},
        {"code": "00700", "adjust_type": "调进", "valid_date": "2021-02-01"},
        {"code": "09999", "adjust_type": "调进", "valid_date": "2027-01-01"},
    ]
    got = uni.latest_inclusion_dates(adjustments, "2026-12-17")
    assert got == {"00700": "2021-02-01"}  # 09999 is in the future; 调出 ignored


def test_normalize_sse_filters_b_shares_and_maps_star():
    b_share = {"A_STOCK_CODE": "900901", "STOCK_TYPE": "2", "COMPANY_ABBR": "云赛B股"}
    assert uni.normalize_sse_row(b_share) is None
    star = uni.normalize_sse_row({"A_STOCK_CODE": "688001", "STOCK_TYPE": "8", "COMPANY_ABBR": "华兴源创", "LIST_DATE": "20190722"})
    assert star["board"] == "STAR" and star["listed_at"] == "2019-07-22"
    main = uni.normalize_sse_row({"A_STOCK_CODE": "600000", "STOCK_TYPE": "1", "COMPANY_ABBR": "浦发银行", "LIST_DATE": "19991110"})
    assert main["board"] == "main" and main["listed_at"] == "1999-11-10"


def test_normalize_szse_strips_html_and_scales_units():
    row = {"agdm": "300750", "agjc": "<a href='#'><u>宁德时代</u></a>", "agssrq": "2018-06-11", "agzgb": "44.06", "bk": "创业板"}
    out = uni.normalize_szse_row(row)
    assert out["name"] == "宁德时代"
    assert out["board"] == "ChiNext"
    assert out["share_count_total"] == 44.06
    assert out["share_count_unit"] == "100m_shares"


def test_parse_hkex_header_date_cn_and_en():
    assert uni.parse_hkex_header_date("Updated: 16 December 2026") == "2026-12-16"
    assert uni.parse_hkex_header_date("更新日期：2026年12月7日") == "2026-12-07"
    assert uni.parse_hkex_header_date("no date here") is None


def test_extract_metric_anchored_eps_avoids_digit_concat():
    metric = dict(next(m for m in PROFILES["gz_moutai"]["metrics"] if m["key"] == "basic_eps"), page=1)
    pages = ["减少3.49个百分点34.19基本每股收益（元／股）65.6668.64-4.3459.49"]
    ex = extract_metric(pages, metric)
    assert ex["raw"] == 65.66


def test_extract_metric_tencent_revenue_uses_total_not_component():
    metric = dict(next(m for m in PROFILES["tencent_holdings"]["metrics"] if m["key"] == "revenue"), page=1)
    pages = ["收入增值服務369,281319,168營銷服務144,973121,374金融科技及企業服務229,435211,956其他8,0777,7596751,766660,257收入成本7(329,173)"]
    ex = extract_metric(pages, metric)
    assert ex["raw"] == 751766.0


def test_profiles_have_unique_ids_and_pages():
    for cid, p in PROFILES.items():
        assert p["company_id"] == cid
        keys = [m["key"] for m in p["metrics"]]
        assert len(keys) == len(set(keys)), cid
        fact_ids = [f"fact_{cid}_fy2025_{k}" for k in keys]
        assert len(fact_ids) == len(set(fact_ids))
        for m in p["metrics"]:
            assert m["page"] >= 1
            assert m["scale"] > 0
        assert p["url"].startswith("https://") or p["url"].startswith("http://")
