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
    result = dcf.assess_business_quality(
        ISSUER, fin([row(y) for y in (2023, 2024, 2025)]), method="qb-quality-gate-v1"
    )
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


def test_v2_growth_working_capital_zhongji_style_passes():
    """中际联合风格：高成长导致营运资金随收入同步扩表，但 WC/Revenue 保持稳定、3年FCF为正。"""
    rows = [
        {**row(2023, ni=2.07e8, deduct=1.80e8, ocf=0.98e8, capex=0.24e8, roic=0.14),
         "revenue": 11.05e8, "working_capital": 4.92e8},
        {**row(2024, ni=3.15e8, deduct=2.84e8, ocf=2.80e8, capex=0.38e8, roic=0.17),
         "revenue": 12.99e8, "working_capital": 6.20e8},
        {**row(2025, ni=5.30e8, deduct=5.12e8, ocf=2.71e8, capex=0.17e8, roic=0.22),
         "revenue": 18.78e8, "working_capital": 8.59e8},
    ]
    v1 = dcf.assess_business_quality(ISSUER, fin(rows), method="qb-quality-gate-v1")
    assert v1["status"] == "FAIL"
    assert "LOW_CASH_CONVERSION" in codes(v1)

    v2 = dcf.assess_business_quality(ISSUER, fin(rows), method="qb-quality-gate-v2")
    assert v2["method"] == "qb-quality-gate-v2"
    assert v2["status"] == "PASS"
    assert v2["passed"] is True
    assert "GROWTH_WORKING_CAPITAL" in v2["flags"]
    assert v2["metrics"]["ocf_to_net_income"] < 0.70  # 保留原始 61.7% 口径不篡改
    assert v2["metrics"]["wc_adjusted_ocf_to_net_income"] >= 0.70
    assert v2["metrics"]["cash_conversion_basis"] == "growth_wc_adjusted"
    assert v2["metrics"]["growth_wc_status"] == "GROWTH_WORKING_CAPITAL"


def test_v2_receivables_deterioration_with_flat_revenue_still_fails():
    """真实回款恶化：收入停滞甚至微降，但应收/存货推高营运资金，必须继续判 FAIL。"""
    rows = [
        {**row(2023, ni=100, deduct=95, ocf=50, capex=10, roic=0.12), "revenue": 1000.0, "working_capital": 200.0},
        {**row(2024, ni=100, deduct=95, ocf=45, capex=10, roic=0.12), "revenue": 1020.0, "working_capital": 350.0},
        {**row(2025, ni=100, deduct=95, ocf=40, capex=10, roic=0.12), "revenue": 1000.0, "working_capital": 600.0},
    ]
    v2 = dcf.assess_business_quality(ISSUER, fin(rows))
    assert v2["status"] == "FAIL"
    assert "LOW_CASH_CONVERSION" in codes(v2)
    assert "GROWTH_WORKING_CAPITAL" not in v2["flags"]


def test_v2_wc_intensity_bloating_even_with_revenue_growth_fails():
    """即使收入增长 >= 20%，若 WC/Revenue 大幅恶化（>+5pp，如靠赊销冲规模），仍不予放行。"""
    rows = [
        {**row(2023, ni=100, deduct=95, ocf=55, capex=10, roic=0.12), "revenue": 1000.0, "working_capital": 200.0},
        {**row(2024, ni=120, deduct=110, ocf=55, capex=10, roic=0.12), "revenue": 1150.0, "working_capital": 450.0},
        {**row(2025, ni=140, deduct=130, ocf=55, capex=10, roic=0.12), "revenue": 1300.0, "working_capital": 700.0},
    ]
    v2 = dcf.assess_business_quality(ISSUER, fin(rows))
    assert v2["status"] == "FAIL"
    assert "LOW_CASH_CONVERSION" in codes(v2)
    assert v2["metrics"]["growth_wc_status"] == "WC_INTENSITY_DETERIORATING"


def test_v2_missing_revenue_or_wc_never_fakes_pass():
    """缺失收入或营运资金数据时，不得假装成长性营运资金通过。"""
    rows = [row(2023, ni=100, ocf=60), row(2024, ni=100, ocf=60), row(2025, ni=100, ocf=60)]
    v2 = dcf.assess_business_quality(ISSUER, fin(rows))
    assert v2["status"] == "FAIL"
    assert "LOW_CASH_CONVERSION" in codes(v2)
    assert v2["metrics"]["growth_wc_status"] == "WC_DATA_UNAVAILABLE"


def test_v2_non_positive_fcf_still_fails_even_with_growth_wc():
    rows = [
        {**row(2023, ni=100, deduct=95, ocf=60, capex=80, roic=0.15), "revenue": 1000.0, "working_capital": 200.0},
        {**row(2024, ni=120, deduct=115, ocf=70, capex=80, roic=0.15), "revenue": 1200.0, "working_capital": 240.0},
        {**row(2025, ni=150, deduct=145, ocf=80, capex=80, roic=0.15), "revenue": 1500.0, "working_capital": 300.0},
    ]
    v2 = dcf.assess_business_quality(ISSUER, fin(rows), method="qb-quality-gate-v2")
    assert v2["status"] == "FAIL"
    assert "NON_POSITIVE_CUMULATIVE_FCF" in codes(v2)


def test_v3_great_wall_motor_style_thin_core_margin_fails():
    """长城汽车风格：高营收低扣非净利率（2.7%）+ 盈利塌陷，v2 误放行但 v3 必须判 FAIL。"""
    rows = [
        {**row(2023, ni=70.22e8, deduct=48.34e8, ocf=177.5e8, capex=90.0e8, roic=None, roe=0.105),
         "revenue": 1732.1e8, "working_capital": -120.0e8},
        {**row(2024, ni=126.92e8, deduct=97.06e8, ocf=277.8e8, capex=102.0e8, roic=None, roe=0.165),
         "revenue": 2021.9e8, "working_capital": -109.1e8},
        {**row(2025, ni=98.65e8, deduct=60.59e8, ocf=403.6e8, capex=115.1e8, roic=None, roe=0.132),
         "revenue": 2228.2e8, "working_capital": -101.3e8},
    ]
    v2 = dcf.assess_business_quality(ISSUER, fin(rows), method="qb-quality-gate-v2")
    assert v2["status"] == "PASS"

    v3 = dcf.assess_business_quality(ISSUER, fin(rows), method="qb-quality-gate-v3")
    assert v3["method"] == "qb-quality-gate-v3"
    assert v3["status"] == "FAIL"
    assert v3["passed"] is False
    assert "THIN_CORE_MARGIN" in codes(v3)
    assert v3["metrics"]["latest_deduct_margin"] == pytest.approx(60.59 / 2228.2, abs=1e-4)


def test_v3_latest_deduct_loss_and_low_latest_returns_fail():
    """最新年度扣非转亏或最新回报率跌破 6%，即使前两年拉高均值也必须判 FAIL。"""
    loss_rows = [
        {**row(2023, ni=80, deduct=80, ocf=100, capex=10, roic=0.18), "revenue": 500.0},
        {**row(2024, ni=60, deduct=60, ocf=90, capex=10, roic=0.14), "revenue": 500.0},
        {**row(2025, ni=5, deduct=-10, ocf=70, capex=10, roic=0.08), "revenue": 500.0},
    ]
    res_loss = dcf.assess_business_quality(ISSUER, fin(loss_rows), method="qb-quality-gate-v3")
    assert res_loss["status"] == "FAIL"
    assert "LATEST_DEDUCT_LOSS" in codes(res_loss)

    low_ret_rows = [
        {**row(2023, ni=80, deduct=80, ocf=100, capex=10, roic=0.18), "revenue": 500.0},
        {**row(2024, ni=70, deduct=70, ocf=90, capex=10, roic=0.12), "revenue": 500.0},
        {**row(2025, ni=35, deduct=35, ocf=70, capex=10, roic=0.055), "revenue": 500.0},
    ]
    res_ret = dcf.assess_business_quality(ISSUER, fin(low_ret_rows), method="qb-quality-gate-v3")
    assert res_ret["status"] == "FAIL"
    assert "LOW_LATEST_RETURNS" in codes(res_ret)


def test_v3_high_quality_companies_pass_and_missing_data_never_fakes_pass():
    """贵州茅台 / 中际联合式高净利率好生意通过 v3，数据缺失仍为 INSUFFICIENT_DATA。"""
    moutai_rows = [
        {**row(2023, ni=747.3e8, deduct=747.5e8, ocf=665.9e8, capex=35.0e8, roic=0.35), "revenue": 1505.6e8},
        {**row(2024, ni=862.3e8, deduct=862.4e8, ocf=924.6e8, capex=40.0e8, roic=0.36), "revenue": 1741.4e8},
        {**row(2025, ni=900.0e8, deduct=900.0e8, ocf=950.0e8, capex=42.0e8, roic=0.36), "revenue": 1850.0e8},
    ]
    res = dcf.assess_business_quality(ISSUER, fin(moutai_rows))
    assert res["method"] == "qb-quality-gate-v3"
    assert res["status"] == "PASS"
    assert res["metrics"]["cumulative_deduct_margin"] > 0.45

    missing = dcf.assess_business_quality(ISSUER, fin(moutai_rows[:2]))
    assert missing["status"] == "INSUFFICIENT_DATA"
    assert missing["passed"] is False
