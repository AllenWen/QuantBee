import json
import re

from engine import sync_universe


def test_bulk_sync_uses_existing_pairs_without_joining_names_or_rewriting_map(tmp_path, monkeypatch):
    sync = sync_universe
    for attr in ('ISSUERS_DIR', 'SECURITIES_DIR', 'FINANCIALS_DIR', 'PRICES_DIR', 'CACHE_DIR'):
        monkeypatch.setattr(sync, attr, tmp_path / attr)
    mapping = tmp_path / 'issuer_map.json'
    original = b'{"000001.SZ":"alpha","00002.HK":"alpha"}\n'
    mapping.write_bytes(original)
    monkeypatch.setattr(sync, 'ISSUER_MAP_PATH', mapping)
    monkeypatch.setattr(sync, 'fetch_a_bulk_financials', lambda *_a, **_kw: ({}, {}))
    monkeypatch.setattr(sync, 'fetch_hk_bulk_financials', lambda *_a, **_kw: {})
    monkeypatch.setattr(sync, 'fetch_profile', lambda *_a, **_kw: {})
    universe = {
        '000001.SZ': {'ticker': '000001.SZ', 'market': 'A_SHARE', 'exchange': 'SZSE', 'name': '同名'},
        '00001.HK': {'ticker': '00001.HK', 'market': 'HK_CONNECT', 'exchange': 'HKEX', 'name': '同名'},
        '00002.HK': {'ticker': '00002.HK', 'market': 'HK_CONNECT', 'exchange': 'HKEX', 'name': '甲集团'},
    }
    assert sync.sync_full_market(universe, {t: {'market_cap': 100} for t in universe}) == 0
    issuers = {p.stem: json.loads(p.read_text())['issuer_id'] for p in sync.SECURITIES_DIR.glob('*.json')}
    assert issuers == {'000001.SZ': 'alpha', '00001.HK': '00001-hk', '00002.HK': 'alpha'}
    assert mapping.read_bytes() == original


def test_a_bulk_loads_all_gate_years_and_roe(monkeypatch):
    ticker = "600519.SH"
    universe = {ticker: {"code": "600519", "market": "A_SHARE"}}
    calls = []

    def rows(report, filter_sql, **kwargs):
        calls.append((report, kwargs.get("cache_name")))
        year = int(re.search(r"REPORTDATE='(\d{4})|REPORT_DATE='(\d{4})", filter_sql).group(1)
                   or re.search(r"REPORTDATE='(\d{4})|REPORT_DATE='(\d{4})", filter_sql).group(2))
        if report == "RPT_LICO_FN_CPD":
            return [{"SECURITY_CODE": "600519", "PUBLISHNAME": "白酒Ⅱ", "WEIGHTAVG_ROE": 30 + year % 10}]
        if report == "RPT_DMSK_FN_INCOME":
            return [{"SECURITY_CODE": "600519", "TOTAL_OPERATE_INCOME": 100, "PARENT_NETPROFIT": 20,
                     "DEDUCT_PARENT_NETPROFIT": 19, "TOTAL_PROFIT": 25, "INCOME_TAX": 5,
                     "NOTICE_DATE": f"{year + 1}-04-01"}]
        if report == "RPT_DMSK_FN_CASHFLOW":
            return [{"SECURITY_CODE": "600519", "NETCASH_OPERATE": 25, "CONSTRUCT_LONG_ASSET": 2}]
        if report == "RPT_DMSK_FN_BALANCE":
            return [{"SECURITY_CODE": "600519", "TOTAL_EQUITY": 100, "MONETARYFUNDS": 10}]
        raise AssertionError(report)

    monkeypatch.setattr(sync_universe, "_bulk_rows", rows)
    financials, industries = sync_universe.fetch_a_bulk_financials(universe)
    assert industries[ticker] == "白酒Ⅱ"
    assert [row["roe"] for row in financials[ticker]["years"]] == [0.33, 0.34, 0.35]
    assert {name for _, name in calls if name and name.startswith("a-summary-")} == {
        "a-summary-2023", "a-summary-2024", "a-summary-2025"
    }


def test_hk_bulk_does_not_treat_partial_capex_as_total(monkeypatch):
    ticker = "00700.HK"
    universe = {ticker: {"code": "00700", "market": "HK_CONNECT"}}

    def rows(report, filter_sql, **kwargs):
        if report == "RPT_HKF10_FN_MAININDICATOR":
            return [{"SECURITY_CODE": "00700", "REPORT_DATE": "2025-12-31", "CURRENCY": "CNY",
                     "OPERATE_INCOME": 100, "HOLDER_PROFIT": 20, "ROIC_YEARLY": 15,
                     "ROE_AVG": 18, "NETCASH_OPERATE": 30}]
        if report == "RPT_HKF10_FN_BALANCE_PC":
            return []
        raise AssertionError(f"partial CapEx endpoint must not be called: {report}")

    monkeypatch.setattr(sync_universe, "_bulk_rows", rows)
    financials = sync_universe.fetch_hk_bulk_financials(universe)
    assert financials[ticker]["years"][0]["capex"] is None
    assert any("不能作为总 CapEx" in warning for warning in financials[ticker]["warnings"])


def test_parse_tencent_quote_extracts_total_and_listing_shares():
    hk_parts = [""] * 75
    hk_parts[3] = "27.30"
    hk_parts[30] = "2026/12/21 16:08:00"
    hk_parts[39] = "8.5"
    hk_parts[45] = "29.65"  # H股局部市值（亿港元）
    hk_parts[69] = "1741985086"  # 全公司总股本
    hk_parts[70] = "108619000"   # H股挂牌股本
    parsed_hk = sync_universe.parse_tencent_quote("09927.HK", "~".join(hk_parts))
    assert parsed_hk is not None
    assert parsed_hk["total_shares"] == 1741985086.0
    assert parsed_hk["listing_shares"] == 108619000.0
    assert parsed_hk["shares_outstanding"] == 108619000.0

    a_parts = [""] * 76
    a_parts[3] = "42.14"
    a_parts[30] = "20261221150000"
    a_parts[39] = "12.3"
    a_parts[45] = "734.07"
    a_parts[46] = "2.1"
    a_parts[73] = "1741985086"   # A股总股本
    parsed_a = sync_universe.parse_tencent_quote("601127.SH", "~".join(a_parts))
    assert parsed_a is not None
    assert parsed_a["total_shares"] == 1741985086.0
    assert parsed_a["listing_shares"] is None
    assert parsed_a["shares_outstanding"] == 1741985086.0
