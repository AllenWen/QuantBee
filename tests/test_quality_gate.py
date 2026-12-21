"""商业质量前置闸门：先数学淘汰，再允许趋势与精细 DCF。"""

import pytest

from engine import math_dcf as dcf


ISSUER = {"name": "甲公司", "sector": "制造业", "is_financial_or_reit": False, "is_st": False}


def row(year, *, ni=60.0, deduct=60.0, ocf=100.0, capex=20.0, roic=0.20, roe=0.18):
    return {
        "year": year, "period_end": f"{year}-12-31", "available_on": f"{year + 1}-04-20",
        "net_income": ni, "deduct_net_income": deduct, "ocf": ocf, "capex": capex,
        "roic": roic, "roe": roe,
    }


def fin(rows):
    return {"financials": rows}


def codes(result):
    return [item["code"] for item in result["reasons"]]


def test_good_business_passes_with_auditable_metrics():
    result = dcf.assess_business_quality(ISSUER, fin([row(y) for y in (2023, 2024, 2025)]))
    assert result["status"] == "PASS"
    assert result["method"] == "qb-quality-gate-v1"
    assert result["window_years"] == 3
    assert result["metrics"]["cumulative_ocf"] == 300.0
    assert result["metrics"]["cumulative_fcf"] == 240.0
    assert result["metrics"]["ocf_to_net_income"] == pytest.approx(5 / 3)
    assert result["metrics"]["average_roic"] == pytest.approx(0.20)
    assert result["reasons"] == []


@pytest.mark.parametrize("issuer,code", [
    ({**ISSUER, "sector": "银行"}, "SPECIAL_INDUSTRY"),
    ({**ISSUER, "sector": "保险"}, "SPECIAL_INDUSTRY"),
    ({**ISSUER, "sector": "证券"}, "SPECIAL_INDUSTRY"),
    ({**ISSUER, "sector": "多元金融"}, "SPECIAL_INDUSTRY"),
    ({**ISSUER, "sector": "房地产开发"}, "SPECIAL_INDUSTRY"),
    ({**ISSUER, "is_financial_or_reit": True}, "SPECIAL_INDUSTRY"),
    ({**ISSUER, "name": "*ST测试"}, "ST_RISK"),
    ({**ISSUER, "name": "ST测试"}, "ST_RISK"),
])
def test_special_industry_and_st_are_direct_skips(issuer, code):
    result = dcf.assess_business_quality(issuer, fin([row(y) for y in (2023, 2024, 2025)]))
    assert result["status"] == "FAIL"
    assert result["skipped"] is True
    assert code in codes(result)


def test_cumulative_deduct_loss_is_a_direct_skip():
    rows = [row(2023, ni=30, deduct=-10), row(2024, ni=30, deduct=-5), row(2025, ni=30, deduct=-2)]
    result = dcf.assess_business_quality(ISSUER, fin(rows))
    assert result["status"] == "FAIL"
    assert "CUMULATIVE_DEDUCT_LOSS" in codes(result)


def test_cash_conversion_and_fcf_failures_are_separate_reasons():
    rows = [row(y, ni=100, ocf=60, capex=70) for y in (2023, 2024, 2025)]
    result = dcf.assess_business_quality(ISSUER, fin(rows))
    assert result["status"] == "FAIL"
    assert {"LOW_CASH_CONVERSION", "NON_POSITIVE_CUMULATIVE_FCF"} <= set(codes(result))


def test_cash_and_return_thresholds_are_inclusive():
    rows = [row(y, ni=100, ocf=70, capex=10, roic=0.08) for y in (2023, 2024, 2025)]
    result = dcf.assess_business_quality(ISSUER, fin(rows))
    assert result["status"] == "PASS"
    assert result["metrics"]["ocf_to_net_income"] == pytest.approx(0.70)
    assert result["metrics"]["average_roic"] == pytest.approx(0.08)


def test_roe_is_used_only_when_roic_is_unavailable():
    rows = [row(y, roic=None, roe=0.079) for y in (2023, 2024, 2025)]
    result = dcf.assess_business_quality(ISSUER, fin(rows))
    assert result["status"] == "FAIL"
    assert result["metrics"]["return_metric"] == "ROE"
    assert "LOW_AVERAGE_RETURNS" in codes(result)


@pytest.mark.parametrize("rows", [
    [row(2024), row(2025)],
    [row(2022), row(2024), row(2025)],
    [row(2023), row(2024), {**row(2025), "ocf": None}],
    [row(2023), row(2024), {**row(2025), "capex": None}],
    [row(2023), row(2024), {**row(2025), "roic": None, "roe": None}],
])
def test_missing_or_nonconsecutive_history_is_not_a_pass(rows):
    result = dcf.assess_business_quality(ISSUER, fin(rows))
    assert result["status"] == "INSUFFICIENT_DATA"
    assert result["passed"] is False
    assert result["gaps"]


def test_latest_three_years_are_used_and_future_rows_are_excluded():
    rows = [row(y) for y in range(2020, 2027)]
    result = dcf.assess_business_quality(ISSUER, fin(rows), as_of="2026-12-21")
    assert result["status"] == "PASS"
    assert result["periods"] == ["FY2023", "FY2024", "FY2025"]


def test_hk_reported_profit_proxy_is_explicit_not_silent():
    rows = []
    for y in (2023, 2024, 2025):
        item = row(y)
        item.pop("deduct_net_income")
        rows.append(item)
    result = dcf.assess_business_quality(ISSUER, fin(rows))
    assert result["status"] == "PASS"
    assert result["metrics"]["deduct_net_income_basis"] == "reported_net_income_proxy"
