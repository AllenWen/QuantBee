"""Conservative EPV / DCF valuation, equity bridge, reverse valuation and MoS.

Design rules
------------
* Every function is deterministic and JSON-in / JSON-out.
* EPV is a *scenario*, not a promised floor.  No growth is embedded in EPV.
* DCF FCFF is discounted with a WACC for the same currency and risk.
* Enterprise value + excess cash + non-operating assets - debt - minority
  interest - other prior claims = common equity value.  Investment income and
  investment assets may not be counted twice.
* A perpetuity growth rate must be strictly below WACC.
* Banks, insurers, brokers, diversified financials and real-estate developers
  return VALUATION_NOT_APPLICABLE instead of a regular DCF.
* Non-positive / non-meaningful values carry a reason; margin of safety is
  null rather than a fabricated number.
"""

from __future__ import annotations

import math
from typing import Any

ENGINE_VERSION = "qb-math-1.0.0"

SPECIAL_INDUSTRIES = {
    "bank": "银行",
    "insurance": "保险",
    "broker": "券商",
    "diversified_financial": "多元金融",
    "real_estate_development": "房地产开发",
}

FORMULAS = {
    "epv": "NOPAT = normalized_ebit*(1-tax_rate); owner_earnings = NOPAT + depreciation_amortization - maintenance_capex; operating_value = owner_earnings/wacc; equity_value = operating_value + excess_cash + non_operating_assets - debt - minority_interest - other_claims; value_per_share = equity_value/diluted_shares",
    "dcf": "FCFF_t = EBIT_t*(1-tax_t) + D&A_t - capex_t - delta_NWC_t; EV = sum(FCFF_t/(1+wacc)^t) + TV/(1+wacc)^N; TV = FCFF_N*(1+g)/(wacc-g)",
    "equity_bridge": "equity_value = operating_value + excess_cash + non_operating_assets - debt - minority_interest - other_claims",
    "margin_of_safety": "margin_of_safety = 1 - price / conservative_value_per_share",
}


class ValuationError(ValueError):
    """A model is structurally invalid or violates a valuation rule."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def _r(value: float | None, ndigits: int = 6) -> float | None:
    if value is None:
        return None
    if not math.isfinite(value):
        return None
    out = round(float(value), ndigits)
    return 0.0 if out == 0 else out


def _num(model: dict[str, Any], key: str, *, default: float | None = None, min_value: float | None = None, max_value: float | None = None, positive: bool = False) -> float:
    if not isinstance(model, dict):
        raise ValuationError("INVALID_MODEL", "model 必须是 JSON 对象")
    if key not in model or model[key] is None:
        if default is not None:
            value = default
        else:
            raise ValuationError("MISSING_FIELD", f"缺少字段 {key}")
    else:
        value = model[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValuationError("INVALID_NUMBER", f"{key} 必须是数字")
    value = float(value)
    if not math.isfinite(value):
        raise ValuationError("INVALID_NUMBER", f"{key} 不是有限数字")
    if positive and value <= 0:
        raise ValuationError("INVALID_RANGE", f"{key} 必须大于 0")
    if min_value is not None and value < min_value:
        raise ValuationError("INVALID_RANGE", f"{key} 不能小于 {min_value}")
    if max_value is not None and value > max_value:
        raise ValuationError("INVALID_RANGE", f"{key} 不能大于 {max_value}")
    return value


def _bool(model: dict[str, Any], key: str, default: bool = False) -> bool:
    value = model.get(key, default)
    if not isinstance(value, bool):
        raise ValuationError("INVALID_BOOLEAN", f"{key} 必须是布尔值")
    return value


def _check_double_count(model: dict[str, Any], non_operating_assets: float) -> None:
    if non_operating_assets > 0 and _bool(model, "investment_income_in_ebit", False):
        raise ValuationError(
            "DOUBLE_COUNT_RISK",
            "EBIT 已包含投资/联营收益，同时又把对应投资资产计入非经营资产，会重复计价。请从未扣除口径的 EBIT 中剔除该收益（investment_income_in_ebit=false）或不计入该资产。",
        )


def _bridge(operating_value: float, *, excess_cash: float, non_operating_assets: float, debt: float, minority_interest: float, other_claims: float) -> dict[str, float]:
    equity_value = operating_value + excess_cash + non_operating_assets - debt - minority_interest - other_claims
    return {
        "operating_value": _r(operating_value),
        "plus_excess_cash": _r(excess_cash),
        "plus_non_operating_assets": _r(non_operating_assets),
        "minus_debt": _r(debt),
        "minus_minority_interest": _r(minority_interest),
        "minus_other_claims": _r(other_claims),
        "equity_value": _r(equity_value),
    }


def equity_bridge(
    operating_value: float,
    *,
    excess_cash: float = 0.0,
    non_operating_assets: float = 0.0,
    debt: float = 0.0,
    minority_interest: float = 0.0,
    other_claims: float = 0.0,
) -> dict[str, Any]:
    """Bridge from operating value to common equity value (no double counting)."""
    vals = {
        "operating_value": operating_value,
        "excess_cash": excess_cash,
        "non_operating_assets": non_operating_assets,
        "debt": debt,
        "minority_interest": minority_interest,
        "other_claims": other_claims,
    }
    for key, value in vals.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValuationError("INVALID_NUMBER", f"{key} 必须是有限数字")
    for key in ("excess_cash", "non_operating_assets", "debt", "minority_interest", "other_claims"):
        if vals[key] < 0:
            raise ValuationError("INVALID_RANGE", f"{key} 不能为负；负值请用对应资产项表达")
    bridge = _bridge(
        float(operating_value),
        excess_cash=float(excess_cash),
        non_operating_assets=float(non_operating_assets),
        debt=float(debt),
        minority_interest=float(minority_interest),
        other_claims=float(other_claims),
    )
    return {
        "formula": FORMULAS["equity_bridge"],
        "components": bridge,
        "value": bridge["equity_value"],
    }


def simple_equity_value(operating_assets: float, net_debt: float = 0.0, other_adjustments: float = 0.0) -> float:
    """Small helper used in acceptance examples: assets - net debt + other."""
    return _r(float(operating_assets) - float(net_debt) + float(other_adjustments))


def margin_of_safety(price: float | None, conservative_value_per_share: float | None) -> dict[str, Any]:
    """Return ``1 - price / conservative_value_per_share`` or a reasoned null."""
    out: dict[str, Any] = {
        "formula": FORMULAS["margin_of_safety"],
        "margin_of_safety": None,
        "reason": None,
    }
    if price is None or isinstance(price, bool) or not isinstance(price, (int, float)) or not math.isfinite(float(price)):
        out["reason"] = "PRICE_MISSING"
        return out
    if price < 0:
        out["reason"] = "NEGATIVE_PRICE"
        return out
    if conservative_value_per_share is None or isinstance(conservative_value_per_share, bool) or not isinstance(conservative_value_per_share, (int, float)) or not math.isfinite(float(conservative_value_per_share)):
        out["reason"] = "VALUE_MISSING"
        return out
    if float(conservative_value_per_share) <= 0:
        out["reason"] = "NON_POSITIVE_CONSERVATIVE_VALUE"
        return out
    out["margin_of_safety"] = _r(1.0 - float(price) / float(conservative_value_per_share))
    return out


def _not_applicable(industry_class: str, model: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "engine_version": ENGINE_VERSION,
        "status": "VALUATION_NOT_APPLICABLE",
        "applicable": False,
        "non_applicable_reason": "SPECIAL_INDUSTRY",
        "industry_class": industry_class,
        "industry_label": SPECIAL_INDUSTRIES.get(industry_class, industry_class),
        "currency": (model or {}).get("currency"),
        "value_per_share": None,
        "equity_value": None,
        "explanation": "银行、保险、券商、多元金融及房地产开发等高杠杆/特殊会计行业默认不适用常规 EPV/DCF 排名；保留研究档案与原文证据，不用统一口径制造虚假折价。",
        "formulas": FORMULAS,
    }


def _common_balance_sheet(model: dict[str, Any]) -> dict[str, float]:
    return {
        "excess_cash": _num(model, "excess_cash", default=0.0, min_value=0.0),
        "non_operating_assets": _num(model, "non_operating_assets", default=0.0, min_value=0.0),
        "debt": _num(model, "debt", default=0.0, min_value=0.0),
        "minority_interest": _num(model, "minority_interest", default=0.0, min_value=0.0),
        "other_claims": _num(model, "other_claims", default=0.0, min_value=0.0),
        "diluted_shares": _num(model, "diluted_shares", positive=True),
    }


def _raw_epv(model: dict[str, Any]) -> tuple[float, dict[str, Any]]:
    ebit = _num(model, "normalized_ebit")
    tax = _num(model, "tax_rate", min_value=0.0, max_value=1.0)
    da = _num(model, "depreciation_amortization", min_value=0.0)
    maint = _num(model, "maintenance_capex", min_value=0.0)
    wacc = _num(model, "wacc", positive=True, max_value=1.0)
    bs = _common_balance_sheet(model)
    _check_double_count(model, bs["non_operating_assets"])
    nopat = ebit * (1.0 - tax)
    owner_earnings = nopat + da - maint
    operating_value = owner_earnings / wacc
    bridge = _bridge(
        operating_value,
        excess_cash=bs["excess_cash"],
        non_operating_assets=bs["non_operating_assets"],
        debt=bs["debt"],
        minority_interest=bs["minority_interest"],
        other_claims=bs["other_claims"],
    )
    per_share = bridge["equity_value"] / bs["diluted_shares"]
    parts = {
        "nopat": _r(nopat),
        "owner_earnings": _r(owner_earnings),
        "bridge": bridge,
        "value_per_share": _r(per_share),
        "wacc": wacc,
        "tax_rate": tax,
        "maintenance_capex": maint,
        "normalized_ebit": ebit,
        "depreciation_amortization": da,
        "diluted_shares": bs["diluted_shares"],
    }
    return per_share, parts


def epv(model: dict[str, Any]) -> dict[str, Any]:
    """Zero-growth Earnings Power Value with explicit maintenance capex."""
    if not isinstance(model, dict):
        raise ValuationError("INVALID_MODEL", "model 必须是 JSON 对象")
    industry_class = model.get("industry_class")
    if industry_class in SPECIAL_INDUSTRIES:
        return _not_applicable(str(industry_class), model)
    if model.get("model_type") not in (None, "epv"):
        raise ValuationError("INVALID_MODEL_TYPE", "epv() 只接受 model_type=epv 的输入")

    raw_per_share, parts = _raw_epv(model)
    currency = model.get("currency")
    applicable = True
    reason = None
    if parts["owner_earnings"] <= 0:
        applicable = False
        reason = "NON_POSITIVE_OWNER_EARNINGS"
    elif raw_per_share <= 0:
        applicable = False
        reason = "NON_POSITIVE_EQUITY_VALUE"

    # Sensitivity: WACC x maintenance capex, everything else held fixed.
    sensitivity = []
    base_wacc = parts["wacc"]
    for wacc_shift in (-0.01, 0.0, 0.01):
        w = base_wacc + wacc_shift
        for capex_shift in (-0.10, 0.0, 0.10):
            if w <= 0 or w > 1.0:
                sensitivity.append({"wacc_shift": wacc_shift, "maintenance_capex_shift": capex_shift, "wacc": _r(w), "value_per_share": None, "reason": "WACC_OUT_OF_RANGE"})
                continue
            shifted = dict(model)
            shifted["wacc"] = w
            shifted["maintenance_capex"] = parts["maintenance_capex"] * (1.0 + capex_shift)
            ps, _ = _raw_epv(shifted)
            sensitivity.append(
                {
                    "wacc_shift": wacc_shift,
                    "maintenance_capex_shift": capex_shift,
                    "wacc": _r(w),
                    "maintenance_capex": _r(shifted["maintenance_capex"]),
                    "value_per_share": _r(ps),
                }
            )

    breakeven_maint = parts["nopat"] + parts["depreciation_amortization"]
    return {
        "engine_version": ENGINE_VERSION,
        "status": "OK",
        "applicable": applicable,
        "non_applicable_reason": reason,
        "model_type": "epv",
        "scenario": model.get("scenario"),
        "currency": currency,
        "value_per_share": parts["value_per_share"],
        "equity_value": parts["bridge"]["equity_value"],
        "operating_value": parts["bridge"]["operating_value"],
        "normalized_ebit": _r(parts["normalized_ebit"]),
        "tax_rate": _r(parts["tax_rate"]),
        "nopat": parts["nopat"],
        "depreciation_amortization": _r(parts["depreciation_amortization"]),
        "maintenance_capex": _r(parts["maintenance_capex"]),
        "owner_earnings": parts["owner_earnings"],
        "wacc": _r(base_wacc),
        "diluted_shares": _r(parts["diluted_shares"]),
        "bridge": parts["bridge"],
        "sensitivity": sensitivity,
        "breakeven_maintenance_capex": _r(breakeven_maint),
        "maintenance_capex_cushion": _r(breakeven_maint - parts["maintenance_capex"]),
        "growth_embedded": 0.0,
        "terminal_value_pct_of_ev": 0.0,
        "failure_conditions": [
            f"维护性资本开支高于 {_r(breakeven_maint, 2)}（当前模型 {_r(parts['maintenance_capex'], 2)}）时，零增长经营价值归零或转负。",
            f"若 WACC 高于模型假设 {_r(base_wacc, 4)}，且经营现金流未能同步增长，保守价值将被下修。",
            "EPV 是零增长假设情景，不是价值下限；若需求、价格或成本结构发生永久变化，结论失效。",
        ],
        "formula": FORMULAS["epv"],
        "warnings": ["EPV 是假设情景，不是价值下限。"],
    }


def _raw_dcf(model: dict[str, Any]) -> dict[str, Any]:
    revenue_base = _num(model, "revenue_base", positive=True)
    wacc = _num(model, "wacc", positive=True, max_value=1.5)
    terminal_growth = _num(model, "terminal_growth")
    if terminal_growth >= wacc:
        raise ValuationError("INVALID_TERMINAL_GROWTH", "永续增长率必须严格低于 WACC（折现率）")
    if terminal_growth <= -1.0:
        raise ValuationError("INVALID_TERMINAL_GROWTH", "永续增长率必须大于 -100%")
    tax_default = _num(model, "tax_rate", min_value=0.0, max_value=1.0)
    projections = model.get("projection_years")
    if not isinstance(projections, list) or not (1 <= len(projections) <= 15):
        raise ValuationError("INVALID_PROJECTIONS", "projection_years 必须包含 1–15 个年度预测")
    bs = _common_balance_sheet(model)
    _check_double_count(model, bs["non_operating_assets"])

    rows = []
    pv_explicit = 0.0
    prev_revenue = revenue_base
    for idx, p in enumerate(projections, start=1):
        if not isinstance(p, dict):
            raise ValuationError("INVALID_PROJECTIONS", f"第 {idx} 年预测必须是对象")
        growth = _num(p, "revenue_growth", min_value=-0.95, max_value=5.0)
        margin = _num(p, "ebit_margin", min_value=-2.0, max_value=2.0)
        tax = _num(p, "tax_rate", default=tax_default, min_value=0.0, max_value=1.0)
        da_pct = _num(p, "da_pct_revenue", min_value=0.0, max_value=2.0)
        capex_pct = _num(p, "capex_pct_revenue", min_value=0.0, max_value=2.0)
        nwc_pct = _num(p, "nwc_change_pct_incremental_revenue", default=0.0, min_value=-1.0, max_value=1.0)
        revenue = prev_revenue * (1.0 + growth)
        ebit = revenue * margin
        nopat = ebit * (1.0 - tax)
        da = revenue * da_pct
        capex = revenue * capex_pct
        delta_revenue = revenue - prev_revenue
        delta_nwc = delta_revenue * nwc_pct
        fcff = nopat + da - capex - delta_nwc
        discount = 1.0 / ((1.0 + wacc) ** idx)
        pv = fcff * discount
        pv_explicit += pv
        rows.append(
            {
                "year_index": idx,
                "year": p.get("year", f"Y{idx}"),
                "revenue_growth": _r(growth),
                "ebit_margin": _r(margin),
                "tax_rate": _r(tax),
                "revenue": _r(revenue),
                "ebit": _r(ebit),
                "nopat": _r(nopat),
                "depreciation_amortization": _r(da),
                "capex": _r(capex),
                "delta_nwc": _r(delta_nwc),
                "fcff": _r(fcff),
                "discount_factor": _r(discount),
                "pv_fcff": _r(pv),
            }
        )
        prev_revenue = revenue

    last_fcff = rows[-1]["fcff"] if rows else 0.0
    # Use unrounded last FCFF for arithmetic consistency; rows store rounded copies.
    terminal_fcff = last_fcff * (1.0 + terminal_growth)
    terminal_value = terminal_fcff / (wacc - terminal_growth)
    pv_terminal = terminal_value / ((1.0 + wacc) ** len(rows))
    enterprise_value = pv_explicit + pv_terminal
    bridge = _bridge(
        enterprise_value,
        excess_cash=bs["excess_cash"],
        non_operating_assets=bs["non_operating_assets"],
        debt=bs["debt"],
        minority_interest=bs["minority_interest"],
        other_claims=bs["other_claims"],
    )
    per_share = bridge["equity_value"] / bs["diluted_shares"]
    return {
        "rows": rows,
        "pv_explicit": pv_explicit,
        "last_fcff": last_fcff,
        "terminal_fcff": terminal_fcff,
        "terminal_value": terminal_value,
        "pv_terminal": pv_terminal,
        "enterprise_value": enterprise_value,
        "bridge": bridge,
        "value_per_share": per_share,
        "terminal_value_pct_of_ev": (pv_terminal / enterprise_value) if abs(enterprise_value) > 1e-12 else None,
        "implied_exit_multiple": (terminal_value / last_fcff) if abs(last_fcff) > 1e-12 else None,
        "wacc": wacc,
        "terminal_growth": terminal_growth,
        "diluted_shares": bs["diluted_shares"],
    }


def _dcf_sensitivity(model: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    base_wacc = float(model["wacc"])
    base_g = float(model["terminal_growth"])
    for w_shift in (-0.01, 0.0, 0.01):
        w = base_wacc + w_shift
        for g_shift in (-0.005, 0.0, 0.005):
            g = base_g + g_shift
            row = {"wacc_shift": w_shift, "terminal_growth_shift": g_shift, "wacc": _r(w), "terminal_growth": _r(g), "value_per_share": None}
            if w <= 0 or w > 1.5:
                row["reason"] = "WACC_OUT_OF_RANGE"
                out.append(row)
                continue
            if g >= w:
                row["reason"] = "TERMINAL_GROWTH_NOT_BELOW_WACC"
                out.append(row)
                continue
            if g <= -1.0:
                row["reason"] = "TERMINAL_GROWTH_OUT_OF_RANGE"
                out.append(row)
                continue
            trial = dict(model)
            trial["wacc"] = w
            trial["terminal_growth"] = g
            try:
                row["value_per_share"] = _r(_raw_dcf(trial)["value_per_share"])
            except ValuationError as exc:
                row["reason"] = exc.code
            out.append(row)
    return out


def dcf(model: dict[str, Any]) -> dict[str, Any]:
    """Explicit-period FCFF DCF with conservative / base / stress scenarios."""
    if not isinstance(model, dict):
        raise ValuationError("INVALID_MODEL", "model 必须是 JSON 对象")
    industry_class = model.get("industry_class")
    if industry_class in SPECIAL_INDUSTRIES:
        return _not_applicable(str(industry_class), model)
    if model.get("model_type") not in (None, "dcf"):
        raise ValuationError("INVALID_MODEL_TYPE", "dcf() 只接受 model_type=dcf 的输入")

    raw = _raw_dcf(model)
    wacc, g = float(model["wacc"]), float(model["terminal_growth"])
    applicable = True
    reason = None
    if raw["last_fcff"] <= 0 or raw["terminal_fcff"] <= 0:
        applicable = False
        reason = "NON_POSITIVE_TERMINAL_FCFF"
    elif raw["value_per_share"] <= 0:
        applicable = False
        reason = "NON_POSITIVE_EQUITY_VALUE"

    return {
        "engine_version": ENGINE_VERSION,
        "status": "OK",
        "applicable": applicable,
        "non_applicable_reason": reason,
        "model_type": "dcf",
        "scenario": model.get("scenario"),
        "currency": model.get("currency"),
        "projection_years": raw["rows"],
        "pv_explicit": _r(raw["pv_explicit"]),
        "terminal_fcff": _r(raw["terminal_fcff"]),
        "terminal_value": _r(raw["terminal_value"]),
        "pv_terminal": _r(raw["pv_terminal"]),
        "enterprise_value": _r(raw["enterprise_value"]),
        "terminal_value_pct_of_ev": _r(raw["terminal_value_pct_of_ev"]),
        "implied_exit_multiple": _r(raw["implied_exit_multiple"]),
        "bridge": raw["bridge"],
        "equity_value": raw["bridge"]["equity_value"],
        "value_per_share": _r(raw["value_per_share"]),
        "wacc": _r(wacc),
        "terminal_growth": _r(g),
        "diluted_shares": _r(raw["diluted_shares"]),
        "growth_embedded": _r(g),
        "sensitivity": _dcf_sensitivity(model),
        "failure_conditions": [
            f"永续增长率达到或超过 WACC（模型 WACC={_r(wacc, 4)}，g={_r(g, 4)}）时模型不成立。",
            f"终端价值占企业价值 {(_r(raw['terminal_value_pct_of_ev'] * 100, 2) if raw['terminal_value_pct_of_ev'] is not None else '—')}%；若终端期 FCFF 转负或资本成本上升，结论失效。",
            "预测期收入增速、EBIT 利润率或再投入假设被原始披露证伪时，需要重算而非平滑调整。",
        ],
        "formula": FORMULAS["dcf"],
        "warnings": ["DCF 对永续假设高度敏感；请与 EPV 和反向估值交叉阅读。"],
    }


def compute_valuation(model: dict[str, Any] | None, industry_class: str | None = None) -> dict[str, Any]:
    """Dispatch a model dict to the right engine; enforce special-industry rule."""
    if industry_class in SPECIAL_INDUSTRIES:
        return _not_applicable(str(industry_class), model if isinstance(model, dict) else None)
    if not isinstance(model, dict):
        raise ValuationError("INVALID_MODEL", "缺少模型输入")
    cls = model.get("industry_class") or industry_class
    if cls in SPECIAL_INDUSTRIES:
        return _not_applicable(str(cls), model)
    model_type = model.get("model_type")
    if model_type == "epv":
        return epv(model)
    if model_type == "dcf":
        return dcf(model)
    raise ValuationError("INVALID_MODEL_TYPE", "model_type 必须是 epv 或 dcf")


def reverse_valuation(model: dict[str, Any] | None, target_price: float, industry_class: str | None = None) -> dict[str, Any]:
    """Solve for the WACC implied by the current price (reverse DCF/EPV).

    Uses bisection over WACC in (max(g+1e-4, 0.001) .. 1.5).  Returns a null
    result with a reason when the target price is outside the solvable range
    or the model is not applicable.  This is algebra, not a forecast.
    """
    out: dict[str, Any] = {
        "method": "implied_wacc",
        "target_price": _r(target_price) if isinstance(target_price, (int, float)) and not isinstance(target_price, bool) else None,
        "implied_wacc": None,
        "reason": None,
    }
    if out["target_price"] is None or out["target_price"] <= 0:
        out["reason"] = "INVALID_TARGET_PRICE"
        return out
    if industry_class in SPECIAL_INDUSTRIES or (isinstance(model, dict) and model.get("industry_class") in SPECIAL_INDUSTRIES):
        out["reason"] = "VALUATION_NOT_APPLICABLE"
        return out
    if not isinstance(model, dict) or model.get("model_type") not in ("epv", "dcf"):
        out["reason"] = "INVALID_MODEL"
        return out

    low = 0.001
    if model["model_type"] == "dcf":
        low = max(low, float(model.get("terminal_growth", 0.0)) + 0.0001)
    high = 1.5 if model["model_type"] == "dcf" else 0.999999

    def value_at(w: float) -> float | None:
        trial = dict(model)
        trial["wacc"] = w
        try:
            raw_per_share = _raw_epv(trial)[0] if trial["model_type"] == "epv" else _raw_dcf(trial)["value_per_share"]
        except ValuationError:
            return None
        return raw_per_share

    v_low, v_high = value_at(low), value_at(high)
    if v_low is None or v_high is None:
        out["reason"] = "MODEL_NOT_SOLVABLE"
        return out
    if not (v_high <= out["target_price"] <= v_low):
        out["reason"] = "TARGET_OUTSIDE_RANGE"
        out["value_at_low_wacc"] = _r(v_low)
        out["value_at_high_wacc"] = _r(v_high)
        return out
    for _ in range(90):
        mid = (low + high) / 2.0
        v_mid = value_at(mid)
        if v_mid is None:
            out["reason"] = "MODEL_NOT_SOLVABLE"
            return out
        if v_mid > out["target_price"]:
            low = mid
        else:
            high = mid
    out["implied_wacc"] = _r((low + high) / 2.0)
    out["value_at_low_wacc"] = _r(v_low)
    out["value_at_high_wacc"] = _r(v_high)
    out["note"] = "反推折现率：在其他假设不变时，当前价格对应的资本成本要求；不是预测，也不构成目标价。"
    return out
