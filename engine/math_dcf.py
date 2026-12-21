"""QuantBee 确定性数学引擎：经营动力学一阶导数 + 保守现金流折现 + 安全边际。

本模块里没有任何模型判断，只有透明、可复算的算术。仓库内所有估值数字
（data/companies/*.json）都必须由本模块的函数（或 CLI）产生，禁止口算。

公式（formula id: qb-dcf-v1）
=============================

1) 所有者收益（两种口径，二选一，必须在 valuation_inputs.method 中写明）::

       epv_ebit        OE = EBIT × (1 − tax_rate) + D&A − maintenance_capex
       ocf_minus_capex OE = OCF − capex          （把全部 CapEx 视作维持性 → 保守）

2) 零增长 EPV（保守 DCF）::

       conservative_dcf = OE / r + net_cash

3) 基准 DCF（温和永续增长，强制 0 ≤ g ≤ r − 0.5% ）::

       base_dcf = OE × (1 + g) / (r − g) + net_cash

4) 安全边际（折价率）::

       margin_of_safety = 1 − market_cap / conservative_dcf

       仅当 OE > 0、conservative_dcf > 0、market_cap > 0 时计算；
       否则返回 None，并在 valuation_reason 写机器可读原因。

5) 经营动力学一阶导数（method: qb-trend-v1）::

       fcf_gap        = OCF − CapEx                       （现金流剪刀差）
       gap_delta_pct  = Δfcf_gap / 当年营业收入
       wc_ratio       = (应收 + 存货 − 应付) / 营业收入
       wc_delta       = 今年 wc_ratio − 去年 wc_ratio
       incremental_roic = ΔEBIT × (1 − tax_rate) / Δ投入资本

   透明规则（阈值见常量）::

       gap_improving      = gap_delta_pct ≥ +0.5% of revenue
       gap_worsening      = gap_delta_pct ≤ −0.5% of revenue
       fcf_turned_negative= 当年 fcf_gap < 0 ≤ 去年 fcf_gap
       wc_deteriorating   = wc_delta ≥ +2% of revenue
       wc_improving       = wc_delta ≤ −2% of revenue
       roic_weak          = incremental_roic 存在且 < r
       roic_strong        = incremental_roic 存在且 ≥ r

       负向项（gap_worsening / fcf_turned_negative / wc_deteriorating / roic_weak）
       命中 ≥ 2 个                                  → DETERIORATING
       gap_improving 且无 wc_deteriorating 且无 roic_weak → IMPROVING
       其余                                          → STABLE
       两年数据不完整（收入 / OCF / CapEx 缺失）       → INSUFFICIENT_DATA
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Mapping

FORMULA_VERSION = "qb-dcf-v1"
TREND_METHOD = "qb-trend-v1"

DEFAULT_DISCOUNT_RATE = 0.09
DEFAULT_BASE_GROWTH = 0.03
MIN_RATE_SPREAD = 0.005  # 基准增长率必须 ≤ 折现率 − 0.5 个百分点

GAP_MATERIALITY = 0.005   # Δ(OCF−CapEx) / 营业收入 的实质性阈值
WC_MATERIALITY = 0.02     # Δ(营运资本/营业收入) 的实质性阈值

# 商业质量前置闸门：只做数学初筛，不含模型判断。
# v1 为原始硬阈值；v2 在保留全部硬底线基础上，仅当高成长伴随稳定的 WC/Revenue 占比且 3 年 FCF>0 时，
# 允许以比例化成长营运资金解释账面 OCF/NI < 70%。
QUALITY_METHOD_V1 = "qb-quality-gate-v1"
QUALITY_METHOD_V2 = "qb-quality-gate-v2"
QUALITY_METHOD = QUALITY_METHOD_V2
QUALITY_WINDOW_YEARS = 3
MIN_OCF_TO_NET_INCOME = 0.70
MIN_AVERAGE_RETURNS = 0.08
MIN_GROWTH_WC_REVENUE_GROWTH = 0.20
MAX_GROWTH_WC_INTENSITY_DRIFT = 0.05

# 营运资金畸变归一化与防护阈值（初筛所有者收益防护）
WC_DISTORTION_OCF_TO_NI_RATIO = 2.0
WC_DISTORTION_SHARE_OF_OCF = 0.30
SPECIAL_INDUSTRY_KEYWORDS = (
    "银行", "保险", "证券", "券商", "信托", "期货", "多元金融", "资本市场服务",
    "货币金融服务", "房地产开发", "房地产", "REIT",
)


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _num(value: Any) -> float | None:
    """把任意输入转成有限 float；None / NaN / 非数值 → None。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(out) or math.isinf(out):
        return None
    return out


def _round(value: float | None, digits: int = 6) -> float | None:
    return None if value is None else round(value, digits)


# ---------------------------------------------------------------------------
# 1. 所有者收益 / 折现 / 安全边际
# ---------------------------------------------------------------------------
def owner_earnings_epv(ebit: float, tax_rate: float, da: float = 0.0,
                       maintenance_capex: float = 0.0) -> float:
    """EBIT 口径所有者收益：EBIT × (1 − 税率) + D&A − 维持性资本开支。"""
    return ebit * (1.0 - tax_rate) + da - maintenance_capex


def owner_earnings_from_ocf(ocf: float, capex: float) -> float:
    """OCF 口径（保守）：OCF − 全部 CapEx（把全部资本开支视作维持性）。"""
    return ocf - capex


def normalize_owner_earnings(
    *,
    ocf: float,
    capex: float,
    net_income: float | None = None,
    working_capital_current: float | None = None,
    working_capital_previous: float | None = None,
) -> dict[str, Any]:
    """对 OCF − CapEx 做营运资金变动归一化与畸变防护，同时保留原始值与归一化依据。

    规则：
    * ``raw_owner_earnings = ocf - capex``；``wc_delta = wc_cur - wc_prev``。
    * 当 ``wc_delta < 0``（营运资金净流出减少/应付占款浮存金大幅流入推高 OCF）：
      全额扣减 ``wc_delta``（``raw + wc_delta``），剥离一次性浮存金。
    * 当 ``wc_delta >= 0``（营运资金净占用增加）：
      仅在 ``0 < raw < net_income`` 时回补至多不超过 ``net_income``，防止高现金流企业被反向虚增。
    * 当 ``net_income > 0``、``ocf >= 2 × net_income`` 且 ``|wc_delta| >= 30% × ocf`` 时，
      标记 ``wc_distorted = True``（``WORKING_CAPITAL_DISTORTED``），阻止初筛输出假性极高安全边际。
    """
    ocf_n = float(ocf)
    capex_n = float(capex)
    ni_n = _num(net_income)
    wc_cur = _num(working_capital_current)
    wc_prev = _num(working_capital_previous)
    raw = owner_earnings_from_ocf(ocf_n, capex_n)
    wc_delta = (wc_cur - wc_prev) if (wc_cur is not None and wc_prev is not None) else None

    if wc_delta is None:
        normalized = raw
        basis = "raw_ocf_minus_capex"
    elif wc_delta < 0:
        normalized = raw + wc_delta
        basis = "wc_inflow_deducted"
    elif ni_n is not None and 0 < raw < ni_n:
        normalized = min(raw + wc_delta, ni_n)
        basis = "wc_outflow_capped_at_net_income"
    else:
        normalized = raw
        basis = "raw_ocf_minus_capex"

    ocf_to_ni = (ocf_n / ni_n) if (ni_n is not None and ni_n > 0) else None
    wc_share_of_ocf = (abs(wc_delta) / ocf_n) if (wc_delta is not None and ocf_n > 0) else None
    distorted = bool(
        ni_n is not None and ni_n > 0
        and ocf_n >= WC_DISTORTION_OCF_TO_NI_RATIO * ni_n
        and wc_delta is not None
        and abs(wc_delta) >= WC_DISTORTION_SHARE_OF_OCF * ocf_n
    )
    return {
        "raw_owner_earnings": round(raw, 2),
        "normalized_owner_earnings": round(normalized, 2),
        "wc_delta": round(wc_delta, 2) if wc_delta is not None else None,
        "normalization_basis": basis,
        "wc_distorted": distorted,
        "wc_distortion_reason": "WORKING_CAPITAL_DISTORTED" if distorted else None,
        "ocf_to_net_income": _round(ocf_to_ni),
        "wc_delta_to_ocf": _round(wc_share_of_ocf),
    }


def conservative_dcf(owner_earnings: float, discount_rate: float,
                     net_cash: float = 0.0) -> float:
    """零增长 EPV 股权价值：OE / r + 可分配净现金调整。"""
    if discount_rate is None or discount_rate <= 0:
        raise ValueError("discount_rate 必须 > 0")
    return owner_earnings / discount_rate + net_cash


def base_dcf(owner_earnings: float, discount_rate: float, growth_rate: float,
             net_cash: float = 0.0) -> float:
    """基准 DCF 股权价值：OE × (1+g) / (r−g) + 净现金调整。

    硬性约束：0 ≤ g ≤ r − 0.5%（增长假设永远不能吃掉安全垫）。
    """
    if discount_rate is None or discount_rate <= 0:
        raise ValueError("discount_rate 必须 > 0")
    if growth_rate < 0:
        raise ValueError("base_growth_rate 必须 ≥ 0")
    if growth_rate > discount_rate - MIN_RATE_SPREAD + 1e-12:
        raise ValueError(
            f"base_growth_rate ({growth_rate}) 必须 ≤ discount_rate − {MIN_RATE_SPREAD} "
            f"({discount_rate - MIN_RATE_SPREAD:.4f})"
        )
    return owner_earnings * (1.0 + growth_rate) / (discount_rate - growth_rate) + net_cash


def margin_of_safety(market_cap: float | None, conservative_value: float | None) -> float | None:
    """安全边际 = 1 − 市值 / 保守价值；任一非正或缺失 → None。"""
    mc = _num(market_cap)
    cv = _num(conservative_value)
    if mc is None or cv is None or mc <= 0 or cv <= 0:
        return None
    return 1.0 - mc / cv


# ---------------------------------------------------------------------------
# 1.5) 商业质量前置闸门（差生意极速跳过）
# ---------------------------------------------------------------------------
def _annual_roic(row: Mapping[str, Any], previous: Mapping[str, Any] | None) -> float | None:
    """优先用同步层显式 ROIC；缺失时用 NOPAT / 平均投入资本复算。"""
    explicit = _num(row.get("roic"))
    if explicit is not None:
        return explicit
    if not previous:
        return None
    ebit, tax = _num(row.get("ebit")), _num(row.get("tax_rate"))
    ic, prior_ic = _num(row.get("invested_capital")), _num(previous.get("invested_capital"))
    if None in (ebit, tax, ic, prior_ic) or ic is None or prior_ic is None or ic <= prior_ic:
        return None
    return ebit * (1.0 - tax) / ((ic + prior_ic) / 2.0)


def _evaluate_growth_wc(recent: list[Mapping[str, Any]], ocf_sum: float, ni_sum: float,
                        fcf_sum: float) -> dict[str, Any]:
    """判断 OCF/NI < 70% 是否由可验证的高成长同步营运资金扩表所致。"""
    base = {
        "growth_wc_eligible": False,
        "growth_wc_status": "WC_DATA_UNAVAILABLE",
        "revenue_growth_2y": None,
        "wc_to_revenue_start": None,
        "wc_to_revenue_end": None,
        "wc_to_revenue_delta": None,
        "growth_wc_allowance": None,
        "wc_adjusted_ocf": None,
        "wc_adjusted_ocf_to_net_income": None,
    }
    if fcf_sum <= 0:
        return {**base, "growth_wc_status": "NON_POSITIVE_FCF"}
    revs = [_num(r.get("revenue")) for r in recent]
    wcs = [_num(r.get("working_capital")) for r in recent]
    if any(v is None or v <= 0 for v in revs) or any(v is None for v in wcs):
        return base

    rev0, rev2 = revs[0], revs[-1]
    wc0, wc2 = wcs[0], wcs[-1]
    assert rev0 is not None and rev2 is not None and wc0 is not None and wc2 is not None
    rev_growth = (rev2 - rev0) / rev0
    wc_ratio_0 = wc0 / rev0
    wc_ratio_2 = wc2 / rev2
    wc_ratio_delta = wc_ratio_2 - wc_ratio_0
    # 只允许回补与起点 WC/Revenue 强度成比例的增长所需 WC，且不得超过实际 WC 增量
    allowance = min(max(wc2 - wc0, 0.0), max(wc_ratio_0, 0.0) * max(rev2 - rev0, 0.0))
    adj_ocf = ocf_sum + allowance
    adj_ratio = adj_ocf / ni_sum

    if rev_growth < MIN_GROWTH_WC_REVENUE_GROWTH:
        status = "NO_MATERIAL_REVENUE_GROWTH"
        eligible = False
    elif wc_ratio_delta > MAX_GROWTH_WC_INTENSITY_DRIFT:
        status = "WC_INTENSITY_DETERIORATING"
        eligible = False
    elif adj_ratio < MIN_OCF_TO_NET_INCOME:
        status = "INSUFFICIENT_AFTER_GROWTH_WC"
        eligible = False
    else:
        status = "GROWTH_WORKING_CAPITAL"
        eligible = True

    return {
        "growth_wc_eligible": eligible,
        "growth_wc_status": status,
        "revenue_growth_2y": _round(rev_growth),
        "wc_to_revenue_start": _round(wc_ratio_0),
        "wc_to_revenue_end": _round(wc_ratio_2),
        "wc_to_revenue_delta": _round(wc_ratio_delta),
        "growth_wc_allowance": round(allowance, 2),
        "wc_adjusted_ocf": round(adj_ocf, 2),
        "wc_adjusted_ocf_to_net_income": _round(adj_ratio),
    }


def assess_business_quality(issuer: Mapping[str, Any], financials_doc: Mapping[str, Any] | None,
                            *, as_of: str | None = None, method: str = QUALITY_METHOD) -> dict:
    """纯数学商业质量初筛；FAIL 直接跳过，INSUFFICIENT_DATA 绝不冒充通过。

    规则固定为最近三个连续财年：特殊行业 / ST / 三年扣非累计为负 /
    累计 OCF < 70% 累计净利润 / 累计 FCF ≤ 0 / 三年平均 ROIC（或 ROE）< 8%。
    ``qb-quality-gate-v2`` 在保留全部硬底线的前提下，对三年累计 FCF > 0、
    2 年营收增长 ≥ 20% 且营运资金占营收比未恶化（Δ(WC/Rev) ≤ +5pp）的公司，
    允许以按期初强度比例化的成长营运资金解释账面 OCF/NI < 70%（标为 GROWTH_WORKING_CAPITAL）；
    数据缺失或回款恶化时绝不放松。
    """
    if method not in (QUALITY_METHOD_V1, QUALITY_METHOD_V2):
        raise ValueError(f"不支持的质量闸门版本: {method}")
    rows = sorted((financials_doc or {}).get("financials") or [], key=lambda r: r["period_end"])
    if as_of:
        rows = [r for r in rows if r["period_end"] <= as_of and r.get("available_on", as_of) <= as_of]
    recent = rows[-QUALITY_WINDOW_YEARS:]
    periods = [f"FY{r['year']}" for r in recent]
    reasons: list[dict] = []
    gaps: list[str] = []
    flags: list[str] = []

    sector = str(issuer.get("sector") or "")
    name = str(issuer.get("name") or "")
    special = bool(issuer.get("is_financial_or_reit")) or any(k in sector for k in SPECIAL_INDUSTRY_KEYWORDS)
    st_risk = bool(issuer.get("is_st")) or name.upper().startswith(("ST", "*ST", "SST", "S*ST"))
    if special:
        reasons.append({"code": "SPECIAL_INDUSTRY", "category": "special_industry",
                        "detail": f"特殊行业：{sector or '金融/地产/REIT'}，不使用通用 DCF。"})
    if st_risk:
        reasons.append({"code": "ST_RISK", "category": "survival_loss",
                        "detail": "证券简称或主体标记包含 ST/*ST 风险警示。"})

    metrics: dict[str, Any] = {
        "window_years": QUALITY_WINDOW_YEARS,
        "deduct_net_income_basis": None,
        "cumulative_net_income": None,
        "cumulative_deduct_net_income": None,
        "cumulative_ocf": None,
        "ocf_to_net_income": None,
        "cumulative_fcf": None,
        "average_roic": None,
        "average_roe": None,
        "return_metric": None,
        "average_returns": None,
        "cash_conversion_basis": "not_applicable",
    }

    if len(recent) < QUALITY_WINDOW_YEARS:
        gaps.append(f"仅 {len(recent)} 个年度，不足 {QUALITY_WINDOW_YEARS} 年。")
    elif any(b["year"] - a["year"] != 1 for a, b in zip(recent, recent[1:])):
        gaps.append("最近年度不连续，不能把缺失年份当作零。")

    if not gaps:
        ni_vals = [_num(r.get("net_income")) for r in recent]
        deduct_vals = [_num(r.get("deduct_net_income")) for r in recent]
        ocf_vals = [_num(r.get("ocf")) for r in recent]
        capex_vals = [_num(r.get("capex")) for r in recent]
        if any(v is None for v in ni_vals):
            gaps.append("净利润序列不完整。")
        if any(v is None for v in ocf_vals):
            gaps.append("经营现金流序列不完整。")
        if any(v is None for v in capex_vals):
            gaps.append("资本开支序列不完整。")
        if all(v is not None for v in deduct_vals):
            metrics["deduct_net_income_basis"] = "reported_deduct_net_income"
        elif all(v is not None for v in ni_vals):
            metrics["deduct_net_income_basis"] = "reported_net_income_proxy"
            deduct_vals = ni_vals
        else:
            gaps.append("扣非净利润不可得，且无净利润代理可显式标注。")

        if not any("净利润序列" in gap or "扣非净利润" in gap for gap in gaps):
            metrics["cumulative_net_income"] = round(sum(ni_vals), 2)
            metrics["cumulative_deduct_net_income"] = round(sum(deduct_vals), 2)
            if sum(deduct_vals) < 0:
                reasons.append({"code": "CUMULATIVE_DEDUCT_LOSS", "category": "survival_loss",
                                "detail": f"近三年扣非累计 {sum(deduct_vals):,.2f} 元为负。",
                                "value": round(sum(deduct_vals), 2)})

        if not any("现金流序列" in gap or "资本开支序列" in gap for gap in gaps):
            ocf_sum, fcf_sum = sum(ocf_vals), sum(v - c for v, c in zip(ocf_vals, capex_vals))
            metrics["cumulative_ocf"] = round(ocf_sum, 2)
            metrics["cumulative_fcf"] = round(fcf_sum, 2)
            if all(v is not None for v in ni_vals) and sum(ni_vals) > 0:
                ratio = ocf_sum / sum(ni_vals)
                metrics["ocf_to_net_income"] = _round(ratio)
                if ratio >= MIN_OCF_TO_NET_INCOME:
                    metrics["cash_conversion_basis"] = "raw_ocf"
                    if method == QUALITY_METHOD_V2:
                        metrics["growth_wc_status"] = "NOT_NEEDED"
                else:
                    if method == QUALITY_METHOD_V2:
                        gwc = _evaluate_growth_wc(recent, ocf_sum, sum(ni_vals), fcf_sum)
                        metrics.update(gwc)
                        if gwc["growth_wc_eligible"]:
                            metrics["cash_conversion_basis"] = "growth_wc_adjusted"
                            flags.append("GROWTH_WORKING_CAPITAL")
                        else:
                            metrics["cash_conversion_basis"] = "failed"
                            reasons.append({"code": "LOW_CASH_CONVERSION", "category": "cash_quality",
                                            "detail": (f"累计经营现金流 / 净利润 = {ratio:.1%}（低于 70%），"
                                                       f"且不符合成长性营运资金例外（{gwc['growth_wc_status']}）。"),
                                            "value": _round(ratio), "threshold": MIN_OCF_TO_NET_INCOME})
                    else:
                        metrics["cash_conversion_basis"] = "failed"
                        reasons.append({"code": "LOW_CASH_CONVERSION", "category": "cash_quality",
                                        "detail": f"累计经营现金流 / 净利润 = {ratio:.1%}，低于 70%。",
                                        "value": _round(ratio), "threshold": MIN_OCF_TO_NET_INCOME})
            if fcf_sum <= 0:
                reasons.append({"code": "NON_POSITIVE_CUMULATIVE_FCF", "category": "cash_quality",
                                "detail": f"近三年累计自由现金流 {fcf_sum:,.2f} 元 ≤ 0。",
                                "value": round(fcf_sum, 2), "threshold": 0})

        by_year = {r["year"]: r for r in rows}
        roic_vals = [_annual_roic(r, by_year.get(r["year"] - 1)) for r in recent]
        roe_vals = [_num(r.get("roe")) for r in recent]
        if all(v is not None for v in roic_vals):
            metrics["return_metric"] = "ROIC"
            metrics["average_roic"] = _round(sum(roic_vals) / len(roic_vals))
            metrics["average_returns"] = metrics["average_roic"]
        elif all(v is not None for v in roe_vals):
            metrics["return_metric"] = "ROE"
            metrics["average_roe"] = _round(sum(roe_vals) / len(roe_vals))
            metrics["average_returns"] = metrics["average_roe"]
        else:
            gaps.append("近三年 ROIC 与 ROE 均不完整。")
        if metrics["average_returns"] is not None and metrics["average_returns"] < MIN_AVERAGE_RETURNS:
            reasons.append({"code": "LOW_AVERAGE_RETURNS", "category": "returns",
                            "detail": f"近三年平均 {metrics['return_metric']} = {metrics['average_returns']:.1%}，低于 8%。",
                            "value": metrics["average_returns"], "threshold": MIN_AVERAGE_RETURNS})

    status = "FAIL" if reasons else ("INSUFFICIENT_DATA" if gaps else "PASS")
    if status == "PASS":
        if "GROWTH_WORKING_CAPITAL" in flags:
            summary = "通过商业质量闸门（成长性营运资金）：高营收增速同步扩表且比例稳定，自由现金流与平均回报达标。"
        else:
            summary = "通过商业质量闸门：现金转化、累计自由现金流与平均回报均达到阈值。"
    elif status == "FAIL":
        summary = "极速跳过：" + "；".join(item["detail"] for item in reasons)
    else:
        summary = "质量证据不足，不进入精细估值：" + "；".join(gaps)
    return {
        "method": method,
        "status": status,
        "passed": status == "PASS",
        "skipped": status == "FAIL",
        "flags": flags,
        "window_years": QUALITY_WINDOW_YEARS,
        "periods": periods,
        "metrics": metrics,
        "reasons": reasons,
        "gaps": gaps,
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# 2. 经营动力学一阶导数（变好 / 走平 / 变差）
# ---------------------------------------------------------------------------
_REQUIRED_TREND_FIELDS = ("revenue", "ocf", "capex")


def _period_ready(period: Mapping[str, Any] | None) -> bool:
    if not period:
        return False
    for key in _REQUIRED_TREND_FIELDS:
        if _num(period.get(key)) is None:
            return False
    return (_num(period.get("revenue")) or 0) > 0


def analyze_trend(current: Mapping[str, Any] | None,
                  previous: Mapping[str, Any] | None,
                  discount_rate: float = DEFAULT_DISCOUNT_RATE) -> dict:
    """计算经营趋势一阶导数。

    ``current`` / ``previous`` 是两年（相邻财年）的标准化记录，至少包含
    ``revenue`` / ``ocf`` / ``capex``；可选 ``ebit`` / ``tax_rate`` /
    ``working_capital`` / ``invested_capital`` / ``period``。
    """
    base = {
        "method": TREND_METHOD,
        "current_period": (current or {}).get("period"),
        "previous_period": (previous or {}).get("period"),
        "ocf_capex_gap": None,
        "working_capital_to_revenue": None,
        "incremental_roic": None,
        "flags": {},
        "negative_flags": [],
        "score": 0,
        "summary": "",
    }

    if not (_period_ready(current) and _period_ready(previous)):
        base["marginal_trend"] = "INSUFFICIENT_DATA"
        base["summary"] = "缺少年度 OCF / CapEx / 营业收入中的一项或两年数据不齐，无法计算一阶导数。"
        return base

    rev_c, rev_p = _num(current["revenue"]), _num(previous["revenue"])
    ocf_c, ocf_p = _num(current["ocf"]), _num(previous["ocf"])
    capex_c, capex_p = _num(current["capex"]), _num(previous["capex"])
    assert rev_c and rev_p and ocf_c is not None and ocf_p is not None
    assert capex_c is not None and capex_p is not None

    gap_c = ocf_c - capex_c
    gap_p = ocf_p - capex_p
    gap_delta = gap_c - gap_p
    gap_delta_pct = gap_delta / rev_c

    flags: dict[str, bool] = {}
    flags["gap_improving"] = gap_delta_pct >= GAP_MATERIALITY
    flags["gap_worsening"] = gap_delta_pct <= -GAP_MATERIALITY
    flags["fcf_turned_negative"] = (gap_c < 0) and (gap_p >= 0)

    wc_ratio_c = wc_ratio_p = wc_delta = None
    wc_c, wc_p = _num(current.get("working_capital")), _num(previous.get("working_capital"))
    if wc_c is not None and wc_p is not None:
        wc_ratio_c = wc_c / rev_c
        wc_ratio_p = wc_p / rev_p
        wc_delta = wc_ratio_c - wc_ratio_p
        flags["wc_deteriorating"] = wc_delta >= WC_MATERIALITY
        flags["wc_improving"] = wc_delta <= -WC_MATERIALITY
    else:
        flags["wc_deteriorating"] = False
        flags["wc_improving"] = False

    ebit_c, ebit_p = _num(current.get("ebit")), _num(previous.get("ebit"))
    tax_rate = _num(current.get("tax_rate"))
    ic_c, ic_p = _num(current.get("invested_capital")), _num(previous.get("invested_capital"))
    inc_roic = None
    if (ebit_c is not None and ebit_p is not None and tax_rate is not None
            and ic_c is not None and ic_p is not None and (ic_c - ic_p) > 0):
        inc_roic = (ebit_c - ebit_p) * (1.0 - tax_rate) / (ic_c - ic_p)
    flags["roic_weak"] = inc_roic is not None and inc_roic < discount_rate
    flags["roic_strong"] = inc_roic is not None and inc_roic >= discount_rate

    negative_flags = [name for name in
                      ("gap_worsening", "fcf_turned_negative", "wc_deteriorating", "roic_weak")
                      if flags.get(name)]
    positive_flags = [name for name in ("gap_improving", "wc_improving", "roic_strong")
                      if flags.get(name)]

    if len(negative_flags) >= 2:
        trend = "DETERIORATING"
    elif flags["gap_improving"] and not flags["wc_deteriorating"] and not flags["roic_weak"]:
        trend = "IMPROVING"
    else:
        trend = "STABLE"

    parts = [
        f"OCF−CapEx 剪刀差 {gap_c / 1e8:,.1f} 亿（去年 {gap_p / 1e8:,.1f} 亿，"
        f"变化 {gap_delta_pct * 100:+.2f}pp 收入），"
    ]
    if wc_delta is not None:
        parts.append(f"营运资本占收入 {wc_ratio_c * 100:.1f}%（{wc_delta * 100:+.2f}pp），")
    if inc_roic is not None:
        parts.append(f"增量 ROIC {inc_roic * 100:.1f}%（折现率 {discount_rate * 100:.1f}%），")
    parts.append(f"判定 {trend}。")
    summary = "".join(parts)

    return {
        "marginal_trend": trend,
        "method": TREND_METHOD,
        "current_period": current.get("period"),
        "previous_period": previous.get("period"),
        "ocf_capex_gap": {
            "current": _round(gap_c, 2),
            "previous": _round(gap_p, 2),
            "delta": _round(gap_delta, 2),
            "delta_pct_of_revenue": _round(gap_delta_pct),
        },
        "working_capital_to_revenue": (
            None if wc_delta is None else {
                "current": _round(wc_ratio_c),
                "previous": _round(wc_ratio_p),
                "delta": _round(wc_delta),
            }
        ),
        "incremental_roic": _round(inc_roic),
        "flags": flags,
        "negative_flags": negative_flags,
        "positive_flags": positive_flags,
        "score": len(positive_flags) - len(negative_flags),
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# 3. 估值总装：把 assumptions 变成公司 JSON 里的估值字段
# ---------------------------------------------------------------------------
def value_company(
    *,
    owner_earnings: float | None = None,
    ebit: float | None = None,
    tax_rate: float | None = None,
    da: float | None = None,
    maintenance_capex: float | None = None,
    net_cash: float = 0.0,
    market_cap: float | None = None,
    price: float | None = None,
    total_shares: float | None = None,
    total_shares_reason: str | None = None,
    discount_rate: float = DEFAULT_DISCOUNT_RATE,
    base_growth_rate: float = DEFAULT_BASE_GROWTH,
    is_financial_or_reit: bool = False,
    currency: str | None = None,
    financial_currency: str | None = None,
    fx_rate: float | None = None,
    fx_date: str | None = None,
    fx_source: str | None = None,
    period: str | None = None,
    extra_inputs: Mapping[str, Any] | None = None,
) -> dict:
    """返回公司 JSON 需要的估值字段（discount_rate / conservative_dcf / base_dcf /
    margin_of_safety / valuation_status / valuation_reason / valuation_inputs）。

    口径约定
    --------
    * 估值先在公司财报币种（financial_currency）下计算，再乘以 ``fx_rate``
      （1 单位财报币种 = fx_rate 单位交易币种）换算到交易币种（currency），
      与统一总股本口径市值（price × total_shares）或显式传入的 market_cap 同币种后才能算安全边际。
    * 当显式传入 ``price`` 时，必须有可靠的 ``total_shares``（发行主体总股本）；若缺失则返回
      ``INSUFFICIENT_DATA / missing_total_shares``，绝不回退到本地单地市值。
    * 银行 / 保险 / 券商 / 地产 / REIT → VALUATION_NOT_APPLICABLE，不输出折现数字。
    """
    inputs: dict[str, Any] = {"formula": FORMULA_VERSION, "method": "n_a"}
    if extra_inputs:
        inputs.update(extra_inputs)

    empty = {
        "discount_rate": None,
        "conservative_dcf": None,
        "base_dcf": None,
        "margin_of_safety": None,
        "intrinsic_value_per_share": None,
        "valuation_market_cap": None,
    }

    if is_financial_or_reit:
        inputs.update({"method": "n_a", "reason": "financial_or_reit"})
        return {**empty, "valuation_status": "VALUATION_NOT_APPLICABLE",
                "valuation_reason": "financial_or_reit", "valuation_inputs": inputs}

    currency = currency or financial_currency or "CNY"
    financial_currency = financial_currency or currency
    r = _num(discount_rate)
    g = _num(base_growth_rate)
    if r is None or g is None:
        raise ValueError("discount_rate / base_growth_rate 必须是数值")

    # --- 1) 所有者收益 -----------------------------------------------------
    oe = _num(owner_earnings)
    if oe is not None:
        method = "ocf_minus_capex"
        inputs.update({
            "method": method,
            "owner_earnings": oe,
            "owner_earnings_currency": financial_currency,
        })
    else:
        ebit_n, tax_n = _num(ebit), _num(tax_rate)
        if ebit_n is None or tax_n is None:
            inputs.update({"method": "epv_ebit", "reason": "missing_owner_earnings_inputs"})
            return {**empty, "discount_rate": r, "valuation_status": "INSUFFICIENT_DATA",
                    "valuation_reason": "missing_financials", "valuation_inputs": inputs}
        oe = owner_earnings_epv(ebit_n, tax_n, da or 0.0, maintenance_capex or 0.0)
        method = "epv_ebit"
        inputs.update({
            "method": method,
            "owner_earnings": oe,
            "owner_earnings_currency": financial_currency,
            "ebit": ebit_n,
            "tax_rate": tax_n,
            "da": da,
            "maintenance_capex": maintenance_capex,
        })

    inputs.update({
        "net_cash": _num(net_cash) or 0.0,
        "discount_rate": r,
        "base_growth_rate": g,
        "currency": currency,
        "financial_currency": financial_currency,
        "period": period,
    })

    # --- 2) 零增长 EPV 与基准 DCF（财报币种） ------------------------------
    if oe <= 0:
        inputs["reason"] = "non_positive_owner_earnings"
        return {**empty, "discount_rate": r, "valuation_status": "INSUFFICIENT_DATA",
                "valuation_reason": "non_positive_owner_earnings", "valuation_inputs": inputs}

    nc = _num(net_cash) or 0.0
    cons_fin = conservative_dcf(oe, r, nc)
    base_fin = base_dcf(oe, r, g, nc)

    # --- 3) 币种换算 --------------------------------------------------------
    if financial_currency != currency:
        fx = _num(fx_rate)
        if fx is None or fx <= 0:
            inputs["reason"] = "fx_unavailable"
            inputs.update({"conservative_dcf_financial_currency": cons_fin})
            return {**empty, "discount_rate": r, "conservative_dcf": None, "base_dcf": None,
                    "valuation_status": "INSUFFICIENT_DATA",
                    "valuation_reason": "fx_unavailable", "valuation_inputs": inputs}
        inputs.update({"fx_rate": fx, "fx_date": fx_date, "fx_source": fx_source})
        cons = cons_fin * fx
        base = base_fin * fx
    else:
        cons, base = cons_fin, base_fin

    # --- 4) 安全边际（优先按 price × 发行主体总股本；禁止单地股本幻觉） ------
    px = _num(price)
    shares = _num(total_shares)
    iv_per_share = (cons / shares) if (shares is not None and shares > 0) else None
    if px is not None:
        inputs["price"] = px
        inputs["total_shares"] = shares
        if px <= 0:
            val_mc = None
            mos = None
            status, reason = "INSUFFICIENT_DATA", "missing_market_cap"
        elif shares is None or shares <= 0:
            val_mc = None
            mos = None
            status, reason = "INSUFFICIENT_DATA", (total_shares_reason or "missing_total_shares")
        else:
            val_mc = px * shares
            mos = margin_of_safety(val_mc, cons)
            if mos is None:
                status, reason = "INSUFFICIENT_DATA", "non_positive_conservative_dcf"
            else:
                status, reason = "OK", None
    else:
        val_mc = _num(market_cap)
        mos = margin_of_safety(val_mc, cons)
        if val_mc is None or val_mc <= 0:
            status, reason = "INSUFFICIENT_DATA", "missing_market_cap"
        elif mos is None:
            status, reason = "INSUFFICIENT_DATA", "non_positive_conservative_dcf"
        else:
            status, reason = "OK", None

    inputs["market_cap"] = val_mc
    return {
        "discount_rate": r,
        "conservative_dcf": _round(cons, 2),
        "base_dcf": _round(base, 2),
        "margin_of_safety": _round(mos),
        "intrinsic_value_per_share": _round(iv_per_share, 4),
        "valuation_market_cap": _round(val_mc, 2),
        "valuation_status": status,
        "valuation_reason": reason,
        "valuation_inputs": inputs,
    }


# ---------------------------------------------------------------------------
# 4. CLI：JSON 进，JSON 出
# ---------------------------------------------------------------------------
def run_assumptions(payload: Mapping[str, Any]) -> dict:
    """执行一份 assumptions JSON，返回 CLI 输出结构。"""
    valuation = value_company(
        owner_earnings=payload.get("owner_earnings"),
        ebit=payload.get("ebit"),
        tax_rate=payload.get("tax_rate"),
        da=payload.get("da"),
        maintenance_capex=payload.get("maintenance_capex"),
        net_cash=payload.get("net_cash", 0.0),
        market_cap=payload.get("market_cap"),
        discount_rate=payload.get("discount_rate", DEFAULT_DISCOUNT_RATE),
        base_growth_rate=payload.get("base_growth_rate", DEFAULT_BASE_GROWTH),
        is_financial_or_reit=bool(payload.get("is_financial_or_reit", False)),
        currency=payload.get("currency"),
        financial_currency=payload.get("financial_currency"),
        fx_rate=payload.get("fx_rate"),
        fx_date=payload.get("fx_date"),
        fx_source=payload.get("fx_source"),
        period=payload.get("period"),
        extra_inputs=payload.get("extra_inputs"),
    )
    out: dict[str, Any] = {
        "formula": FORMULA_VERSION,
        "ticker": payload.get("ticker"),
        "valuation": valuation,
    }
    trend_spec = payload.get("trend")
    if isinstance(trend_spec, Mapping):
        trend = analyze_trend(
            trend_spec.get("current"), trend_spec.get("previous"),
            discount_rate=valuation["discount_rate"] or DEFAULT_DISCOUNT_RATE,
        )
        out["trend"] = trend
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m engine.math_dcf",
        description="QuantBee 确定性估值 / 趋势计算（JSON 进、JSON 出）",
    )
    parser.add_argument("--input", "-i", type=Path, help="assumptions JSON 文件路径；省略则从 stdin 读")
    parser.add_argument("--output", "-o", type=Path, help="输出 JSON 路径；省略则打印到 stdout")
    args = parser.parse_args(argv)

    if args.input:
        payload = json.loads(args.input.read_text(encoding="utf-8"))
    else:
        payload = json.loads(sys.stdin.read())

    result = run_assumptions(payload)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
