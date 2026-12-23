"""Explicitly synthetic, temporary disclosures. No writes to the checkout or web assets."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from engine import publish, records
from tests.test_records import base_world, write

DAY = '2026-12-23'
CUT = '2026-12-01'
SHARES = 100
A = '000001.SZ'
H = '00001.HK'


def source(root, name='fy25', disclosed='2026-04-20', end='2025-12-31'):
    content = b'%PDF-1.4 test only ' + name.encode()
    sha = hashlib.sha256(content).hexdigest()
    (root / 'sources' / f'{sha}.pdf').write_bytes(content)
    return {
        'id': name,
        'issuer_id': 'alpha',
        'kind': 'STATUTORY',
        'attribution': 'DISCLOSURE',
        'title': f'甲公司合并年报 {name}',
        'publisher': '甲公司',
        'period_end': end,
        'currency': 'CNY',
        'unit': 'UNIT',
        'disclosed_on': disclosed,
        'sha256': sha,
        'locator': '第 17 页，附注 6：在保阀门',
        'url': f'https://static.cninfo.com.cn/example/{name}.pdf',
    }


def world(root: Path, *, hk=True):
    assert root.resolve() != records.DATA.resolve()
    base_world(root)
    if hk:
        write(
            root / 'securities' / f'{H}.json',
            {
                'issuer_id': 'alpha',
                'ticker': H,
                'exchange': 'HKEX',
                'market': 'HK_CONNECT',
                'currency': 'HKD',
                'track': 'OTHER',
            },
        )
        quote(root, H, 8.75)
    quote(root, A, 7)
    return root


def quote(root, ticker, price, day='2026-12-22', **changes):
    hk = ticker == H
    q = {
        'ticker': ticker,
        'price_date': day,
        'price': price,
        'currency': 'HKD' if hk else 'CNY',
        'shares_outstanding': 5 if hk else 95,
        'listing_shares': 5 if hk else 95,
        'total_shares': SHARES,
        'trading_status': 'TRADING',
        'price_source': 'test',
        'share_unit': 'SHARE',
        'price_unit': 'PER_SHARE',
    }
    if hk:
        q['fx'] = {'from_currency': 'CNY', 'fx_rate': 1.25, 'fx_date': day, 'fx_source': 'test'}
    q.update(changes)
    write(root / 'prices' / ticker / f'{day}.json', {k: v for k, v in q.items() if v is not None})


def reading(root, state='DEEP_DIVE'):
    from engine import reading as book

    roster = book.freeze(root, CUT)
    obj = {
        'reading_id': 'rd-01',
        'parent_reading_id': None,
        'roster_version': roster['roster_version'],
        'package_id': 'p-0001',
        'issuer_id': 'alpha',
        'decision_as_of': CUT,
        'read_on': CUT,
        'status': state,
        'agent': 'reader',
        'reason': '需查核检修时阀门停机与备品的真实更换成本。',
        'fact': '甲公司在保的 44 台耐酸阀须每 90 天重新做密封试验。',
        'source': source(root),
    }
    if state == 'NEEDS_SOURCE':
        obj.update(source=None, fact=None, reason='未找到含阀门分部附注的年度报告原件。')
    return obj


def statement(root, year=2025, **changes):
    values = {
        'current_assets': 1600,
        'total_liabilities': 400,
        'senior_claims_ex_liabilities': 100,
        'receivables': 200,
        'inventories': 100,
        'restricted_cash': 100,
        'consolidated_net_income': 100,
        'ocf': 140,
        'maintenance_capex': 20,
        'growth_capex': 10,
        'non_common_cash': 10,
        'diluted_shares': 100,
        'operating_ebit': 200,
        'tax_rate': 0.25,
        'da': 10,
        'capex': 30,
        'operating_wc_change': 10,
        'average_invested_capital': 1000,
        'interest_debt': 100,
        'equity': 1000,
        'preferred_equity': 40,
        'minority_interest': 60,
        'excess_cash': 100,
    }
    values.update(changes)
    src = source(root, f'fy{year % 100}', f'{year + 1}-04-20', f'{year}-12-31')
    return {
        'statement_id': 'st-' + str(year),
        'source': src,
        'agent': 'archivist',
        'basis': 'CONSOLIDATED_FY',
        'available_on': src['disclosed_on'],
        'cycle_peak': False,
        'values': values,
        'locators': {k: f'合并报表第 {i + 1} 页，{k}' for i, k in enumerate(values)},
    }


def put(root, kind, obj):
    who = obj.get('agent') or obj.get('author_agent') or obj['reviewer_agent']
    return records.submit(root, kind, obj, who)


def prep(root, years=(2023, 2024, 2025), **changes):
    put(root, 'reading', reading(root))
    for year in years:
        put(root, 'statement', statement(root, year, **changes))


def thesis(root, route='GRAHAM', *, rid=None, parent=None, extra=None):
    s = records.load(root)
    g = route == 'GRAHAM'
    ids = ['st-2025'] if g else ['st-2023', 'st-2024', 'st-2025']
    evidence = [s.statements[i]['source'] for i in ids]

    def claim(text):
        return {'text': text, 'evidence_ids': ['fy25']}

    business = {
        k: claim(v)
        for k, v in {
            'offering': '出售带校验证书的耐酸阀，安装以后每季按台收密封试验费。',
            'user': '化工厂的检修班组使用阀门。',
            'buyer': '安全总工审批备品名录。',
            'payer': '工厂设备部按季付款。',
            'why_pay': '检修窗口只有八小时，重新送样可能错过开机。',
            'unit_cash': '每台检测费扣工时与胶圈后才是现金。',
            'growth_cost': '新增站点先垫付胶圈备件和两班检修工工资。',
            'moat': '停机事故由签字人负责，使替换须先跑完整检修周期。',
            'alternative': '也可能是首批阀门仍在三年保修期，出保便可替换。',
            'test': '对照出保后无强制采购条款的自由续费率。',
            'to_common': '分红前还要核对子公司少数股东的优先分配权。',
        }.items()
    }
    argument = {
        'rationale': '市场把停建新站等同于存量检测费也会消失。',
        'why_wait': '在保阀门逐季出保，可以观察首批自由续单。',
        'counter': '厂方新获检验资质，已经能自己做密封试验。',
        'withdraw': '若两处主站连续两季改为自检则撤回。',
        'downside': '客户自行检测使两处服务站无法摊薄工时。',
        'sensitivity': '最敏感的是大客户应收账款，而非胶圈价格。',
    }
    if g:
        argument.update(
            collections='核对两处服务站应收的期后回款。',
            inventory='库存通用密封件可异地调拨。',
            restrictions='履约保证金按受限现金单列，不计回收。',
            priority_claims='优先股及少数权益未计入总负债。',
            distribution='站点出售交割后根据已批准议案派特别股息。',
            waiting_cost='等待交割期间停开新站，老站覆盖工资。',
            largest_loss='大额履约保证金可能无法解除冻结。',
        )
        low = {
            'receivables_rate': 1,
            'inventory_rate': 1,
            'restricted_rate': 0,
            'other_rate': 1,
            'taxes': 0,
            'disposal_cost': 0,
            'annual_burn': 0,
            'years': 2,
            'payout_rate': 1,
            'discount_rate': 0,
        }
        high = {**low, 'restricted_rate': 0.5, 'years': 1}
    else:
        argument.update(
            customer_cohorts='新装收阀门款，存量按季收密封费。',
            reinvestment='新站须用单站现金回本期检验，不沿用老站利润率。',
            capex_split='换检测台用于维持，新站另列增长支出。',
            cycle='三个年度横跨下游开工收缩及恢复。',
            price_test='检验当前价格需要多少出保检测费才能覆盖资本成本。',
        )
        low = {'cash_factor': 1, 'growth': 0, 'discount_rate': 0.10}
        high = {'cash_factor': 1, 'growth': 0.04, 'discount_rate': 0.09}
    doc = {
        'schema_version': '3.0',
        'research_id': rid or route.lower(),
        'parent_research_id': parent,
        'revision_note': '重新核对出保与发货口径。' if parent else None,
        'reading_id': 'rd-01',
        'author_agent': 'analyst',
        'issuer_id': 'alpha',
        'route': route,
        'created_on': '2026-12-02',
        'decision_as_of': CUT,
        'expires_on': '2027-03-01',
        'conclusion': 'SUPPORTED',
        'reliability': 'ESTIMABLE',
        'moat_trend': 'WEAK' if g else 'STABLE',
        'evidence': evidence,
        'business': business,
        'argument': {k: claim(v) for k, v in argument.items()},
        'to_verify': ['尚未访谈厂方安全总工。'],
        'knowledge_scope': '已见年报与当前股价，未见其他人的报告。',
        'statement_ids': ids,
        'assumptions': {'low': low, 'high': high},
    }
    doc.update(extra or {})
    doc['calculation'] = records.calculate(s, doc)
    return doc


def review(root, doc, verdict='APPROVE', reviewer='checker'):
    rid = doc['research_id']
    s = records.load(root)
    return {
        'schema_version': '3.0',
        'review_id': f'{rid}-{reviewer}',
        'reviewer_agent': reviewer,
        'research_id': rid,
        'content_sha256': records.digest(root / 'reports' / f'{rid}.json'),
        'reviewed_on': '2026-12-03',
        'checked_sources': deepcopy(doc['evidence']),
        'checked_amounts': {key: deepcopy(s.statements[key]['values']) for key in doc['statement_ids']},
        'checks': {
            k: {'passed': True, 'note': '另开原件重查密封试验的合同条款和分配顺序。'}
            for k in ('original', 'assumptions', 'calculation', 'counter', 'specificity')
        },
        'recalculation': deepcopy(doc['calculation']),
        'verdict': verdict,
        'judgement': '已逐项核对原文，厂方取得检测资质仍是最大风险。',
        'unresolved': [] if verdict == 'APPROVE' else ['履约保证金是否能收回尚存在实质分歧。'],
    }


def approve(root, route='GRAHAM', **kwargs):
    doc = thesis(root, route, **kwargs)
    put(root, 'report', doc)
    put(root, 'review', review(root, doc))
    return doc


def emit_e2e():
    # The browser intercepts these responses in memory. Never copy them to web/public or out/.
    import contextlib
    import io

    with TemporaryDirectory() as tmp, patch.object(records, 'today', return_value=DAY):
        root = world(Path(tmp))
        prep(root)
        approve(root)
        approve(root, 'BUFFETT')
        quote(root, H, 10)
        with contextlib.redirect_stdout(io.StringIO()):
            assert publish.main(['--data-dir', tmp]) == 0
        with contextlib.redirect_stdout(io.StringIO()) as status:
            assert publish.main(['--data-dir', tmp, '--web-status']) == 0
        docs = {'/data/status.json': json.loads(status.getvalue())}
        for p in [*root.glob('public/**/*.json'), *root.glob('companies/*.json')]:
            docs['/data/' + str(p.relative_to(root))] = records.read(p)
        print(json.dumps(docs, ensure_ascii=False))


if __name__ == '__main__':
    emit_e2e()
