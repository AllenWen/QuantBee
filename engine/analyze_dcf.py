"""批量确定性 10 年 DCF 分析器（只针对通过质量闸门与明细校验的标的）。

规则与口径
----------
1. 跳过明细不达标的标的：``quality_gate.status != "PASS"``、``screen.status != "OK"``
   （如 ``WORKING_CAPITAL_DISTORTED``、``non_positive_owner_earnings``、``ambiguous_total_shares``、
   ``fx_unavailable``），以及最新财年营收或净利润非正的公司。
2. 全部估值计算调用 ``engine.math_dcf.value_build_company``（``qb-build-v1``），禁止手写估值数字：
   * 机会成本折现率：中国 10 年期国债收益率 ``0.015033``（1.5033%，CFETS 2026-12-18），
     同时输出 ``5.0%`` 与 ``9.0%`` 两档折现率敏感性对照；
   * 10 年保守收入/利润/FCF 推演由近三年财报（FY2023–FY2025）确定性推导；
   * 终局价值按第 10 年净利润 × 终局市盈率（默认 ``10.0x PE``）计算并折现至当前，加上净现金。
3. 本模块只读 ``data/``（不改任何输入层或发布层文件），并将分析成果写入 ``analysis/`` 目录。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping

from . import math_dcf

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
ANALYSIS_DIR = ROOT / "analysis"

CHINA_10Y_CGB_YIELD = 0.015033  # 2026-12-18 CFETS 中国10年期国债收益率 (1.5033%)
CHINA_10Y_CGB_DATE = "2026-12-18"
CHINA_10Y_CGB_SOURCE = "CFETS/中国货币网 (https://www.chinamoney.com.cn/chinese/sddsintigy/)"
DEFAULT_TERMINAL_PE = 10.0
SENSITIVITY_RATES = (0.05, 0.09)


def build_conservative_10y_assumptions(
    rows: list[Mapping[str, Any]],
    *,
    discount_rate: float = CHINA_10Y_CGB_YIELD,
    terminal_pe: float = DEFAULT_TERMINAL_PE,
) -> tuple[dict[str, Any] | None, str | None]:
    """由近三年连续财报确定性生成 qb-build-v1 保守 10 年假设。"""
    ordered = sorted(rows, key=lambda r: r["year"])
    if len(ordered) < 3:
        return None, "insufficient_history"
    r0, r1, r2 = ordered[-3], ordered[-2], ordered[-1]
    rev0, rev2 = math_dcf._num(r0.get("revenue")), math_dcf._num(r2.get("revenue"))
    ni2 = math_dcf._num(r2.get("net_income"))
    if rev0 is None or rev2 is None or rev0 <= 0 or rev2 <= 0 or ni2 is None or ni2 <= 0:
        return None, "non_positive_rev_or_ni_latest"

    cagr_2y = (rev2 / rev0) ** 0.5 - 1.0
    g1_3 = min(max(cagr_2y * 0.70, 0.0), 0.12)
    g4_7 = min(max(cagr_2y * 0.40, 0.0), 0.06)
    g8_10 = 0.03 if g1_3 > 0.03 else g1_3
    growth_rates = [round(g1_3, 6)] * 3 + [round(g4_7, 6)] * 4 + [round(g8_10, 6)] * 3

    margins = []
    for row in (r0, r1, r2):
        rv, ni = math_dcf._num(row.get("revenue")), math_dcf._num(row.get("net_income"))
        if rv and rv > 0 and ni is not None:
            margins.append(ni / rv)
    if not margins:
        return None, "missing_margin"
    margin_latest = ni2 / rev2
    conservative_margin = min(margin_latest, sum(margins) / len(margins))
    if conservative_margin <= 0:
        return None, "non_positive_margin"

    nis = [math_dcf._num(r.get("net_income")) for r in (r0, r1, r2)]
    ocfs = [math_dcf._num(r.get("ocf")) for r in (r0, r1, r2)]
    capexs = [math_dcf._num(r.get("capex")) for r in (r0, r1, r2)]
    if any(v is None for v in (*nis, *ocfs, *capexs)):
        return None, "missing_cashflow_history"
    sum_ni = sum(nis)  # type: ignore[arg-type]
    sum_fcf = sum(o - c for o, c in zip(ocfs, capexs))  # type: ignore[operator]
    fcf_conv = min(max(sum_fcf / sum_ni, 0.50), 1.00) if sum_ni > 0 else 0.70
    net_cash = math_dcf._num(r2.get("net_cash")) or 0.0

    return {
        "formula": math_dcf.BUILD_FORMULA_VERSION,
        "base_year": int(r2["year"]),
        "horizon_years": 10,
        "discount_rate": discount_rate,
        "net_cash_policy": "REPORTED",
        "net_cash": net_cash,
        "segments": [{
            "name": "主营合并保守推演",
            "mode": "revenue_growth",
            "base_revenue": rev2,
            "growth_rates": growth_rates,
            "net_margin": round(conservative_margin, 6),
            "fcf_conversion": round(fcf_conv, 6),
        }],
        "terminal": {
            "method": "terminal_multiple",
            "metric": "net_profit",
            "multiple": terminal_pe,
        },
        "derived_metrics": {
            "hist_2y_rev_cagr": round(cagr_2y, 6),
            "g_y1_3": round(g1_3, 6),
            "g_y4_7": round(g4_7, 6),
            "g_y8_10": round(g8_10, 6),
            "conservative_net_margin": round(conservative_margin, 6),
            "fcf_conversion": round(fcf_conv, 6),
        },
    }, None


def run_batch_analysis(
    data_dir: Path = DATA_DIR,
    *,
    discount_rate: float = CHINA_10Y_CGB_YIELD,
    terminal_pe: float = DEFAULT_TERMINAL_PE,
) -> dict[str, Any]:
    """对 data_dir 中所有质量与明细均通过的发行主体执行 10 年 qb-build-v1 DCF 分析。"""
    index = json.loads((data_dir / "index.json").read_text(encoding="utf-8"))
    total_issuers = len(index["companies"])
    total_securities = sum(len(c["securities"]) for c in index["companies"])

    skipped_counts: dict[str, int] = {
        "quality_gate_failed": 0,
        "quality_gate_insufficient_data": 0,
        "WORKING_CAPITAL_DISTORTED": 0,
        "non_positive_owner_earnings": 0,
        "ambiguous_total_shares": 0,
        "missing_total_shares": 0,
        "fx_unavailable": 0,
        "missing_market_cap": 0,
        "non_positive_rev_or_ni_latest": 0,
        "non_positive_margin": 0,
        "other": 0,
    }
    skipped_samples: list[dict[str, Any]] = []
    analyzed_rows: list[dict[str, Any]] = []
    analyzed_issuers: set[str] = set()

    for company in index["companies"]:
        cid = company["issuer_id"]
        q_status = company["quality_gate"]["status"]
        if q_status == "FAIL":
            skipped_counts["quality_gate_failed"] += 1
            continue
        if q_status != "PASS":
            skipped_counts["quality_gate_insufficient_data"] += 1
            continue

        pub_path = data_dir / "public" / "companies" / f"{cid}.json"
        fin_path = data_dir / "financials" / f"{cid}.json"
        pub_doc = json.loads(pub_path.read_text(encoding="utf-8"))
        fin_doc = json.loads(fin_path.read_text(encoding="utf-8"))

        ok_vals = [v for v in pub_doc["valuations"] if v["screen"]["status"] == "OK"]
        if not ok_vals:
            reason = pub_doc["valuations"][0]["screen"].get("reason") or "other"
            key = reason if reason in skipped_counts else "other"
            skipped_counts[key] += 1
            if reason == "WORKING_CAPITAL_DISTORTED":
                skipped_samples.append({
                    "issuer_id": cid,
                    "name": company["name"],
                    "reason": reason,
                    "raw_owner_earnings": pub_doc["valuations"][0]["screen"].get("raw_owner_earnings"),
                    "normalized_owner_earnings": pub_doc["valuations"][0]["screen"].get("normalized_owner_earnings"),
                    "wc_delta": pub_doc["valuations"][0]["screen"].get("wc_delta"),
                })
            continue

        base_assumptions, err = build_conservative_10y_assumptions(
            fin_doc["financials"], discount_rate=discount_rate, terminal_pe=terminal_pe,
        )
        if base_assumptions is None:
            key = err if err in skipped_counts else "other"
            skipped_counts[key] += 1
            skipped_samples.append({"issuer_id": cid, "name": company["name"], "reason": err})
            continue

        derived = base_assumptions.pop("derived_metrics")
        for val in ok_vals:
            fx_rate = (val.get("fx") or {}).get("fx_rate")
            payload = {
                **base_assumptions,
                "ticker": val["ticker"],
                "financial_currency": fin_doc["currency"],
                "currency": val["currency"],
                "fx_rate": fx_rate,
                "total_shares": val["screen"]["total_shares"],
                "price": val["price"],
            }
            res = math_dcf.value_build_company(payload)
            if res["valuation_status"] != "OK":
                rs = res.get("valuation_reason") or "other"
                key = rs if rs in skipped_counts else "other"
                skipped_counts[key] += 1
                continue

            sens: dict[str, dict[str, Any]] = {}
            for r_alt in SENSITIVITY_RATES:
                alt = math_dcf.value_build_company({**payload, "discount_rate": r_alt})
                sens[f"{r_alt:.2%}"] = {
                    "intrinsic_value_per_share": alt["intrinsic_value_per_share"],
                    "margin_of_safety": alt["margin_of_safety"],
                }

            analyzed_issuers.add(cid)
            analyzed_rows.append({
                "issuer_id": cid,
                "name": company["name"],
                "sector": company["sector"],
                "ticker": val["ticker"],
                "market": val["market"],
                "track": company["track"],
                "marginal_trend": company["marginal_trend"],
                "quality_flags": company["quality_gate"].get("flags") or [],
                "currency": val["currency"],
                "financial_currency": fin_doc["currency"],
                "price": val["price"],
                "total_shares": val["screen"]["total_shares"],
                "valuation_market_cap": res["valuation_market_cap"],
                "intrinsic_value_per_share": res["intrinsic_value_per_share"],
                "margin_of_safety": res["margin_of_safety"],
                "conservative_dcf": res["conservative_dcf"],
                "pv_cash_flows_fin": res["pv_cash_flows_financial_currency"],
                "pv_terminal_value_fin": res["pv_terminal_value_financial_currency"],
                "terminal_value_fin": res["terminal_value_financial_currency"],
                "net_cash_fin": res["net_cash"],
                "year_10_revenue_fin": res["yearly_schedule"][-1]["revenue"],
                "year_10_net_profit_fin": res["yearly_schedule"][-1]["net_profit"],
                "screen_zero_growth_mos": val["screen"]["margin_of_safety"],
                "assumptions": derived,
                "sensitivity": sens,
            })

    analyzed_rows.sort(
        key=lambda r: (r["margin_of_safety"] is None, -(r["margin_of_safety"] or -999.0), r["ticker"])
    )
    return {
        "schema_version": "1.0",
        "as_of": index.get("as_of"),
        "methodology": {
            "formula": math_dcf.BUILD_FORMULA_VERSION,
            "quality_gate": math_dcf.QUALITY_METHOD,
            "horizon_years": 10,
            "discount_rate": discount_rate,
            "discount_rate_basis": f"中国10年期国债收益率 ({CHINA_10Y_CGB_DATE}, {CHINA_10Y_CGB_SOURCE})",
            "terminal_method": "terminal_multiple",
            "terminal_metric": "net_profit",
            "terminal_pe": terminal_pe,
            "sensitivity_rates": list(SENSITIVITY_RATES),
        },
        "funnel": {
            "total_issuers": total_issuers,
            "total_securities": total_securities,
            "analyzed_issuers": len(analyzed_issuers),
            "analyzed_securities": len(analyzed_rows),
            "skipped_issuers_or_securities": skipped_counts,
        },
        "skipped_distortion_samples": skipped_samples,
        "results": analyzed_rows,
    }


def _fmt_yi(val: float | None, ccy: str = "") -> str:
    if val is None:
        return "—"
    return f"{val / 1e8:,.2f}亿{ccy}"


def render_markdown_summary(report: Mapping[str, Any]) -> str:
    m = report["methodology"]
    f = report["funnel"]
    rows: list[dict[str, Any]] = report["results"]
    sk = f["skipped_issuers_or_securities"]

    non_det = [r for r in rows if r["marginal_trend"] != "DETERIORATING"]
    gwc_rows = [r for r in rows if "GROWTH_WORKING_CAPITAL" in r["quality_flags"]]
    stone_rows = [r for r in non_det if r["track"] == "STONE"]
    by_issuer: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_issuer.setdefault(r["issuer_id"], []).append(r)
    ah_rows = [rs for rs in by_issuer.values() if len(rs) > 1]

    lines = [
        "# QuantBee 全市场合格标的 10 年 DCF 分析报告（qb-build-v1）",
        "",
        f"- **数据基准日**：`{report['as_of']}`",
        f"- **估值公式**：`{m['formula']}`（10 年期盈利与自由现金流推演 + 第 10 年净利润 × {m['terminal_pe']:.0f}x 终局 PE 折现 + 净现金）",
        f"- **机会成本（折现率 r）**：`{m['discount_rate']:.4%}`（{m['discount_rate_basis']}），并附 `5.00%` / `9.00%` 敏感性对照",
        "- **筛选铁律**：跳过所有未通过 `qb-quality-gate-v2`、触发 `WORKING_CAPITAL_DISTORTED` 畸变防护、当年所有者收益或净利润非正、以及总股本存在冲突的标的。",
        "",
        "## 一、筛选漏斗（只分析明细过关的公司）",
        "",
        f"- 全市场覆盖：`{f['total_issuers']}` 家发行主体 / `{f['total_securities']}` 只证券",
        f"- **进入 10 年 DCF 精细测算**：**`{f['analyzed_issuers']}` 家发行主体 / `{f['analyzed_securities']}` 只证券**",
        f"- 跳过明细不达标公司：",
        f"  - 未通过质量闸门（`FAIL`）：`{sk['quality_gate_failed']}` 家",
        f"  - 质量证据不足（`INSUFFICIENT_DATA`，如港股缺失完整 CapEx）：`{sk['quality_gate_insufficient_data']}` 家",
        f"  - 通过质量闸门但最新财年所有者收益非正：`{sk['non_positive_owner_earnings']}` 家",
        f"  - 营运资金剧烈畸变拦截（`WORKING_CAPITAL_DISTORTED`，如赛力斯）：`{sk['WORKING_CAPITAL_DISTORTED']}` 家",
        f"  - 总股本冲突 / 缺汇率 / 最新年亏损：`{sk['ambiguous_total_shares'] + sk['fx_unavailable'] + sk['non_positive_rev_or_ni_latest'] + sk['non_positive_margin']}` 家",
        "",
        "## 二、非恶化标的 Top 30（IMPROVING / STABLE，按国债折现率安全边际排序）",
        "",
        "| 代码 | 名称 | 趋势 | 赛道 | 现价 | 1.5033%国债折现每股价值 | 国债折现安全边际 | 5%折现安全边际 | 9%折现安全边际 | 10年后净利 | 终局PE价值(未折现) |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in non_det[:30]:
        s5 = r["sensitivity"].get("5.00%", {}).get("margin_of_safety")
        s9 = r["sensitivity"].get("9.00%", {}).get("margin_of_safety")
        lines.append(
            f"| {r['ticker']} | {r['name']} | {r['marginal_trend']} | {r['track']} | "
            f"{r['price']:.2f} {r['currency']} | {r['intrinsic_value_per_share']:.2f} {r['currency']} | "
            f"{r['margin_of_safety']*100:+.2f}% | "
            f"{(f'{s5*100:+.2f}%' if s5 is not None else '—')} | "
            f"{(f'{s9*100:+.2f}%' if s9 is not None else '—')} | "
            f"{_fmt_yi(r['year_10_net_profit_fin'])} | {_fmt_yi(r['terminal_value_fin'])} |"
        )

    lines.extend([
        "",
        f"## 三、成长性营运资金放行名单（`GROWTH_WORKING_CAPITAL`，共 {len(gwc_rows)} 只）",
        "",
        "| 代码 | 名称 | 趋势 | 2年营收CAGR | 保守净利率 | 现价 | 国债折现每股价值 | 安全边际 | 9%折现安全边际 |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for r in gwc_rows:
        s9 = r["sensitivity"].get("9.00%", {}).get("margin_of_safety")
        lines.append(
            f"| {r['ticker']} | {r['name']} | {r['marginal_trend']} | "
            f"{r['assumptions']['hist_2y_rev_cagr']*100:+.1f}% | "
            f"{r['assumptions']['conservative_net_margin']*100:.1f}% | "
            f"{r['price']:.2f} {r['currency']} | {r['intrinsic_value_per_share']:.2f} {r['currency']} | "
            f"{r['margin_of_safety']*100:+.2f}% | "
            f"{(f'{s9*100:+.2f}%' if s9 is not None else '—')} |"
        )

    lines.extend([
        "",
        f"## 四、石头下金子（`STONE`，非恶化前 20 名，共 {len(stone_rows)} 只）",
        "",
        "| 代码 | 名称 | 行业 | 趋势 | 现价 | 国债折现每股价值 | 安全边际 | 5%折现安全边际 | 9%折现安全边际 |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for r in stone_rows[:20]:
        s5 = r["sensitivity"].get("5.00%", {}).get("margin_of_safety")
        s9 = r["sensitivity"].get("9.00%", {}).get("margin_of_safety")
        lines.append(
            f"| {r['ticker']} | {r['name']} | {r['sector']} | {r['marginal_trend']} | "
            f"{r['price']:.2f} {r['currency']} | {r['intrinsic_value_per_share']:.2f} {r['currency']} | "
            f"{r['margin_of_safety']*100:+.2f}% | "
            f"{(f'{s5*100:+.2f}%' if s5 is not None else '—')} | "
            f"{(f'{s9*100:+.2f}%' if s9 is not None else '—')} |"
        )

    lines.extend([
        "",
        f"## 五、A+H 两地上市合格标的同时估值对照（按统一全公司总股本，共 {len(ah_rows)} 家）",
        "",
        "| 公司 | A 股代码 / 现价 / 每股价值 / 折价 | H 股代码 / 现价 / 每股价值 / 折价 | 统一总股本(亿股) |",
        "| --- | --- | --- | ---: |",
    ])
    for pair in sorted(ah_rows, key=lambda rs: -max(x["margin_of_safety"] for x in rs))[:25]:
        a_row = next((x for x in pair if x["ticker"].endswith((".SH", ".SZ"))), pair[0])
        h_row = next((x for x in pair if x["ticker"].endswith(".HK")), pair[-1])
        lines.append(
            f"| {a_row['name']} | "
            f"{a_row['ticker']} · {a_row['price']:.2f} → {a_row['intrinsic_value_per_share']:.2f} CNY ({a_row['margin_of_safety']*100:+.1f}%) | "
            f"{h_row['ticker']} · {h_row['price']:.2f} → {h_row['intrinsic_value_per_share']:.2f} HKD ({h_row['margin_of_safety']*100:+.1f}%) | "
            f"{a_row['total_shares']/1e8:.2f} |"
        )

    lines.extend([
        "",
        "> 免责声明：本分析仅为基于历史财务数据的确定性情景推演（`qb-build-v1`），不构成投资建议；"
        "折现率采用中国 10 年期国债收益率仅反映无风险机会成本基准，真实股权投资须叠加行业风险与人工一手年报核验。",
        "",
    ])
    return "\n".join(lines)


def write_analysis_outputs(
    data_dir: Path = DATA_DIR,
    out_dir: Path = ANALYSIS_DIR,
    *,
    discount_rate: float = CHINA_10Y_CGB_YIELD,
    terminal_pe: float = DEFAULT_TERMINAL_PE,
) -> tuple[Path, Path, dict[str, Any]]:
    report = run_batch_analysis(data_dir, discount_rate=discount_rate, terminal_pe=terminal_pe)
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "universe_qb_build_results.json"
    md_path = out_dir / "universe_qb_build_summary.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown_summary(report), encoding="utf-8")
    return json_path, md_path, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m engine.analyze_dcf",
        description="对质量与明细均通过的全市场标的执行 10 年 qb-build-v1 DCF（机会成本=中国国债，终值=PE折现）",
    )
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--out-dir", type=Path, default=ANALYSIS_DIR)
    parser.add_argument("--discount-rate", type=float, default=CHINA_10Y_CGB_YIELD)
    parser.add_argument("--terminal-pe", type=float, default=DEFAULT_TERMINAL_PE)
    args = parser.parse_args(argv)

    json_path, md_path, report = write_analysis_outputs(
        args.data_dir, args.out_dir,
        discount_rate=args.discount_rate, terminal_pe=args.terminal_pe,
    )
    f = report["funnel"]
    print(f"✓ 分析完成：{f['analyzed_issuers']} 家发行主体 / {f['analyzed_securities']} 只证券"
          f"（全市场 {f['total_issuers']} 家中跳过明细不达标标的）")
    print(f"  输出：{json_path.relative_to(ROOT)} 与 {md_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
