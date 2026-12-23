"""Independent examples for the valuation, trend and public JSON CLI contracts."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from engine import math_dcf as dcf


@pytest.mark.parametrize("net_cash", [40, 0, -40])
def test_zero_growth_and_base_equity_bridge(net_cash):
    # NOPAT = 75, OE = 75 + 12 - 7 = 80; cash is added once, after discounting.
    oe = dcf.owner_earnings_epv(100, 0.25, da=12, maintenance_capex=7)
    assert oe == 80
    assert dcf.owner_earnings_from_ocf(125, 45) == 80
    assert dcf.conservative_dcf(oe, 0.10, net_cash) == pytest.approx(800 + net_cash)
    assert dcf.base_dcf(oe, 0.10, 0, net_cash) == pytest.approx(800 + net_cash)
    assert dcf.base_dcf(oe, 0.10, 0.02, net_cash) == pytest.approx(1020 + net_cash)

    result = dcf.value_company(
        ebit=100, tax_rate=0.25, da=12, maintenance_capex=7, net_cash=net_cash,
        market_cap=420, discount_rate=0.10, base_growth_rate=0.02,
    )
    assert result["valuation_status"] == "OK"
    assert result["valuation_reason"] is None
    assert result["valuation_inputs"]["method"] == "epv_ebit"
    assert result["valuation_inputs"]["owner_earnings"] == oe
    assert result["conservative_dcf"] == 800 + net_cash
    assert result["base_dcf"] == 1020 + net_cash
    assert result["margin_of_safety"] == round(1 - 420 / (800 + net_cash), 6)


@pytest.mark.parametrize("rate", [None, 0, -0.01])
def test_non_positive_discount_rate_rejected(rate):
    with pytest.raises(ValueError, match="discount_rate"):
        dcf.conservative_dcf(10, rate)
    with pytest.raises(ValueError, match="discount_rate"):
        dcf.base_dcf(10, rate, 0)


def test_minimum_discount_spread_is_inclusive():
    assert dcf.base_dcf(10, 0.09, 0.085) == pytest.approx(2170)
    for growth in (-0.001, 0.085001, 0.09, 0.10):
        with pytest.raises(ValueError, match="base_growth_rate"):
            dcf.base_dcf(10, 0.09, growth)


@pytest.mark.parametrize("market_cap,expected", [(70, 0.3), (100, 0), (230, -1.3)])
def test_margin_is_discount_to_conservative_value_not_upside(market_cap, expected):
    assert dcf.margin_of_safety(market_cap, 100) == pytest.approx(expected)


@pytest.mark.parametrize("bad", [None, 0, -1, True, "?", float("nan"), float("inf")])
def test_invalid_margin_inputs_are_not_zero_discount(bad):
    assert dcf.margin_of_safety(bad, 100) is None
    assert dcf.margin_of_safety(100, bad) is None


def test_financials_and_reits_never_emit_valuation_numbers():
    result = dcf.value_company(is_financial_or_reit=True, owner_earnings=80, market_cap=400)
    assert result["valuation_status"] == "VALUATION_NOT_APPLICABLE"
    assert result["valuation_reason"] == "financial_or_reit"
    assert result["valuation_inputs"]["method"] == "n_a"
    for key in ("discount_rate", "conservative_dcf", "base_dcf", "margin_of_safety"):
        assert result[key] is None


@pytest.mark.parametrize(
    "inputs,reason,conservative",
    [
        ({"ebit": 80}, "missing_financials", None),
        ({"owner_earnings": 0, "net_cash": 200}, "non_positive_owner_earnings", None),
        ({"owner_earnings": -1}, "non_positive_owner_earnings", None),
        ({"owner_earnings": 10, "market_cap": None}, "missing_market_cap", 100),
        ({"owner_earnings": 10, "market_cap": 0}, "missing_market_cap", 100),
        ({"owner_earnings": 10, "net_cash": -100}, "non_positive_conservative_dcf", 0),
        ({"owner_earnings": 10, "net_cash": -101}, "non_positive_conservative_dcf", -1),
    ],
)
def test_insufficient_valuation_preserves_known_values(inputs, reason, conservative):
    result = dcf.value_company(**({"market_cap": 50, "discount_rate": 0.1} | inputs))
    assert result["valuation_status"] == "INSUFFICIENT_DATA"
    assert result["valuation_reason"] == reason
    assert result["margin_of_safety"] is None
    assert result["conservative_dcf"] == conservative
    if conservative is None:
        assert result["base_dcf"] is None


@pytest.mark.parametrize("rate", [None, 0, -1])
def test_no_comparison_between_currencies_without_a_valid_fx_rate(rate):
    result = dcf.value_company(
        currency="HKD", financial_currency="CNY", fx_rate=rate,
        owner_earnings=100, discount_rate=0.1, market_cap=500,
    )
    assert result["valuation_reason"] == "fx_unavailable"
    assert result["valuation_status"] == "INSUFFICIENT_DATA"
    assert result["valuation_inputs"]["conservative_dcf_financial_currency"] == 1000
    assert result["conservative_dcf"] is result["base_dcf"] is result["margin_of_safety"] is None


def test_fx_applies_to_both_equity_values_before_comparing_market_cap():
    result = dcf.value_company(
        owner_earnings=80, ebit=999, tax_rate=0.1, net_cash=40, market_cap=525,
        discount_rate=0.10, base_growth_rate=0.02, currency="HKD", financial_currency="CNY",
        fx_rate=1.25, fx_date="2025-12-31", fx_source="test",
    )
    assert result["valuation_inputs"]["method"] == "ocf_minus_capex"
    assert result["valuation_inputs"]["fx_source"] == "test"
    assert result["conservative_dcf"] == 1050
    assert result["base_dcf"] == 1325
    assert result["margin_of_safety"] == 0.5


def test_value_company_uses_price_and_total_shares_over_local_market_cap():
    # H 股本地挂牌市值只有 200（20 股 × 10 元），但发行主体总股本为 100 股
    result = dcf.value_company(
        owner_earnings=120, net_cash=0, discount_rate=0.10, base_growth_rate=0.0,
        price=10.0, total_shares=100.0, market_cap=200.0,
    )
    assert result["valuation_status"] == "OK"
    assert result["conservative_dcf"] == 1200.0
    assert result["intrinsic_value_per_share"] == 12.0
    assert result["valuation_market_cap"] == 1000.0
    assert result["margin_of_safety"] == pytest.approx(1 - 1000.0 / 1200.0, abs=1e-6)


def test_value_company_with_price_but_missing_total_shares_returns_insufficient_data():
    result = dcf.value_company(
        owner_earnings=120, net_cash=0, discount_rate=0.10, base_growth_rate=0.0,
        price=10.0, total_shares=None, market_cap=200.0,
    )
    assert result["valuation_status"] == "INSUFFICIENT_DATA"
    assert result["valuation_reason"] == "missing_total_shares"
    assert result["margin_of_safety"] is None
    assert result["conservative_dcf"] == 1200.0


def test_normalize_owner_earnings_deducts_wc_float_and_flags_distortion():
    # 赛力斯 FY2025 样本：OCF 28.91B, CapEx 4.17B, NI 5.96B, WC -22.39B -> -36.72B
    seres = dcf.normalize_owner_earnings(
        ocf=28.91e9, capex=4.17e9, net_income=5.96e9,
        working_capital_current=-36.72e9, working_capital_previous=-22.39e9,
    )
    assert seres["raw_owner_earnings"] == pytest.approx(24.74e9)
    assert seres["wc_delta"] == pytest.approx(-14.33e9)
    assert seres["normalized_owner_earnings"] == pytest.approx(10.41e9)
    assert seres["wc_distorted"] is True
    assert seres["wc_distortion_reason"] == "WORKING_CAPITAL_DISTORTED"

    # 正常小幅 WC 流入：扣除浮存金流入但不触发极端失真拒估
    mild = dcf.normalize_owner_earnings(
        ocf=120.0, capex=20.0, net_income=95.0,
        working_capital_current=90.0, working_capital_previous=100.0,
    )
    assert mild["raw_owner_earnings"] == 100.0
    assert mild["normalized_owner_earnings"] == 90.0
    assert mild["wc_distorted"] is False

    # 正常成长期 WC 占用：回补上限不超过净利润，绝不反向高估
    growth = dcf.normalize_owner_earnings(
        ocf=80.0, capex=10.0, net_income=100.0,
        working_capital_current=120.0, working_capital_previous=100.0,
    )
    assert growth["normalized_owner_earnings"] == 90.0
    assert growth["wc_distorted"] is False

    # 极端 WC 流出回流错配（OCF 远高于 NI 且 |dWC| >= 30% OCF）：触发失真保护且不虚增
    extreme_out = dcf.normalize_owner_earnings(
        ocf=254.0, capex=42.0, net_income=45.0,
        working_capital_current=206.0, working_capital_previous=100.0,
    )
    assert extreme_out["normalized_owner_earnings"] == 212.0  # raw_oe >= net_income，不往上加
    assert extreme_out["wc_distorted"] is True


def test_normalize_owner_earnings_catches_negative_wc_float_and_cashflow_divergence():
    # 长城汽车 FY2025：相邻年度 WC_delta 仅 +7.8 亿（占 OCF 1.9%），但存在 -101.3 亿负 WC 浮存且 OCF 达扣非 6.66x
    gwm = dcf.normalize_owner_earnings(
        ocf=403.6e8, capex=115.1e8, net_income=98.65e8, deduct_net_income=60.59e8,
        working_capital_current=-101.3e8, working_capital_previous=-109.1e8,
    )
    assert gwm["raw_owner_earnings"] == pytest.approx(288.5e8)
    assert gwm["wc_distorted"] is True
    assert gwm["wc_distortion_reason"] == "WORKING_CAPITAL_DISTORTED"
    assert gwm["profit_anchor"] == pytest.approx(60.59e8)
    assert gwm["profit_capped_owner_earnings"] == pytest.approx(round(1.25 * 60.59e8, 2))

    # 温和现金流领先净利润（如格力 1.6x）：不触发拒估，但初筛封顶在 1.25x 利润锚
    gree = dcf.normalize_owner_earnings(
        ocf=463.8e8, capex=17.1e8, net_income=290.0e8, deduct_net_income=277.1e8,
        working_capital_current=20.7e8, working_capital_previous=15.0e8,
    )
    assert gree["wc_distorted"] is False
    assert gree["profit_cap_applied"] is True
    assert gree["profit_capped_owner_earnings"] == pytest.approx(round(1.25 * 277.1e8, 2))


def _zhongji_build_payload(**overrides):
    """中际联合风格 10 年分部 + 存量维保 + 净现金 + 终局PE 测算输入。"""
    payload = {
        "formula": "qb-build-v1",
        "ticker": "605305.SH",
        "base_year": 2025,
        "horizon_years": 10,
        "discount_rate": 0.09,
        "financial_currency": "CNY",
        "currency": "CNY",
        "total_shares": 212_520_000.0,
        "price": 30.0,
        "net_cash_policy": "REPORTED",
        "net_cash": 1.6e9,
        "segments": [
            {
                "name": "新装设备",
                "mode": "unit_economics",
                # 10 万台需求 × 50% 份额 × 4 万元/台 = 20 亿元/年营收；25% 净利率 → 5.0 亿元/年利润
                "market_units": 100_000.0,
                "market_share": 0.50,
                "unit_price": 40_000.0,
                "net_margin": 0.25,
                "fcf_conversion": 1.0,
            },
            {
                "name": "存量维保",
                "mode": "installed_base",
                # 期初在网 18 万台，每年净增 1 万台（新增 5 万 - 拆机 4 万）→ 第10年 28 万台；
                # 50% 付费（14 万台）× 4000 元/台 = 5.6 亿元，45% 净利率 → 2.52 亿元利润（第10年合计 7.52 亿）
                "initial_units": 180_000.0,
                "annual_additions": 50_000.0,
                "annual_retirements": 40_000.0,
                "fee_paying_ratio": 0.50,
                "annual_fee_per_unit": 4_000.0,
                "net_margin": 0.45,
                "fcf_conversion": 1.0,
            },
        ],
        "terminal": {
            "method": "terminal_multiple",
            "metric": "net_profit",
            "multiple": 10.0,
        },
    }
    payload.update(overrides)
    return payload


def test_build_v1_zhongji_segmented_and_installed_base_model():
    res = dcf.value_build_company(_zhongji_build_payload())
    assert res["formula"] == "qb-build-v1"
    assert res["valuation_status"] == "OK"
    assert len(res["yearly_schedule"]) == 10

    # 第1年：新装 20亿(净利5亿) + 存量(18+1=19万台×50%×4000=3.8亿, 净利1.71亿) → 营收23.8亿, 净利6.71亿
    y1 = res["yearly_schedule"][0]
    assert y1["year"] == 2026
    assert y1["revenue"] == pytest.approx(2.38e9)
    assert y1["net_profit"] == pytest.approx(6.71e8)
    assert y1["fcf"] == pytest.approx(6.71e8)

    # 第10年：新装 20亿(净利5亿) + 存量(28万台×50%×4000=5.6亿, 净利2.52亿) → 营收25.6亿, 净利7.52亿
    y10 = res["yearly_schedule"][9]
    assert y10["year"] == 2035
    assert y10["revenue"] == pytest.approx(2.56e9)
    assert y10["net_profit"] == pytest.approx(7.52e8)

    # 终局价值 = 7.52亿 × 10 = 75.2亿（未折现）；现值 + 10年FCF现值 + 16亿净现金 = 股权价值
    assert res["terminal_value_financial_currency"] == pytest.approx(7.52e9)
    r = 0.09
    expected_pv_fcf = sum(row["fcf"] / ((1 + r) ** row["year_index"]) for row in res["yearly_schedule"])
    expected_pv_tv = 7.52e9 / ((1 + r) ** 10)
    expected_eq = expected_pv_fcf + expected_pv_tv + 1.6e9
    assert res["pv_cash_flows_financial_currency"] == pytest.approx(expected_pv_fcf, rel=1e-6)
    assert res["pv_terminal_value_financial_currency"] == pytest.approx(expected_pv_tv, rel=1e-6)
    assert res["equity_value_financial_currency"] == pytest.approx(expected_eq, rel=1e-6)
    assert res["conservative_dcf"] == pytest.approx(expected_eq, rel=1e-6)
    assert res["intrinsic_value_per_share"] == pytest.approx(expected_eq / 212_520_000.0, rel=1e-4)
    assert res["margin_of_safety"] == pytest.approx(1 - (30.0 * 212_520_000.0) / expected_eq, abs=1e-5)


def test_build_v1_revenue_growth_and_perpetual_growth_and_multilisting():
    payload = {
        "formula": "qb-build-v1",
        "horizon_years": 3,
        "discount_rate": 0.10,
        "financial_currency": "CNY",
        "currency": "HKD",
        "fx_rate": 1.2,
        "total_shares": 100.0,
        "price": 12.0,
        "net_cash_policy": "EXCLUDE",
        "net_cash": 500.0,
        "segments": [
            {
                "name": "主业",
                "mode": "revenue_growth",
                "base_revenue": 100.0,
                "growth_rates": [0.10, 0.10, 0.10],
                "net_margin": 0.20,
                "fcf_conversion": 1.0,
            },
            {
                "name": "副业",
                "mode": "revenue_schedule",
                "revenues": [50.0, 50.0, 50.0],
                "net_margin": 0.20,
                "fcf_conversion": 1.0,
            },
        ],
        "terminal": {"method": "perpetual_growth", "growth_rate": 0.02, "metric": "fcf"},
        "listings": [
            {"ticker": "000001.SZ", "currency": "CNY", "price": 10.0, "fx_rate": 1.0},
            {"ticker": "07001.HK", "currency": "HKD", "price": 12.0, "fx_rate": 1.2},
        ],
    }
    res = dcf.value_build_company(payload)
    assert res["valuation_status"] == "OK"
    assert res["net_cash"] == 0.0  # EXCLUDE
    # Y1=110+50=160 (FCF=32), Y2=121+50=171 (FCF=34.2), Y3=133.1+50=183.1 (FCF=36.62)
    assert res["yearly_schedule"][2]["fcf"] == pytest.approx(36.62)
    tv = 36.62 * 1.02 / (0.10 - 0.02)
    eq_cny = 32 / 1.1 + 34.2 / 1.21 + 36.62 / 1.331 + tv / 1.331
    assert res["equity_value_financial_currency"] == pytest.approx(eq_cny, abs=0.01)
    assert res["conservative_dcf"] == pytest.approx(eq_cny * 1.2, abs=0.02)
    assert len(res["listings"]) == 2
    # A 股 10 CNY vs H 股 12 HKD（汇率1.2）同价 → 安全边际一致
    assert res["listings"][0]["margin_of_safety"] == res["listings"][1]["margin_of_safety"]


def test_build_v1_boundary_conditions_return_insufficient_data():
    # 1) 负利润
    neg = dcf.value_build_company(_zhongji_build_payload(segments=[
        {"name": "亏损", "mode": "revenue_schedule", "revenues": [100.0, 100.0], "net_margin": -0.10}
    ], horizon_years=2))
    assert neg["valuation_status"] == "INSUFFICIENT_DATA"
    assert neg["valuation_reason"] == "non_positive_profit"
    assert neg["conservative_dcf"] is None

    # 2) 非法折现率
    bad_r = dcf.value_build_company(_zhongji_build_payload(discount_rate=0.0))
    assert bad_r["valuation_status"] == "INSUFFICIENT_DATA"
    assert bad_r["valuation_reason"] == "invalid_discount_rate"

    # 3) 缺 fx
    no_fx = dcf.value_build_company(_zhongji_build_payload(currency="HKD", fx_rate=None))
    assert no_fx["valuation_status"] == "INSUFFICIENT_DATA"
    assert no_fx["valuation_reason"] == "fx_unavailable"
    assert no_fx["conservative_dcf"] is None

    # 4) 有现价但缺总股本
    no_shares = dcf.value_build_company(_zhongji_build_payload(total_shares=None))
    assert no_shares["valuation_status"] == "INSUFFICIENT_DATA"
    assert no_shares["valuation_reason"] == "missing_total_shares"
    assert no_shares["margin_of_safety"] is None


def test_build_v1_cli_invocation(tmp_path, capsys):
    inp = tmp_path / "build.json"
    inp.write_text(json.dumps(_zhongji_build_payload()), encoding="utf-8")
    assert dcf.main(["--input", str(inp)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["formula"] == "qb-build-v1"
    assert out["valuation"]["valuation_status"] == "OK"
    assert len(out["valuation"]["yearly_schedule"]) == 10


PREVIOUS = {"period": "FY2024", "revenue": 1000, "ocf": 100, "capex": 40}


def test_improving_uses_current_revenue_and_after_tax_incremental_roic():
    previous = dict(PREVIOUS, working_capital=100, ebit=50, invested_capital=400)
    current = dict(period="FY2025", revenue=2000, ocf=120, capex=50,
                   working_capital=140, ebit=62, tax_rate=0.25, invested_capital=500)
    t = dcf.analyze_trend(current, previous, discount_rate=0.09)
    assert t["marginal_trend"] == "IMPROVING"
    assert t["ocf_capex_gap"] == {"current": 70, "previous": 60, "delta": 10, "delta_pct_of_revenue": 0.005}
    assert t["working_capital_to_revenue"] == {"current": 0.07, "previous": 0.1, "delta": -0.03}
    assert t["incremental_roic"] == 0.09  # equal to r counts as strong
    assert set(t["positive_flags"]) == {"gap_improving", "wc_improving", "roic_strong"}
    assert t["negative_flags"] == []
    assert t["score"] == 3


@pytest.mark.parametrize(
    "ocf,wc,ebit,trend,negative",
    [
        (104.99, 0, 70, "STABLE", set()),  # below +0.5%, even with strong ROIC
        (105, 19, 70, "IMPROVING", set()),
        (105, 20, 70, "STABLE", {"wc_deteriorating"}),  # exactly +2pp
        (105, 0, 55, "STABLE", {"roic_weak"}),
        (95, 0, 70, "STABLE", {"gap_worsening"}),  # one negative is insufficient
        (95, 20, 70, "DETERIORATING", {"gap_worsening", "wc_deteriorating"}),
        (105, 20, 55, "DETERIORATING", {"wc_deteriorating", "roic_weak"}),
        (39, 0, 70, "DETERIORATING", {"gap_worsening", "fcf_turned_negative"}),
    ],
)
def test_trend_flag_thresholds_and_precedence(ocf, wc, ebit, trend, negative):
    prev = dict(PREVIOUS, working_capital=0, ebit=50, invested_capital=500)
    cur = dict(PREVIOUS, ocf=ocf, working_capital=wc, ebit=ebit, tax_rate=0.2, invested_capital=600)
    t = dcf.analyze_trend(cur, prev, discount_rate=0.1)
    assert t["marginal_trend"] == trend
    assert set(t["negative_flags"]) == negative


@pytest.mark.parametrize("capital", [None, 100, 90])
def test_optional_series_or_non_increasing_capital_do_not_imply_weak_roic(capital):
    prev = dict(PREVIOUS, ebit=50, invested_capital=100)
    cur = dict(PREVIOUS, ocf=110, ebit=10, tax_rate=0.25, invested_capital=capital)
    t = dcf.analyze_trend(cur, prev)
    assert t["marginal_trend"] == "IMPROVING"
    assert t["working_capital_to_revenue"] is t["incremental_roic"] is None
    assert not t["flags"]["roic_weak"] and not t["flags"]["roic_strong"]


@pytest.mark.parametrize("incomplete", [None, {}, dict(PREVIOUS, revenue=0),
                                        dict(PREVIOUS, ocf=None), dict(PREVIOUS, capex="NaN")])
def test_incomplete_period_on_either_side_is_not_stable(incomplete):
    for cur, prev in [(PREVIOUS, incomplete), (incomplete, PREVIOUS)]:
        t = dcf.analyze_trend(cur, prev)
        assert t["marginal_trend"] == "INSUFFICIENT_DATA"
        assert t["ocf_capex_gap"] is None
        assert t["flags"] == {}
        assert t["summary"]


@pytest.mark.parametrize("via_file", [False, True])
def test_cli_json_round_trip(tmp_path, via_file):
    payload = json.dumps({
        "ticker": "00700.HK", "owner_earnings": 9, "market_cap": 70,
        "discount_rate": 0.09, "base_growth_rate": 0, "extra_inputs": {"note": "年报"},
        "trend": {"current": dict(PREVIOUS, period="FY2025", ocf=120), "previous": PREVIOUS},
    })
    cmd = [sys.executable, "-m", "engine.math_dcf"]
    if via_file:
        src, dst = tmp_path / "in.json", tmp_path / "out.json"
        src.write_text(payload, encoding="utf-8")
        cmd.extend(["--input", str(src), "--output", str(dst)])
    run = subprocess.run(cmd, input=None if via_file else payload, text=True, check=True,
                         capture_output=True, cwd=Path(__file__).resolve().parents[1])
    result = json.loads(run.stdout)
    if via_file:
        assert json.loads(dst.read_text(encoding="utf-8")) == result
    assert result["ticker"] == "00700.HK"
    assert result["formula"] == "qb-dcf-v1"
    assert result["valuation"]["valuation_inputs"]["note"] == "年报"
    assert result["valuation"]["margin_of_safety"] == 0.3
    assert result["trend"]["marginal_trend"] == "IMPROVING"
