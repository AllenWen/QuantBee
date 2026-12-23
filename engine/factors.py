"""Clue-only screens on complete, dated, consolidated statement extracts.

No opinion, quality-gate score, legacy working capital or one-year owner earnings
is an input to ranking.  Sort before conversion to JSON numbers.
"""

from __future__ import annotations

from statistics import median

from . import reading
from .routes import D, ncav

MIN_ROIC = D('.12')
MIN_CONVERSION = D('.90')
MAX_LEVERAGE = D('.80')
POLICY = {
    'GRAHAM': {
        'version': 'qb-ncav-v1',
        'formula': '普通股 NCAV = 流动资产 − 总负债 − 负债外优先索偿（含少数权益）。仅计正值。',
        'order': '股价 ÷ 同币种每股 NCAV 升序；严格低于 2/3 倍及 1 倍分别标记。',
        'requirements': '需要流动资产、全部负债、负债外优先索偿、合并净利及经营净现金流。前四项金额和现金流须有合并年报原文定位。亏损、现金净流出另标；账面 NCAV 不是可回收价值。',
    },
    'BUFFETT': {
        'version': 'qb-fcff-v1',
        'min_median_roic': float(MIN_ROIC),
        'min_cash_conversion': float(MIN_CONVERSION),
        'max_debt_equity': float(MAX_LEVERAGE),
        'requirements': '连续三年 ROIC 中位数 ≥ 12%；累计 OCF / 累计合并净利 ≥ 90%（分母为正）；最新有息债务 / 总权益 ≤ 80%。',
        'order': '三年正常化 FCFF 中位数 ÷ 同口径 EV 降序，不截取固定名次。',
        'formula': 'ROIC = 税后经营利润 / 期初期末平均投入资本。FCFF = 经营 EBIT × (1 − 税率) + 折旧摊销 − 全部资本支出 − 经营营运资金增量；正常化时只扣正增量，剔除营运资金释放。EV = 全股本市值 + 含租赁有息债务 + 优先股 + 少数权益 − 可用超额现金。折旧摊销、税率、投资和净债务分项不能缺。披露标记高点或最新正 EBIT 达三年中位数 125% 时提示周期风险。',
    },
}

G_FIELDS = {
    'current_assets',
    'total_liabilities',
    'senior_claims_ex_liabilities',
    'ocf',
    'consolidated_net_income',
}
B_FIELDS = {
    'operating_ebit',
    'tax_rate',
    'da',
    'capex',
    'operating_wc_change',
    'average_invested_capital',
    'ocf',
    'consolidated_net_income',
}
EV_FIELDS = {'interest_debt', 'equity', 'preferred_equity', 'minority_interest', 'excess_cash'}
NAMES = {
    'current_assets': '流动资产',
    'total_liabilities': '总负债',
    'senior_claims_ex_liabilities': '负债外优先索偿',
    'consolidated_net_income': '合并净利',
    'ocf': '经营净现金流',
    'operating_ebit': '经营 EBIT',
    'tax_rate': '税率',
    'da': '折旧摊销',
    'capex': '全部资本支出',
    'operating_wc_change': '经营营运资金增量',
    'average_invested_capital': '平均投入资本',
    'interest_debt': '含租赁有息债务',
    'equity': '总权益',
    'preferred_equity': '优先股',
    'minority_interest': '少数权益',
    'excess_cash': '可用超额现金',
}


def missing(fields, values):
    return ['缺少' + NAMES[k] for k in sorted(fields - values.keys())]


def complete(key, annual):
    """Financial field coverage only; not a signal or a proxy for admission."""
    if key == 'GRAHAM':
        return G_FIELDS <= annual[-1]['values'].keys()
    docs = annual[-3:]
    return (
        len(docs) == 3
        and reading.consecutive(docs)
        and all(B_FIELDS <= doc['values'].keys() for doc in docs)
        and EV_FIELDS <= docs[-1]['values'].keys()
    )


def graham(annual, market):
    v = reading.amounts(annual[-1])
    if gaps := missing(G_FIELDS, v):
        return None, gaps
    book = ncav(v)
    if book <= 0:
        return None, ['普通股 NCAV 非正']
    risks = list(annual[-1].get('risk_notes', []))
    if v['consolidated_net_income'] < 0:
        risks.append('合并亏损')
    if v['ocf'] < 0:
        risks.append('经营现金净流出')
    if 'restricted_cash' not in v:
        risks.append('受限资金待核')
    elif v['restricted_cash']:
        risks.append('存在受限资金')
    if market is None:
        return None, []
    p, n, fx = market
    cap, denominator = p * n, book * fx
    two_thirds, below = cap * 3 < denominator * 2, cap < denominator
    row = {
        'current_assets': float(v['current_assets']),
        'total_liabilities': float(v['total_liabilities']),
        'senior_claims_ex_liabilities': float(v['senior_claims_ex_liabilities']),
        'ncav': float(book),
        'ncav_per_share': float(denominator / n),
        'multiple': float(cap / denominator),
        'below_two_thirds': two_thirds,
        'below_one': below,
        'ocf': float(v['ocf']),
        'consolidated_net_income': float(v['consolidated_net_income']),
        'risks': risks,
        'basis': '合并年报 · 负债外索偿只扣一次',
        'reason': '普通股 NCAV 为正，已核对账面三项、合并净利和经营现金流。',
    }
    return (cap / denominator, row), []


def buffett(annual, market):
    docs = annual[-3:]
    if len(docs) != 3 or not reading.consecutive(docs):
        return None, ['缺连续三个合并财年']
    gaps = []
    series = []
    risk = list(dict.fromkeys(text for doc in docs for text in doc.get('risk_notes', [])))
    vals = [reading.amounts(doc) for doc in docs]
    for doc, v in zip(docs, vals):
        end = doc['source']['period_end']
        gaps.extend(f'{end} {m}' for m in missing(B_FIELDS, v))
    last = vals[-1]
    ev_gaps = missing(EV_FIELDS, last)
    if gaps:
        return None, gaps + ev_gaps
    if ('equity' in last and last['equity'] <= 0) or sum(v['consolidated_net_income'] for v in vals) <= 0:
        return None, ['累计净利或期末总权益非正，质量比率不适用']
    for doc, v in zip(docs, vals):
        nopat = v['operating_ebit'] * (1 - v['tax_rate'])
        change = v['operating_wc_change']
        before_wc = nopat + v['da'] - v['capex']
        if change < 0:
            risk.append(f"{doc['source']['period_end'][:4]} 经营营运资金释放（已剔除）")
        series.append(
            dict(
                period_end=doc['source']['period_end'],
                available_on=doc['available_on'],
                **{k: v[k] for k in B_FIELDS},
                roic=nopat / v['average_invested_capital'],
                fcff=before_wc - change,
                normalized=before_wc - max(D(0), change),
            )
        )
    roic = median(v['roic'] for v in series)
    conversion = sum(v['ocf'] for v in vals) / sum(v['consolidated_net_income'] for v in vals)
    leverage = (
        last['interest_debt'] / last['equity'] if {'interest_debt', 'equity'} <= last.keys() else None
    )
    if roic < MIN_ROIC:
        gaps.append(f'三年 ROIC 中位数低于 12%（约 {roic:.2%}）')
    if conversion < MIN_CONVERSION:
        gaps.append(f'三年累计现金转化低于 90%（约 {conversion:.2%}）')
    if leverage is not None and leverage > MAX_LEVERAGE:
        gaps.append(f'有息债务 / 总权益高于 80%（约 {leverage:.2%}）')
    gaps.extend(ev_gaps)
    if gaps or market is None:
        return None, gaps
    norm = median(v['normalized'] for v in series)
    if any(d['cycle_peak'] is True for d in docs) or (
        last['operating_ebit'] > 0
        and last['operating_ebit'] >= D('1.25') * median(v['operating_ebit'] for v in vals)
    ):
        risk.append('可能处于周期高点')
    elif any(d['cycle_peak'] is None for d in docs):
        risk.append('周期位置待核')
    if norm <= 0:
        risk.append('正常化 FCFF 非正')
    p, n, fx = market
    ev = (
        p * n / fx
        + last['interest_debt']
        + last['preferred_equity']
        + last['minority_interest']
        - last['excess_cash']
    )
    if ev <= 0:
        return None, ['EV 非正，收益率不适用']
    row = dict(
        **{k: float(last[k]) for k in EV_FIELDS},
        median_roic=float(roic),
        cash_conversion=float(conversion),
        leverage=float(leverage),
        normalized_fcff=float(norm),
        ev=float(ev),
        fcff_yield=float(norm / ev),
        risks=risk,
        series=[{k: val if isinstance(val, str) else float(val) for k, val in v.items()} for v in series],
        basis='三年合并 FCFF 中位数 / 合并 EV',
        reason='ROIC、现金转化与杠杆三项均达标。',
    )
    return (-norm / ev, row), []
