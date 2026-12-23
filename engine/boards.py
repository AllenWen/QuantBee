"""Admission policy, applied once per security. Only engine.publish persists these views."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import localcontext

from . import factors, reading, routes
from .routes import D

MAX_PRICE = D('.70')
QUOTE_DAYS = 3
FX_DAYS = 5
ANNUAL_DAYS = 550
POLICY = {
    'version': 'qb-admission-v1',
    'max_price_fraction': float(MAX_PRICE),
    'min_margin': float(1 - MAX_PRICE),
    'max_band_multiple': routes.MAX_BAND,
    'duration': '有效期最长一年。新财报、重大事项、股本变化或实质争议须先复核，价格变化不改变经营判断。',
    'rule': '至少一条路线独立复核通过，现价不高于该路线保守每股价值下限的 70%。同一证券只列一次，路线不合并。',
    'scope': '仅限仓库内沪深 A 股与港股通。30% 是准入政策，不是收益承诺。',
}
FRESHNESS = {
    'max_quote_days': QUOTE_DAYS,
    'max_fx_days': FX_DAYS,
    'max_annual_days': ANNUAL_DAYS,
    'market_basis': '发行主体普通股总股本，按证券报价币种分别换算；缺失、停牌或过期暂停。',
}


def age(day, earlier):
    return (date.fromisoformat(day) - date.fromisoformat(earlier)).days


def strict_shares(issuer, securities, prices, day, events):
    # Never invoke the legacy equal-tranche or single A-share fallback for new boards.
    relevant = [prices[sec['ticker']] for sec in securities if sec['ticker'] in prices]
    last_change = max(
        (e['source']['disclosed_on'] for e in events if e['kind'] == 'SHARES_CHANGE'), default=''
    )
    fresh = {
        q['ticker']: q
        for q in relevant
        if age(day, q['price_date']) <= QUOTE_DAYS
        and q['price_date'] >= last_change
        and q.get('total_shares')
    }
    if not fresh:
        return None, '缺少可核验的当期发行主体总股本'
    values = [D(q['total_shares']) for q in fresh.values()]
    # A formal post-action number can supersede the undated master, not a
    # contradictory fresh quote. A bare announcement or price alone cannot.
    disclosed = [
        D(e['total_shares'])
        for e in events
        if e['kind'] == 'SHARES_CHANGE'
        and e['source']['disclosed_on'] == last_change
        and 'total_shares' in e
    ]
    if disclosed:
        values.extend(disclosed)
    elif issuer.get('total_shares'):
        values.append(D(issuer['total_shares']))
    # Explicit local tranches can disprove a total. They never establish one by summing.
    listed = [
        D(q['listing_shares'])
        for q in relevant
        if q.get('listing_shares')
        and age(day, q['price_date']) <= QUOTE_DAYS
        and q['price_date'] >= last_change
    ]
    if (
        len(set(values)) != 1
        or sum(listed) > values[0]
        or (len(listed) < len(securities) and sum(listed) == values[0])
    ):
        return None, '发行主体总股本口径冲突'
    n = values[0]
    if not n or n != int(n):
        return None, '发行主体总股本须为正的整股数'
    return int(n), None


def observation(sec, q, ccy, shares, share_issue, day, events):
    issues = [share_issue] if share_issue else []
    if not ccy:
        issues.append('缺财报币种')
    if not q:
        return None, [*issues, '缺行情']
    if any(e['kind'] == 'SHARES_CHANGE' and e['source']['disclosed_on'] > q['price_date'] for e in events):
        issues.append('股本变化后缺新报价')
    if age(day, q['price_date']) > QUOTE_DAYS:
        issues.append('行情过期')
    trading = sorted(
        (e for e in events if e['ticker'] == sec['ticker']),
        key=lambda e: (e['source']['disclosed_on'], e['kind'] == 'SUSPENSION'),
    )
    if q.get('trading_status') == 'SUSPENDED' or (trading and trading[-1]['kind'] == 'SUSPENSION'):
        issues.append('当前停牌')
    elif q.get('trading_status') != 'TRADING' or (
        trading and trading[-1]['source']['disclosed_on'] > q['price_date']
    ):
        issues.append('缺有效交易状态或复牌后报价')
    fx = D(1)
    if ccy and ccy != sec['currency']:
        data = q.get('fx')
        if not data or data['from_currency'] != ccy:
            issues.append('缺同口径汇率')
        elif age(day, data['fx_date']) > FX_DAYS:
            issues.append('汇率过期')
        else:
            fx = D(data['fx_rate'])
    return (None if issues else (D(q['price']), D(shares), fx)), issues


def history(s, iid):
    reports = sorted(
        (doc for doc in s.route_reports.values() if doc['issuer_id'] == iid),
        key=lambda doc: (doc['route'], doc['decision_as_of'], doc['created_on'], doc['research_id']),
    )
    rows = []
    for doc in reports:
        reviews = sorted(
            (v for v in s.route_reviews.values() if v['research_id'] == doc['research_id']),
            key=lambda v: (v['reviewed_on'], v['review_id']),
        )
        rows.append(
            {
                'report': doc,
                'reviews': reviews,
                'state': routes.state(reviews),
                'current': doc == s.latest_route[(iid, doc['route'])],
            }
        )
    return rows


def holds(item, profile, day, annual, events, latest_reading, last_share_change):
    doc = item['report']
    reasons = []
    if item['state'] != 'APPROVED':
        reasons.append(
            {'DISPUTED': '存在实质争议', 'NEEDS_WORK': '复核要求修订', 'UNREVIEWED': '尚未独立复核'}[
                item['state']
            ]
        )
    if profile['disputed']['active']:
        reasons.append('发行主体既有研究存在实质分歧')
    if doc['conclusion'] != 'SUPPORTED':
        reasons.append('论点未获支持或已撤回')
    if doc['reliability'] != 'ESTIMABLE' or not doc['calculation']:
        reasons.append('暂时估不准')
    if doc['expires_on'] < day:
        reasons.append('研究到期')
    if not latest_reading or latest_reading['reading_id'] != doc['reading_id']:
        reasons.append('原文阅读记录已修订')
    cutoff = doc['decision_as_of']
    if any(f['available_on'] > cutoff for f in profile['financials']) or any(
        f['available_on'] > cutoff for f in annual
    ):
        reasons.append('新财报或财报修订待重审')
    if doc['statement_ids']:
        selected = annual[-len(doc['statement_ids']) :]
        if doc['statement_ids'] != [d['statement_id'] for d in selected]:
            reasons.append('未覆盖最新可用财报')
    if last_share_change > cutoff:
        reasons.append('行情中的总股本变化，须核对权益口径后重新复核')
    claims = [*doc['business'].values(), *doc['argument'].values()]
    cited = {key for claim in claims for key in claim['evidence_ids']}
    addressed = {src['sha256'] for src in doc['evidence'] if src['id'] in cited}
    for event in events:
        if event['ticker']:
            continue
        src = event['source']
        # Merely moving the judgment date forward does not address a new filing.
        if src['disclosed_on'] > cutoff or src['sha256'] not in addressed:
            reasons.append(
                {'MATERIAL': '重大事项', 'FILING': '新财报', 'SHARES_CHANGE': '股本变化'}[event['kind']]
                + '待复核：'
                + event['detail']
            )
    return reasons


def route_view(doc, market, ccy):
    p, n, fx = market
    calc = doc['calculation']
    low, high = D(calc['low']), D(calc['high'])
    floor = low * fx
    paid = p * n
    # Cross multiply; there is no display rounding, local market cap or route averaging here.
    meets = paid <= MAX_PRICE * floor
    if doc['route'] == 'GRAHAM':
        a = doc['assumptions']['low']
        need = paid / fx * (1 + D(a['discount_rate'])) ** a['years']
        price_test = (
            f"按保守等待期 {a['years']} 年，普通股至少须累计收回 {need:,.0f} {ccy} 才能覆盖现价及时间成本。"
        )
    else:
        multiple = D(calc['bridge']['low']['pv_multiple'])
        need = paid / fx / multiple
        price_test = (
            f"沿用下限的增长与折现假设，现价要求起始年度普通股现金至少 {need:,.0f} {ccy}。"
            + doc['argument']['price_test']['text']
        )
    return dict(
        route=doc['route'],
        research_id=doc['research_id'],
        low=float(floor / n),
        high=float(high * fx / n),
        margin=float(1 - paid / floor),
        revisit=float(MAX_PRICE * floor / n),
        meets_policy=meets,
        offering=doc['business']['offering']['text'],
        price_test=price_test,
        decision_as_of=doc['decision_as_of'],
        expires_on=doc['expires_on'],
        **{k: doc['argument'][k]['text'] for k in ('rationale', 'why_wait', 'counter', 'withdraw')},
    )


def exclusion_category(reasons, market_issues):
    if any('冲突' in msg or '整股' in msg or '存托凭证' in msg or '临时旧柜台' in msg for msg in reasons):
        return 'INCONSISTENT'
    if any('不适用' in msg for msg in reasons):
        return 'INAPPLICABLE'
    if any('缺' in msg or '尚未补录' in msg for msg in reasons if msg not in market_issues):
        return 'MISSING'
    if any('非正' in msg or '低于' in msg or '高于' in msg for msg in reasons):
        return 'THRESHOLD'
    if any('停牌' in msg or '过期' in msg or '交易状态' in msg or '股本变化' in msg for msg in reasons):
        return 'PAUSED'
    return 'MISSING'


def assemble(s, profiles, index, day):
    """Attach company views and return the exact rows to publish. Input order is irrelevant."""
    with localcontext() as ctx:
        ctx.prec = 50
        return _assemble(s, profiles, index, day)


def _assemble(s, profiles, index, day):
    latest = index['as_of']
    status = 'STALE' if not latest or age(day, latest) > QUOTE_DAYS else 'READY'
    meta = {'schema_version': '1.0', 'as_of': day, 'market_date': latest, 'status': status}
    research = {**meta, 'policy': {**FRESHNESS, **POLICY}, 'safety': [], 'watch': [], 'paused': []}
    screens = {
        key: {
            **meta,
            'policy': {**FRESHNESS, **factors.POLICY[key]},
            'route': key,
            'rows': [],
            'excluded': [],
            'coverage': {
                'issuers': len(s.issuers),
                'securities': len(s.securities),
                'complete_issuers': 0,
                'market_ready_securities': 0,
            },
        }
        for key in routes.ROUTES
    }
    ranked = defaultdict(list)
    ledger = reading.ledger(s)
    statements, events = defaultdict(list), defaultdict(list)
    for d in s.statements.values():
        statements[d['source']['issuer_id']].append(d)
    statements_with_data = set(statements)
    for e in s.events.values():
        events[e['source']['issuer_id']].append(e)
    for profile in profiles:
        iid = profile['issuer_id']
        ccy = profile['financial_currency']
        secs = profile['securities']
        disclosures = sorted(events[iid], key=lambda e: (e['source']['disclosed_on'], e['event_id']))
        annual = reading.annual(statements[iid], day)
        hist = history(s, iid)
        active = [h for h in hist if h['current']]
        rd = s.latest_reading.get(iid)
        dossier = {
            'as_of': day,
            'reading': rd,
            'history': hist,
            'statements': statements[iid],
            'events': disclosures,
            'securities': [],
        }
        profile['dossier'] = dossier
        last_change = max((s.share_changes.get(sec['ticker'], '') for sec in secs), default='')
        reason_map = {
            h['report']['route']: holds(h, profile, day, annual, disclosures, rd, last_change)
            for h in active
        }
        state = (
            '有争议'
            if any(h['state'] == 'DISPUTED' for h in active) or profile['disputed']['active']
            else '已复核'
            if any(h['state'] == 'APPROVED' for h in active)
            else '待复核'
            if active
            else '待深挖'
            if rd and rd['status'] == 'DEEP_DIVE'
            else '尚无路线研究'
        )
        if rd and rd['status'] == 'DEEP_DIVE':
            ledger['leads'].append(
                {
                    'issuer_id': iid,
                    'name': profile['name'],
                    'ticker': secs[0]['ticker'],
                    'state': state,
                    'reason': rd['reason'],
                    'fact': rd['fact'],
                }
            )
        ordinary = [sec for sec in secs if sec['ticker'] not in s.unsupported_counters]
        shares, share_issue = strict_shares(s.issuers[iid], ordinary, s.prices, day, disclosures)
        financial_issues = []
        if not annual:
            financial_issues.append('缺带原件和附注定位的合并年报')
        else:
            last = annual[-1]
            end = last['source']['period_end']
            if age(day, end) > ANNUAL_DAYS:
                financial_issues.append('年报过期')
            if any(row['period_end'] > end for row in profile['financials']):
                financial_issues.append('新财年尚未补录')
            if any(
                e['kind'] == 'FILING'
                and e['source']['period_end'][4:] == end[4:]
                and e['source']['disclosed_on'] > last['available_on']
                for e in disclosures
            ):
                financial_issues.append('年报或修订尚未补录')
        if not financial_issues and not profile['is_financial_or_reit']:
            for key, screen in screens.items():
                if factors.complete(key, annual):
                    screen['coverage']['complete_issuers'] += 1
        for sec in secs:
            ticker = sec['ticker']
            q = s.prices.get(ticker)
            market, market_issues = observation(sec, q, ccy, shares, share_issue, day, disclosures)
            if ticker in s.unsupported_counters:
                market = None
                market_issues.append(s.unsupported_counters[ticker])
            base = {'ticker': ticker, 'issuer_id': iid, 'name': profile['name']}
            common = dict(
                **base,
                currency=sec['currency'],
                price=q['price'] if q else None,
                price_date=q['price_date'] if q else None,
                total_shares=shares,
                financial_currency=ccy,
                fx=q.get('fx') if q and sec['currency'] != ccy else None,
            )
            view = {
                'ticker': ticker,
                'total_shares': shares,
                'research_state': state,
                'routes': [],
                'paused': [],
                'factors': {},
                'market_issues': market_issues,
                'trading_status': q.get('trading_status', 'UNKNOWN') if q else 'UNKNOWN',
                'listing_shares': q.get('listing_shares') if q else None,
            }
            dossier['securities'].append(view)
            for h in active:
                doc = h['report']
                reasons = reason_map[doc['route']] + financial_issues + market_issues
                if q and q['price_date'] < doc['decision_as_of']:
                    reasons.append('报价早于研究基准日')
                if reasons:
                    paused = {
                        'ticker': ticker,
                        'route': doc['route'],
                        'research_id': doc['research_id'],
                        'reasons': reasons,
                    }
                    view['paused'].append(paused)
                    research['paused'].append(paused)
                else:
                    view['routes'].append(route_view(doc, market, ccy))
            if view['routes']:
                bucket = 'safety' if any(v['meets_policy'] for v in view['routes']) else 'watch'
                research[bucket].append({**common, 'routes': view['routes']})
            # Independent of the research branches above: neither a veto nor an admission ticket.
            for key, fn in (('GRAHAM', factors.graham), ('BUFFETT', factors.buffett)):
                if market is not None:
                    screens[key]['coverage']['market_ready_securities'] += 1
                if profile['is_financial_or_reit']:
                    result, reasons = None, ['金融、地产或 REIT 不适用合并工商口径']
                else:
                    result, reasons = (None, []) if financial_issues else fn(annual, market)
                    reasons = reasons + financial_issues + market_issues
                if reasons:
                    row = dict(
                        **base,
                        reasons=reasons,
                        research_state=state,
                        category=exclusion_category(reasons, market_issues),
                        price_date=q['price_date'] if q else None,
                        available_on=annual[-1]['available_on'] if annual else None,
                    )
                    screens[key]['excluded'].append(row)
                else:
                    sort_key, metrics = result
                    window = annual[-1:] if key == 'GRAHAM' else annual[-3:]
                    row = dict(
                        **common,
                        **metrics,
                        research_state=state,
                        period_end=annual[-1]['source']['period_end'],
                        available_on=max(d['available_on'] for d in window),
                    )
                    ranked[key].append((sort_key, ticker, row))
                view['factors'][key] = row
    for key, screen in screens.items():
        for rank, (_, _, row) in enumerate(sorted(ranked[key]), 1):
            row['rank'] = rank
            screen['rows'].append(row)
        screen['excluded'].sort(key=lambda r: r['ticker'])
    for bucket in ('safety', 'watch', 'paused'):
        research[bucket].sort(key=lambda r: r['ticker'])
    research['coverage'] = {
        'issuers': len(s.issuers),
        'securities': len(s.securities),
        'readings': ledger['read_count'],
        'leads': len(ledger['leads']),
        'reports': len(s.latest_route),
        'statements': len(s.statements),
        'issuers_with_statements': len(s.issuers.keys() & statements_with_data),
        'next_issuer_id': ledger['next_issuer_id'],
        'next_name': ledger['next_name'],
        'next_package': next((p['package_id'] for p in ledger['packages'] if p['next_issuer_id']), None),
        'graham': len(screens['GRAHAM']['rows']),
        'buffett': len(screens['BUFFETT']['rows']),
    }
    # Keep the front page small: no multi-MB exclusion lists, new ranking or
    # promotion of leads to the independently reviewed safety/watch lists.
    research['preview'] = {
        'leads': ledger['leads'][:3],
        **{
            key.lower(): {
                'complete_issuers': screen['coverage']['complete_issuers'],
                'rows': screen['rows'][:4],
            }
            for key, screen in screens.items()
        },
    }
    return {
        'research': research,
        'graham': screens['GRAHAM'],
        'buffett': screens['BUFFETT'],
        'ledger': ledger,
    }
