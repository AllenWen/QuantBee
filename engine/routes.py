"""One research file = one falsifiable argument and one reproducible equity interval.

The two routes share source checks, not assumptions, denominators, or votes. There
is no market observation in a research calculation (including its share history).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, localcontext
from statistics import median

from . import reading
from . import records as r

ROUTES = ('GRAHAM', 'BUFFETT')
GRAHAM_FIELDS = {
    'current_assets',
    'receivables',
    'inventories',
    'restricted_cash',
    'total_liabilities',
    'senior_claims_ex_liabilities',
}
BUFFETT_FIELDS = {'ocf', 'maintenance_capex', 'growth_capex', 'capex', 'non_common_cash', 'diluted_shares'}
MAX_BAND = 2


def D(value):
    return Decimal(str(value))


def exact(value):
    if isinstance(value, Decimal):
        return format(value, 'f')
    if isinstance(value, dict):
        return {k: exact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [exact(v) for v in value]
    return value


def ncav(v):
    return v['current_assets'] - v['total_liabilities'] - v['senior_claims_ex_liabilities']


def realization(v, scenario):
    """The four pools are disjoint. All booked liabilities have already left NCAV."""
    a = {k: D(x) for k, x in scenario.items()}
    other = v['current_assets'] - v['receivables'] - v['inventories'] - v['restricted_cash']
    losses = {
        'receivables': v['receivables'] * (1 - a['receivables_rate']),
        'inventory': v['inventories'] * (1 - a['inventory_rate']),
        'restricted_cash': v['restricted_cash'] * (1 - a['restricted_rate']),
        'other': other * (1 - a['other_rate']),
        'taxes': a['taxes'],
        'disposal_cost': a['disposal_cost'],
        'burn': a['annual_burn'] * a['years'],
    }
    residual = max(D(0), ncav(v) - sum(losses.values()))
    losses['not_distributed'] = residual * (1 - a['payout_rate'])
    proceeds = residual * a['payout_rate']
    value = proceeds / (1 + a['discount_rate']) ** int(a['years'])
    losses['time_cost'] = proceeds - value
    return {
        'value': value,
        'costs': losses,
        'largest': max(losses, key=losses.get) if any(losses.values()) else None,
        'ncav': ncav(v),
        'distribution': proceeds,
        'years': scenario['years'],
    }


def compound(series, scenario):
    """Cash after both kinds of capex. No leverage-up, excess cash add-back or growth perpetuity."""
    a = {k: D(x) for k, x in scenario.items()}
    cash = [v['ocf'] - v['maintenance_capex'] - v['growth_capex'] - v['non_common_cash'] for v in series]
    per_share = [n / v['diluted_shares'] for n, v in zip(cash, series)]
    # A historical median on its own must not hide dilution. Apply the tighter of the two anchors.
    anchor = min(median(cash), median(per_share) * series[-1]['diluted_shares'])
    r.require(anchor > 0, '缺少正的跨周期普通股现金锚，暂不能估值')
    base = anchor * a['cash_factor']
    multiple = sum(((1 + a['growth']) / (1 + a['discount_rate'])) ** i for i in range(1, 6))
    multiple += ((1 + a['growth']) / (1 + a['discount_rate'])) ** 5 / a['discount_rate']
    return {
        'value': base * multiple,
        'annual_cash': cash,
        'annual_cash_per_share': per_share,
        'normalized_cash': anchor,
        'base_cash': base,
        'pv_multiple': multiple,
    }


def check_argument(s, doc):
    iid, cutoff = doc['issuer_id'], doc['decision_as_of']
    r.require(iid in s.issuers, '未知研究主体')
    read = s.readings.get(doc['reading_id'])
    r.require(
        read
        and read['issuer_id'] == iid
        and read['status'] == 'DEEP_DIVE'
        and read['decision_as_of'] <= cutoff
        and read['read_on'] <= doc['created_on'],
        '须关联本主体基准日前的正式原文深挖记录',
    )
    r.require(
        cutoff <= doc['created_on'] <= r.today() and doc['created_on'] <= doc['expires_on'], '研究日期无效'
    )
    r.require(
        (date.fromisoformat(doc['expires_on']) - date.fromisoformat(cutoff)).days <= 365,
        '研究有效期最长一年',
    )
    by_id, originals, urls, locations = {}, {}, {}, set()
    for src in doc['evidence']:
        reading.check_source(s, src, cutoff)
        # Different pages of one PDF can back a segment description and consolidated figures.
        # Keep both locators, never let a second reference change the original's provenance.
        sha, url = src['sha256'], src['url']
        origin = reading.origin(src)
        loc = (sha, src['locator'])
        r.require(
            src['id'] not in by_id
            and loc not in locations
            and originals.setdefault(sha, origin) == origin
            and urls.setdefault(url, sha) == sha,
            '重复定位或同一原件的披露主体、日期、摘要有冲突',
        )
        locations.add(loc)
        r.require(
            (src['attribution'] == 'COUNTERPARTY') == (src['issuer_id'] != iid),
            '交叉证据必须来自另一披露主体',
        )
        by_id[src['id']] = src
    r.require(read['source'] in doc['evidence'], '必须重新核实并包含阅读记录对应原件')
    for claim in (*doc['business'].values(), *doc['argument'].values()):
        r.require(set(claim['evidence_ids']) <= by_id.keys(), '判断引用未知原件')
        if any(by_id[k]['attribution'] == 'COMPANY_CLAIM' for k in claim['evidence_ids']):
            r.require('公司称' in claim['text'], '自述不得作为独立证实，须标明公司称')
    b = doc['business']
    r.require(
        len({b[k]['text'].strip() for k in ('moat', 'alternative', 'test')}) == 3,
        '竞争机制、相反解释和区分证据不可相同',
    )
    if doc['conclusion'] == 'SUPPORTED':
        r.require(
            doc['assumptions'] and doc['reliability'] == 'ESTIMABLE', '参数敏感或缺少估值不能支持入选'
        )
        if doc['route'] == 'BUFFETT':
            r.require(doc['moat_trend'] not in ('WEAK', 'UNCERTAIN'), '复利路线必须证明竞争优势')


def calculate(s, doc):
    r.validate('route_report', {**doc, 'calculation': None})
    check_argument(s, doc)
    g = doc['route'] == 'GRAHAM'
    ids = doc['statement_ids']
    if doc['assumptions'] is None:
        r.require(not ids, '无法估值时只归档原文，不绑定虚拟计算')
        return None
    r.require(doc['reliability'] == 'ESTIMABLE', '敏感或无法估值时不得给出貌似可靠的金额区间')
    r.require(
        not s.issuers[doc['issuer_id']]['is_financial_or_reit'], '特殊行业不适用本版股东现金或资产模型'
    )
    r.require(
        len(ids) == 1 if g else (3 <= len(ids) <= 9 and len(ids) % 2 == 1),
        '回收法用一期；复利法用连续三、五、七或九个跨周期财年',
    )
    statements = []
    for key in ids:
        row = s.statements.get(key)
        r.require(
            row and row['source']['issuer_id'] == doc['issuer_id'] and row['source'] in doc['evidence'],
            f'{key}: 财报补录未绑定本公司同一原件、期间、定位和币种',
        )
        r.require(row['available_on'] <= doc['decision_as_of'], f'{key}: 财报可用日晚于判断基准日')
        missing = (GRAHAM_FIELDS if g else BUFFETT_FIELDS) - row['values'].keys()
        r.require(not missing, f'{key}: 缺少金额 {sorted(missing)}')
        statements.append(row)
    r.require(reading.consecutive(statements), '不得跳过中间财年、倒序或重复使用财年')
    with localcontext() as ctx:
        ctx.prec = 50
        series = [reading.amounts(d) for d in statements]
        bridge = {
            case: realization(series[-1], params) if g else compound(series, params)
            for case, params in doc['assumptions'].items()
        }
        low, high = bridge['low']['value'], bridge['high']['value']
        r.require(low <= high, '情景上下限颠倒')
        r.require(low > 0 and high <= MAX_BAND * low, '价值对参数过于敏感，暂不能可靠估值')
        return exact(
            {
                'formula': 'qb-realization-v1' if g else 'qb-compound-v1',
                'currency': statements[-1]['source']['currency'],
                'unit': 'UNIT',
                'low': low,
                'high': high,
                'statement_sha256': {k: r.digest(s.root / 'statements' / f'{k}.json') for k in ids},
                'bridge': bridge,
            }
        )


def audit_report(s, doc):
    r.validate('route_report', doc)
    key = (doc['issuer_id'], doc['route'])
    previous = s.latest_route.get(key)
    r.require(
        doc['parent_research_id'] == (previous and previous['research_id']), '必须追加到该路线的最新版本'
    )
    if previous:
        r.require(
            doc['revision_note']
            and doc['created_on'] >= previous['created_on']
            and doc['decision_as_of'] >= previous['decision_as_of'],
            '修订必须说明如何处理前版及其反证，日期不可回退',
        )
    r.require(doc['calculation'] == calculate(s, doc), '区间与原文、附注金额或程序复算不符')


def audit_review(s, v):
    r.validate('route_review', v)
    rid = v['research_id']
    doc = s.route_reports.get(rid)
    r.require(doc, f'{rid}: 缺少通过校验的对应路线研究')
    r.require(v['reviewer_agent'] != doc['author_agent'], '研究者不得复核自己的报告')
    r.require(v['content_sha256'] == r.digest(s.root / 'reports' / f'{rid}.json'), '内容哈希不匹配')
    r.require(doc['created_on'] <= v['reviewed_on'] <= r.today(), '复核日期无效')
    r.require(
        sorted(v['checked_sources'], key=lambda x: x['id'])
        == sorted(doc['evidence'], key=lambda x: x['id']),
        '逐份原文、定位、期间、单位及币种核对不符',
    )
    if v['checks']['original']['passed']:
        r.require(
            v['checked_amounts'] == {k: s.statements[k]['values'] for k in doc['statement_ids']},
            '逐项原文金额不符',
        )
    if v['checks']['calculation']['passed']:
        r.require(v['recalculation'] == doc['calculation'], '独立复算不一致')
    if v['verdict'] == 'APPROVE':
        r.require(
            all(item['passed'] for item in v['checks'].values()) and not v['unresolved'],
            '检查未全部通过或有未解决分歧，不可批准',
        )
    else:
        r.require(v['unresolved'], '需具体说明补正项或实质争议')


def state(reviews):
    verdicts = {v['verdict'] for v in reviews}
    if 'DISPUTED' in verdicts:
        return 'DISPUTED'
    if 'NEEDS_WORK' in verdicts:
        return 'NEEDS_WORK'
    return 'APPROVED' if 'APPROVE' in verdicts else 'UNREVIEWED'
