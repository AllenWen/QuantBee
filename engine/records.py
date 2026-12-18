"""Offline source validation and append-only commands for researchers and reviewers."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import os
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlsplit

from jsonschema import Draft202012Validator, FormatChecker

from . import math_dcf
from .build_index import is_banned_citation_url

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
OFFICIAL = ('cninfo.com.cn', 'sse.com.cn', 'szse.cn', 'hkexnews.hk', 'hkex.com.hk', 'csrc.gov.cn')
SCALES = {'UNIT': 1, 'THOUSAND': 1000, 'TEN_THOUSAND': 10000, 'MILLION': 10**6, 'HUNDRED_MILLION': 10**8}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def _unique(pairs):
    record = {}
    for key, value in pairs:
        require(key not in record, f'JSON 重复字段: {key}')
        record[key] = value
    return record


def finite(text):
    n = float(text)
    require(math.isfinite(n), f'非有限数: {text}')
    return n


def read(path: Path) -> dict:
    try:
        return json.loads(path.read_bytes(), object_pairs_hook=_unique, parse_float=finite, parse_constant=finite)
    except ValueError as exc:
        raise ValueError(f'{path}: JSON 解析失败: {exc}') from exc


def encode(obj: dict) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False, sort_keys=True) + '\n').encode()


def digest(path: Path) -> str:
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


@lru_cache
def validator(kind: str):
    spec = read(ROOT / 'schemas' / f'{kind}.schema.json')
    return Draft202012Validator(spec, format_checker=FormatChecker())


def validate(kind: str, obj: dict, label='') -> None:
    errors = [f'{e.json_path}: {e.message}' for e in validator(kind).iter_errors(obj)]
    require(not errors, f'{label or kind} schema: ' + '; '.join(errors))


@contextmanager
def locked(root: Path):
    """One local writer at a time, including price imports and publication. No lockfile in Git."""
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def save(path: Path, payload: bytes, *, append=False) -> None:
    """Do not expose partial JSON. Linking (instead of replacing) protects immutable IDs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_bytes() == payload:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.tmp', delete=False) as f:
        temp = Path(f.name)
    try:
        temp.write_bytes(payload)
        temp.chmod(0o644)
        if append:
            os.link(temp, path)
        else:
            os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _rows(root, folder, kind, key):
    result = {}
    for path in sorted((root / folder).rglob('*.json')):
        row = read(path)
        validate(kind, row, path)
        identifier = row[key]
        require(path == root / folder / f'{identifier}.json', f'{path}: 文件名必须匹配 {key}')
        result[identifier] = row
    return result


def today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


@dataclass
class Snapshot:
    root: Path
    companies: dict
    securities: dict
    financials: dict
    prices: dict
    reports: dict
    reviews: dict


def load(root: Path = DATA) -> Snapshot:
    companies = _rows(root, 'companies', 'company', 'company_id')
    stocks = _rows(root, 'securities', 'security', 'ticker')
    facts = _rows(root, 'financials', 'financials', 'company_id')
    require(companies and stocks and companies.keys() == facts.keys(), '公司、证券或财务档案缺失')
    for ticker, stock in stocks.items():
        require(stock['company_id'] in companies, f'{ticker}: 证券未关联发行主体')
        market, exchange = {'SH': ('A_SHARE', 'SSE'), 'SZ': ('A_SHARE', 'SZSE'),
                            'HK': ('HK_CONNECT', 'HKEX')}[ticker[-2:]]
        require((stock['market'], stock['exchange']) == (market, exchange), f'{ticker}: 市场/交易所不匹配')
    for cid, f in facts.items():
        years = set()
        synced = datetime.fromisoformat(f['data_quality']['synced_at']).astimezone(timezone.utc).date().isoformat()
        require(synced <= today(), f'{cid}: 财务采集日在未来')
        for row in f['financials']:
            require(row['period_end'] <= row['available_on'] <= synced, f'{cid}: 财务数据可用日错误')
            year = row['year']
            require(year == int(row['period_end'][:4]) and year not in years, f'{cid}: 财年重复或不匹配')
            years.add(year)
    prices = {}
    for path in sorted((root / 'prices').rglob('*.json')):
        quote = read(path)
        validate('price', quote, path)
        ticker, day = quote['ticker'], quote['price_date']
        require(path == root / 'prices' / ticker / f'{day}.json', f'{path}: 证券/价格日期不匹配')
        require(ticker in stocks and quote['currency'] == stocks[ticker]['currency'], f'{path}: 证券或币种错误')
        require(day <= today(), f'{path}: 未来价格')
        if fx := quote.get('fx'):
            currency = facts[stocks[ticker]['company_id']]['currency']
            require(fx['from_currency'] == currency and fx['fx_date'] <= day, f'{path}: 汇率币种或日期错误')
        if ticker not in prices or day > prices[ticker]['price_date']:
            prices[ticker] = quote
    s = Snapshot(root, companies, stocks, facts, prices,
                 _rows(root, 'reports', 'report', 'report_id'), _rows(root, 'reviews', 'review', 'review_id'))
    for report in s.reports.values():
        audit_report(s, report)
    for review in s.reviews.values():
        audit_review(s, review)
    return s


def _evidence(s: Snapshot, report: dict, row: dict) -> dict:
    cid = report['company_id']
    allowed = (*OFFICIAL, *s.companies[cid]['ir_hosts'])
    ids, hashes, urls = set(), set(), set()
    values = {}
    for item in report['evidence']:
        key = item['id']
        link = urlsplit(item['url'])
        host = (link.hostname or '').lower().rstrip('.')
        require(not is_banned_citation_url(item['url']) and not link.username and not link.password
                and link.port in (None, 80, 443) and any(host == h or host.endswith('.' + h) for h in allowed)
                and link.path.strip('/') and '\\' not in item['url'], f'{key}: 非法或非一手来源')
        url = (host.removeprefix('www.'), unquote(link.path).rstrip('/').casefold())
        sha = item['sha256']
        require(key not in ids and sha not in hashes and url not in urls, f'{key}: 重复引文，同一原文应合并定位')
        ids.add(key)
        hashes.add(sha)
        urls.add(url)
        require(item['disclosed_on'] <= report['data_cutoff'], f'{key}: 引文披露晚于数据截止日')
        require(item['currency'] == s.financials[cid]['currency'], f'{key}: 财报币种不一致')
        source = s.root / 'sources' / f'{sha}.pdf'
        require(source.is_file() and digest(source) == sha, f'{key}: 原文缺失或 SHA-256 不匹配')
        for metric, raw in item['values'].items():
            require(item['disclosed_on'] >= row['period_end'], f'{key}: 披露早于财年末')
            full = Decimal(str(raw)) * SCALES[item['unit']]
            require(row.get(metric) is not None and full == Decimal(str(row[metric])),
                    f'{key}/{metric}: 原文金额或单位与财务快照不一致')
            values[metric] = float(full)
    return values


def valuation(s: Snapshot, report: dict, *, quote=None, security=None) -> dict:
    """Rebuild inputs from dated evidence. Only publication can add a market observation."""
    cid = report['company_id']
    require(cid in s.companies, '研究关联的公司不存在')
    f = s.financials[cid]
    end = report['period_end']
    row = next((row for row in f['financials'] if row['period_end'] == end), None)
    require(row is not None, '财报期间不存在')
    require(row['available_on'] <= report['data_cutoff'] <= report['created_on'] <= today(),
            '财报尚未披露、数据截止日无效或报告使用未来数据')
    values = _evidence(s, report, row)
    a = report['assumptions']
    needed = {'capex', 'ocf'} if a['method'] == 'ocf_minus_capex' else {'ebit', 'da', 'capex'}
    if a['net_cash_policy'] == 'REPORTED':
        needed.add('net_cash')
    require(needed <= values.keys(), f'缺少原文金额: {sorted(needed - values.keys())}')
    require(values['capex'] >= 0, '资本支出应为付现正数或零')
    require(a['base_growth_rate'] <= a['discount_rate'] - math_dcf.MIN_RATE_SPREAD + 1e-12, '增长率超出安全范围')
    if a['method'] == 'ocf_minus_capex':
        inputs = {'owner_earnings': math_dcf.owner_earnings_from_ocf(values['ocf'], values['capex']),
                  'extra_inputs': {'ocf': values['ocf'], 'capex': values['capex']}}
    else:
        inputs = {'ebit': values['ebit'], 'tax_rate': a['tax_rate'], 'da': values['da'],
                  'maintenance_capex': values['capex'] * a['maintenance_fraction']}
    fx = (quote or {}).get('fx', {})
    return math_dcf.value_company(
        **inputs, period=f"FY{row['year']}", financial_currency=f['currency'],
        currency=security['currency'] if security else f['currency'],
        net_cash=values['net_cash'] if a['net_cash_policy'] == 'REPORTED' else 0,
        discount_rate=a['discount_rate'], base_growth_rate=a['base_growth_rate'],
        is_financial_or_reit=s.companies[cid]['is_financial_or_reit'],
        market_cap=market_cap(quote), fx_rate=fx.get('fx_rate'), fx_date=fx.get('fx_date'), fx_source=fx.get('fx_source'))


def market_cap(quote):
    if not quote:
        return None
    return float(round(Decimal(str(quote['price'])) * Decimal(str(quote['shares_outstanding'])), 2))


def calculate(s: Snapshot, report: dict) -> dict:
    # A draft may omit the program-owned calculation block; it may never supply prices or a discount.
    blank = dict(formula=math_dcf.FORMULA_VERSION, unit='UNIT', currency='CNY', owner_earnings=None,
                 conservative_dcf=None, base_dcf=None)
    validate('report', {**report, 'calculation': blank})
    result = valuation(s, report)
    oe = result['valuation_inputs'].get('owner_earnings')
    return {**blank, 'currency': s.financials[report['company_id']]['currency'],
            'owner_earnings': round(oe, 2) if oe is not None else None,
            'conservative_dcf': result['conservative_dcf'], 'base_dcf': result['base_dcf']}


def audit_report(s: Snapshot, report: dict):
    validate('report', report)
    require(report['calculation'] == calculate(s, report), f"{report['report_id']}: 研究结果与引擎复算不符")


def audit_review(s: Snapshot, review: dict):
    validate('review', review)
    rid = review['report_id']
    require(rid in s.reports, f'{rid}: 复核指向的研究不存在')
    report = s.reports[rid]
    require(review['reviewer'] != report['author'], f'{rid}: 研究者不得自审')
    require(review['report_sha256'] == digest(s.root / 'reports' / f'{rid}.json'), f'{rid}: 研究摘要不匹配')
    require(report['created_on'] <= review['reviewed_on'] <= today(), f'{rid}: 复核日期无效')
    require(set(review['evidence_ids']) == {e['id'] for e in report['evidence']}, f'{rid}: 未逐份复核原文')
    checks = review['checks']
    if checks['calculation']['passed']:
        require(review['recalculation'] == report['calculation'], f'{rid}: 复核结果与引擎不符')
    if review['verdict'] == 'APPROVE':
        require(all(c['passed'] for c in checks.values()), f'{rid}: 复核未全部通过，不可批准')


def submit(root: Path, kind: str, record: dict, agent: str) -> Path:
    validate(kind, record)
    identity = 'author' if kind == 'report' else 'reviewer'
    require(record[identity] == agent, f'{identity} 与提交人不一致')
    path = root / (kind + 's') / (record[kind + '_id'] + '.json')
    with locked(root):
        s = load(root)
        (audit_report if kind == 'report' else audit_review)(s, record)
        save(path, encode(record), append=True)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=DATA)
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('check', help='只检查输入，允许公开产物尚未重建')
    commands.add_parser('calculate', help='研究草稿复算，不写入任何文件').add_argument('path', type=Path)
    for kind in ('report', 'review'):
        command = commands.add_parser('submit-' + kind, help='检查并追加文件，不发布')
        command.add_argument('path', type=Path)
        command.add_argument('--agent', required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == 'check':
            s = load(args.data_dir)
            print(f'输入通过：{len(s.securities)} 只证券，{len(s.reports)} 份研究，{len(s.reviews)} 份复核')
        elif args.action == 'calculate':
            print(encode(calculate(load(args.data_dir), read(args.path))).decode(), end='')
        else:
            path = submit(args.data_dir, args.action.removeprefix('submit-'), read(args.path), args.agent)
            print(path, digest(path))
        return 0
    except (OSError, ValueError, ArithmeticError) as exc:
        print(f'拒绝: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
