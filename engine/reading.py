"""Immutable roster, first-hand readings, statement extracts and material disclosures.

Legacy scans are intentionally not an input to the cursor.  No network, work assignment
or writes to publication paths here.  A freeze is the only roster writer.
"""

from __future__ import annotations

import hashlib
import itertools
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

from . import records as r
from .citations import is_banned_citation_url

SIZE = 50


def version(body):
    return hashlib.sha256(r.encode(body)).hexdigest()


def roster(issuers, day, register=None):
    r.require(date.fromisoformat(day).isoformat() == day <= r.today(), '无效或未来名册日期')
    body = {
        'order': 'issuer_id_asc',
        'package_size': SIZE,
        'issuer_ids': sorted(issuers),
        'decision_as_of': day,
    }
    if register:
        body['register_sha256'] = register
    return {**body, 'roster_version': version(body)}


def freeze(root: Path, day: str):
    with r.locked(root):
        snapshot = r.load(root)
        r.require(
            not snapshot.register or snapshot.registers[snapshot.register] <= day,
            '不能使用基准日后的登记表',
        )
        doc = roster(snapshot.issuers, day, snapshot.register)
        r.validate('roster', doc)
        r.save(root / 'rosters' / f"{doc['roster_version']}.json", r.encode(doc), append=True)
    return doc


def current(s, as_of=None):
    r.require(
        not as_of or not s.register or as_of >= s.registers[s.register],
        '不能引用基准日后的登记表，历史回放请使用 --roster-version',
    )
    ids = sorted(s.issuers)
    candidates = [
        v
        for v in s.rosters.values()
        if v['issuer_ids'] == ids
        and v.get('register_sha256') == s.register
        and (not as_of or v['decision_as_of'] == as_of)
    ]
    return (
        max(candidates, key=lambda v: v['decision_as_of'])
        if candidates
        else roster(ids, as_of or r.today(), s.register)
    )


def package_id(index):
    return f'p-{index // SIZE + 1:04d}'


def origin(src):
    # One document may have many locators, periods, display units and attributions.
    return tuple(src[k] for k in ('issuer_id', 'publisher', 'kind', 'disclosed_on', 'url'))


def remember_source(s, src):
    """Only index accepted records. A rejected submission cannot poison unrelated readings."""
    s.source_origins[src['sha256']] = origin(src)
    s.source_hashes[src['url']] = src['sha256']


def check_source(s, src, deadline, *, owner=None):
    """Same offline trust boundary for readings, adverse events and research."""
    iid, key, sha = src['issuer_id'], src['id'], src['sha256']
    r.require(iid in s.issuers and (owner is None or iid == owner), f'{key}: 原件披露主体不符')
    r.require(
        src['period_end'] <= src['disclosed_on'] <= deadline <= r.today(),
        f'{key}: 期间或披露日晚于判断基准日',
    )
    link = urlsplit(src['url'])
    host = (link.hostname or '').lower().rstrip('.')
    allowed = (*r.OFFICIAL, *s.issuers[iid]['ir_hosts'])
    r.require(
        not is_banned_citation_url(src['url'])
        and not link.username
        and not link.password
        and link.port in (None, 80, 443)
        and link.scheme in ('http', 'https')
        and any(host == h or host.endswith('.' + h) for h in allowed)
        and link.path.strip('/')
        and '\\' not in src['url'],
        f'{key}: 必须引用一手原文',
    )
    r.require(
        not any(t in src['locator'].lower() for t in ('data/', 'working_capital', '快照', '财务摘要')),
        f'{key}: 快照不能替代原文定位',
    )
    r.require(
        src['kind'] != 'IR' or src['attribution'] in ('COMPANY_CLAIM', 'COUNTERPARTY'),
        f'{key}: 公司自述须标为公司称',
    )
    r.require(
        s.source_origins.get(sha, origin(src)) == origin(src)
        and s.source_hashes.get(src['url'], sha) == sha,
        f'{key}: 同一原件的披露主体、日期、URL 或 SHA-256 有冲突',
    )
    path = s.root / 'sources' / f'{sha}.pdf'
    r.require(path.is_file() and r.digest(path) == sha, f'{key}: 原文缺失或 SHA-256 不匹配，需 {sha}.pdf')
    with path.open('rb') as fh:
        r.require(fh.read(5) == b'%PDF-', f'{key}: 文件不是 PDF 原件')


def audit_reading(s, doc):
    iid = doc['issuer_id']
    frozen = s.rosters.get(doc['roster_version'])
    r.require(frozen and iid in frozen['issuer_ids'] and iid in s.issuers, f'{iid}: 未冻结的名册或未知主体')
    r.require(
        package_id(frozen['issuer_ids'].index(iid)) == doc['package_id'], f'{iid}: 主体不在该工作包内'
    )
    r.require(
        frozen['decision_as_of'] == doc['decision_as_of'] <= doc['read_on'] <= r.today(),
        f'{iid}: 基准日不符或阅读日在未来',
    )
    prior = s.latest_reading.get(iid)
    r.require(
        doc['parent_reading_id'] == (prior and prior['reading_id'])
        and (
            not prior
            or (doc['read_on'] >= prior['read_on'] and doc['decision_as_of'] >= prior['decision_as_of'])
        ),
        f'{iid}: 必须追加到最新阅读记录',
    )
    if doc['status'] != 'NEEDS_SOURCE':
        src = doc['source']
        check_source(s, src, doc['decision_as_of'], owner=iid)
        r.require(src['attribution'] != 'COUNTERPARTY', '本公司披露不能作为第三方证实')
        r.require(src['attribution'] != 'COMPANY_CLAIM' or '公司称' in doc['fact'], '自述须标明公司称')
        r.require(
            not any(x['fact'] == doc['fact'] and x['issuer_id'] != iid for x in s.readings.values()),
            f'{iid}: 不能批量复制其他公司的事实',
        )


def amounts(doc):
    """Convert money once. A ratio is never a percent or a monetary amount; shares are individual."""
    scale = r.SCALES[doc['source']['unit']]
    return {
        k: Decimal(str(v)) * (1 if k in ('tax_rate', 'diluted_shares') else scale)
        for k, v in doc['values'].items()
    }


def audit_statement(s, doc):
    src = doc['source']
    iid, end = src['issuer_id'], src['period_end']
    check_source(s, src, doc['available_on'])
    r.require(src['kind'] == 'STATUTORY' and src['attribution'] == 'DISCLOSURE', '财务补录只接受法定披露')
    r.require(
        iid in s.financials and src['currency'] == s.financials[iid]['currency'], '补录与财报币种不符'
    )
    r.require(doc['locators'].keys() == doc['values'].keys(), '每项补录均须有附注定位')
    r.require(
        not any(
            d['source']['issuer_id'] == iid
            and d['source']['period_end'] == end
            and d['available_on'] == doc['available_on']
            for d in s.statements.values()
        ),
        f'{iid}: 同一财年同一可用日存在重复版本',
    )
    v = amounts(doc)
    parts = ('receivables', 'inventories', 'restricted_cash')
    if 'current_assets' in v:
        r.require(sum(v[k] for k in parts if k in v) <= v['current_assets'], '资产分项重叠或超过流动资产')
    if {'maintenance_capex', 'growth_capex', 'capex'} <= v.keys():
        r.require(v['maintenance_capex'] + v['growth_capex'] == v['capex'], '维持及增长开支与总支出不符')
    if 'senior_claims_ex_liabilities' in v:
        # A disclosed component is already a lower bound. Missing components cannot
        # be treated as zeros to fill a missing total or complete an EV calculation.
        known = [v[k] for k in ('preferred_equity', 'minority_interest') if k in v]
        r.require(
            not known or sum(known) <= v['senior_claims_ex_liabilities'],
            '负债外优先索偿未覆盖优先股和少数权益',
        )
    if {'interest_debt', 'total_liabilities'} <= v.keys():
        r.require(v['interest_debt'] <= v['total_liabilities'], '有息债务超过总负债')


def annual(statements, cutoff):
    """Latest *available* version per fiscal year. Never splice fields from different filings."""
    by_end = {}
    for doc in sorted(statements, key=lambda d: d['available_on']):
        if doc['available_on'] <= cutoff:
            by_end[doc['source']['period_end']] = doc
    return [by_end[k] for k in sorted(by_end)]


def consecutive(docs):
    ends = [date.fromisoformat(d['source']['period_end']) for d in docs]
    return all(350 <= (b - a).days <= 380 for a, b in itertools.pairwise(ends))


def audit_event(s, doc):
    src = doc['source']
    check_source(s, src, r.today())
    r.require(src['attribution'] != 'COUNTERPARTY', '事项应绑定本主体的正式披露')
    if doc['kind'] != 'MATERIAL':
        r.require(
            src['kind'] in ('STATUTORY', 'EXCHANGE', 'REGULATOR') and src['attribution'] == 'DISCLOSURE',
            '股本、财报、停复牌须有法定、交易所或监管原件，不能仅凭公司自述',
        )
    is_trading = doc['kind'] in ('SUSPENSION', 'RESUMPTION')
    ticker = doc['ticker']
    r.require(bool(ticker) == is_trading, '停复牌按证券；财报、股本与重大事项按发行主体')
    if ticker:
        r.require(s.securities.get(ticker, {}).get('issuer_id') == src['issuer_id'], '停复牌证券归属不一致')


def accept(s, kind, doc):
    if kind == 'roster':
        key = doc.get('register_sha256')
        r.require(
            not key or (key in s.registers and s.registers[key] <= doc['decision_as_of']),
            '缺当期身份登记表',
        )
        scope = s.register_views[key][0]
        r.require(doc == roster(scope, doc['decision_as_of'], key), '名册不完整、版本摘要或顺序不符')
        s.rosters[doc['roster_version']] = doc
    elif kind == 'reading':
        audit_reading(s, doc)
        s.readings[doc['reading_id']] = doc
        s.latest_reading[doc['issuer_id']] = doc
    elif kind == 'statement':
        audit_statement(s, doc)
        s.statements[doc['statement_id']] = doc
    elif kind == 'event':
        audit_event(s, doc)
        s.events[doc['event_id']] = doc
    if doc.get('source'):
        remember_source(s, doc['source'])


def chain(rows, parent):
    """Parents first, independent of file creation order and filenames. Ties never decide an admission."""
    children = defaultdict(list)
    for key, row in rows.items():
        children[row.get(parent)].append(key)
    pending = list(children[None])
    seen = set()
    for key in pending:
        seen.add(key)
        yield key, rows[key]
        pending.extend(children[key])
    for key in sorted(set(rows) - seen):
        yield key, rows[key]  # broken link/cycle: audit rejects it, no implicit root


def collect(s):
    for kind, key in [
        ('roster', 'roster_version'),
        ('statement', 'statement_id'),
        ('event', 'event_id'),
        ('reading', 'reading_id'),
    ]:
        folder = kind + 's'
        rows = {}
        for path in sorted((s.root / folder).rglob('*.json')):
            try:
                obj = r.read(path)
                r.validate(kind, obj, path)
                r.require(path == s.root / folder / f'{obj[key]}.json', f'{path}: 文件名必须匹配 {key}')
                rows[path.stem] = obj
            except (ValueError, OSError) as exc:
                s.rejected[str(path.relative_to(s.root))] = str(exc)
        ordered = chain(rows, 'parent_reading_id') if kind == 'reading' else rows.items()
        for identifier, doc in ordered:
            try:
                accept(s, kind, doc)
            except (ValueError, OSError) as exc:
                s.rejected[f'{folder}/{identifier}.json'] = str(exc)
                if kind == 'reading' and doc['issuer_id'] in s.issuers:
                    s.failed_readings[doc['issuer_id']] = str(exc)


def ledger(s, as_of=None, *, frozen_version=None, with_members=False):
    if frozen_version:
        r.require(frozen_version in s.rosters, '未登记的冻结版本')
        book = s.rosters[frozen_version]
        r.require(not as_of or as_of == book['decision_as_of'], '版本与基准日不一致')
    else:
        book = current(s, as_of)
    ids, day = book['issuer_ids'], book['decision_as_of']
    entries, follow_up, packages = [], [], []
    tickers = defaultdict(list)
    key = book.get('register_sha256')
    issuers, stocks = s.register_views.get(key, (s.issuers, s.securities))
    for stock in stocks.values():
        tickers[stock['issuer_id']].append(stock['ticker'])
    verified = set()
    members = []
    for iid in ids:
        # Carry forward actual evidence for the same issuer, but never import a
        # later reading or a newer identity overlay into a historical replay.
        doc = s.latest_reading.get(iid)
        while doc:
            recorded_key = s.rosters[doc['roster_version']].get('register_sha256')
            if doc['decision_as_of'] <= day and s.registers.get(recorded_key, '') <= s.registers.get(
                key, ''
            ):
                break
            doc = s.readings.get(doc['parent_reading_id'])
        base = {
            'issuer_id': iid,
            'name': issuers.get(iid, {}).get('name', iid),
            'tickers': sorted(tickers[iid]),
        }
        if iid in s.failed_readings:
            follow_up.append({**base, 'reason': s.failed_readings[iid]})
        elif doc and doc['decision_as_of'] <= day:
            if doc['status'] == 'NEEDS_SOURCE':
                follow_up.append({**base, 'reason': doc['reason']})
            else:
                verified.add(iid)
                entries.append({**base, **doc})
        if with_members:
            status = 'REJECTED' if iid in s.failed_readings else doc['status'] if doc else 'UNREAD'
            members.append({**base, 'status': status, 'reading_id': doc['reading_id'] if doc else None})
    for pos in range(0, len(ids), SIZE):
        group = ids[pos : pos + SIZE]
        packages.append(
            {
                'package_id': package_id(pos),
                'roster_version': book['roster_version'],
                'decision_as_of': day,
                'range_start': group[0],
                'range_end': group[-1],
                'count': len(group),
                'read_count': sum(i in verified for i in group),
                'next_issuer_id': next((i for i in group if i not in verified), None),
            }
        )
        if with_members:
            packages[-1].update(issuer_ids=group, members=members[pos : pos + SIZE])
    nxt = next((i for i in ids if i not in verified), None)
    return {
        'roster_version': book['roster_version'],
        'decision_as_of': day,
        'package_size': SIZE,
        'frozen': book['roster_version'] in s.rosters,
        'register_sha256': book.get('register_sha256'),
        'total': len(ids),
        'read_count': len(verified),
        'next_issuer_id': nxt,
        'next_name': issuers.get(nxt, {}).get('name'),
        'next_tickers': sorted(tickers[nxt]) if nxt else [],
        'packages': packages,
        'entries': entries,
        'follow_up': follow_up,
        'leads': [],
    }


def plan(s, day=None, selected=None, frozen_version=None):
    """Read-only handoff, including when source recovery blocks writes."""
    view = ledger(s, day, frozen_version=frozen_version, with_members=True)
    if selected:
        view['packages'] = [p for p in view['packages'] if p['package_id'] == selected]
        r.require(view['packages'], '不存在该工作包')
    return dict(
        blocked=bool(s.rejected) or not view['frozen'] or view['register_sha256'] != s.register,
        **{k: v for k, v in view.items() if k not in ('entries', 'leads')},
    )
