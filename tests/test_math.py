from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tools.math_kit import (
    ENGINE_VERSION,
    ValuationError,
    compute_valuation,
    dcf,
    epv,
    equity_bridge,
    margin_of_safety,
    operating_metrics,
    reverse_valuation,
    simple_equity_value,
)

EPV_A = dict(model_type="epv", currency="CNY", normalized_ebit=200, tax_rate=0.25, depreciation_amortization=60, maintenance_capex=100, wacc=0.10, excess_cash=200, non_operating_assets=0, debt=100, minority_interest=0, other_claims=0, diluted_shares=100)


def dcf_model(**over):
    m = dict(
        model_type="dcf", currency="CNY", revenue_base=1000, tax_rate=0.25, wacc=0.10, terminal_growth=0.0,
        excess_cash=200, non_operating_assets=0, debt=100, minority_interest=0, other_claims=0, diluted_shares=100,
        projection_years=[dict(revenue_growth=0.0, ebit_margin=0.20, da_pct_revenue=0.06, capex_pct_revenue=0.10, nwc_change_pct_incremental_revenue=0.0) for _ in range(5)],
    )
    m.update(over)
    return m


def test_epv_and_maintenance_capex_scenarios_are_computed_not_hardcoded():
    a = epv(EPV_A)
    c = epv({**EPV_A, "maintenance_capex": 130})
    e = epv({**EPV_A, "maintenance_capex": 105})
    assert a["value_per_share"] == 12.0
    assert a["equity_value"] == 1200.0
    assert c["value_per_share"] == 9.0
    assert e["value_per_share"] == 11.5
    assert a["owner_earnings"] == 110.0
    assert c["owner_earnings"] == 80.0
    assert a["terminal_value_pct_of_ev"] == 0.0
    assert a["growth_embedded"] == 0.0
    assert a["applicable"] is True and a["status"] == "OK"
    # EPV is a scenario with sensitivity, not a promised floor.
    assert len(a["sensitivity"]) == 9
    assert a["warnings"]
    assert "不是价值下限" in " ".join(a["warnings"])


def test_independent_dcf_recomputation_and_equity_bridge():
    r = dcf(dcf_model())
    assert r["value_per_share"] == 12.0
    assert r["enterprise_value"] == pytest.approx(1100.0, abs=1e-4)
    assert r["pv_explicit"] == pytest.approx(416.986545, abs=1e-4)
    assert r["pv_terminal"] == pytest.approx(683.013455, abs=1e-4)
    assert r["bridge"]["equity_value"] == pytest.approx(1200.0, abs=1e-4)
    assert 0 < r["terminal_value_pct_of_ev"] < 1
    assert r["sensitivity"]


def test_acceptance_edge_equity_value_60_and_zero_mos():
    # Operating assets 100, net debt 40, other adjustments 0, market cap 60.
    value = simple_equity_value(100, 40, 0)
    assert value == 60.0
    mos = margin_of_safety(60, 60)
    assert mos["margin_of_safety"] == 0.0
    assert mos["reason"] is None
    bridge = equity_bridge(100, debt=40)
    assert bridge["value"] == 60.0


def test_non_positive_values_and_bad_inputs_do_not_make_fake_discounts():
    for bad in (0, -1, None):
        m = margin_of_safety(7.8, bad)
        assert m["margin_of_safety"] is None
        assert m["reason"] in {"NON_POSITIVE_CONSERVATIVE_VALUE", "VALUE_MISSING"}
    assert margin_of_safety(None, 12)["reason"] == "PRICE_MISSING"
    assert margin_of_safety(-1, 12)["reason"] == "NEGATIVE_PRICE"

    negative = epv({**EPV_A, "normalized_ebit": -10, "maintenance_capex": 300})
    assert negative["applicable"] is False
    assert negative["non_applicable_reason"] == "NON_POSITIVE_OWNER_EARNINGS"
    assert negative["equity_value"] < 0


def test_perpetual_growth_must_be_below_discount_rate():
    with pytest.raises(ValuationError) as exc:
        dcf(dcf_model(terminal_growth=0.10))
    assert exc.value.code == "INVALID_TERMINAL_GROWTH"
    with pytest.raises(ValuationError) as exc2:
        dcf(dcf_model(wacc=0.05, terminal_growth=0.06))
    assert exc2.value.code == "INVALID_TERMINAL_GROWTH"
    # A valid negative perpetuity growth still computes.
    r = dcf(dcf_model(terminal_growth=-0.02, wacc=0.10))
    assert r["status"] == "OK"
    assert r["equity_value"] > 0


def test_invalid_numeric_inputs_are_rejected_not_smoothed():
    with pytest.raises(ValuationError) as exc:
        epv({**EPV_A, "wacc": 0})
    assert exc.value.code in {"INVALID_RANGE"}
    with pytest.raises(ValuationError):
        epv({**EPV_A, "diluted_shares": 0})
    with pytest.raises(ValuationError):
        epv({**EPV_A, "tax_rate": 1.2})
    with pytest.raises(ValuationError) as exc:
        dcf(dcf_model(projection_years=[]))
    assert exc.value.code == "INVALID_PROJECTIONS"


def test_double_counting_investment_income_and_assets_is_rejected():
    with pytest.raises(ValuationError) as exc:
        epv({**EPV_A, "non_operating_assets": 150, "investment_income_in_ebit": True})
    assert exc.value.code == "DOUBLE_COUNT_RISK"
    with pytest.raises(ValuationError) as exc2:
        dcf(dcf_model(non_operating_assets=150, investment_income_in_ebit=True))
    assert exc2.value.code == "DOUBLE_COUNT_RISK"


@pytest.mark.parametrize("industry", ["bank", "insurance", "broker", "diversified_financial", "real_estate_development"])
def test_special_industries_are_valuation_not_applicable(industry):
    r = compute_valuation(EPV_A, industry)
    assert r["status"] == "VALUATION_NOT_APPLICABLE"
    assert r["applicable"] is False
    assert r["value_per_share"] is None
    assert r["non_applicable_reason"] == "SPECIAL_INDUSTRY"
    # ...even if the input itself claims a model_type
    r2 = compute_valuation({**EPV_A, "industry_class": industry})
    assert r2["status"] == "VALUATION_NOT_APPLICABLE"


def test_reverse_valuation_solves_implied_wacc():
    rev = reverse_valuation(EPV_A, 7.8, "non_financial")
    assert rev["implied_wacc"] is not None
    assert 0.10 < rev["implied_wacc"] < 1.0
    # At price 12 the implied WACC equals the model WACC (10%).
    rev12 = reverse_valuation(EPV_A, 12.0, "non_financial")
    assert rev12["implied_wacc"] == pytest.approx(0.10, abs=1e-4)
    rev_dcf = reverse_valuation(dcf_model(), 12.0, "non_financial")
    assert rev_dcf["implied_wacc"] == pytest.approx(0.10, abs=1e-4)
    assert reverse_valuation(EPV_A, 7.8, "bank")["reason"] == "VALUATION_NOT_APPLICABLE"
    high = reverse_valuation(EPV_A, 100000.0, "non_financial")
    assert high["implied_wacc"] is None and high["reason"] == "TARGET_OUTSIDE_RANGE"


def test_metrics_formulas_trend_rules_and_insufficient_data():
    years = [
        dict(period="FY2023", revenue=900, net_income=100, operating_cash_flow=120, capex=65, invested_capital=520, operating_income=160, tax_rate=0.25, receivables=80, inventory=100, payables=50, diluted_shares=100),
        dict(period="FY2024", revenue=1000, net_income=120, operating_cash_flow=150, capex=70, invested_capital=600, operating_income=200, tax_rate=0.25, receivables=85, inventory=105, payables=55, diluted_shares=100),
    ]
    m = operating_metrics({"years": years})
    assert m["trend"] == "IMPROVING"
    lat = m["latest"]
    assert lat["cash_conversion"] == 1.25
    assert lat["free_cash_flow"] == 80.0
    assert lat["revenue_growth"] == pytest.approx(0.111111, abs=1e-6)
    assert lat["incremental_roic"] == pytest.approx(0.375, abs=1e-6)
    assert lat["share_dilution_pct"] == 0.0
    assert lat["receivables_change_pct"] == pytest.approx(0.0625)
    assert lat["inventory_change_pct"] == pytest.approx(0.05)
    assert lat["working_capital"] == 135.0
    assert lat["working_capital_change"] == 5.0

    # Too few years -> INSUFFICIENT_DATA, never a fabricated score.
    short = operating_metrics({"years": years[:1]})
    assert short["trend"] == "INSUFFICIENT_DATA"
    assert short["latest"] is None

    # Missing a required flow -> INSUFFICIENT_DATA with a reason naming the field.
    broken = [dict(years[0]), dict(years[1])]
    broken[1].pop("capex")
    mb = operating_metrics({"years": broken})
    assert mb["trend"] == "INSUFFICIENT_DATA"
    assert "latest.capex" in mb["trend_reason"]

    # Non-positive net income: cash conversion is null, not a meaningless sign flip.
    neg = [dict(years[0]), {**years[1], "net_income": -10, "operating_cash_flow": 20, "capex": 5}]
    mn = operating_metrics({"years": neg})
    assert mn["latest"]["cash_conversion"] is None
    assert "zero_denominator" in (mn["anomaly_reasons"]["cash_conversion"] or "") or "非正" in mn["trend_reason"] or mn["trend"] != "IMPROVING"
    assert mn["trend"] in {"DETERIORATING", "STABLE", "INSUFFICIENT_DATA"}

    # Deterioration triggers: dilution, negative FCF and cash conversion below 0.7.
    bad = [dict(years[0]), {**years[1], "diluted_shares": 110, "operating_cash_flow": 60, "capex": 80}]
    mbad = operating_metrics({"years": bad})
    assert mbad["trend"] == "DETERIORATING"
    assert "share_dilution_above_3pct" in mbad["trend_reason"]
    assert "negative_free_cash_flow" in mbad["trend_reason"]

    # Incremental ROIC with zero change in invested capital is null with a reason.
    flat = [dict(years[0]), {**years[1], "invested_capital": 520}]
    mf = operating_metrics({"years": flat})
    assert mf["latest"]["incremental_roic"] is None
    assert mf["anomaly_reasons"]["incremental_roic"] == "zero_change_in_invested_capital"


def test_math_cli_json_roundtrip(tmp_path: Path):
    model_file = tmp_path / "model.json"
    out_file = tmp_path / "out.json"
    model_file.write_text(json.dumps(EPV_A), encoding="utf-8")
    proc = subprocess.run([sys.executable, "-m", "tools.math_kit", "valuation", "--input", str(model_file), "--output", str(out_file)], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(out_file.read_text(encoding="utf-8"))
    assert out["value_per_share"] == 12.0
    assert out["engine_version"] == ENGINE_VERSION
    # Input is not mutated by the engine.
    assert json.loads(model_file.read_text(encoding="utf-8")) == EPV_A
