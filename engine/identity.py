"""Reconcile only the tickers already in the checkout against dated, offline registers.

Neither initials, company names nor outstanding share counts establish common ownership.
Physical input paths are unchanged: old scan IDs remain valid for their own history, not
for assigning another reading. The A-share ID anchors the common consolidated accounts.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date
from pathlib import Path

from . import records as r
from .sync_universe import SOUTHBOUND_URL

URLS = {
    'a': 'https://www.cninfo.com.cn/new/data/szse_stock.json',
    'h': 'https://www.cninfo.com.cn/new/data/hke_stock.json',
    'connect': SOUTHBOUND_URL.format(page_size=1000, page=1),
}


def _keys(securities, documents, temporary, as_of):
    """One unambiguous orgId for each in-scope security, not one per short name."""
    by_code = {ticker.split('.')[0]: ticker for ticker in securities}
    r.require(len(by_code) == len(securities), '名册内证券代码重复')
    registered, symbols = {}, {}
    for key, category in [('a', 'A股'), ('h', '港股')]:
        for row in documents[key]['stockList']:
            ticker = by_code.get(row['code'])
            if not ticker or (
                row['category'] != category and not (key == 'a' and row['category'] == 'CDR')
            ):
                continue
            r.require(
                ticker.endswith('.HK') == (key == 'h')
                and ticker not in registered
                and isinstance(row['orgId'], str)
                and row['orgId'].strip(),
                f'{ticker}: 机构代码歧义',
            )
            registered[ticker] = row['orgId']
            symbols[ticker] = row['zwjc']
    # A non-standard temporary counter is an explicit exception, requiring the exchange
    # to list both OLD/NEW counters on this date in both languages. Never join on name alone.
    for old, new in temporary.items():
        entries = {
            o['SECURITY_CODE'] + '.HK': o
            for o in documents['connect']['result']
            if o['SECURITY_TYPE'] == '股票' and o['UPDATE_DATE'] == as_of
        }
        r.require(
            old in securities
            and old not in registered
            and new in registered
            and old in entries
            and new in entries,
            '临时代码缺交易所当日配对记录',
        )
        for label, old_tag, new_tag in [('ABBR_CN', '（旧）', '（新）'), ('ABBR_EN', '-OLD', '-NEW')]:
            left, right = entries[old][label].strip(), entries[new][label].strip()
            r.require(
                left.endswith(old_tag)
                and right.endswith(new_tag)
                and left[: -len(old_tag)] == right[: -len(new_tag)],
                '临时代码未明确配对',
            )
        registered[old] = registered[new]
    r.require(
        registered.keys() == securities.keys(),
        f'证券身份未确认，需另行核实 {sorted(securities.keys() - registered.keys())[:8]}',
    )
    return registered, symbols


def _resolve(s, documents, spec):
    temporary = spec['temporary_counters']
    keys, names = _keys(s.securities, documents, temporary, spec['as_of'])
    groups = defaultdict(list)
    for ticker, org in keys.items():
        groups[org].append(ticker)
    primary = {}
    for org, tickers in groups.items():
        a = [t for t in tickers if not t.endswith('.HK')]
        h = [t for t in tickers if t.endswith('.HK') and t not in temporary]
        r.require(len(a) <= 1 and len(h) <= 1, f'{org}: 机构编号对应多只同市场股票，需人工核实')
        primary[org] = (a or h)[0]
    issuers, securities, used = {}, {}, set()
    # A second, unrelated company sharing an old ID gets its own ticker-derived identifier.
    # Neither the parent's currency nor its estimates can be used for it.
    for org, first in sorted(primary.items(), key=lambda x: (x[1].endswith('.HK'), x[1])):
        iid = s.securities[first]['issuer_id']
        if iid in used:
            r.require(first.endswith('.HK'), f'{iid}: 同一主体多个 A 股，须人工核实')
            iid = first.lower().replace('.', '-')
            r.require(iid not in s.issuers and iid not in used, '新编号与既有发行主体冲突')
            issuers[iid] = {
                'issuer_id': iid,
                'name': names[first],
                'name_en': None,
                'sector': '待核实',
                'ir_hosts': [],
                'is_financial_or_reit': False,
            }
            r.validate('issuer', issuers[iid])
        else:
            issuers[iid] = s.issuers[iid]
        used.add(iid)
        for ticker in groups[org]:
            securities[ticker] = {**s.securities[ticker], 'issuer_id': iid}
    return issuers, securities


def _read(path, spec):
    r.validate('identity', spec)
    r.require(path.name == spec['as_of'] + '.json' and spec['as_of'] <= r.today(), '登记表日期错误')
    documents = {}
    for key, item in spec['registers'].items():
        original = path.parent / 'originals' / (item['sha256'] + '.json')
        r.require(
            item['url'] == URLS[key] and original.is_file() and r.digest(original) == item['sha256'],
            f"机构登记表缺失或 SHA-256 不匹配：{item['sha256']}",
        )
        documents[key] = r.read(original)
    return documents


def apply(s):
    s.legacy_issuers, s.legacy_securities = s.issuers, s.securities
    s.register_views[None] = (s.issuers, s.securities)
    for path in sorted((s.root / 'identity').glob('*.json')):
        spec = r.read(path)
        documents = _read(path, spec)
        key = r.digest(path)
        s.registers[key] = spec['as_of']
        s.register_views[key] = _resolve(s, documents, spec)
    if not s.registers:
        return
    s.register = key
    s.issuers, s.securities = s.register_views[key]
    s.temporary = spec['temporary_counters']
    s.unsupported_counters = {t: '临时旧柜台，须核对换股口径' for t in s.temporary}
    receipts = {row['code'] for row in documents['a']['stockList'] if row['category'] == 'CDR'}
    s.unsupported_counters.update(
        {t: '存托凭证，不适用普通股分母' for t in s.securities if t.split('.')[0] in receipts}
    )


def install(root: Path, day, files, temporary):
    r.require(date.fromisoformat(day).isoformat() == day <= r.today(), '登记日期无效')
    path = root / 'identity' / f'{day}.json'
    with r.locked(root):
        s = r.load(root)
        r.require(not s.register or s.registers[s.register] <= day, '登记日期不能回退')
        spec = {
            'as_of': day,
            'temporary_counters': temporary,
            'registers': {key: {'sha256': r.digest(file), 'url': URLS[key]} for key, file in files.items()},
        }
        r.validate('identity', spec)
        if path.exists():
            if path.read_bytes() != r.encode(spec):
                raise FileExistsError(path)
            return
        s.issuers, s.securities = s.legacy_issuers, s.legacy_securities
        for key, file in files.items():
            sha = spec['registers'][key]['sha256']
            r.save(path.parent / 'originals' / f'{sha}.json', file.read_bytes(), append=True)
        issuers, securities = _resolve(s, _read(path, spec), spec)
        protected = set(s.latest_reading) | {t['issuer_id'] for t in s.tasks.values()}
        protected.update(doc['source']['issuer_id'] for doc in [*s.events.values(), *s.statements.values()])
        r.require(protected <= issuers.keys(), '身份变化涉及已有研究或任务，需人工迁移，不可自动覆盖')
        r.save(path, r.encode(spec), append=True)
        print(f'{len(issuers)} 个唯一发行主体，{len(securities)} 只证券 · 登记快照 {r.digest(path)}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-of', required=True)
    for key, url in URLS.items():
        parser.add_argument('--' + key, type=Path, required=key != 'connect', help=url)
    parser.add_argument('--temporary', action='append', default=[], metavar='OLD.HK=NEW.HK')
    args = parser.parse_args()
    try:
        files = {key: vars(args)[key] for key in URLS if vars(args)[key]}
        install(r.DATA, args.as_of, files, dict(item.split('=') for item in args.temporary))
    except (OSError, ValueError, TypeError, KeyError) as e:
        parser.error(str(e))


if __name__ == '__main__':
    main()
