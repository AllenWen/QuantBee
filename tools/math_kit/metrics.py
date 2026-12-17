"""Operating metrics with explicit formulas, windows and anomaly handling.

Input (all monetary values in one currency and one unit, e.g. CNY million)::

    {"years": [
       {"period": "FY2023", "period_end": "2023-12-31", "revenue": ...,
        "net_income": ..., "operating_cash_flow": ..., "capex": ...,
        "invested_capital": ..., "operating_income": ..., "tax_rate": 0.25,
        "receivables": ..., "inventory": ..., "payables": ...,
        "diluted_shares": ...},
       ...
    ]}

Years are ordered by the caller (publisher sorts by period_end).  The latest
year is used for levels and the prior year for year-over-year changes.  A
missing or non-meaningful denominator yields ``None`` plus a reason; it is
never replaced by zero.  ``trend`` is a rules-based label, not a score.
"""

from __future__ import annotations

from typing import Any

METRICS_VERSION = "qb-metrics-1.0.0"


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if out != out or out in (float("inf"), float("-inf")):
        return None
    return out


def _r(value: float | None) -> float | None:
    return None if value is None else round(value, 6)


def _ratio(numer: float | None, denom: float | None, reason: str) -> tuple[float | None, str | None]:
    if numer is None or denom is None:
        return None, "missing_input"
    if abs(denom) < 1e-12:
        return None, f"zero_denominator:{reason}"
    return numer / denom, None


def operating_metrics(data: dict[str, Any]) -> dict[str, Any]:
    """Compute operating metrics and a rules-based trend label.

    Formulas
    --------
    * cash_conversion = operating_cash_flow / net_income (latest year)
    * free_cash_flow = operating_cash_flow - capex (latest year)
    * working_capital = receivables + inventory - payables (payables optional,
      zero is used only when the input explicitly omits it and a note is added)
    * working_capital_change = WC(latest) - WC(prior)
    * receivables_change_pct = receivables(latest)/receivables(prior) - 1
    * inventory_change_pct = inventory(latest)/inventory(prior) - 1
    * incremental_roic = delta(operating_income * (1 - tax_rate)) / delta(invested_capital)
    * share_dilution_pct = diluted_shares(latest)/diluted_shares(prior) - 1

    Trend rules (first match wins)
    ------------------------------
    1. INSUFFICIENT_DATA when fewer than two years, or either year lacks
       operating_cash_flow, capex, or diluted_shares.
    2. DETERIORATING when cash_conversion < 0.70, free_cash_flow < 0,
       incremental_roic < 0.08 (when computable), or share_dilution_pct > 0.03.
    3. IMPROVING when free_cash_flow > 0, cash_conversion >= 1.00,
       revenue_growth > 0, share_dilution_pct <= 0.01 and
       (incremental_roic is None or incremental_roic >= 0.12), and latest
       cash_conversion is at least prior-year cash_conversion.
    4. STABLE otherwise.
    """

    years = data.get("years") if isinstance(data, dict) else None
    out: dict[str, Any] = {
        "metrics_version": METRICS_VERSION,
        "formulas_version": "2026-01",
        "trend": "INSUFFICIENT_DATA",
        "trend_reason": "",
        "notes": [],
        "latest": None,
        "prior": None,
    }
    if not isinstance(years, list) or len(years) < 2:
        out["trend_reason"] = "需要至少两个年度（累计、合并口径）才能判断趋势。"
        return out

    prior, latest = years[-2], years[-1]
    if not isinstance(prior, dict) or not isinstance(latest, dict):
        out["trend_reason"] = "年度数据格式不完整。"
        return out

    def get(row: dict[str, Any], key: str) -> float | None:
        return _num(row.get(key))

    def working_capital(row: dict[str, Any]) -> tuple[float | None, str]:
        rec, inv, pay = get(row, "receivables"), get(row, "inventory"), get(row, "payables")
        if rec is None or inv is None:
            return None, "missing_receivables_or_inventory"
        if pay is None:
            return rec + inv, "payables_missing_treated_as_zero"
        return rec + inv - pay, "receivables_plus_inventory_minus_payables"

    required = ["operating_cash_flow", "capex", "diluted_shares"]
    missing = [f"{row_name}.{key}" for row_name, row in (("prior", prior), ("latest", latest)) for key in required if get(row, key) is None]
    if missing:
        out["trend_reason"] = "关键年度数据缺失：" + ", ".join(missing)
        return out

    ocf, capex, ni = get(latest, "operating_cash_flow"), get(latest, "capex"), get(latest, "net_income")
    rev, rev_prior = get(latest, "revenue"), get(prior, "revenue")
    shares, shares_prior = get(latest, "diluted_shares"), get(prior, "diluted_shares")

    fcf = None if ocf is None or capex is None else ocf - capex
    if ni is None or ni <= 0:
        cash_conversion, cc_reason = None, "non_positive_net_income"
    else:
        cash_conversion, cc_reason = _ratio(ocf, ni, "net_income")
    prior_ni = get(prior, "net_income")
    prior_ocf = get(prior, "operating_cash_flow")
    if prior_ni is None or prior_ni <= 0:
        prior_cc = None
    else:
        prior_cc, _ = _ratio(prior_ocf, prior_ni, "net_income")
    revenue_growth, rg_reason = _ratio(None if rev is None or rev_prior is None else rev - rev_prior, rev_prior, "revenue")
    dilution, dil_reason = _ratio(None if shares is None or shares_prior is None else shares - shares_prior, shares_prior, "diluted_shares")
    rec_change, rec_reason = _ratio(None if get(latest, "receivables") is None or get(prior, "receivables") is None else get(latest, "receivables") - get(prior, "receivables"), get(prior, "receivables"), "receivables")
    inv_change, inv_reason = _ratio(None if get(latest, "inventory") is None or get(prior, "inventory") is None else get(latest, "inventory") - get(prior, "inventory"), get(prior, "inventory"), "inventory")

    wc_latest, wc_basis = working_capital(latest)
    wc_prior, wc_prior_basis = working_capital(prior)
    wc_change = None if wc_latest is None or wc_prior is None else wc_latest - wc_prior
    if wc_basis == "payables_missing_treated_as_zero" or wc_prior_basis == "payables_missing_treated_as_zero":
        out["notes"].append("应付款项未提供；营运资金仅按应收+存货计算，趋势判断需谨慎。")
    if cc_reason:
        out["notes"].append(f"现金转化率不可用：{cc_reason}")
    if rg_reason:
        out["notes"].append(f"收入增长率不可用：{rg_reason}")

    inc_roic = None
    inc_roic_reason = None
    oi_latest, oi_prior = get(latest, "operating_income"), get(prior, "operating_income")
    ic_latest, ic_prior = get(latest, "invested_capital"), get(prior, "invested_capital")
    tax_latest, tax_prior = get(latest, "tax_rate"), get(prior, "tax_rate")
    if None in (oi_latest, oi_prior, ic_latest, ic_prior, tax_latest, tax_prior):
        inc_roic_reason = "missing_operating_income_invested_capital_or_tax_rate"
    elif abs(ic_latest - ic_prior) < 1e-12:
        inc_roic_reason = "zero_change_in_invested_capital"
    elif (ic_latest - ic_prior) < 0:
        inc_roic_reason = "negative_incremental_invested_capital"
    else:
        nopat_latest = oi_latest * (1 - tax_latest)
        nopat_prior = oi_prior * (1 - tax_prior)
        inc_roic = (nopat_latest - nopat_prior) / (ic_latest - ic_prior)
    if inc_roic_reason:
        out["notes"].append(f"增量 ROIC 不可用：{inc_roic_reason}")

    # Rules are evaluated in order.
    deteriorating_reasons: list[str] = []
    if cash_conversion is not None and cash_conversion < 0.70:
        deteriorating_reasons.append("cash_conversion_below_0.70")
    if fcf is not None and fcf < 0:
        deteriorating_reasons.append("negative_free_cash_flow")
    if inc_roic is not None and inc_roic < 0.08:
        deteriorating_reasons.append("incremental_roic_below_0.08")
    if dilution is not None and dilution > 0.03:
        deteriorating_reasons.append("share_dilution_above_3pct")

    improving = False
    improving_blockers: list[str] = []
    if fcf is not None and fcf > 0:
        pass
    else:
        improving_blockers.append("free_cash_flow_not_positive")
    if cash_conversion is not None and cash_conversion >= 1.0:
        pass
    else:
        improving_blockers.append("cash_conversion_below_1.0")
    if revenue_growth is not None and revenue_growth > 0:
        pass
    else:
        improving_blockers.append("revenue_not_growing")
    if dilution is not None and dilution <= 0.01:
        pass
    else:
        improving_blockers.append("dilution_above_1pct")
    if inc_roic is not None and inc_roic < 0.12:
        improving_blockers.append("incremental_roic_below_0.12")
    if prior_cc is not None and cash_conversion is not None and cash_conversion < prior_cc:
        improving_blockers.append("cash_conversion_not_improving")
    if not improving_blockers:
        improving = True

    if deteriorating_reasons:
        trend = "DETERIORATING"
        trend_reason = "；".join(deteriorating_reasons)
    elif improving:
        trend = "IMPROVING"
        trend_reason = "自由现金流为正、现金转化≥100%、收入增长、稀释≤1%、增量ROIC未低于12%且现金转化未变差"
    else:
        trend = "STABLE"
        trend_reason = "未触发恶化规则；改善条件未全部满足：" + "；".join(improving_blockers)

    out.update(
        {
            "trend": trend,
            "trend_reason": trend_reason,
            "latest_period": latest.get("period"),
            "prior_period": prior.get("period"),
            "latest": {
                "operating_cash_flow": _r(ocf),
                "capex": _r(capex),
                "free_cash_flow": _r(fcf),
                "net_income": _r(ni),
                "cash_conversion": _r(cash_conversion),
                "revenue_growth": _r(revenue_growth),
                "incremental_roic": _r(inc_roic),
                "share_dilution_pct": _r(dilution),
                "receivables_change_pct": _r(rec_change),
                "inventory_change_pct": _r(inv_change),
                "working_capital": _r(wc_latest),
                "working_capital_change": _r(wc_change),
                "working_capital_basis": wc_basis,
            },
            "prior": {
                "operating_cash_flow": _r(get(prior, "operating_cash_flow")),
                "capex": _r(get(prior, "capex")),
                "net_income": _r(get(prior, "net_income")),
                "cash_conversion": _r(prior_cc),
                "diluted_shares": _r(shares_prior),
                "working_capital": _r(wc_prior),
            },
            "anomaly_reasons": {
                "cash_conversion": cc_reason,
                "revenue_growth": rg_reason,
                "share_dilution": dil_reason,
                "receivables_change": rec_reason,
                "inventory_change": inv_reason,
                "incremental_roic": inc_roic_reason,
            },
            "rule": "qb-metrics-rules-1.0",
        }
    )
    return out
