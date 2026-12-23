"""发布程序：合并任务、研究报告、独立复核与市场快照，生成全部公开结果。

读取（只读输入层）::

    data/issuers/  data/securities/  data/financials/  data/prices/
    data/tasks/    data/reports/     data/reviews/     data/scans/
    data/identity/ data/rosters/     data/readings/    data/statements/ data/events/ data/sources/

生成（只写这些公开路径，任何 Agent 不得手工修改）::

    data/public/companies/{issuer_id}.json   发行主体完整公开档案
    data/companies/{ticker}.json             兼容的按证券轻量视图
    data/index.json                          兼容总索引（含覆盖范围与被拒清单）
    data/public/tasks.json                   公开研究任务列表
    data/public/research.json                安全边际够 / 值得跟踪（互斥）
    data/public/{graham,buffett}.json         独立因子榜（含排除明细）
    data/public/ledger.json                  原文阅读、未核实线索和真实断点
    data/public/release.json                 最后写入的发布回执，绑定整份公开快照的文件名和字节

发布规则（全部程序化，详见 README）
--------------------------------
1. 主名单仅由各证券当前有效的 v3 路线报告产生（见 boards）；旧版研究状态仅供回看。
   以下 RESEARCHED、recommendable 等字段保持原 v2 语义，不作当前准入依据。
2. 存在有效 DISPUTED 复核，或两份已复核研究的长期结论方向冲突时，双方报告都保留，
   公司标记为有争议并从主要推荐列表移除；不得平均两个估值。
3. 研究估值数字冻结自研究文件（财报币种），发布时只按当前价格与汇率重算折价；
   价格刷新不修改研究或复核文件。
4. 同一发行主体的每只上市证券分别计算价格、市值与折价；不同币种不合并、不平均。
5. generated_at 记录原始输入日期；当前名单按 UTC 核验日处理时效。同输入、同日重发逐字节一致。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from . import archive, boards, factors, math_dcf, reading, records
from .records import (
    Snapshot,
    encode,
    market_cap,
    require,
    resolve_total_shares,
    save,
    validate,
    valuation_market_cap,
)

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
DEFAULT_CURATED_PATH = ROOT / 'analysis' / 'buffett_maogugu_results.json'
CURATED_DISCLAIMER = '人工假设案例 · 未独立复核 · 不构成研究结论/投资建议'

DEEP_VALUE_THRESHOLD = 0.30
DEFAULT_DISCOUNT_RATE = math_dcf.DEFAULT_DISCOUNT_RATE
DEFAULT_BASE_GROWTH = math_dcf.DEFAULT_BASE_GROWTH

COVERAGE = ('同步子集：仅覆盖已同步财务与行情的沪深 A 股与港股通发行人，不是全市场；'
            '证据仅限法定披露、交易所文件与公司官方 IR。')

TRACK_RANK = {'GIANT': 2, 'STONE': 1, 'OTHER': 0}


# ---------------------------------------------------------------------------
# 数学初筛（无研究介入；与已复核研究估值共用 math_dcf，不另写公式）
# ---------------------------------------------------------------------------
def _sorted_years(financials_doc: dict) -> list[dict]:
    return sorted(financials_doc['financials'], key=lambda row: row['period_end'])


def skipped_screen(quality: dict) -> dict:
    """质量闸门未通过时不调用趋势或 DCF，也不输出伪精确估值数字。"""
    failed = quality['status'] == 'FAIL'
    primary = quality['reasons'][0]['code'] if failed and quality['reasons'] else 'quality_data_insufficient'
    return {'basis': 'SCREEN', 'status': 'SKIPPED_QUALITY_GATE' if failed else 'INSUFFICIENT_DATA',
            'reason': primary, 'method': 'not_evaluated', 'period': None,
            'owner_earnings': None, 'net_cash': None, 'discount_rate': None,
            'base_growth_rate': None, 'conservative_dcf': None, 'base_dcf': None,
            'margin_of_safety': None, 'quality_gate_status': quality['status'],
            'quality_summary': quality['summary']}


def not_evaluated_trend(quality: dict) -> dict:
    return {'method': math_dcf.QUALITY_METHOD, 'marginal_trend': 'NOT_EVALUATED',
            'current_period': None, 'previous_period': None, 'ocf_capex_gap': None,
            'working_capital_to_revenue': None, 'incremental_roic': None, 'flags': {},
            'negative_flags': [], 'positive_flags': [], 'score': None,
            'summary': quality['summary']}


def screen_valuation(issuer: dict, fin: dict | None, quote: dict | None, security: dict,
                     quality: dict | None = None, *,
                     total_shares: float | None = None,
                     total_shares_reason: str | None = None,
                     screen_formula: str = math_dcf.SCREEN_FORMULA_VERSION) -> dict:
    """仅对通过质量闸门者计算最新财年零增长初筛；不是研究结论。"""
    quality = quality or math_dcf.assess_business_quality(issuer, fin)
    if not quality['passed']:
        return skipped_screen(quality)
    out = {'basis': 'SCREEN', 'formula': screen_formula, 'status': None, 'reason': None,
           'method': 'ocf_minus_capex', 'period': None, 'owner_earnings': None, 'net_cash': None,
           'discount_rate': DEFAULT_DISCOUNT_RATE, 'base_growth_rate': DEFAULT_BASE_GROWTH,
           'conservative_dcf': None, 'base_dcf': None, 'margin_of_safety': None,
           'total_shares': total_shares, 'intrinsic_value_per_share': None,
           'valuation_market_cap': None, 'profit_cap_applied': False,
           'quality_gate_status': quality['status'], 'quality_summary': quality['summary']}
    currency = security['currency']
    financial_currency = fin['currency'] if fin else currency
    years = _sorted_years(fin) if fin and fin['financials'] else []
    row = years[-1] if years else None
    prev_row = years[-2] if (len(years) >= 2 and years[-1]['year'] - years[-2]['year'] == 1) else None
    if row is None or row.get('ocf') is None or row.get('capex') is None:
        out['status'], out['reason'] = 'INSUFFICIENT_DATA', 'missing_financials'
        return out
    out['period'] = f"FY{row['year']}"
    if screen_formula == math_dcf.SCREEN_FORMULA_VERSION and row.get('deduct_net_income') is not None and row['deduct_net_income'] <= 0:
        out['status'], out['reason'] = 'INSUFFICIENT_DATA', 'non_positive_deduct_net_income'
        out['net_cash'] = row.get('net_cash') or 0.0
        return out
    use_v2 = screen_formula == math_dcf.SCREEN_FORMULA_VERSION
    norm = math_dcf.normalize_owner_earnings(
        ocf=row['ocf'], capex=row['capex'], net_income=row.get('net_income'),
        deduct_net_income=row.get('deduct_net_income'),
        working_capital_current=row.get('working_capital'),
        working_capital_previous=prev_row.get('working_capital') if prev_row else None,
        strict_profit_guard=use_v2,
    )
    effective_oe = norm['profit_capped_owner_earnings'] if use_v2 else norm['normalized_owner_earnings']
    out.update(
        raw_owner_earnings=norm['raw_owner_earnings'],
        normalized_owner_earnings=norm['normalized_owner_earnings'],
        profit_capped_owner_earnings=norm['profit_capped_owner_earnings'],
        profit_anchor=norm['profit_anchor'],
        profit_cap_applied=norm['profit_cap_applied'] if use_v2 else False,
        wc_delta=norm['wc_delta'],
        normalization_basis=norm['normalization_basis'],
        wc_distortion={
            'distorted': norm['wc_distorted'],
            'reason': norm['wc_distortion_reason'],
            'ocf_to_net_income': norm['ocf_to_net_income'],
            'wc_delta_to_ocf': norm['wc_delta_to_ocf'],
            'negative_wc_float_risk': norm['negative_wc_float_risk'],
            'cashflow_profit_diverged': norm['cashflow_profit_diverged'],
        },
    )
    if norm['wc_distorted']:
        out['status'], out['reason'] = 'INSUFFICIENT_DATA', norm['wc_distortion_reason'] or 'WORKING_CAPITAL_DISTORTED'
        out['owner_earnings'] = norm['raw_owner_earnings']
        out['net_cash'] = row.get('net_cash') or 0.0
        return out

    fx = (quote or {}).get('fx')
    if financial_currency != currency and not (fx and fx.get('fx_rate')):
        out['status'], out['reason'] = 'INSUFFICIENT_DATA', 'fx_unavailable'
        out['owner_earnings'] = effective_oe
        return out
    result = math_dcf.value_company(
        owner_earnings=effective_oe,
        net_cash=row.get('net_cash') or 0.0,
        price=quote['price'] if quote else None,
        total_shares=total_shares,
        total_shares_reason=total_shares_reason,
        market_cap=market_cap(quote),
        discount_rate=DEFAULT_DISCOUNT_RATE, base_growth_rate=DEFAULT_BASE_GROWTH,
        currency=currency, financial_currency=financial_currency,
        fx_rate=(fx or {}).get('fx_rate'), fx_date=(fx or {}).get('fx_date'),
        fx_source=(fx or {}).get('fx_source'), period=out['period'])
    out.update(status=result['valuation_status'], reason=result['valuation_reason'],
               owner_earnings=result['valuation_inputs'].get('owner_earnings'),
               net_cash=result['valuation_inputs'].get('net_cash'),
               conservative_dcf=result['conservative_dcf'], base_dcf=result['base_dcf'],
               margin_of_safety=result['margin_of_safety'],
               intrinsic_value_per_share=result.get('intrinsic_value_per_share'),
               valuation_market_cap=result.get('valuation_market_cap'))
    return out


def screen_bucket(screen: dict) -> str:
    if screen['status'] == 'SKIPPED_QUALITY_GATE':
        return 'SKIPPED_QUALITY_GATE'
    if screen['status'] == 'VALUATION_NOT_APPLICABLE':
        return 'NOT_APPLICABLE'
    if screen['status'] != 'OK' or screen['margin_of_safety'] is None:
        return 'INSUFFICIENT_DATA'
    margin = screen['margin_of_safety']
    if margin >= DEEP_VALUE_THRESHOLD:
        return 'DEEP_VALUE'
    if margin > 0:
        return 'MODEST'
    return 'NOT_CHEAP'


def screening_reason(screen: dict) -> str:
    if screen['status'] == 'SKIPPED_QUALITY_GATE':
        return screen['reason'] or 'quality_gate_failed'
    if screen['status'] == 'VALUATION_NOT_APPLICABLE':
        return 'financial_or_reit'
    if screen['status'] != 'OK':
        return screen['reason'] or 'missing_financials'
    if screen['margin_of_safety'] is None:
        return 'missing_market_cap'
    if screen['margin_of_safety'] > 0:
        return 'shallow_discount'
    return 'rich_valuation'


# ---------------------------------------------------------------------------
# 已复核研究估值：数字冻结自研究文件，折价按当前价格重算
# ---------------------------------------------------------------------------
def research_valuation(report: dict, quote: dict | None, security: dict,
                       financial_currency: str, *, is_financial_or_reit: bool = False,
                       total_shares: float | None = None,
                       total_shares_reason: str | None = None) -> dict | None:
    if is_financial_or_reit:
        return {'research_id': report['research_id'], 'decision_as_of': report['decision_as_of'],
                'method': None, 'period': None, 'currency': security['currency'],
                'financial_currency': financial_currency, 'fx': None, 'owner_earnings': None,
                'conservative_dcf': None, 'base_dcf': None, 'margin_of_safety': None,
                'total_shares': total_shares, 'intrinsic_value_per_share': None,
                'valuation_market_cap': None,
                'status': 'VALUATION_NOT_APPLICABLE', 'reason': 'financial_or_reit',
                'net_cash_policy': None}
    calc = report['calculation']
    cons_fin, base_fin, oe = calc['conservative_dcf'], calc['base_dcf'], calc['owner_earnings']
    fx = (quote or {}).get('fx')
    convert = financial_currency != security['currency']
    if convert:
        rate = float(fx['fx_rate']) if fx and fx.get('fx_rate') else None
        fx_out = dict(fx) if rate else None
    else:
        rate, fx_out = 1.0, None
    reason = None
    cons_sec = base_sec = None
    val_mc = None
    iv_per_share = None
    if cons_fin is None or rate is None:
        reason = 'missing_financials' if cons_fin is None else 'fx_unavailable'
    else:
        cons_sec = round(cons_fin * rate, 2)
        base_sec = round(base_fin * rate, 2) if base_fin is not None else None
        iv_per_share = round(cons_sec / total_shares, 4) if (total_shares and total_shares > 0) else None
        if not quote or quote.get('price') is None or float(quote['price']) <= 0:
            reason = 'missing_market_cap'
        elif total_shares is None or total_shares <= 0:
            reason = total_shares_reason or 'missing_total_shares'
        else:
            val_mc = valuation_market_cap(quote, total_shares)
    margin = math_dcf.margin_of_safety(val_mc, cons_sec) if (cons_sec is not None and val_mc is not None) else None
    out = {
        'research_id': report['research_id'],
        'decision_as_of': report['decision_as_of'],
        'formula': calc.get('formula', math_dcf.FORMULA_VERSION),
        'method': report['assumptions']['method'],
        'period': f"FY{report['period_end'][:4]}",
        'currency': security['currency'],
        'financial_currency': financial_currency,
        'fx': fx_out,
        'owner_earnings': oe,
        'conservative_dcf': cons_sec,
        'base_dcf': base_sec,
        'margin_of_safety': margin,
        'total_shares': total_shares,
        'intrinsic_value_per_share': iv_per_share,
        'valuation_market_cap': val_mc,
        'status': 'OK' if margin is not None else 'INSUFFICIENT_DATA',
        'reason': reason,
        'net_cash_policy': report['assumptions']['net_cash_policy'],
    }
    if calc.get('formula') == math_dcf.BUILD_FORMULA_VERSION:
        out.update({
            'terminal_value': round(calc['terminal_value'] * rate, 2) if (calc.get('terminal_value') is not None and rate is not None) else None,
            'pv_cash_flows': round(calc['pv_cash_flows'] * rate, 2) if (calc.get('pv_cash_flows') is not None and rate is not None) else None,
            'pv_terminal_value': round(calc['pv_terminal_value'] * rate, 2) if (calc.get('pv_terminal_value') is not None and rate is not None) else None,
            'net_cash': round(calc['net_cash'] * rate, 2) if (calc.get('net_cash') is not None and rate is not None) else None,
            'yearly_schedule': calc.get('yearly_schedule', []),
        })
    return out


# ---------------------------------------------------------------------------
# 研究与复核聚合
# ---------------------------------------------------------------------------
def _order_key(report: dict) -> tuple:
    return (report['decision_as_of'], report['created_on'], report['research_id'])


def review_rows(reviews: dict, research_id: str) -> list[dict]:
    rows = [review for review in reviews.values() if review['research_id'] == research_id]
    return sorted(rows, key=lambda r: (r['reviewed_on'], r['review_id']))


def review_state(reviews: dict, report: dict) -> str:
    verdicts = [review['verdict'] for review in review_rows(reviews, report['research_id'])]
    if 'DISPUTED' in verdicts:
        return 'DISPUTED'
    if 'APPROVE' in verdicts:
        return 'APPROVED'
    if 'NEEDS_WORK' in verdicts:
        return 'NEEDS_WORK'
    return 'UNREVIEWED'


def assessment(report: dict, reviews: dict) -> dict:
    return {
        'research_id': report['research_id'],
        'task_id': report['task_id'],
        'parent_research_id': report['parent_research_id'],
        'author_agent': report['author_agent'],
        'created_on': report['created_on'],
        'decision_as_of': report['decision_as_of'],
        'research_lens': report['research_lens'],
        'question': report['question'],
        'conclusions': report['conclusions'],
        'claims': report['claims'],
        'counter_evidence': report['counter_evidence'],
        'falsification_conditions': report['falsification_conditions'],
        'knowledge_scope': report['knowledge_scope'],
        'calculation': report.get('calculation'),
        'moat_assessment': report.get('moat_assessment'),
        'valuation_range': report.get('valuation_range'),
        'evidence': report['evidence'],
        'reviews': [{'review_id': review['review_id'], 'reviewer_agent': review['reviewer_agent'],
                     'reviewed_on': review['reviewed_on'], 'verdict': review['verdict'],
                     'judgement': review['judgement'], 'unresolved': review['unresolved']}
                    for review in review_rows(reviews, report['research_id'])],
        'review_state': review_state(reviews, report),
    }


def _disputed_pairs(issuer_reports: list[dict], reviews: dict) -> list[tuple[dict, dict]]:
    pairs = []
    for report in issuer_reports:
        for review in review_rows(reviews, report['research_id']):
            if review['verdict'] == 'DISPUTED':
                pairs.append((report, review))
    return pairs


def _durability_conflict(issuer_reports: list[dict], reviews: dict) -> bool:
    approved = [r for r in issuer_reports if review_state(reviews, r) == 'APPROVED'
                and r['research_lens'] in ('DURABILITY', 'BOTH')]
    statuses = {r['conclusions'].get('DURABILITY', {}).get('status') for r in approved}
    return 'SUPPORTED' in statuses and bool(statuses & {'NOT_SUPPORTED', 'SUPERSEDED'})


def issuer_dispute(issuer_reports: list[dict], reviews: dict) -> tuple[bool, str | None]:
    """存在有效 DISPUTED 复核，或已复核研究的长期结论方向冲突 → 有争议。"""
    pairs = _disputed_pairs(issuer_reports, reviews)
    if pairs:
        report, review = pairs[0]
        note = '；'.join(item['note'] for item in review['unresolved']) or review['judgement']
        return True, f"{review['reviewer_agent']} 在复核 {report['research_id']} 时提出实质分歧：{note}"
    if _durability_conflict(issuer_reports, reviews):
        return True, '已通过复核的长期结论方向冲突（同时存在支持与不支持/已推翻），双方报告都保留。'
    return False, None


def durability_dispute(issuer_reports: list[dict], reviews: dict) -> str | None:
    for report, review in _disputed_pairs(issuer_reports, reviews):
        if report['research_lens'] in ('DURABILITY', 'BOTH'):
            note = '；'.join(item['note'] for item in review['unresolved']) or review['judgement']
            return f"{review['reviewer_agent']} 在复核 {report['research_id']} 时提出实质分歧：{note}"
    if _durability_conflict(issuer_reports, reviews):
        return '已通过复核的长期结论方向冲突（同时存在支持与不支持/已推翻），双方报告都保留。'
    return None


def latest_approved(reports: list[dict], reviews: dict, lens: str | None = None) -> dict | None:
    pool = [r for r in reports if review_state(reviews, r) == 'APPROVED'
            and (lens is None or r['research_lens'] in (lens, 'BOTH'))]
    return max(pool, key=_order_key) if pool else None


def excellence_status(issuer_reports: list[dict], issuer_tasks: list[dict], reviews: dict,
                      latest_available: str | None) -> tuple[str, dict | None, str | None]:
    """长期卓越候选状态：完全由任务、研究与复核推导，不含任何永久标签或评分。"""
    dur_reports = [r for r in issuer_reports if r['research_lens'] in ('DURABILITY', 'BOTH')]
    dur_tasks = [t for t in issuer_tasks if t['research_lens'] in ('DURABILITY', 'BOTH')]
    reason = durability_dispute(issuer_reports, reviews)
    if reason:
        return 'DISPUTED', None, reason
    current = latest_approved(dur_reports, reviews)
    if current is not None:
        status = current['conclusions'].get('DURABILITY', {}).get('status')
        if status == 'SUPPORTED':
            if latest_available and latest_available > current['decision_as_of']:
                return 'OUTDATED', current, '支持结论的判断基准日早于最新可得财年，等待覆盖新财年的研究。'
            return 'EVIDENCE_SUPPORTED', current, None
        if status in ('NOT_SUPPORTED', 'SUPERSEDED'):
            return 'FALSIFIED', current, None
        return 'INSUFFICIENT_DATA', current, None
    if dur_reports or dur_tasks:
        return 'CANDIDATE', None, None
    return 'NOT_TRACKED', None, None


# ---------------------------------------------------------------------------
# 公开视图组装
# ---------------------------------------------------------------------------
def _published_counter(report: dict | None) -> str:
    if not report:
        return ''
    if report.get('counter_evidence'):
        return report['counter_evidence']['statement']
    for claim in report.get('claims', []):
        if claim.get('stance') == 'OPPOSE':
            return claim['statement']
    return ''


def _published_thesis(report: dict | None) -> str:
    if not report:
        return ''
    conclusion = report['conclusions'].get('VALUATION') or report['conclusions'].get('DURABILITY')
    return conclusion['text'] if conclusion else ''


def _trend_period(years: list[dict], index: int) -> dict | None:
    if len(years) < 2:
        return None
    row = years[index]
    keys = ('revenue', 'ocf', 'capex', 'ebit', 'tax_rate', 'working_capital', 'invested_capital')
    return {'period': f"FY{row['year']}", **{k: row.get(k) for k in keys}}


def _load_curated_map(curated_path: Path | None) -> dict[str, dict]:
    if not curated_path or not curated_path.exists():
        return {}
    raw = json.loads(curated_path.read_text(encoding='utf-8'))
    out: dict[str, dict] = {}
    for item in raw:
        case = item.get('case') or {}
        iid = case.get('issuer_id')
        if iid:
            out[iid] = item
    return out


def _fmt_amt(value: float | None, currency: str | None) -> str:
    if value is None:
        return '—'
    unit = '元' if currency == 'CNY' else ('港元' if currency == 'HKD' else (currency or ''))
    if abs(value) >= 1e8:
        return f'{value / 1e8:,.2f} 亿{unit}'
    if abs(value) >= 1e4:
        return f'{value / 1e4:,.2f} 万{unit}'
    return f'{value:,.2f} {unit}'


def _band_per_share(band: dict | None, rate: float | None, total_shares: float | None) -> list[float] | None:
    if not band or rate is None or not total_shares or total_shares <= 0:
        return None
    lo, hi = band.get('equity_value_low'), band.get('equity_value_high')
    if lo is None or hi is None:
        return None
    return [round(lo * rate / total_shares, 2), round(hi * rate / total_shares, 2)]


def _build_moat_judgement(
    current_durability: dict | None,
    disputed: bool,
    dispute_reason: str | None,
) -> dict:
    if disputed:
        return {
            'status': 'CONTESTED',
            'moat_trend': 'UNCERTAIN',
            'research_id': current_durability['research_id'] if current_durability else None,
            'decision_as_of': current_durability['decision_as_of'] if current_durability else None,
            'summary': dispute_reason or '独立复核存在实质分歧，护城河结论待解。',
            'why_customers_pay': None,
            'mechanism_framework': None,
            'competing_explanation': None,
            'buffett_cash_test': None,
            'counter_evidence': _published_counter(current_durability) or (dispute_reason or ''),
        }
    if current_durability is None:
        return {
            'status': 'UNRESEARCHED',
            'moat_trend': None,
            'research_id': None,
            'decision_as_of': None,
            'summary': '尚未完成经独立复核的护城河深挖研究。',
            'why_customers_pay': None,
            'mechanism_framework': None,
            'competing_explanation': None,
            'buffett_cash_test': None,
            'counter_evidence': '',
        }
    ma = current_durability.get('moat_assessment')
    dur_conc = current_durability['conclusions'].get('DURABILITY') or {}
    dur_status = dur_conc.get('status')
    if ma:
        status = ma['credibility']
        trend = ma['moat_trend']
        summary = ma['summary']
    else:
        status_map = {
            'SUPPORTED': 'CREDIBLE',
            'NOT_SUPPORTED': 'WEAK',
            'SUPERSEDED': 'WEAK',
            'INSUFFICIENT_EVIDENCE': 'INSUFFICIENT_EVIDENCE',
        }
        status = status_map.get(dur_status, 'INSUFFICIENT_EVIDENCE')
        trend = 'UNCERTAIN'
        summary = dur_conc.get('text') or ''
    return {
        'status': status,
        'moat_trend': trend,
        'research_id': current_durability['research_id'],
        'decision_as_of': current_durability['decision_as_of'],
        'summary': summary,
        'why_customers_pay': ma['why_customers_pay'] if ma else None,
        'mechanism_framework': ma['mechanism_framework'] if ma else None,
        'competing_explanation': ma['competing_explanation'] if ma else None,
        'buffett_cash_test': ma['buffett_cash_test'] if ma else None,
        'counter_evidence': _published_counter(current_durability),
    }


def _build_valuation_judgement(
    valued_research: dict | None,
    moat_judgement: dict,
    valuations: list[dict],
    fin: dict | None,
    total_shares: float | None,
    total_shares_reason: str | None,
    is_financial_or_reit: bool,
) -> dict:
    fin_ccy = fin['currency'] if fin else None
    if valued_research is None or is_financial_or_reit:
        sec_rows = [
            {
                'ticker': v['ticker'],
                'exchange': v['exchange'],
                'market': v['market'],
                'currency': v['currency'],
                'price': v['price'],
                'price_date': v['price_date'],
                'total_shares': total_shares,
                'valuation_market_cap': valuation_market_cap({'price': v['price']}, total_shares) if (v['price'] and total_shares) else None,
                'fx_rate': (v['fx'] or {}).get('fx_rate'),
                'fx_date': (v['fx'] or {}).get('fx_date'),
                'weak_per_share': None,
                'normal_per_share': None,
                'strong_per_share': None,
                'implied_owner_earnings_yield': None,
                'verdict': 'UNRESEARCHED',
                'implied_expectation_note': '尚无通过独立复核的估值研究（若属金融或 REIT，不适用现金流折现）。' if is_financial_or_reit else '尚未完成经独立复核的区间估值与现价反推。',
            }
            for v in valuations
        ]
        return {
            'status': 'UNRESEARCHED',
            'research_id': valued_research['research_id'] if valued_research else None,
            'decision_as_of': valued_research['decision_as_of'] if valued_research else None,
            'period': f"FY{valued_research['period_end'][:4]}" if valued_research and valued_research.get('period_end') else None,
            'financial_currency': fin_ccy,
            'summary': '尚未完成经独立复核的估值深挖研究。',
            'error_tolerance_note': None,
            'key_drivers': [],
            'weak_case': None,
            'normal_case': None,
            'strong_case': None,
            'securities': sec_rows,
        }

    vr = valued_research.get('valuation_range')
    val_conc = valued_research['conclusions'].get('VALUATION') or {}
    period = f"FY{valued_research['period_end'][:4]}" if valued_research.get('period_end') else None
    if not vr:
        calc = valued_research.get('calculation') or {}
        cons_fin = calc.get('conservative_dcf')
        base_fin = calc.get('base_dcf')
        oe_fin = calc.get('owner_earnings')
        reliability = 'RELIABLE' if (cons_fin is not None and base_fin is not None) else 'INSUFFICIENT_EVIDENCE'
        weak_case = {'equity_value_low': cons_fin, 'equity_value_high': cons_fin, 'owner_earnings': oe_fin,
                     'conditions': '零增长保守估值基线'} if cons_fin is not None else None
        normal_case = {'equity_value_low': cons_fin, 'equity_value_high': base_fin, 'owner_earnings': oe_fin,
                       'conditions': '基准情景估值区间'} if (cons_fin is not None and base_fin is not None) else None
        strong_case = None
        summary = val_conc.get('text') or ''
        err_note = None
        drivers = []
    else:
        reliability = vr['reliability']
        weak_case = vr['weak_case']
        normal_case = vr['normal_case']
        strong_case = vr['strong_case']
        summary = vr['summary']
        err_note = vr['error_tolerance_note']
        drivers = vr['key_drivers']

    moat_ok = moat_judgement['status'] == 'CREDIBLE'
    moat_labels = {
        'CONTESTED': '护城河存在实质分歧',
        'WEAK': '护城河偏弱或已被削弱',
        'INSUFFICIENT_EVIDENCE': '护城河证据不足',
        'UNRESEARCHED': '护城河尚未深挖核实',
    }

    sec_rows = []
    for v in valuations:
        ccy = v['currency']
        fx = v.get('fx')
        if fin_ccy and fin_ccy != ccy:
            rate = float(fx['fx_rate']) if fx and fx.get('fx_rate') else None
        else:
            rate = 1.0
        price = v['price']
        price_date = v['price_date']
        val_mc_sec = valuation_market_cap({'price': price}, total_shares) if (price and total_shares) else None
        val_mc_fin = (val_mc_sec / rate) if (val_mc_sec is not None and rate) else None

        weak_ps = _band_per_share(weak_case, rate, total_shares)
        norm_ps = _band_per_share(normal_case, rate, total_shares)
        strong_ps = _band_per_share(strong_case, rate, total_shares)
        norm_oe = (normal_case or {}).get('owner_earnings')
        implied_yield = round(norm_oe / val_mc_fin, 6) if (norm_oe is not None and val_mc_fin and val_mc_fin > 0) else None
        yield_txt = f"{implied_yield * 100:.1f}%" if implied_yield is not None else '—'

        if val_mc_fin is None or price is None:
            verdict = 'UNRELIABLE' if reliability == 'UNRELIABLE' else 'MOAT_UNCLEAR' if not moat_ok else 'UNRESEARCHED'
            note = f"{v['ticker']} 缺少可用现价、汇率或全公司总股本（{total_shares_reason or 'missing_data'}），无法对当前价格作犯错空间反推。"
        elif not moat_ok:
            verdict = 'MOAT_UNCLEAR'
            note = (f"{v['ticker']} 现价 {price} {ccy}（{price_date}），对应全公司市值 {_fmt_amt(val_mc_fin, fin_ccy)}。"
                    f"因{moat_labels.get(moat_judgement['status'], '护城河未查实')}，即使看起来便宜也不列为发现。")
        elif reliability == 'UNRELIABLE' or not normal_case or normal_case.get('equity_value_low') is None or normal_case.get('equity_value_high') is None:
            verdict = 'UNRELIABLE'
            note = (f"{v['ticker']} 现价 {price} {ccy}（{price_date}），对应全公司市值 {_fmt_amt(val_mc_fin, fin_ccy)}。"
                    "护城河判断与估值状态分立展示：因关键假设区间过宽或缺乏可靠锚点，目前无法可靠估值。")
        else:
            n_lo = normal_case['equity_value_low']
            n_hi = normal_case['equity_value_high']
            w_hi = weak_case.get('equity_value_high') if weak_case else None
            s_lo = strong_case.get('equity_value_low') if strong_case else None
            if (w_hi is not None and val_mc_fin <= w_hi) or val_mc_fin <= n_lo * 0.85:
                verdict = 'ATTRACTIVE_MARGIN'
                note = (f"{v['ticker']} 现价 {price} {ccy}（{price_date}），全公司市值 {_fmt_amt(val_mc_fin, fin_ccy)}"
                        f"（常态所有者收益隐含回报 {yield_txt}），低于常态区间下限 {_fmt_amt(n_lo, fin_ccy)}；"
                        "即使常态假设小幅落空仍留有实质犯错空间。")
            elif val_mc_fin < n_lo:
                verdict = 'FAIR_TIGHT'
                note = (f"{v['ticker']} 现价 {price} {ccy}（{price_date}），全公司市值 {_fmt_amt(val_mc_fin, fin_ccy)}"
                        f"（常态所有者收益隐含回报 {yield_txt}），小幅低于常态区间下限 {_fmt_amt(n_lo, fin_ccy)}（尚未达到 15% 以上显着折扣门槛）；"
                        "若常态假设小幅走弱，犯错空间仍有限。")
            elif val_mc_fin <= n_hi:
                verdict = 'FAIR_TIGHT'
                note = (f"{v['ticker']} 现价 {price} {ccy}（{price_date}），全公司市值 {_fmt_amt(val_mc_fin, fin_ccy)}"
                        f"（常态所有者收益隐含回报 {yield_txt}），处于常态区间 {_fmt_amt(n_lo, fin_ccy)}–{_fmt_amt(n_hi, fin_ccy)} 内；"
                        "价格要求维持常态表现，犯错空间有限。")
            else:
                verdict = 'WATCH_EXPENSIVE'
                if s_lo is not None and val_mc_fin >= s_lo:
                    note = (f"{v['ticker']} 现价 {price} {ccy}（{price_date}），全公司市值 {_fmt_amt(val_mc_fin, fin_ccy)}"
                            f"（常态所有者收益隐含回报 {yield_txt}），已高于常态上限 {_fmt_amt(n_hi, fin_ccy)} 并触及或超出偏强下限 {_fmt_amt(s_lo, fin_ccy)}。"
                            "生意好，但价格已经押注了好结局，列为观察。")
                else:
                    note = (f"{v['ticker']} 现价 {price} {ccy}（{price_date}），全公司市值 {_fmt_amt(val_mc_fin, fin_ccy)}"
                            f"（常态所有者收益隐含回报 {yield_txt}），高于常态区间上限 {_fmt_amt(n_hi, fin_ccy)}。"
                            "好生意但太贵，当前价格要求高于常态的持续增长或利润率改善，列为观察。")

        sec_rows.append({
            'ticker': v['ticker'],
            'exchange': v['exchange'],
            'market': v['market'],
            'currency': ccy,
            'price': price,
            'price_date': price_date,
            'total_shares': total_shares,
            'valuation_market_cap': val_mc_sec,
            'fx_rate': rate if (fin_ccy and fin_ccy != ccy) else None,
            'fx_date': (fx or {}).get('fx_date') if (fin_ccy and fin_ccy != ccy) else None,
            'weak_per_share': weak_ps,
            'normal_per_share': norm_ps,
            'strong_per_share': strong_ps,
            'implied_owner_earnings_yield': implied_yield,
            'verdict': verdict,
            'implied_expectation_note': note,
        })

    return {
        'status': reliability,
        'research_id': valued_research['research_id'],
        'decision_as_of': valued_research['decision_as_of'],
        'period': period,
        'financial_currency': fin_ccy,
        'summary': summary,
        'error_tolerance_note': err_note,
        'key_drivers': drivers,
        'weak_case': weak_case,
        'normal_case': normal_case,
        'strong_case': strong_case,
        'securities': sec_rows,
    }


def _curated_tier(tier: dict, price: float | None, total_shares: float | None, *, include_details: bool = False) -> dict:
    iv = tier.get('intrinsic_value_per_share')
    mos = tier.get('margin_of_safety')
    if iv and iv > 0 and price is not None and price > 0:
        mos = round(1.0 - price / iv, 6)
    base = {
        'discount_rate': tier.get('discount_rate'),
        'conservative_dcf': tier.get('conservative_dcf'),
        'intrinsic_value_per_share': round(iv, 4) if iv is not None else None,
        'margin_of_safety': mos,
    }
    if include_details:
        base.update({
            'pv_cash_flows': tier.get('pv_cash_flows_financial_currency'),
            'pv_terminal_value': tier.get('pv_terminal_value_financial_currency'),
            'net_cash': tier.get('net_cash'),
            'equity_value': tier.get('equity_value_financial_currency'),
        })
    return base


def _build_curated_blocks(item: dict | None, prices: dict[str, dict]) -> tuple[dict | None, dict | None]:
    if not item:
        return None, None
    case = item['case']
    category = str(case['category'])
    short_cat = str(case.get('short_category') or category.split(' · ')[0])
    is_cautionary = '反面警示' in category
    common = {
        'disclaimer': CURATED_DISCLAIMER,
        'formula': math_dcf.BUILD_FORMULA_VERSION,
        'category': category,
        'short_category': short_cat,
        'is_cautionary': is_cautionary,
        'terminal_pe': float(case['terminal_pe']),
        'true_net_cash_cny': case.get('true_net_cash_cny'),
        'reported_cash_only_cny': case.get('reported_cash_only_cny'),
        'net_cash_note': str(case.get('net_cash_note') or ''),
        'fy2025_summary': str(case.get('fy2025_summary') or ''),
        'business_thesis': str(case.get('business_thesis') or ''),
        'risk_factors': str(case.get('risk_factors') or ''),
    }
    pub_vals = []
    idx_secs = []
    for sec_row in item.get('securities', []):
        sec = sec_row['security']
        ticker = sec['ticker']
        quote = prices.get(ticker)
        price = float(quote['price']) if (quote and quote.get('price') is not None) else sec.get('price')
        total_shares = sec.get('total_shares')
        cgb = _curated_tier(sec_row['cgb_1_5pct'], price, total_shares, include_details=True)
        s5 = _curated_tier(sec_row['stress_5pct'], price, total_shares, include_details=False)
        s8 = _curated_tier(sec_row['stress_8pct'], price, total_shares, include_details=False)
        pub_vals.append({
            'ticker': ticker,
            'market': sec['market'],
            'currency': sec['currency'],
            'price': price,
            'total_shares': total_shares,
            'fx_rate': sec.get('fx_rate'),
            'cgb_1_5pct': cgb,
            'stress_5pct': s5,
            'stress_8pct': s8,
        })
        idx_secs.append({
            'ticker': ticker,
            'currency': sec['currency'],
            'price': price,
            'cgb_1_5pct': _curated_tier(sec_row['cgb_1_5pct'], price, total_shares, include_details=False),
            'stress_5pct': s5,
            'stress_8pct': s8,
        })
    pub_curated = {
        **common,
        'segments': [
            {
                'name': str(seg.get('name') or ''),
                'mode': str(seg.get('mode') or ''),
                'fcf_conversion': seg.get('fcf_conversion'),
            }
            for seg in case.get('segments', [])
        ],
        'valuations': pub_vals,
    }
    idx_curated = {
        **common,
        'securities': idx_secs,
    }
    return pub_curated, idx_curated


def build(s: Snapshot, *,
          quality_method: str = math_dcf.QUALITY_METHOD,
          screen_formula: str = math_dcf.SCREEN_FORMULA_VERSION,
          curated_path: Path | None = None) -> tuple[list[dict], list[dict], dict, dict]:
    public_issuers: list[dict] = []
    compat_securities: list[dict] = []
    index_entries: list[dict] = []
    # Validate completed legacy tasks before any new materialization (including --check).
    tasks_public = _tasks(s)
    curated_map = _load_curated_map(curated_path)
    by_issuer = {}
    for sec in s.securities.values():
        by_issuer.setdefault(sec['issuer_id'], []).append(sec)
    latest_scans = _latest_scan_by_issuer(s, 'RESEARCHED')

    for issuer_id in sorted(s.issuers):
        issuer = s.issuers[issuer_id]
        fin = s.financials.get(issuer_id)
        securities = sorted(by_issuer.get(issuer_id, []), key=lambda sec: sec['ticker'])
        require(securities, f'{issuer_id}: 发行主体没有关联证券')
        years = _sorted_years(fin) if fin else []
        latest_available = years[-1]['available_on'] if years else None

        issuer_reports = sorted((report for report in s.reports.values() if report['issuer_id'] == issuer_id),
                                key=_order_key)
        issuer_tasks = [task for task in s.tasks.values() if task['issuer_id'] == issuer_id]

        disputed, dispute_reason = issuer_dispute(issuer_reports, s.reviews)
        approved = [r for r in issuer_reports if review_state(s.reviews, r) == 'APPROVED']
        research_status = 'DISPUTED' if disputed else ('RESEARCHED' if approved else 'UNRESEARCHED')

        quality = math_dcf.assess_business_quality(issuer, fin, method=quality_method)
        trend = (math_dcf.analyze_trend(_trend_period(years, -1), _trend_period(years, -2),
                                        discount_rate=DEFAULT_DISCOUNT_RATE)
                 if quality['passed'] else not_evaluated_trend(quality))

        total_shares, total_shares_reason = resolve_total_shares(issuer, securities, s.prices)
        valued_research = latest_approved(issuer_reports, s.reviews, lens='VALUATION')
        valuations = []
        for security in securities:
            quote = s.prices.get(security['ticker'])
            screen = screen_valuation(issuer, fin, quote, security, quality,
                                      total_shares=total_shares,
                                      total_shares_reason=total_shares_reason,
                                      screen_formula=screen_formula)
            research = None
            if valued_research and fin:
                research = research_valuation(valued_research, quote, security, fin['currency'],
                                              is_financial_or_reit=issuer['is_financial_or_reit'],
                                              total_shares=total_shares,
                                              total_shares_reason=total_shares_reason)
            valuations.append({
                'ticker': security['ticker'], 'exchange': security['exchange'], 'market': security['market'],
                'currency': security['currency'],
                'price': quote['price'] if quote else None,
                'price_date': quote['price_date'] if quote else None,
                'price_source': quote['price_source'] if quote else None,
                'shares_outstanding': quote['shares_outstanding'] if quote else None,
                'market_cap': market_cap(quote),
                'fx': dict(quote['fx']) if quote and quote.get('fx') else None,
                'screen': screen,
                'research': research,
            })

        excellence, current_durability, excellence_reason = excellence_status(
            issuer_reports, issuer_tasks, s.reviews, latest_available)
        current_any = latest_approved(issuer_reports, s.reviews)
        support_claim = counter = None
        if current_durability is not None:
            support_claim = next((c['statement'] for c in current_durability['claims']
                                  if c.get('stance') == 'SUPPORT'), None)
            counter = (current_durability['counter_evidence'] or {}).get('statement') or next(
                (c['statement'] for c in current_durability['claims'] if c.get('stance') == 'OPPOSE'), None)

        pub_curated, idx_curated = _build_curated_blocks(curated_map.get(issuer_id), s.prices)
        latest_scan = latest_scans.get(issuer_id)
        if latest_scan and latest_scan['status'] == 'REVIEWED' and research_status != 'RESEARCHED':
            latest_scan = {**latest_scan, 'status':'PENDING_REVIEW'}
        moat_judgement = _build_moat_judgement(current_durability, disputed, dispute_reason)
        valuation_judgement = _build_valuation_judgement(
            valued_research, moat_judgement, valuations, fin,
            total_shares, total_shares_reason, issuer['is_financial_or_reit'],
        )
        verdict_rank = {
            'ATTRACTIVE_MARGIN': 0,
            'FAIR_TIGHT': 1,
            'WATCH_EXPENSIVE': 2,
            'UNRELIABLE': 3,
            'MOAT_UNCLEAR': 4,
            'UNRESEARCHED': 5,
        }
        sec_verdicts = [row['verdict'] for row in valuation_judgement['securities']]
        best_verdict = min(sec_verdicts, key=lambda vd: verdict_rank.get(vd, 9)) if sec_verdicts else 'UNRESEARCHED'

        public_issuers.append({
            'schema_version': '3.0',
            'generated_at': None,  # filled after all inputs are seen
            'issuer_id': issuer_id,
            'name': issuer['name'],
            'name_en': issuer.get('name_en'),
            'sector': issuer['sector'],
            'is_financial_or_reit': issuer['is_financial_or_reit'],
            'quality_gate': quality,
            'financial_currency': fin['currency'] if fin else None,
            'marginal_trend': trend['marginal_trend'],
            'trend_signals': trend,
            'financials': years,
            'data_quality': fin['data_quality'] if fin else {'sources': [], 'synced_at': None},
            'research_status': research_status,
            'disputed': {'active': disputed, 'reason': dispute_reason},
            'excellence': {'status': excellence,
                           'research_id': current_durability['research_id'] if current_durability else None,
                           'as_of': current_durability['decision_as_of'] if current_durability else None,
                           'reason': excellence_reason},
            'excellence_support': ({'research_id': current_durability['research_id'],
                                    'statement': support_claim} if support_claim else None),
            'excellence_counter': ({'research_id': current_durability['research_id'],
                                    'statement': counter} if counter else None),
            'assessments': [assessment(report, s.reviews) for report in issuer_reports],
            'valuations': valuations,
            'securities': [{'ticker': sec['ticker'], 'exchange': sec['exchange'], 'market': sec['market'],
                            'currency': sec['currency'], 'track': sec['track']} for sec in securities],
            'kill_switch': _published_counter(current_any),
            'one_sentence_thesis': _published_thesis(current_any),
            'curated': pub_curated,
            'latest_scan': latest_scan,
            'moat_judgement': moat_judgement,
            'valuation_judgement': valuation_judgement,
        })

        index_entries.append({
            'issuer_id': issuer_id,
            'name': issuer['name'],
            'name_en': issuer.get('name_en'),
            'sector': issuer['sector'],
            'track': max((sec['track'] for sec in securities), key=lambda t: TRACK_RANK[t]),
            'is_financial_or_reit': issuer['is_financial_or_reit'],
            'latest_gross_margin': years[-1].get('gross_margin') if years else None,
            'quality_gate': quality,
            'marginal_trend': trend['marginal_trend'],
            'trend_score': trend['score'],
            'research_status': research_status,
            'excellence_status': excellence,
            'recommendable': not disputed,
            'kill_switch': _published_counter(current_any),
            'one_sentence_thesis': _published_thesis(current_any),
            'excellence_support': support_claim,
            'excellence_counter': counter,
            'excellence_research_id': current_durability['research_id'] if current_durability else None,
            'scan_status': latest_scan['status'] if latest_scan else None,
            'moat_status': moat_judgement['status'],
            'valuation_verdict': best_verdict,
            'curated': idx_curated,
            'securities': [_security_row(v) for v in valuations],
        })

    for issuer_doc in public_issuers:
        for valuation_row in issuer_doc['valuations']:
            compat_securities.append(_compat_security(issuer_doc, valuation_row))

    index = _index(s, index_entries)
    for doc in public_issuers:
        doc['generated_at'] = index['generated_at']
    for doc in compat_securities:
        doc['generated_at'] = index['generated_at']
    tasks_public['generated_at'] = index['generated_at']
    return public_issuers, compat_securities, index, tasks_public


def _security_row(valuation: dict) -> dict:
    screen = valuation['screen']
    research = valuation['research']
    return {
        'ticker': valuation['ticker'], 'exchange': valuation['exchange'], 'market': valuation['market'],
        'currency': valuation['currency'],
        'price': valuation['price'], 'price_date': valuation['price_date'],
        'market_cap': valuation['market_cap'],
        'valuation_status': screen['status'], 'valuation_reason': screen['reason'],
        'conservative_dcf': screen['conservative_dcf'], 'base_dcf': screen['base_dcf'],
        'margin_of_safety': screen['margin_of_safety'], 'discount_rate': screen['discount_rate'],
        'valuation_basis': 'SCREEN',
        'research_margin_of_safety': research['margin_of_safety'] if research else None,
        'screen_bucket': screen_bucket(screen), 'screening_reason': screening_reason(screen),
        'quality_reason': screen['reason'] if screen['status'] == 'SKIPPED_QUALITY_GATE' else None,
    }


def _compat_security(issuer_doc: dict, valuation: dict) -> dict:
    screen = valuation['screen']
    return {
        'schema_version': '3.0',
        'generated_at': None,
        'issuer_id': issuer_doc['issuer_id'],
        'issuer_name': issuer_doc['name'],
        'ticker': valuation['ticker'],
        'exchange': valuation['exchange'],
        'market': valuation['market'],
        'currency': valuation['currency'],
        'track': next(sec['track'] for sec in issuer_doc['securities']
                      if sec['ticker'] == valuation['ticker']),
        'is_financial_or_reit': issuer_doc['is_financial_or_reit'],
        'quality_gate': issuer_doc['quality_gate'],
        'marginal_trend': issuer_doc['marginal_trend'],
        'price': valuation['price'], 'price_date': valuation['price_date'],
        'price_source': valuation['price_source'],
        'shares_outstanding': valuation['shares_outstanding'], 'market_cap': valuation['market_cap'],
        'valuation_status': screen['status'], 'valuation_reason': screen['reason'],
        'conservative_dcf': screen['conservative_dcf'], 'base_dcf': screen['base_dcf'],
        'margin_of_safety': screen['margin_of_safety'],
        'valuation_basis': 'SCREEN',
        'research_margin_of_safety': (valuation['research'] or {}).get('margin_of_safety'),
        'research_status': issuer_doc['research_status'],
        'excellence_status': issuer_doc['excellence']['status'],
        'public_profile': issuer_doc['issuer_id'],
    }


def _index(s: Snapshot, entries: list[dict]) -> dict:
    def best_margin(entry: dict) -> float | None:
        margins = [row['margin_of_safety'] for row in entry['securities'] if row['margin_of_safety'] is not None]
        return max(margins) if margins else None

    entries.sort(key=lambda e: (best_margin(e) is None, -(best_margin(e) or 0.0), e['issuer_id']))
    price_dates = [row['price_date'] for entry in entries for row in entry['securities'] if row['price_date']]
    input_dates = price_dates[:]
    for fin in s.financials.values():
        input_dates.append(fin['data_quality']['synced_at'][:10])
    input_dates += [report['created_on'] for report in s.reports.values()]
    input_dates += [review['reviewed_on'] for review in s.reviews.values()]
    input_dates += [task['created_on'] for task in s.tasks.values()]
    input_dates += [scan['scanned_on'] for scan in getattr(s, 'scans', {}).values()]
    input_dates += [d['created_on'] for d in s.route_reports.values()]
    input_dates += [d['reviewed_on'] for d in s.route_reviews.values()]
    input_dates += [d['read_on'] for d in s.readings.values()]
    input_dates += [d['available_on'] for d in s.statements.values()]
    input_dates += [d['source']['disclosed_on'] for d in s.events.values()]
    open_deadlines = sorted(task['decision_as_of'] for task in s.tasks.values() if task['status'] == 'OPEN')

    def count(key: str, rows) -> dict[str, int]:
        out: dict[str, int] = {}
        for row in rows:
            out[str(row.get(key))] = out.get(str(row.get(key)), 0) + 1
        return dict(sorted(out.items()))

    security_rows = [row for entry in entries for row in entry['securities']]
    quality_counts = count('status', (entry['quality_gate'] for entry in entries))
    skip_reasons: dict[str, int] = {}
    primary_skip_reasons: dict[str, int] = {}
    for entry in entries:
        reasons = entry['quality_gate']['reasons']
        for code in {item['code'] for item in reasons}:
            skip_reasons[code] = skip_reasons.get(code, 0) + 1
        if reasons:
            primary = reasons[0]['code']
            primary_skip_reasons[primary] = primary_skip_reasons.get(primary, 0) + 1
    good_deep = [row for entry in entries
                 if entry['quality_gate']['passed'] and entry['marginal_trend'] in ('IMPROVING', 'STABLE')
                 for row in entry['securities'] if row['screen_bucket'] == 'DEEP_VALUE']
    return {
        'schema_version': '3.0',
        'generated_at': max(input_dates) if input_dates else None,
        'as_of': max(price_dates) if price_dates else None,
        'coverage': COVERAGE,
        'research_deadline': open_deadlines[0] if open_deadlines else None,
        'thresholds': {'deep_value': DEEP_VALUE_THRESHOLD},
        'counts': {
            'issuers': len(entries),
            'securities': len(security_rows),
            'recommended': sum(1 for entry in entries if entry['recommendable']),
            'by_market': count('market', security_rows),
            'by_trend': count('marginal_trend', entries),
            'by_research_status': count('research_status', entries),
            'by_excellence_status': count('excellence_status', entries),
            'quality_pass': quality_counts.get('PASS', 0),
            'quality_failed': quality_counts.get('FAIL', 0),
            'quality_insufficient_data': quality_counts.get('INSUFFICIENT_DATA', 0),
            'quality_skip_reasons': dict(sorted(skip_reasons.items())),
            'quality_primary_skip_reasons': dict(sorted(primary_skip_reasons.items())),
            'good_business_deep_value_securities': len(good_deep),
            'improving_deep_value_securities': sum(
                1 for entry in entries if entry['quality_gate']['passed']
                and entry['marginal_trend'] == 'IMPROVING'
                for row in entry['securities'] if row['screen_bucket'] == 'DEEP_VALUE'
            ),
            'stable_deep_value_securities': sum(
                1 for entry in entries if entry['quality_gate']['passed']
                and entry['marginal_trend'] == 'STABLE'
                for row in entry['securities'] if row['screen_bucket'] == 'DEEP_VALUE'
            ),
            'deep_value_securities': sum(1 for row in security_rows if row['screen_bucket'] == 'DEEP_VALUE'),
            'curated_cases': sum(1 for entry in entries if entry.get('curated') is not None),
            'curated_cautionary': sum(1 for entry in entries if (entry.get('curated') or {}).get('is_cautionary')),
            'open_tasks': sum(1 for task in s.tasks.values() if task['status'] == 'OPEN'),
            'completed_tasks': sum(1 for task in s.tasks.values() if task['status'] == 'COMPLETED'),
            'rejected_reports': sum(1 for key in s.rejected if key.startswith('reports/')),
            'rejected_reviews': sum(1 for key in s.rejected if key.startswith('reviews/')),
        },
        'companies': entries,
        'rejected': [{'path': path, 'reason': reason} for path, reason in sorted(s.rejected.items())],
    }


def _latest_scan_by_issuer(s: Snapshot, research_status: str | None = None,
                           research_status_map: dict[str, str] | None = None) -> dict[str, dict]:
    scans = sorted(getattr(s, 'scans', {}).values(), key=lambda r: (r['scanned_on'], r['round_id']))
    latest: dict[str, dict] = {}
    for scan_round in scans:
        for entry in scan_round['entries']:
            iid = entry['issuer_id']
            st = entry['status']
            r_status = research_status_map.get(iid,'UNRESEARCHED') if research_status_map else (research_status or 'UNRESEARCHED')
            if st == 'REVIEWED' and r_status != 'RESEARCHED':
                st = 'PENDING_REVIEW'
            latest[iid] = {
                'round_id': scan_round['round_id'],
                'agent': scan_round['agent'],
                'scanned_on': entry['scanned_on'],
                'status': st,
                'summary': entry['summary'],
                'why_overlooked': entry.get('why_overlooked'),
                'how_it_makes_money': entry.get('how_it_makes_money'),
                'biggest_risk': entry.get('biggest_risk'),
                'linked_task_id': entry.get('linked_task_id'),
                'linked_research_id': entry.get('linked_research_id'),
                'evidence_refs': entry['evidence_refs'],
            }
    return latest


def build_scans(s: Snapshot, index: dict) -> dict:
    research_status_map = {c['issuer_id']: c['research_status'] for c in index['companies']}
    primary_ticker_map = {
        c['issuer_id']: (c['securities'][0]['ticker'] if c['securities'] else None)
        for c in index['companies']
    }
    scans = sorted(getattr(s, 'scans', {}).values(), key=lambda r: (r['scanned_on'], r['round_id']))
    # The legacy scan page intentionally reports the historical scope and identifiers.
    historical = s.legacy_issuers or s.issuers
    old_links = {}
    for ticker, sec in sorted(s.legacy_securities.items()):
        iid = sec['issuer_id']
        # Preserve the old counter after a join. On a split, never link A's
        # legacy research to a different company just because H sorts first.
        if iid not in s.issuers or s.securities[ticker]['issuer_id'] == iid:
            old_links.setdefault(iid, ticker)
    primary_ticker_map.update(old_links)
    latest = _latest_scan_by_issuer(s, research_status_map=research_status_map)
    rounds = []
    for scan_round in scans:
        disc_count = sum(1 for e in scan_round['entries'] if e['status'] in ('TO_DEEP_DIVE', 'PENDING_REVIEW', 'REVIEWED'))
        rounds.append({
            'round_id': scan_round['round_id'],
            'agent': scan_round['agent'],
            'scanned_on': scan_round['scanned_on'],
            'range_start': scan_round['range_start'],
            'range_end': scan_round['range_end'],
            'next_issuer_id': scan_round.get('next_issuer_id'),
            'count': len(scan_round['entries']),
            'discoveries_count': disc_count,
            'notes': scan_round.get('notes', ''),
        })
    records_list = []
    for iid in sorted(latest):
        row = latest[iid]
        issuer = historical.get(iid) or s.issuers[iid]
        records_list.append({
            'issuer_id': iid,
            'name': issuer['name'],
            'primary_ticker': primary_ticker_map.get(iid),
            'sector': issuer['sector'],
            'research_status': research_status_map.get(iid, 'UNRESEARCHED'),
            **row,
        })
    discoveries = [r for r in records_list if r['status'] in ('TO_DEEP_DIVE', 'PENDING_REVIEW', 'REVIEWED')]
    counts_by_status = {'SKIP': 0, 'INSUFFICIENT_DATA': 0, 'TO_DEEP_DIVE': 0, 'PENDING_REVIEW': 0, 'REVIEWED': 0}
    for r in records_list:
        counts_by_status[r['status']] = counts_by_status.get(r['status'], 0) + 1
    total_issuers = len(historical)
    last_round = rounds[-1] if rounds else None
    all_sorted_issuers = sorted(historical)
    checkpoint = {
        'last_round_id': last_round['round_id'] if last_round else None,
        'last_scanned_on': last_round['scanned_on'] if last_round else None,
        'last_issuer_id': last_round['range_end'] if last_round else None,
        'next_issuer_id': (last_round['next_issuer_id'] if last_round else (all_sorted_issuers[0] if all_sorted_issuers else None)),
        'progress_pct': round(len(records_list) / total_issuers * 100.0, 2) if total_issuers else 0.0,
    }
    return {
        'schema_version': '1.0',
        'generated_at': index['generated_at'],
        'order': 'issuer_id_asc',
        'total_issuers': total_issuers,
        'scanned_count': len(records_list),
        'counts_by_status': counts_by_status,
        'checkpoint': checkpoint,
        'rounds': list(reversed(rounds)),
        'discoveries': discoveries,
        'records': records_list,
    }


def _tasks(s: Snapshot) -> dict:
    rows = []
    for task_id, task in sorted(s.tasks.items()):
        issuer_reports = [report for report in s.reports.values() if report['task_id'] == task_id]
        approved = sum(1 for report in issuer_reports if review_state(s.reviews, report) == 'APPROVED')
        require(not (task['status'] == 'COMPLETED' and approved == 0),
                f"{task_id}: 任务标记 COMPLETED 但没有通过独立复核的研究")
        rows.append({
            'task_id': task_id,
            'issuer_id': task['issuer_id'],
            'issuer_name': s.issuers[task['issuer_id']]['name'],
            'question': task['question'],
            'research_lens': task['research_lens'],
            'decision_as_of': task['decision_as_of'],
            'status': task['status'],
            'created_on': task['created_on'],
            'reports_submitted': len(issuer_reports),
            'reports_approved': approved,
        })
    rows.sort(key=lambda row: (row['decision_as_of'], row['task_id']))
    return {'schema_version': '3.0', 'generated_at': None, 'tasks': rows}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _status(s, state, error=None, *, as_of=None):
    """Metadata shared by the archived release and the separate live audit."""
    out = {
        'status': state,
        'error': error,
        'as_of': as_of or records.today(),
        'policy': {**boards.FRESHNESS, **boards.POLICY},
        'methods': factors.POLICY,
        'market_date': None,
        'issuers': None,
        'securities': None,
        'missing': [],
        'rejected': {},
    }
    if s is not None:
        out.update(
            issuers=len(s.issuers),
            securities=len(s.securities),
            market_date=max((v['price_date'] for v in s.prices.values()), default=None),
        )
        if state == 'FAILED':
            log = reading.ledger(s)
            nxt = log['next_issuer_id']
            out.update(
                missing=archive.gaps(s.root),
                rejected={
                    folder: sum(path.startswith(folder + '/') for path in s.rejected)
                    for folder in ('reports', 'reviews', 'scans', 'readings', 'statements', 'events')
                },
                checkpoint={
                    'read_count': log['read_count'],
                    'next_issuer_id': nxt,
                    'name': s.issuers[nxt]['name'] if nxt else None,
                    'package': next((p for p in log['packages'] if p['next_issuer_id']), None),
                    'follow_up': log['follow_up'],
                },
            )
    return out


def _emit(data, name, payload, *, verify):
    path = data / name
    if verify:
        require(
            path.is_file() and path.read_bytes() == payload,
            f'{name} 未发布或与最新校验不一致，请重新发布。',
        )
    else:
        save(path, payload)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m engine.publish', description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=DATA)
    parser.add_argument('--curated-path', type=Path, default=None)
    parser.add_argument('--quality-method', default=math_dcf.QUALITY_METHOD)
    parser.add_argument('--screen-formula', default=math_dcf.SCREEN_FORMULA_VERSION)
    parser.add_argument('--check', action='store_true', help='只校验并生成到内存，不写任何文件')
    parser.add_argument(
        '--web-status', action='store_true', help='只读：用本地原件重算并核验已发布快照，输出诊断，不写文件'
    )
    args = parser.parse_args(argv)
    s = None
    try:
        with records.locked(args.data_dir):
            s = records.collect(args.data_dir)
            return _run(s, args)
    except (OSError, ValueError, ArithmeticError) as exc:
        if args.web_status:
            print(encode(_status(s, 'FAILED', str(exc))).decode(), end='')
        print(f'发布失败: {exc}', file=sys.stderr)
        return 1


def _run(s, args):
    _tasks(s)
    # A rejected new input (especially a suspension, amendment or objection)
    # must not silently restore yesterday's eligibility. Legacy rejections stay in index.rejected.
    if s.blocked or (s.rejected and (args.web_status or s.route_reports or s.rosters or s.statements)):
        first = min(s.blocked or s.rejected)
        raise ValueError(f'{first}: {s.rejected[first]}')
    curated_path = args.curated_path
    if curated_path is None and args.data_dir.resolve() == DATA.resolve() and DEFAULT_CURATED_PATH.exists():
        curated_path = DEFAULT_CURATED_PATH
    public_issuers, compat_securities, index, tasks_public = build(
        s,
        quality_method=args.quality_method,
        screen_formula=args.screen_formula,
        curated_path=curated_path,
    )
    scans_public = build_scans(s, index)
    views = boards.assemble(s, public_issuers, index, records.today())
    for name, doc in views.items():
        validate('public_factor' if name in ('graham', 'buffett') else 'public_' + name, doc)
    for doc in public_issuers:
        validate('public_issuer', doc)
    for doc in compat_securities:
        validate('public_security', doc)
    validate('public_index', index)
    validate('public_tasks', tasks_public)
    validate('public_scans', scans_public)
    data = args.data_dir
    if args.web_status:
        target = data / 'public' / 'research.json'
        require(target.is_file(), '未找到正式发布的研究快照，请先运行 engine.publish。')
        snapshot = records.read(target)
        validate('public_research', snapshot, target)
        if snapshot['as_of'] < records.today():
            diagnostic = _status(s, 'STALE', '已发布快照不在当前核验日，请重新发布。')
            print(encode(diagnostic).decode(), end='')
            return 0
    elif args.check:
        print(
            f"校验通过：{len(public_issuers)} 家发行主体，{len(compat_securities)} 只证券，"
            f"{len(index['rejected'])} 份输入被拒绝（详见 index.rejected）"
        )
        return 0

    # The publisher and --web-status share exactly one inventory. A web build
    # can check these published bytes without reading any inputs or PDFs.
    outputs = {
        'index.json': index,
        'public/tasks.json': tasks_public,
        'public/scans.json': scans_public,
        **{f'public/{name}.json': doc for name, doc in views.items()},
        **{f"public/companies/{doc['issuer_id']}.json": doc for doc in public_issuers},
        **{f"companies/{doc['ticker']}.json": doc for doc in compat_securities},
    }
    digest = hashlib.sha256()
    for name, doc in sorted(outputs.items()):
        payload = encode(doc)
        _emit(data, name, payload, verify=args.web_status)
        # SHA-256 of the sorted sha256sum lines, with POSIX relative paths and LF.
        digest.update(f'{hashlib.sha256(payload).hexdigest()}  {name}\n'.encode())

    for folder in ('public/companies', 'companies'):
        for path in (data / folder).glob('*.json'):
            if path.relative_to(data).as_posix() not in outputs:
                require(not args.web_status, f'{folder} 有多余档案，请重新发布。')
                path.unlink()

    # Commit marker last, never issue it for a legacy export with rejected inputs.
    receipt = 'public/release.json'
    if s.rejected:
        (data / receipt).unlink(missing_ok=True)
    else:
        research = views['research']
        release = _status(s, research['status'], as_of=research['as_of'])
        release['snapshot'] = {'version': 1, 'file_count': len(outputs), 'sha256': digest.hexdigest()}
        payload = encode(release)
        _emit(data, receipt, payload, verify=args.web_status)
        if args.web_status:
            print(payload.decode(), end='')
            return 0

    counts = index['counts']
    print(
        f"✓ 已发布 {counts['issuers']} 家发行主体 / {counts['securities']} 只证券 · 行情日期 {index['as_of']}"
    )
    print(
        f"  安全边际够 {len(views['research']['safety'])} · 值得跟踪 {len(views['research']['watch'])} · "
        f"格雷厄姆 {len(views['graham']['rows'])} · 巴菲特 {len(views['buffett']['rows'])} · "
        f"原文 {views['ledger']['read_count']}/{views['ledger']['total']}"
    )
    print(f"  历史研究: {counts['by_research_status']}")
    print(f"  excellence: {counts['by_excellence_status']}")
    print(
        f"  tasks: open={counts['open_tasks']} completed={counts['completed_tasks']} · "
        f"最近研究截止 {index['research_deadline'] or '—'}"
    )
    for row in index['rejected']:
        print(f"  拒绝 {row['path']}: {row['reason']}", file=sys.stderr)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
