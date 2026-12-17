"""Schema, first-party evidence rules and index assembly, without changing data/."""

import json

import pytest
from jsonschema import Draft202012Validator

from engine import build_index as index


@pytest.fixture(scope="module")
def schema():
    spec = json.loads(index.SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(spec)
    return spec


@pytest.fixture
def company():
    # Synthetic: tests should keep working after a fresh sync or research edit.
    return {
        "schema_version": "1.0", "ticker": "000001.SZ", "name": "测试公司", "sector": "制造业",
        "market": "A_SHARE", "exchange": "SZSE", "track": "OTHER", "is_financial_or_reit": False,
        "currency": "CNY", "financial_currency": "CNY", "price": 7, "price_date": "2025-12-31",
        "price_source": None, "shares_outstanding": 10, "market_cap": 70,
        "marginal_trend": "INSUFFICIENT_DATA", "trend_signals": {
            "method": "qb-trend-v1", "current_period": "FY2025", "previous_period": None,
            "flags": {}, "summary": "缺上年数据。",
        },
        "discount_rate": 0.1, "conservative_dcf": 100, "base_dcf": 100, "margin_of_safety": 0.3,
        "valuation_status": "OK", "valuation_reason": None, "valuation_inputs": {
            "formula": "qb-dcf-v1", "method": "ocf_minus_capex", "owner_earnings": 10,
            "net_cash": 0, "discount_rate": 0.1, "base_growth_rate": 0,
        },
        "research_status": "UNRESEARCHED", "updated_at": None, "filing_period": None,
        "one_sentence_thesis": "", "business_moat": "", "forensic_check": "", "kill_switch": "",
        "citations": [{"title": "年度报告", "url": "https://www.cninfo.com.cn/test.pdf",
                       "doc_type": "annual_report"}],
        "financials": [{"year": 2025, "period_end": "2025-12-31", "ocf": 15, "capex": 5}],
        "data_quality": {"sources": []},
    }


def test_valid_schema_and_filename_contract(company, schema):
    assert index.validate_company(company, schema, file_ticker="000001.SZ.json") == []
    errors = index.validate_company(company, schema, file_ticker="000002.SZ.json")
    assert any("file name" in error for error in errors)
    del company["kill_switch"]
    assert any("kill_switch" in error for error in index.validate_company(company, schema))


@pytest.mark.parametrize("field,value", [
    ("extra_field", 0), ("ticker", "1.SZ"), ("ticker", 1), ("currency", "cny"),
    ("price", 0), ("price_date", "2025/12/31"), ("research_status", "DONE"),
    ("marginal_trend", "UNKNOWN"), ("valuation_inputs", {"method": "other"}),
    ("financials", [{"year": "2025"}]), ("citations", [{"url": "https://www.sse.com.cn/"}]),
])
def test_schema_rejects_invalid_shapes(company, schema, field, value):
    errors = index.validate_company(company | {field: value}, schema)
    assert any(e.startswith("schema:") and field in e for e in errors)


@pytest.mark.parametrize("url", [
    "https://finance.sina.com.cn/story", "https://eastmoney.com/", "http://guba.eastmoney.com/thread",
    "https://guba.com.cn/", "https://m.XueQiu.com./123", "https://mp.weixin.qq.com/s/post",
    "https://research.10jqka.com.cn/target", "https://www.reuters.com/article", "https:///no-host",
])
def test_banned_sources_are_rejected_even_if_labelled_annual_report(company, schema, url):
    assert index.is_banned_citation_url(url)
    company["citations"][0]["url"] = url
    assert any("citations[0].url 命中禁用域名" in e for e in index.validate_company(company, schema))


@pytest.mark.parametrize("url", [
    "https://static.cninfo.com.cn/notice.pdf", "http://www.sse.com.cn/notice",
    "https://www1.hkexnews.hk/listedco/report.pdf", "https://www.szse.cn/inquiry",
])
def test_official_hosts_pass_the_domain_filter(company, schema, url):
    assert not index.is_banned_citation_url(url)
    company["citations"][0]["url"] = url
    assert not index.validate_company(company, schema)


def test_doc_type_and_url_scheme_are_checked_separately(company, schema):
    company["citations"][0].update(url="ftp://www.sse.com.cn/a.pdf", doc_type="news")
    errors = index.validate_company(company, schema)
    assert any("不是 http(s)" in e for e in errors)
    assert any("doc_type 非法" in e for e in errors)


@pytest.mark.parametrize("change,marker", [
    ({"margin_of_safety": 0.31}, "与公式不一致"),
    ({"market_cap": None}, "缺失"),
    ({"conservative_dcf": None}, "缺失"),
    ({"margin_of_safety": None}, "缺失"),
    ({"valuation_status": "VALUATION_NOT_APPLICABLE"}, "必须为 null"),
])
def test_semantic_checks_after_schema_validation(company, schema, change, marker):
    assert any(marker in e for e in index.validate_company(company | change, schema))


@pytest.mark.parametrize("status,margin,bucket,reason", [
    ("OK", 0.30, "DEEP_VALUE", "unresearched"),
    ("OK", 0.299999, "MODEST", "shallow_discount"),
    ("OK", 0, "NOT_CHEAP", "rich_valuation"),
    ("OK", -1, "NOT_CHEAP", "rich_valuation"),
    ("INSUFFICIENT_DATA", None, "INSUFFICIENT_DATA", "fx_unavailable"),
    ("VALUATION_NOT_APPLICABLE", None, "NOT_APPLICABLE", "financial_or_reit"),
])
def test_radar_buckets_and_directory_reasons(company, status, margin, bucket, reason):
    company.update(valuation_status=status, margin_of_safety=margin, valuation_reason="fx_unavailable")
    assert index.screen_bucket(company) == bucket
    assert index.screening_reason(company) == reason


def test_index_sorts_nulls_last_breaks_ties_and_uses_latest_fiscal_year(company):
    company["financials"].append({"year": 2024, "period_end": "2024-12-31", "ocf": 5, "capex": 2})
    other = dict(company, ticker="000002.SZ", research_status="RESEARCHED")
    rich = dict(company, ticker="000003.SZ", margin_of_safety=-0.5, market_cap=150, price_date="2026-01-02")
    missing = dict(company, ticker="000004.SZ", valuation_status="INSUFFICIENT_DATA",
                   margin_of_safety=None, market_cap=None, financials=[])
    result = index.build_index([missing, rich, other, company], generated_at="2026-01-03T00:00:00Z")
    assert result["counts"]["total"] == 4
    assert result["counts"]["deep_value"] == 2
    assert result["as_of"] == "2026-01-02"
    entries = result["companies"]
    assert [e["ticker"] for e in entries] == ["000001.SZ", "000002.SZ", "000003.SZ", "000004.SZ"]
    assert entries[0]["fy_year"] == 2025 and entries[0]["fcf"] == 10
    assert entries[1]["screening_reason"] == "researched"
    assert entries[-1]["fcf"] is None


def test_index_cli_check_only_and_invalid_files_never_overwrite(tmp_path, company, monkeypatch, capsys):
    folder = tmp_path / "companies"
    folder.mkdir()
    (folder / "000001.SZ.json").write_text(json.dumps(company), encoding="utf-8")
    output = tmp_path / "index.json"
    load = index.load_companies
    monkeypatch.setattr(index, "load_companies", lambda: load(folder))
    monkeypatch.setattr(index, "ROOT", tmp_path)
    monkeypatch.setattr(index, "INDEX_PATH", output)
    assert index.main(["--check"]) == 0
    assert not output.exists()
    assert index.main([]) == 0
    original = output.read_bytes()
    assert json.loads(original)["counts"]["total"] == 1

    (folder / "broken.json").write_text("{", encoding="utf-8")
    (folder / "empty.json").write_text("{}", encoding="utf-8")
    assert index.main([]) == 1
    stderr = capsys.readouterr().err
    assert "broken.json: JSON 解析失败" in stderr
    assert "empty.json: schema:" in stderr
    assert output.read_bytes() == original
