"""研究事实层的离线校验与追加式提交：主体身份、名册、原文阅读、财报补录、事项、研究与复核。

职责边界
--------
* 本模块只维护**输入层**（data/ 下的 issuers、securities、financials、prices、
  identity、rosters、readings、statements、events、tasks、reports、reviews、sources）。
  公开结果一律由 engine.publish 生成。
* 研究报告与复核是追加式文件：submit 只能新建，不能覆盖（用硬链接实现“存在即拒绝”）。
* 身份（author_agent / reviewer_agent）来自贡献记录（git 提交人），仅用于协作审计，
  不是身份认证。
"""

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
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlsplit

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from . import math_dcf
from .citations import is_banned_citation_url

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
OFFICIAL = ('cninfo.com.cn', 'sse.com.cn', 'szse.cn', 'hkexnews.hk', 'hkex.com.hk', 'csrc.gov.cn')
SCALES = {'UNIT': 1, 'THOUSAND': 1000, 'TEN_THOUSAND': 10000, 'MILLION': 10**6, 'HUNDRED_MILLION': 10**8}

#: 长期卓越（DURABILITY）证据类别：每条判断必须归入其中一类
DURABILITY_TOPICS = ('OPERATING_QUALITY', 'PER_SHARE_VALUE', 'ADAPTATION', 'CAPITAL_GOVERNANCE')
#: 实质性长期结论必须覆盖全部四类证据；证据不足时应给 INSUFFICIENT_EVIDENCE 并写明缺口
MATERIAL_DURABILITY_CONCLUSIONS = ('SUPPORTED', 'NOT_SUPPORTED', 'SUPERSEDED')

LENS = ('DURABILITY', 'VALUATION', 'BOTH')
MARKET_BY_SUFFIX = {'SH': ('A_SHARE', 'SSE'), 'SZ': ('A_SHARE', 'SZSE'), 'HK': ('HK_CONNECT', 'HKEX')}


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
def _schema_registry():
    # All schema references are resolved locally, including on a disconnected research machine.
    store = Registry()
    for path in (ROOT / 'schemas').glob('*.schema.json'):
        spec = read(path)
        if '$id' in spec:
            store = store.with_resource(spec['$id'], Resource.from_contents(spec))
    return store


@lru_cache
def validator(kind: str):
    spec = read(ROOT / 'schemas' / f'{kind}.schema.json')
    return Draft202012Validator(spec, format_checker=FormatChecker(), registry=_schema_registry())


def validate(kind: str, obj: dict, label='') -> None:
    if kind in ('report', 'review') and isinstance(obj, dict) and obj.get('schema_version') == '3.0':
        kind = 'route_' + kind
    errors = [f'{e.json_path}: {e.message}' for e in validator(kind).iter_errors(obj)]
    require(not errors, f'{label or kind} schema: ' + '; '.join(errors))


@contextmanager
def locked(root: Path):
    """One local writer at a time, including research submissions and publication. No lockfile in Git."""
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
            os.link(temp, path)  # Fails when the research/review ID already exists.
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
    issuers: dict
    securities: dict
    financials: dict
    prices: dict
    tasks: dict
    reports: dict
    reviews: dict
    scans: dict = field(default_factory=dict)
    reports_raw: dict = field(default_factory=dict)
    rejected: dict = field(default_factory=dict)
    rosters: dict = field(default_factory=dict)
    readings: dict = field(default_factory=dict)
    latest_reading: dict = field(default_factory=dict)
    failed_readings: dict = field(default_factory=dict)
    statements: dict = field(default_factory=dict)
    events: dict = field(default_factory=dict)
    route_reports: dict = field(default_factory=dict)
    latest_route: dict = field(default_factory=dict)
    route_reviews: dict = field(default_factory=dict)
    blocked: set = field(default_factory=set)
    register: str | None = None
    registers: dict = field(default_factory=dict)
    register_views: dict = field(default_factory=dict)
    share_changes: dict = field(default_factory=dict)
    source_origins: dict = field(default_factory=dict)
    source_hashes: dict = field(default_factory=dict)
    legacy_issuers: dict = field(default_factory=dict)
    legacy_securities: dict = field(default_factory=dict)
    temporary: dict = field(default_factory=dict)
    unsupported_counters: dict = field(default_factory=dict)


def _audit_base(s: Snapshot) -> None:
    for issuer_id, f in s.financials.items():
        require(issuer_id in s.issuers, f'{issuer_id}: 财务档案的发行主体不存在')
        years = set()
        synced = datetime.fromisoformat(f['data_quality']['synced_at']).astimezone(timezone.utc).date().isoformat()
        require(synced <= today(), f'{issuer_id}: 财务采集日在未来')
        for row in f['financials']:
            require(row['period_end'] <= row['available_on'] <= synced, f'{issuer_id}: 财务数据可用日错误')
            year = row['year']
            require(year == int(row['period_end'][:4]) and year not in years, f'{issuer_id}: 财年重复或不匹配')
            years.add(year)
    for ticker, stock in s.securities.items():
        require(stock['issuer_id'] in s.issuers, f'{ticker}: 证券未关联发行主体')
        market, exchange = MARKET_BY_SUFFIX[ticker[-2:]]
        require((stock['market'], stock['exchange']) == (market, exchange), f'{ticker}: 市场/交易所不匹配')
        if ticker not in s.prices:
            continue
        quote = s.prices[ticker]
        require(quote['currency'] == stock['currency'], f'{ticker}: 价格币种与证券不一致')
        if fx := quote.get('fx'):
            currency = s.financials[stock['issuer_id']]['currency']
            require(fx['from_currency'] == currency, f'{ticker}: 汇率币种错误')


def _load_prices(s: Snapshot) -> dict:
    root, securities, financials = s.root, s.securities, s.financials
    # Historical FX belongs to the identity in effect on *its* observation date.
    timeline = sorted(((day, s.register_views[key][1]) for key, day in s.registers.items()), reverse=True)
    last_total = {}
    prices = {}
    for path in sorted((root / 'prices').rglob('*.json')):
        quote = read(path)
        validate('price', quote, path)
        ticker, day = quote['ticker'], quote['price_date']
        require(path == root / 'prices' / ticker / f'{day}.json', f'{path}: 证券/价格日期不匹配')
        require(ticker in securities, f'{path}: 价格指向未知证券')
        require(day <= today(), f'{path}: 未来价格')
        if fx := quote.get('fx'):
            historical = next((stocks for first, stocks in timeline if day >= first), s.legacy_securities)
            cid = historical[ticker]['issuer_id']
            require(cid in financials, f'{path}: 缺少发行主体财务档案，无法核对汇率币种')
            require(fx['from_currency'] == financials[cid]['currency'] and fx['fx_date'] <= day,
                    f'{path}: 汇率币种或日期错误')
            # An FX pair attached to an old, incorrect parent is not the new company's FX.
            if financials.get(securities[ticker]['issuer_id'],{}).get('currency') != fx['from_currency']:
                del quote['fx']
        # Paths are validated and sorted per ticker/day. A change in the explicit
        # total is a reason to recheck even if a corporate-action notice is still missing.
        if quote.get('total_shares') is not None:
            if ticker in last_total and last_total[ticker] != quote['total_shares']:
                s.share_changes[ticker] = day
            last_total[ticker] = quote['total_shares']
        if ticker not in prices or day > prices[ticker]['price_date']:
            prices[ticker] = quote
    return prices


def _audit_task(s: Snapshot, task: dict) -> None:
    require(task['issuer_id'] in s.issuers, f"{task['task_id']}: 任务的发行主体不存在")
    require(task['decision_as_of'] <= today(), f"{task['task_id']}: 研究截止日在未来")


def _evidence(s: Snapshot, report: dict, row: dict | None) -> dict:
    cid = report['issuer_id']
    allowed = (*OFFICIAL, *s.issuers[cid]['ir_hosts'])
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
        require(item['disclosed_on'] <= report['decision_as_of'], f'{key}: 引文披露晚于判断基准日')
        require(item['currency'] == s.financials[cid]['currency'], f'{key}: 财报币种不一致')
        source = s.root / 'sources' / f'{sha}.pdf'
        require(source.is_file() and digest(source) == sha, f'{key}: 原文缺失或 SHA-256 不匹配，需 {sha}.pdf')
        if row is None:
            require(not item['values'], f'{key}: 非估值研究不得绑定原文金额，数字请写入判断陈述')
            continue
        for metric, raw in item['values'].items():
            require(item['disclosed_on'] >= row['period_end'], f'{key}: 披露早于财年末')
            full = Decimal(str(raw)) * SCALES[item['unit']]
            require(row.get(metric) is not None and full == Decimal(str(row[metric])),
                    f'{key}/{metric}: 原文金额或单位与财务快照不一致')
            values[metric] = float(full)
    return values


def valuation(s: Snapshot, report: dict, *, quote=None, security=None) -> dict:
    """Rebuild inputs from dated evidence. Only publication can add a market observation."""
    cid = report['issuer_id']
    require(cid in s.issuers, '研究关联的发行主体不存在')
    f = s.financials[cid]
    end = report['period_end']
    row = next((row for row in f['financials'] if row['period_end'] == end), None)
    require(row is not None, '财报期间不存在')
    require(row['available_on'] <= report['decision_as_of'] <= report['created_on'] <= today(),
            '财报尚未披露、判断基准日无效或研究使用未来数据')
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
    total_shares = None
    total_shares_reason = None
    if quote is not None:
        secs = [sec for sec in s.securities.values() if sec['issuer_id'] == cid]
        total_shares, total_shares_reason = resolve_total_shares(s.issuers[cid], secs, s.prices)
    return math_dcf.value_company(
        **inputs, period=f"FY{row['year']}", financial_currency=f['currency'],
        currency=security['currency'] if security else f['currency'],
        net_cash=values['net_cash'] if a['net_cash_policy'] == 'REPORTED' else 0,
        discount_rate=a['discount_rate'], base_growth_rate=a['base_growth_rate'],
        is_financial_or_reit=s.issuers[cid]['is_financial_or_reit'],
        price=quote['price'] if quote else None,
        total_shares=total_shares,
        total_shares_reason=total_shares_reason,
        market_cap=market_cap(quote),
        fx_rate=fx.get('fx_rate'), fx_date=fx.get('fx_date'), fx_source=fx.get('fx_source'))


def _positive_num(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if out <= 0:
        return None
    return out


def resolve_total_shares(issuer: dict, securities: list[dict], prices: dict[str, dict]) -> tuple[float | None, str | None]:
    """确定性解析发行主体全公司总股本（跨上市地统一分母）。

    优先级与护栏：
    1. 报价文件显式携带的 ``total_shares``（A 股为总股本、港股为全公司总股本）：
       若同主体多只证券均有 ``total_shares`` 且差异超过 5%，说明可能存在母子公司误合并或口径冲突，
       返回 ``(None, "ambiguous_total_shares")``，绝不猜测或平均；
       否则按最新价日期（同日期优先 A 股）确定性选取同一数值，使所有上市地共用同一总股本。
    2. 发行主体档案显式记录的 ``issuer.total_shares``。
    3. 仅当无显式 ``total_shares`` 时的兼容回退：
       - 单只 A 股（且未标 ``listing_shares``）：沿用 ``shares_outstanding``；
       - 多只上市地且各自 ``shares_outstanding`` 差异 ≤ 1%（如早期对称测试数据）：沿用；
       - 单只港股通或跨地 ``shares_outstanding`` 不一致：无法区分 H 股股本与全公司总股本，
         返回 ``(None, "missing_total_shares")``，严禁以单地股本充当全公司总股本。
    """
    quoted = [(sec, prices[sec['ticker']]) for sec in securities if sec['ticker'] in prices]
    explicit: list[tuple[dict, dict, float]] = []
    for sec, q in quoted:
        ts = _positive_num(q.get('total_shares'))
        if ts is not None:
            explicit.append((sec, q, ts))
    if explicit:
        vals = [ts for _, _, ts in explicit]
        hi, lo = max(vals), min(vals)
        if (hi - lo) / hi > 0.05:
            return None, 'ambiguous_total_shares'
        explicit.sort(key=lambda item: (item[1]['price_date'], item[0]['market'] == 'A_SHARE', item[0]['ticker']),
                      reverse=True)
        return explicit[0][2], None

    issuer_ts = _positive_num(issuer.get('total_shares'))
    if issuer_ts is not None:
        return issuer_ts, None

    if not quoted:
        return None, 'missing_market_cap'
    if len(securities) == 1:
        sec, q = quoted[0]
        if sec['market'] == 'A_SHARE' and _positive_num(q.get('listing_shares')) is None:
            sh = _positive_num(q.get('shares_outstanding'))
            return (sh, None) if sh is not None else (None, 'missing_total_shares')
        return None, 'missing_total_shares'

    if len(quoted) == len(securities):
        sh_vals = [_positive_num(q.get('shares_outstanding')) for _, q in quoted]
        if all(v is not None for v in sh_vals):
            hi, lo = max(sh_vals), min(sh_vals)  # type: ignore[type-var]
            if (hi - lo) / hi <= 0.01:
                return sh_vals[0], None
    return None, 'missing_total_shares'


def valuation_market_cap(quote: dict | None, total_shares: float | None) -> float | None:
    if not quote or total_shares is None or total_shares <= 0:
        return None
    return float(round(Decimal(str(quote['price'])) * Decimal(str(total_shares)), 2))


def market_cap(quote):
    if not quote:
        return None
    return float(round(Decimal(str(quote['price'])) * Decimal(str(quote['shares_outstanding'])), 2))


def _blank_calculation(currency: str, formula: str = math_dcf.FORMULA_VERSION) -> dict:
    base = {'formula': formula, 'unit': 'UNIT', 'currency': currency, 'owner_earnings': None,
            'conservative_dcf': None, 'base_dcf': None}
    if formula == math_dcf.BUILD_FORMULA_VERSION:
        base.update({
            'yearly_schedule': [],
            'terminal_value': None,
            'pv_cash_flows': None,
            'pv_terminal_value': None,
            'net_cash': None,
            'total_shares': None,
            'per_share_value': None,
        })
    return base


def _build_calculation(s: Snapshot, report: dict, values: dict) -> dict:
    cid = report['issuer_id']
    fin_ccy = s.financials[cid]['currency']
    a = report['assumptions']
    if s.issuers[cid]['is_financial_or_reit']:
        return _blank_calculation(fin_ccy, math_dcf.BUILD_FORMULA_VERSION)
    net_cash = values['net_cash'] if a['net_cash_policy'] == 'REPORTED' else 0.0
    secs = [sec for sec in s.securities.values() if sec['issuer_id'] == cid]
    resolved_shares, _ = resolve_total_shares(s.issuers[cid], secs, s.prices)
    total_shares = a.get('total_shares') or resolved_shares
    res = math_dcf.value_build_company({
        **a,
        'financial_currency': fin_ccy,
        'currency': fin_ccy,
        'net_cash': net_cash,
        'total_shares': total_shares,
        'is_financial_or_reit': False,
    })
    require(res['valuation_status'] == 'OK',
            f"{report['research_id']}: 分部估值假设无效或利润非正 ({res['valuation_reason']})")
    return {
        'formula': math_dcf.BUILD_FORMULA_VERSION,
        'unit': 'UNIT',
        'currency': fin_ccy,
        'owner_earnings': None,
        'conservative_dcf': res['conservative_dcf'],
        'base_dcf': res['base_dcf'],
        'yearly_schedule': res['yearly_schedule'],
        'terminal_value': res['terminal_value_financial_currency'],
        'pv_cash_flows': res['pv_cash_flows_financial_currency'],
        'pv_terminal_value': res['pv_terminal_value_financial_currency'],
        'net_cash': res['net_cash'],
        'total_shares': res['total_shares'],
        'per_share_value': res['per_share_financial_currency'],
    }


def calculate(s: Snapshot, report: dict) -> dict | None:
    """Program-owned calculation, including v3 route-specific unfused intervals."""
    if report.get('schema_version') == '3.0':
        from . import routes
        return routes.calculate(s, report)
    if report['research_lens'] == 'DURABILITY':
        return None
    # A draft may omit the program-owned calculation block; it may never supply prices or a discount.
    currency = s.financials[report['issuer_id']]['currency']
    method = report['assumptions']['method']
    formula = math_dcf.BUILD_FORMULA_VERSION if method == 'segmented_build' else math_dcf.FORMULA_VERSION
    validate('report', {**report, 'calculation': _blank_calculation(currency, formula)})
    if s.issuers[report['issuer_id']]['is_financial_or_reit']:
        return _blank_calculation(currency, formula)
    if method == 'segmented_build':
        cid = report['issuer_id']
        row = next((r for r in s.financials[cid]['financials'] if r['period_end'] == report['period_end']), None)
        require(row is not None, '财报期间不存在')
        require(row['available_on'] <= report['decision_as_of'] <= report['created_on'] <= today(),
                '财报尚未披露、判断基准日无效或研究使用未来数据')
        values = _evidence(s, report, row)
        if report['assumptions']['net_cash_policy'] == 'REPORTED':
            require('net_cash' in values, '缺少原文金额: [\'net_cash\']')
        return _build_calculation(s, report, values)
    result = valuation(s, report)
    oe = result['valuation_inputs'].get('owner_earnings')
    return {**_blank_calculation(currency), 'owner_earnings': round(oe, 2) if oe is not None else None,
            'conservative_dcf': result['conservative_dcf'], 'base_dcf': result['base_dcf']}


def audit_report(s: Snapshot, report: dict) -> None:
    validate('report', report)
    if report.get('schema_version') == '3.0':
        from . import routes
        return routes.audit_report(s, report)
    cid = report['issuer_id']
    require(cid in s.issuers, f"{report['research_id']}: 发行主体不存在")
    task = s.tasks.get(report['task_id'])
    require(task is not None, f"{report['research_id']}: 研究任务不存在")
    require(task['issuer_id'] == cid, f"{report['research_id']}: 任务与研究主体不一致")
    lens = report['research_lens']
    allowed = ('DURABILITY', 'VALUATION', 'BOTH') if task['research_lens'] == 'BOTH' else (task['research_lens'],)
    require(lens in allowed, f"{report['research_id']}: 研究视角超出任务范围")
    require(report['decision_as_of'] <= task['decision_as_of'], f"{report['research_id']}: 判断基准日晚于研究截止时间")
    require(report['decision_as_of'] <= report['created_on'] <= today(),
            f"{report['research_id']}: 判断基准日晚于创建日或创建日在未来")
    if parent := report['parent_research_id']:
        require(parent != report['research_id'], f"{report['research_id']}: 父版本不能是自身")
        pro = s.reports_raw.get(parent)
        require(pro is not None, f"{report['research_id']}: 父版本研究不存在")
        require(pro['issuer_id'] == cid, f"{report['research_id']}: 父版本属于其他发行主体")

    d = report['conclusions'].get('DURABILITY')
    v = report['conclusions'].get('VALUATION')
    if lens == 'DURABILITY':
        require(d is not None and v is None, f"{report['research_id']}: DURABILITY 研究必须只填写长期结论")
    elif lens == 'VALUATION':
        require(v is not None and d is None, f"{report['research_id']}: VALUATION 研究必须只填写估值结论")
    else:
        require(d is not None and v is not None, f"{report['research_id']}: BOTH 研究必须分别填写两个结论")

    evidence_ids = {item['id'] for item in report['evidence']}
    claim_ids = set()
    for claim in report['claims']:
        require(claim['claim_id'] not in claim_ids, f"{report['research_id']}: 判断编号重复")
        claim_ids.add(claim['claim_id'])
        require(set(claim['evidence_ids']) <= evidence_ids, f"{claim['claim_id']}: 判断指向了不存在的证据编号")
    if lens in ('DURABILITY', 'BOTH'):
        for claim in report['claims']:
            require(claim.get('topic') in DURABILITY_TOPICS and claim.get('stance') in ('SUPPORT', 'OPPOSE'),
                    f"{claim['claim_id']}: 长期判断必须标注四类证据类别与支持/相反立场")
        stances = {claim['stance'] for claim in report['claims']}
        require('SUPPORT' in stances and 'OPPOSE' in stances,
                f"{report['research_id']}: 必须同时记录支持事实与相反事实，不得跳过反方审查")
        require(report['counter_evidence'] is not None, f"{report['research_id']}: 长期研究必须给出最强反证")
        require(set(report['counter_evidence']['evidence_ids']) <= evidence_ids,
                f"{report['research_id']}: 最强反证指向了不存在的证据编号")
        if d['status'] in MATERIAL_DURABILITY_CONCLUSIONS:
            by_topic: dict[str, set] = {}
            for claim in report['claims']:
                by_topic.setdefault(claim['topic'], set()).add(claim['stance'])
            missing = [topic for topic in DURABILITY_TOPICS
                       if not {'SUPPORT', 'OPPOSE'} <= by_topic.get(topic, set())]
            require(not missing,
                    f"{report['research_id']}: 实质性长期结论的每一类证据都必须同时记录支持事实与"
                    f"相反事实，缺少反方或正方事实的类别：{missing}；"
                    "数据不足时应给出 INSUFFICIENT_EVIDENCE 并写明缺口")

    if report.get('moat_assessment') is not None:
        require(lens in ('DURABILITY', 'BOTH'),
                f"{report['research_id']}: 非 DURABILITY/BOTH 研究不得填写 moat_assessment")
    if vr := report.get('valuation_range'):
        require(lens in ('VALUATION', 'BOTH'),
                f"{report['research_id']}: 非 VALUATION/BOTH 研究不得填写 valuation_range")
        for key in ('weak_case', 'normal_case', 'strong_case'):
            band = vr.get(key)
            if band and band.get('equity_value_low') is not None and band.get('equity_value_high') is not None:
                require(band['equity_value_low'] <= band['equity_value_high'],
                        f"{report['research_id']}: {key} 估值区间下限不得高于上限")

    row = None
    if lens in ('VALUATION', 'BOTH'):
        if not s.issuers[cid]['is_financial_or_reit']:
            row = next((row for row in s.financials[cid]['financials']
                        if row['period_end'] == report['period_end']), None)
            require(row is not None, f"{report['research_id']}: 财报期间不存在")
    values = _evidence(s, report, row)
    if lens in ('VALUATION', 'BOTH'):
        a = report['assumptions']
        if a['method'] == 'segmented_build':
            needed = {'net_cash'} if a['net_cash_policy'] == 'REPORTED' else set()
            require(needed <= values.keys(), f"{report['research_id']}: 缺少原文金额 {sorted(needed - values.keys())}")
            if not s.issuers[cid]['is_financial_or_reit']:
                require(row['available_on'] <= report['decision_as_of'],
                        f"{report['research_id']}: 所依据财报在判断基准日之后才可得")
                expected = _build_calculation(s, report, values)
                require(report['calculation'] == expected, f"{report['research_id']}: 研究结果与引擎复算不符")
        else:
            needed = {'capex', 'ocf'} if a['method'] == 'ocf_minus_capex' else {'ebit', 'da', 'capex'}
            if a['net_cash_policy'] == 'REPORTED':
                needed.add('net_cash')
            require(needed <= values.keys(), f"{report['research_id']}: 缺少原文金额 {sorted(needed - values.keys())}")
            require(values['capex'] >= 0, f"{report['research_id']}: 资本支出应为付现正数或零")
            require(a['base_growth_rate'] <= a['discount_rate'] - math_dcf.MIN_RATE_SPREAD + 1e-12,
                    f"{report['research_id']}: 增长率超出安全范围")
            require(row['available_on'] <= report['decision_as_of'],
                    f"{report['research_id']}: 所依据财报在判断基准日之后才可得")
            if not s.issuers[cid]['is_financial_or_reit']:
                if a['method'] == 'ocf_minus_capex':
                    inputs = {'owner_earnings': math_dcf.owner_earnings_from_ocf(values['ocf'], values['capex']),
                              'extra_inputs': {'ocf': values['ocf'], 'capex': values['capex']}}
                else:
                    inputs = {'ebit': values['ebit'], 'tax_rate': a['tax_rate'], 'da': values['da'],
                              'maintenance_capex': values['capex'] * a['maintenance_fraction']}
                result = math_dcf.value_company(
                    **inputs, period=f"FY{row['year']}", financial_currency=s.financials[cid]['currency'],
                    net_cash=values['net_cash'] if a['net_cash_policy'] == 'REPORTED' else 0,
                    discount_rate=a['discount_rate'], base_growth_rate=a['base_growth_rate'])
                oe = result['valuation_inputs'].get('owner_earnings')
                expected = {**_blank_calculation(s.financials[cid]['currency']),
                            'owner_earnings': round(oe, 2) if oe is not None else None,
                            'conservative_dcf': result['conservative_dcf'], 'base_dcf': result['base_dcf']}
                require(report['calculation'] == expected, f"{report['research_id']}: 研究结果与引擎复算不符")


def audit_review(s: Snapshot, review: dict) -> None:
    validate('review', review)
    if review.get('schema_version') == '3.0':
        from . import routes
        return routes.audit_review(s, review)
    rid = review['research_id']
    report = s.reports.get(rid)
    require(report is not None, f'{rid}: 复核指向的研究不存在或未通过校验')
    require(review['reviewer_agent'] != report['author_agent'], f'{rid}: 研究者不得复核自己的报告')
    require(review['content_sha256'] == digest(s.root / 'reports' / f'{rid}.json'),
            f'{rid}: 内容哈希不匹配，研究报告已变更，旧复核自动失效')
    require(report['created_on'] <= review['reviewed_on'] <= today(), f'{rid}: 复核日期无效')
    require(set(review['evidence_ids']) == {e['id'] for e in report['evidence']}, f'{rid}: 未逐份复核原文')
    lens = report['research_lens']
    checks = review['checks']
    if lens == 'DURABILITY':
        require(review['recalculation'] is None and 'calculation' not in checks,
                f'{rid}: 长期研究没有估值重算')
    else:
        require(review['recalculation'] is not None and 'calculation' in checks, f'{rid}: 估值研究必须重算并核对')
        if checks['calculation']['passed']:
            require(review['recalculation'] == report['calculation'], f'{rid}: 复核重算结果与研究不符')
    if review['verdict'] == 'APPROVE':
        require(all(c['passed'] for c in checks.values()), f'{rid}: 复核未全部通过，不可批准')
        if lens != 'DURABILITY':
            require(review['recalculation'] == report['calculation'], f'{rid}: 批准前必须重算一致')
    if review['verdict'] == 'DISPUTED':
        require(review['unresolved'], f'{rid}: 实质分歧必须写明未解决的争议点')


def audit_scan_round(s: Snapshot, scan_round: dict) -> None:
    validate('scan_round', scan_round)
    rid = scan_round['round_id']
    require(scan_round['scanned_on'] <= today(), f'{rid}: 翻查日期在未来')
    known = s.issuers.keys() | s.legacy_issuers.keys()
    require(scan_round['range_start'] in known and scan_round['range_end'] in known,
            f'{rid}: 翻查范围发行主体不存在')
    require(scan_round['range_start'] <= scan_round['range_end'], f'{rid}: range_start 不可晚于 range_end')
    nxt = scan_round.get('next_issuer_id')
    require(nxt is None or nxt in known, f'{rid}: 断点 next_issuer_id 不存在')
    seen: set[str] = set()
    for entry in scan_round['entries']:
        iid = entry['issuer_id']
        require(iid in known, f'{rid}/{iid}: 发行主体不存在')
        require(iid not in seen, f'{rid}/{iid}: 同轮次内发行主体重复')
        seen.add(iid)
        require(entry['scanned_on'] <= today(), f'{rid}/{iid}: 翻查日期在未来')
        for ref in entry['evidence_refs']:
            require(ref['disclosed_on'] <= entry['scanned_on'], f'{rid}/{iid}: 一手出处披露晚于翻查日')
            if url := ref.get('url'):
                link = urlsplit(url)
                require(not is_banned_citation_url(url) and not link.username and not link.password
                        and link.port in (None, 80, 443) and '\\' not in url,
                        f'{rid}/{iid}: 翻查出处命中禁止域名或非法 URL: {url}')
        if entry['status'] in ('TO_DEEP_DIVE', 'PENDING_REVIEW', 'REVIEWED'):
            for field_name in ('why_overlooked', 'how_it_makes_money', 'biggest_risk'):
                require(bool((entry.get(field_name) or '').strip()),
                        f'{rid}/{iid}: {entry["status"]} 必须填写 {field_name}')
        if task_id := entry.get('linked_task_id'):
            require(task_id in s.tasks, f'{rid}/{iid}: 关联任务 {task_id} 不存在')
        if entry['status'] == 'REVIEWED':
            linked_rid = entry.get('linked_research_id')
            require(bool(linked_rid and linked_rid in s.reports),
                    f'{rid}/{iid}: REVIEWED 必须关联已通过校验的正式研究报告')
            has_approve = any(
                rev['research_id'] == linked_rid and rev['verdict'] == 'APPROVE'
                for rev in s.reviews.values()
            )
            require(has_approve, f'{rid}/{iid}: REVIEWED 必须已获得正式 APPROVE 独立复核')


def collect(root: Path = DATA) -> Snapshot:
    """读取并校验全部输入层。基础层与任务层损坏即失败；研究/复核/翻查逐文件容错并记录拒绝原因。"""
    issuers = _rows(root, 'issuers', 'issuer', 'issuer_id')
    securities = _rows(root, 'securities', 'security', 'ticker')
    financials = _rows(root, 'financials', 'financials', 'issuer_id')
    tasks = _rows(root, 'tasks', 'task', 'task_id')
    s = Snapshot(root, issuers, securities, financials, {}, tasks, {}, {}, {})
    _audit_base(s)
    from . import identity

    identity.apply(s)
    s.prices = _load_prices(s)
    s.financials = {i: f for i, f in financials.items() if i in s.issuers}
    _audit_base(s)
    for task_id, task in tasks.items():
        try:
            _audit_task(s, task)
        except ValueError as exc:
            raise ValueError(f'tasks/{task_id}.json: {exc}') from exc

    from . import reading

    reading.collect(s)
    rejected = s.rejected
    s.blocked.update(rejected)
    pending = {}
    for path in sorted((root / 'reports').glob('*.json')):
        rel = str(path.relative_to(root))
        try:
            report = read(path)
            require(
                isinstance(report, dict) and report.get('research_id') == path.stem,
                f'{path}: 文件名必须匹配 research_id',
            )
            if report.get('schema_version') == '3.0':
                validate('route_report', report)
                pending[path.stem] = report
            else:
                s.reports_raw[path.stem] = report
        except (OSError, ValueError) as exc:
            rejected[rel] = str(exc)
            s.blocked.add(rel)
    for rid, report in s.reports_raw.items():
        try:
            audit_report(s, report)
            s.reports[rid] = report
        except (ValueError, OSError) as exc:
            rejected[f'reports/{rid}.json'] = str(exc)
    for rid, report in reading.chain(pending, 'parent_research_id'):
        try:
            audit_report(s, report)
            for src in report['evidence']:
                reading.remember_source(s, src)
            s.route_reports[rid] = report
            s.latest_route[(report['issuer_id'], report['route'])] = report
        except (ValueError, OSError, ArithmeticError) as exc:
            rejected[f'reports/{rid}.json'] = str(exc)
            s.blocked.add(f'reports/{rid}.json')

    for path in sorted((root / 'reviews').glob('*.json')):
        rel = str(path.relative_to(root))
        review = None
        try:
            review = read(path)
            require(
                isinstance(review, dict) and review.get('review_id') == path.stem,
                f'{path}: 文件名必须匹配 review_id',
            )
            audit_review(s, review)
            dest = s.route_reviews if review.get('schema_version') == '3.0' else s.reviews
            dest[path.stem] = review
        except (ValueError, OSError) as exc:
            rejected[rel] = str(exc)
            if (
                not isinstance(review, dict)
                or review.get('schema_version') == '3.0'
                or review.get('research_id') in pending
            ):
                s.blocked.add(rel)

    scans = {}
    scans_dir = root / 'scans'
    if scans_dir.is_dir():
        for path in sorted(scans_dir.glob('*.json')):
            round_id = path.name.removesuffix('.json')
            try:
                scan_round = read(path)
                require(
                    isinstance(scan_round, dict) and scan_round.get('round_id') == round_id,
                    f'{path}: 文件名必须匹配 round_id',
                )
                audit_scan_round(s, scan_round)
            except (ValueError, OSError) as exc:
                rejected[f'scans/{round_id}.json'] = str(exc)
                continue
            scans[round_id] = scan_round
    s.scans = scans

    s.rejected = rejected
    return s


def load(root: Path = DATA) -> Snapshot:
    """严格读取：任何输入层文件损坏都抛错。供提交入口与全量体检使用。"""
    s = collect(root)
    require(
        not s.rejected,
        '存在被拒绝的研究或复核:\n' + '\n'.join(f'  {k}: {v}' for k, v in sorted(s.rejected.items())),
    )
    return s


INPUTS = {
    'report': ('author_agent', 'reports', 'research_id'),
    'review': ('reviewer_agent', 'reviews', 'review_id'),
    'scan_round': ('agent', 'scans', 'round_id'),
    'reading': ('agent', 'readings', 'reading_id'),
    'statement': ('agent', 'statements', 'statement_id'),
    'event': ('agent', 'events', 'event_id'),
}
COMMANDS = {'submit-' + ('scan' if k == 'scan_round' else k): k for k in INPUTS}


def submit_batch(root, kind, records, agent):
    """Validate a packet under one lock. A partial I/O retry is an idempotent replay."""
    from . import reading

    require(kind in ('reading', 'statement', 'event'), '仅原文阅读、财报补录或事项支持成包追加')
    identity, folder, key = INPUTS[kind]
    paths = {}
    with locked(root):
        s = load(root)
        for record in records:
            validate(kind, record)
            require(record[identity] == agent, f'{identity} 与提交人不一致')
            path = root / folder / f"{record[key]}.json"
            payload = encode(record)
            if path.exists() or path in paths:
                if (paths[path] if path in paths else path.read_bytes()) != payload:
                    raise FileExistsError(path)
            else:
                if kind == 'reading':
                    frozen = s.rosters.get(record['roster_version'])
                    require(
                        frozen
                        and frozen.get('register_sha256') == s.register
                        and frozen['issuer_ids'] == sorted(s.issuers),
                        '请按当前身份表与已冻结名册执行',
                    )
                reading.accept(s, kind, record)
            paths[path] = payload
        for path, payload in paths.items():
            save(path, payload, append=True)
    return list(paths)


def submit(root: Path, kind: str, record: dict, agent: str) -> Path:
    if kind in ('reading', 'statement', 'event'):
        return submit_batch(root, kind, [record], agent)[0]
    validate(kind, record)
    identity, folder, key = INPUTS[kind]
    require(record[identity] == agent, f'{identity} 与提交人不一致')
    path = root / folder / f"{record[key]}.json"
    with locked(root):
        s = collect(root)
        if record.get('schema_version') == '3.0':
            require(not s.rejected, '体检未通过，暂停追加：请先恢复原件并运行 check')
            if path.exists():
                if path.read_bytes() == encode(record):
                    return path  # idempotent replay of an already audited immutable input
                raise FileExistsError(path)
        if kind == 'report':
            audit_report(s, record)
        elif kind == 'review':
            audit_review(s, record)
        elif kind == 'scan_round':
            audit_scan_round(s, record)
        save(path, encode(record), append=True)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=DATA)
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('check', help='全量体检：基础层必须通过，研究/复核/翻查逐文件报告拒绝原因')
    commands.add_parser('calculate', help='研究草稿复算，不写入任何文件').add_argument('path', type=Path)
    plan = commands.add_parser('plan', help='只读：重放名册，列出不重叠工作包和最早未读断点')
    plan.add_argument('--as-of')
    plan.add_argument('--package')
    plan.add_argument('--roster-version', help='按已冻结版本复看只读工作包')
    freeze = commands.add_parser('freeze-roster', help='通过体检后追加冻结全量名册，供外部 Agent 分包执行')
    freeze.add_argument('--as-of', required=True)
    for action_name in COMMANDS:
        command = commands.add_parser(action_name, help='检查并追加文件，不发布')
        if COMMANDS[action_name] in ('reading', 'statement', 'event'):
            command.add_argument('path', type=Path, nargs='+')
        else:
            command.add_argument('path', type=Path)
        command.add_argument('--agent', required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == 'check':
            s = collect(args.data_dir)
            print(
                f'校验结果：{len(s.issuers)} 家发行主体，{len(s.securities)} 只证券，{len(s.tasks)} 个任务，'
                f'{len(s.reports) + len(s.route_reports)} 份研究，{len(s.reviews) + len(s.route_reviews)} 份复核，'
                f'{len(s.scans)} 轮旧扫描，{len(s.readings)} 条阅读记录，{len(s.statements)} 份财报补录'
            )
            for key, reason in sorted(s.rejected.items()):
                print(f'  拒绝 {key}: {reason}', file=sys.stderr)
            return 1 if s.rejected else 0
        elif args.action == 'plan':
            from . import reading

            print(
                encode(
                    reading.plan(collect(args.data_dir), args.as_of, args.package, args.roster_version)
                ).decode(),
                end='',
            )
        elif args.action == 'freeze-roster':
            from . import reading

            print(reading.freeze(args.data_dir, args.as_of)['roster_version'])
        elif args.action == 'calculate':
            print(encode(calculate(collect(args.data_dir), read(args.path))).decode(), end='')
        elif isinstance(args.path, list):
            for path in submit_batch(
                args.data_dir, COMMANDS[args.action], map(read, args.path), args.agent
            ):
                print(path, digest(path))
        else:
            path = submit(args.data_dir, COMMANDS[args.action], read(args.path), args.agent)
            print(path, digest(path))
        return 0
    except (OSError, ValueError, ArithmeticError) as exc:
        print(f'拒绝: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
