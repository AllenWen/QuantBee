"""引擎 · 全市场数据底座同步：拉取 A 股（沪深）与港股通名录、行情、核心财报 → 输入层 JSON。

已冻结名册的常用命令（不更新财务、名册或研究，不覆盖旧价）::

    python -m engine.sync_universe --prices-only --package p-0001
    python -m engine.sync_universe --prices-only --missing-fx
    python -m engine.sync_universe --prices-only

以下为未冻结的旧库初始化用法，当前库禁用::

    python -m engine.sync_universe --limit 20
    python -m engine.sync_universe --limit 20 --include 600519.SH 00700.HK
    python -m engine.sync_universe --limit 0                    # 不限量（自行承担抓取时间与限流风险）
    python -m engine.sync_universe --limit 50 --refresh         # 忽略缓存重抓财务数据

设计要点
--------
* 名录：A 股用 ``akshare.stock_info_a_code_name``（沪深，剔除北交所）；港股通用上交所
  港股通标的证券名单接口（仅股票，剔除 ETF）。
* 行情：腾讯行情批量接口（A 股 + 港股同一接口），给出最新价 / 总市值 / 总股本。
* 财报：A 股用新浪三大报表（利润表 / 现金流量表 / 资产负债表，年度）；港股通用
  东财港股三大报表 + 港股财务指标（币种）。
* 断点缓存：``data/cache/``（不提交）。任何一家公司的原始财务快照 / 行情 / 简介
  都有磁盘缓存，失败写 ``data/cache/failures.jsonl``，重跑自动跳过成功项。
* 只写输入层：``data/issuers``、``data/securities``、``data/financials``、``data/prices``。
  估值初筛、趋势与研究结论一律由 ``python3 -m engine.publish`` 在发布时计算；
  本程序不生成 ``data/index.json`` 或任何公开结果。
* issuer_id 解析：优先查 ``data/issuer_map.json``（{ticker: issuer_id}，用于同一公司
  多个上市地点的合并）；缺失时按 ticker 派生并显式警告需要人工归并。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
ISSUERS_DIR = DATA_DIR / "issuers"
SECURITIES_DIR = DATA_DIR / "securities"
FINANCIALS_DIR = DATA_DIR / "financials"
PRICES_DIR = DATA_DIR / "prices"
ISSUER_MAP_PATH = DATA_DIR / "issuer_map.json"
CACHE_DIR = DATA_DIR / "cache"

DEFAULT_INCLUDE = []
DEFAULT_LIMIT = 30
DEFAULT_MIN_NET_MARGIN = 0.10

#: track 规则（金额为交易币种）
GIANT_MARKET_CAP = 100_000_000_000      # ≥ 1000 亿 → GIANT 阳光巨头
STONE_MAX_MARKET_CAP = 30_000_000_000   # ≤ 300 亿
STONE_MIN_NET_MARGIN = 0.15             # 且净利率 ≥ 15% → STONE 石头下隐形冠军

TENCENT_QT_BATCH = 60
QUOTE_TTL_SECONDS = 20 * 3600
UNIVERSE_TTL_SECONDS = 7 * 24 * 3600
FIN_TTL_SECONDS = 30 * 24 * 3600
PROFILE_TTL_SECONDS = 30 * 24 * 3600
FX_TTL_SECONDS = 12 * 3600
MAX_FINANCIAL_FIRMS = 2  # 自动采样里最多放几家金融/地产（演示“估值不适用”）

SOUTHBOUND_URL = (
    "https://query.sse.com.cn/commonQuery.do?sqlId=COMMON_SSE_JYFW_HGT_XXPL_BDZQQD_L"
    "&isPagination=true&pageHelp.pageSize={page_size}&pageHelp.pageNo={page}"
    "&pageHelp.beginPage={page}&pageHelp.endPage={page}&pageHelp.cacheSize=1"
)

FINANCIAL_KEYWORDS = ("银行", "保险", "证券", "信托", "期货", "金融", "资本市场服务", "货币金融服务")
REIT_KEYWORDS = ("房地产", "地产", "REIT", "置业")

CURRENCY_MAP = {
    "人民币": "CNY", "CNY": "CNY", "RMB": "CNY",
    "港币": "HKD", "港元": "HKD", "HKD": "HKD",
    "美元": "USD", "USD": "USD",
    "新加坡元": "SGD", "SGD": "SGD",
    "日元": "JPY", "JPY": "JPY",
    "欧元": "EUR", "EUR": "EUR",
    "英镑": "GBP", "GBP": "GBP",
}

# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(out) or math.isinf(out):
        return None
    return out


def _clean_name(text: Any) -> str:
    return re.sub(r"[\s\u3000]+", "", str(text or "")).strip()


def _read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _is_fresh(path: Path, ttl_seconds: float) -> bool:
    try:
        age = time.time() - path.stat().st_mtime
    except OSError:
        return False
    return age < ttl_seconds


def _log_failure(step: str, item: str, url: str, error: Any) -> None:
    path = CACHE_DIR / "failures.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"at": _now(), "step": step, "item": item, "url": url, "error": str(error)[:500]}
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


_SESSION = None


def _http():
    global _SESSION
    if _SESSION is None:
        import requests

        _SESSION = requests.Session()
        _SESSION.headers.update({
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
            "Accept": "*/*",
        })
    return _SESSION


def _get_text(url: str, *, headers: dict | None = None, timeout: int = 20, encoding: str | None = None,
              params: dict | None = None) -> str:
    resp = _http().get(url, params=params or {}, headers=headers or {}, timeout=timeout)
    resp.raise_for_status()
    if encoding:
        resp.encoding = encoding
    return resp.text


def _get_json(url: str, *, headers: dict | None = None, timeout: int = 20,
              params: dict | None = None) -> Any:
    resp = _http().get(url, params=params or {}, headers=headers or {}, timeout=timeout)
    resp.raise_for_status()
    return resp.json()


def _retry(fn, *, attempts: int = 3, delay: float = 2.0, label: str = ""):
    """给不稳定的公开接口加一点耐心（交易所接口偶发 SSL EOF / 超时）。"""
    last: Exception | None = None
    for i in range(attempts):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(delay * (i + 1))
    assert last is not None
    if label:
        _log_failure(f"retry:{label}", label, "", last)
    raise last


# ---------------------------------------------------------------------------
# 1. 名录
# ---------------------------------------------------------------------------
def fetch_universe_a(*, refresh: bool = False) -> list[dict]:
    """沪深 A 股名录（剔除北交所）。"""
    path = CACHE_DIR / "universe_a.json"
    if not refresh and _is_fresh(path, UNIVERSE_TTL_SECONDS):
        cached = _read_json(path)
        if cached:
            return cached["rows"]

    import akshare as ak

    df = _retry(ak.stock_info_a_code_name, label="stock_info_a_code_name")
    rows: list[dict] = []
    for code_raw, name_raw in zip(df["code"].astype(str), df["name"].astype(str)):
        code = code_raw.strip().zfill(6)
        if code.startswith("6"):
            exchange, suffix = "SSE", "SH"
        elif code.startswith(("0", "3")):
            exchange, suffix = "SZSE", "SZ"
        else:
            continue  # 北交所 / 其他板块不在本仓库范围
        rows.append({
            "ticker": f"{code}.{suffix}", "code": code, "name": _clean_name(name_raw),
            "name_en": None, "exchange": exchange, "market": "A_SHARE",
        })
    _write_json(path, {"fetched_at": _now(), "count": len(rows), "rows": rows})
    return rows


def fetch_universe_hk(*, refresh: bool = False) -> list[dict]:
    """港股通（南向）标的证券名单 —— 上交所披露，仅保留股票，剔除 ETF。"""
    path = CACHE_DIR / "universe_hk.json"
    if not refresh and _is_fresh(path, UNIVERSE_TTL_SECONDS):
        cached = _read_json(path)
        if cached:
            return cached["rows"]

    page, raw_rows = 1, []
    while True:
        url = SOUTHBOUND_URL.format(page=page, page_size=200)
        payload = _get_json(url, headers={"Referer": "https://www.sse.com.cn/"})
        page_help = payload.get("pageHelp") or {}
        data = page_help.get("data") or []
        raw_rows.extend(data)
        total_pages = int(page_help.get("pageCount") or 1)
        if not data or page >= total_pages:
            break
        page += 1
        time.sleep(0.2)

    stocks: list[dict] = []
    seen: set[str] = set()
    for r in raw_rows:
        if str(r.get("SECURITY_TYPE", "")).strip() != "股票":
            continue
        code = str(r.get("SECURITY_CODE", "")).strip().zfill(5)
        ticker = f"{code}.HK"
        if ticker in seen:
            continue
        seen.add(ticker)
        stocks.append({
            "ticker": ticker, "code": code, "name": _clean_name(r.get("ABBR_CN")),
            "name_en": (str(r.get("ABBR_EN") or "").strip() or None),
            "exchange": "HKEX", "market": "HK_CONNECT",
        })
    _write_json(path, {"fetched_at": _now(), "count": len(stocks), "rows": stocks})
    return stocks


# ---------------------------------------------------------------------------
# 2. 行情快照（腾讯批量接口）
# ---------------------------------------------------------------------------
def _tencent_code(ticker: str) -> str:
    code, suffix = ticker.split(".")
    return f"{suffix.lower()}{code}"


def parse_tencent_quote(ticker: str, body: str) -> dict | None:
    """解析腾讯行情一行；返回 price / market_cap / shares / price_date / pe / pb。"""
    parts = body.split("~")
    if len(parts) < 50:
        return None
    if parts[2] and parts[2] != ticker.split('.')[0]:
        return None
    price = _to_float(parts[3])
    mcap_yi = _to_float(parts[45]) or _to_float(parts[44])
    if price is None or price <= 0 or mcap_yi is None or mcap_yi <= 0:
        return None
    market_cap = mcap_yi * 1e8
    pe = _to_float(parts[39])

    if ticker.endswith(".HK"):
        total_shares = _to_float(parts[69]) if len(parts) > 69 else None
        listing_shares = _to_float(parts[70]) if len(parts) > 70 else None
        shares = listing_shares if (listing_shares and listing_shares > 0) else total_shares
        pb = None
        stamp = parts[30] if len(parts) > 30 else ""
        m = re.match(r"(\d{4})/(\d{1,2})/(\d{1,2})", stamp)
        price_date = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else None
    else:
        total_shares = _to_float(parts[73]) if len(parts) > 73 else None
        listing_shares = None
        shares = total_shares
        pb = _to_float(parts[46])
        stamp = parts[30] if len(parts) > 30 else ""
        price_date = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}" if re.match(r"\d{8}", stamp or "") else None

    # Field 6 is actual turnover in lots/shares for the stamped session. Never assume that
    # a carried-forward close with no trades means tradable. A formal suspension overrides it.
    status = "UNKNOWN"
    if any(x.strip().upper() in {"停牌", "SUSPENDED", "HALTED"} for x in parts):
        status = "SUSPENDED"
    elif price_date and (_to_float(parts[6]) or 0) > 0:
        status = "TRADING"
    if shares is None or shares <= 0:
        shares = market_cap / price
    if total_shares is not None and total_shares <= 0:
        total_shares = None
    if listing_shares is not None and listing_shares <= 0:
        listing_shares = None
    return {
        "price": price,
        "trading_status":status,
        "market_cap": market_cap,
        "shares_outstanding": shares,
        "total_shares": total_shares,
        "listing_shares": listing_shares,
        "pe": pe,
        "pb": pb,
        "price_date": price_date,
        "source": "tencent_qt",
    }


def fetch_quotes(tickers: Iterable[str], *, refresh: bool = False,
                 sleep: float = 0.15) -> dict[str, dict]:
    """批量行情（带磁盘缓存；默认 20 小时内不重复请求）。"""
    tickers = list(tickers)
    path = CACHE_DIR / "quotes.json"
    cache: dict[str, dict] = _read_json(path, {}) or {}
    now = time.time()
    out: dict[str, dict] = {}
    todo: list[str] = []
    for t in tickers:
        item = cache.get(t)
        if (not refresh) and item and (now - float(item.get("_ts", 0)) < QUOTE_TTL_SECONDS) and item.get("price"):
            out[t] = item
        else:
            todo.append(t)

    for i in range(0, len(todo), TENCENT_QT_BATCH):
        batch = todo[i:i + TENCENT_QT_BATCH]
        code_to_ticker = {_tencent_code(t): t for t in batch}
        url = "https://qt.gtimg.cn/q=" + ",".join(code_to_ticker)
        try:
            text = _get_text(url, headers={"Referer": "https://gu.qq.com/"}, encoding="gbk")
        except Exception as exc:  # noqa: BLE001
            _log_failure("tencent_quote", ",".join(batch[:3]), url, exc)
            continue
        for line in text.strip().splitlines():
            var, sep, rest = line.partition("=")
            if not sep:
                continue
            key = var.strip().replace("v_", "")
            ticker = code_to_ticker.get(key)
            if not ticker:
                continue
            body = rest.strip().strip(";").strip('"')
            parsed = parse_tencent_quote(ticker, body)
            if parsed:
                parsed["_ts"] = now
                cache[ticker] = parsed
                out[ticker] = parsed
        time.sleep(sleep)
    _write_json(path, cache)
    return out


# ---------------------------------------------------------------------------
# 3. 公司简介 / 行业
# ---------------------------------------------------------------------------
def fetch_profile(ticker: str, *, refresh: bool = False) -> dict:
    """行业分类 + 英文名（巨潮 / 东财 F10，带缓存）。"""
    path = CACHE_DIR / "profile" / f"{ticker}.json"
    if not refresh and _is_fresh(path, PROFILE_TTL_SECONDS):
        cached = _read_json(path)
        if cached:
            return cached

    import akshare as ak

    code = ticker.split(".")[0]
    sector, name_en, source = "", None, ""
    if ticker.endswith(".HK"):
        df = _retry(lambda: ak.stock_hk_company_profile_em(symbol=code), label=f"hk_profile:{code}")
        if len(df):
            row = df.iloc[0]
            sector = str(row.get("所属行业") or "").strip()
            name_en = str(row.get("英文名称") or "").strip() or None
            source = "akshare.stock_hk_company_profile_em"
    else:
        df = _retry(lambda: ak.stock_profile_cninfo(symbol=code), label=f"cninfo_profile:{code}")
        if len(df):
            row = df.iloc[0]
            sector = str(row.get("所属行业") or "").strip()
            name_en = str(row.get("英文名称") or "").strip() or None
            source = "akshare.stock_profile_cninfo"
    out = {"sector": sector or "未分类", "name_en": name_en, "source": source, "fetched_at": _now()}
    _write_json(path, out)
    return out


def is_financial_or_reit(sector: str) -> bool:
    text = sector or ""
    return any(k in text for k in FINANCIAL_KEYWORDS) or any(k in text for k in REIT_KEYWORDS)


# ---------------------------------------------------------------------------
# 4. 汇率（Frankfurter / ECB）
# ---------------------------------------------------------------------------
def fetch_fx(base: str, quote: str, *, refresh: bool = False) -> dict | None:
    """1 单位 base = rate 单位 quote。"""
    if base == quote:
        return {"rate": 1.0, "date": _today(), "source": "identity"}
    path = CACHE_DIR / "fx.json"
    cache: dict[str, dict] = _read_json(path, {}) or {}
    key = f"{base}->{quote}"
    item = cache.get(key)
    if (not refresh) and item and (time.time() - float(item.get("_ts", 0)) < FX_TTL_SECONDS):
        return item
    url = f"https://api.frankfurter.app/latest?from={base}&to={quote}"
    try:
        payload = _get_json(url, timeout=15)
        rate = _to_float((payload.get("rates") or {}).get(quote))
        if rate is None or rate <= 0:
            return None
        item = {"rate": rate, "date": payload.get("date"), "source": "frankfurter.app (ECB)", "_ts": time.time()}
        cache[key] = item
        _write_json(path, cache)
        return item
    except Exception as exc:  # noqa: BLE001
        _log_failure("fx", key, url, exc)
        return item  # 过期也比没有好


# ---------------------------------------------------------------------------
# 5. 财务数据：A 股（新浪三大报表 · 年度）
# ---------------------------------------------------------------------------
def _row_val(row: Any, *names: str) -> float | None:
    """从一行报表里按顺序取第一个可用数值。"""
    for name in names:
        if name in row:
            val = _to_float(row[name])
            if val is not None:
                return val
    return None


def _sum_or_none(*values: float | None) -> float | None:
    vals = [v for v in values if v is not None]
    return float(sum(vals)) if vals else None


def _parse_a_statements(income: Any, cash: Any, balance: Any) -> list[dict]:
    """把新浪三张表解析成按年（12-31）的标准化记录，升序返回。"""

    def annual_rows(df: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if df is None or not hasattr(df, "iterrows"):
            return out
        for _, row in df.iterrows():
            date_raw = str(row.get("报告日", "")).strip()
            if not re.fullmatch(r"\d{8}", date_raw) or not date_raw.endswith("1231"):
                continue
            out[date_raw] = row
        return out

    inc_by_date = annual_rows(income)
    cf_by_date = annual_rows(cash)
    bs_by_date = annual_rows(balance)
    dates = sorted(set(inc_by_date) & set(cf_by_date) & set(bs_by_date))
    if not dates:
        dates = sorted(set(inc_by_date) | set(cf_by_date) | set(bs_by_date))

    records: list[dict] = []
    for date_raw in dates:
        inc = inc_by_date.get(date_raw)
        cf = cf_by_date.get(date_raw)
        bs = bs_by_date.get(date_raw)

        revenue = ni = ebit = tax_rate = ocf = capex = wc = ic = equity = net_cash = None
        other_cash_like = None
        if inc is not None:
            revenue = _row_val(inc, "营业收入", "营业总收入")
            ni = _row_val(inc, "归属于母公司所有者的净利润", "净利润")
            pbt = _row_val(inc, "利润总额")
            interest_exp = _row_val(inc, "利息费用")
            finance_exp = _row_val(inc, "财务费用")
            if pbt is not None:
                add_back = interest_exp if interest_exp is not None else max(finance_exp or 0.0, 0.0)
                ebit = pbt + add_back
                tax_exp = _row_val(inc, "所得税费用")
                if tax_exp is not None and pbt > 0:
                    tax_rate = min(max(tax_exp / pbt, 0.0), 0.6)
        if cf is not None:
            ocf = _row_val(cf, "经营活动产生的现金流量净额")
            capex = _row_val(cf, "购建固定资产、无形资产和其他长期资产所支付的现金")
        if bs is not None:
            ar = _row_val(bs, "应收票据及应收账款")
            if ar is None:
                ar = _sum_or_none(_row_val(bs, "应收账款"), _row_val(bs, "应收票据"))
            inv = _row_val(bs, "存货")
            ap = _row_val(bs, "应付票据及应付账款")
            if ap is None:
                ap = _sum_or_none(_row_val(bs, "应付账款"), _row_val(bs, "应付票据"))
            if ar is not None or inv is not None or ap is not None:
                wc = (ar or 0.0) + (inv or 0.0) - (ap or 0.0)

            equity = _row_val(bs, "所有者权益(或股东权益)合计")
            if equity is None:
                equity = _sum_or_none(_row_val(bs, "归属于母公司股东权益合计"), _row_val(bs, "少数股东权益"))
            debt = _sum_or_none(_row_val(bs, "短期借款"), _row_val(bs, "长期借款"), _row_val(bs, "应付债券"))
            cash_like = _sum_or_none(_row_val(bs, "货币资金"), _row_val(bs, "交易性金融资产"))
            if equity is not None:
                ic = (equity or 0.0) + (debt or 0.0) - (cash_like or 0.0)
            if cash_like is not None or debt is not None:
                net_cash = (cash_like or 0.0) - (debt or 0.0)
            other_cash_like = _sum_or_none(
                _row_val(bs, "拆出资金"), _row_val(bs, "一年内到期的非流动资产")
            )

        records.append({
            "year": int(date_raw[:4]),
            "period_end": f"{date_raw[:4]}-{date_raw[4:6]}-{date_raw[6:8]}",
            "revenue": revenue,
            "net_income": ni,
            "ebit": ebit,
            "tax_rate": round(tax_rate, 6) if tax_rate is not None else None,
            "ocf": ocf,
            "capex": capex,
            "da": None,
            "working_capital": wc,
            "invested_capital": ic,
            "equity": equity,
            "net_cash": net_cash,
            "net_margin": (ni / revenue) if (ni is not None and revenue) else None,
            "other_cash_like_excluded": other_cash_like,
        })
    return records


def fetch_financials_a(ticker: str, *, refresh: bool = False) -> dict:
    """A 股年度财务摘要（新浪三大报表），带磁盘缓存。"""
    path = CACHE_DIR / "fin" / f"{ticker}.json"
    if not refresh and _is_fresh(path, FIN_TTL_SECONDS):
        cached = _read_json(path)
        if cached:
            return cached

    import akshare as ak

    code = ticker.split(".")[0]
    sina = ("sh" if ticker.endswith(".SH") else "sz") + code
    income = _retry(lambda: ak.stock_financial_report_sina(symbol=sina, indicator="利润表"), label=f"a_income:{ticker}")
    time.sleep(0.2)
    cash = _retry(lambda: ak.stock_financial_report_sina(symbol=sina, indicator="现金流量表"), label=f"a_cash:{ticker}")
    time.sleep(0.2)
    balance = _retry(lambda: ak.stock_financial_report_sina(symbol=sina, indicator="资产负债表"), label=f"a_balance:{ticker}")

    years = _parse_a_statements(income, cash, balance)
    out = {
        "ticker": ticker, "currency": "CNY", "source": "sina_statements", "fetched_at": _now(),
        "years": years[-6:],  # 最近 6 个年度足够复算
    }
    _write_json(path, out)
    return out


# ---------------------------------------------------------------------------
# 6. 财务数据：港股通（东财港股三大报表 · 年度，长表）
# ---------------------------------------------------------------------------
HK_IS_ITEMS = {
    "revenue": ("004001999", "004001001"),     # 营运收入 / 营业额
    "ebit": ("004010999",),                     # 经营溢利
    "pbt": ("004011999",),                      # 除税前溢利
    "finance_cost": ("004011201",),             # 融资成本
    "tax": ("004012001",),                      # 税项
    "net_income": ("004025002",),               # 股东应占溢利
}
HK_CF_ITEMS = {
    "ocf": ("003999",),                         # 经营业务现金净额
    "da": ("001009",),                          # 折旧及摊销
    "capex": ("005007",),                       # 购建无形资产及其他资产（流出，负数）
    "buyback": ("007008",),                     # 回购股份
    "dividends_paid": ("007004",),              # 已付股息(融资)
}
HK_BS_ITEMS = {
    "cash": ("004002010",),                     # 现金及等价物
    "short_deposit": ("004002011",),            # 短期存款
    "fv_current": ("004002013",),               # 指定以公允价值记账之金融资产(流动)
    "short_debt": ("004011010",),               # 短期贷款
    "long_debt": ("004020001",),                # 长期贷款
    "notes_nc": ("004020018",),                 # 应付票据(非流动)
    "inventory": ("004002001",),                # 存货
    "receivables": ("004002003",),              # 应收帐款
    "payables": ("004011001",),                 # 应付帐款
    "notes_payable": ("004011002",),            # 应付票据
    "equity": ("004030999",),                   # 股东权益（归母）
    "minority": ("004027999",),                 # 少数股东权益
    "total_equity": ("004028999",),             # 净资产（含少数股东）
    "total_assets": ("004009999",),
}


def _pivot_hk_long(df: Any) -> dict[str, dict[str, float]]:
    """东财港股长表（报告期 × 项目代码）→ {date: {code: amount}}。"""
    out: dict[str, dict[str, float]] = {}
    if df is None or not hasattr(df, "iterrows"):
        return out
    for _, row in df.iterrows():
        date = str(row.get("报告期", ""))[:10]
        code = str(row.get("项目代码", "")).strip()
        amt = _to_float(row.get("金额"))
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) or not code or amt is None:
            continue
        out.setdefault(date, {})[code] = amt
    return out


def _hk_pick(items: dict[str, float], codes: Iterable[str]) -> float | None:
    for code in codes:
        if code in items and items[code] is not None:
            return items[code]
    return None


def _parse_hk_statements(income: Any, cash: Any, balance: Any) -> list[dict]:
    is_by_date = _pivot_hk_long(income)
    cf_by_date = _pivot_hk_long(cash)
    bs_by_date = _pivot_hk_long(balance)
    dates = sorted(set(is_by_date) | set(cf_by_date) | set(bs_by_date))

    records: list[dict] = []
    for date in dates:
        is_items = is_by_date.get(date, {})
        cf_items = cf_by_date.get(date, {})
        bs_items = bs_by_date.get(date, {})

        revenue = _hk_pick(is_items, HK_IS_ITEMS["revenue"])
        ni = _hk_pick(is_items, HK_IS_ITEMS["net_income"])
        pbt = _hk_pick(is_items, HK_IS_ITEMS["pbt"])
        fin_cost = _hk_pick(is_items, HK_IS_ITEMS["finance_cost"])
        tax = _hk_pick(is_items, HK_IS_ITEMS["tax"])
        op_profit = _hk_pick(is_items, HK_IS_ITEMS["ebit"])
        ebit = (pbt + fin_cost) if (pbt is not None and fin_cost is not None) else (pbt if pbt is not None else op_profit)
        tax_rate = None
        if tax is not None and pbt is not None and pbt > 0:
            tax_rate = min(max(tax / pbt, 0.0), 0.6)

        ocf = _hk_pick(cf_items, HK_CF_ITEMS["ocf"])
        da = _hk_pick(cf_items, HK_CF_ITEMS["da"])
        capex_raw = _hk_pick(cf_items, HK_CF_ITEMS["capex"])
        capex = abs(capex_raw) if capex_raw is not None else None
        buyback = _hk_pick(cf_items, HK_CF_ITEMS["buyback"])
        dividends_paid = _hk_pick(cf_items, HK_CF_ITEMS["dividends_paid"])

        cash_ = _hk_pick(bs_items, HK_BS_ITEMS["cash"])
        short_deposit = _hk_pick(bs_items, HK_BS_ITEMS["short_deposit"])
        fv_current = _hk_pick(bs_items, HK_BS_ITEMS["fv_current"])
        short_debt = _hk_pick(bs_items, HK_BS_ITEMS["short_debt"])
        long_debt = _hk_pick(bs_items, HK_BS_ITEMS["long_debt"])
        notes_nc = _hk_pick(bs_items, HK_BS_ITEMS["notes_nc"])
        inventory = _hk_pick(bs_items, HK_BS_ITEMS["inventory"])
        receivables = _hk_pick(bs_items, HK_BS_ITEMS["receivables"])
        payables = _hk_pick(bs_items, HK_BS_ITEMS["payables"])
        notes_payable = _hk_pick(bs_items, HK_BS_ITEMS["notes_payable"])
        total_equity = _hk_pick(bs_items, HK_BS_ITEMS["total_equity"])
        if total_equity is None:
            total_equity = _sum_or_none(_hk_pick(bs_items, HK_BS_ITEMS["equity"]),
                                        _hk_pick(bs_items, HK_BS_ITEMS["minority"]))

        cash_like = _sum_or_none(cash_, short_deposit, fv_current)
        debt = _sum_or_none(short_debt, long_debt, notes_nc)
        net_cash = ((cash_like or 0.0) - (debt or 0.0)) if (cash_like is not None or debt is not None) else None
        ic = ((total_equity or 0.0) + (debt or 0.0) - (cash_like or 0.0)) if total_equity is not None else None
        wc = None
        if receivables is not None and payables is not None:
            wc = receivables + (inventory or 0.0) - payables - (notes_payable or 0.0)

        records.append({
            "year": int(date[:4]),
            "period_end": date,
            "revenue": revenue,
            "net_income": ni,
            "ebit": ebit,
            "tax_rate": round(tax_rate, 6) if tax_rate is not None else None,
            "ocf": ocf,
            "capex": capex,
            "da": da,
            "working_capital": wc,
            "invested_capital": ic,
            "equity": total_equity,
            "net_cash": net_cash,
            "net_margin": (ni / revenue) if (ni is not None and revenue) else None,
            "buyback": abs(buyback) if buyback is not None else None,
            "dividends_paid": abs(dividends_paid) if dividends_paid is not None else None,
        })
    return records


def fetch_financials_hk(ticker: str, *, refresh: bool = False) -> dict:
    """港股通年度财务摘要（东财港股报表），带磁盘缓存。"""
    path = CACHE_DIR / "fin" / f"{ticker}.json"
    if not refresh and _is_fresh(path, FIN_TTL_SECONDS):
        cached = _read_json(path)
        if cached:
            return cached

    import akshare as ak

    code = ticker.split(".")[0]
    currency = "HKD"
    try:
        ind = _retry(lambda: ak.stock_financial_hk_analysis_indicator_em(symbol=code, indicator="按报告期"), label=f"hk_ind:{ticker}")
        if len(ind):
            raw_cur = str(ind.iloc[0].get("CURRENCY") or "").strip()
            currency = CURRENCY_MAP.get(raw_cur, raw_cur if re.fullmatch(r"[A-Z]{3}", raw_cur) else "HKD")
    except Exception as exc:  # noqa: BLE001
        _log_failure("hk_indicator_currency", ticker, "", exc)

    income = _retry(lambda: ak.stock_financial_hk_report_em(symbol=code, indicator="利润表", period="年度"), label=f"hk_income:{ticker}")
    time.sleep(0.2)
    cash = _retry(lambda: ak.stock_financial_hk_report_em(symbol=code, indicator="现金流量表", period="年度"), label=f"hk_cash:{ticker}")
    time.sleep(0.2)
    balance = _retry(lambda: ak.stock_financial_hk_report_em(symbol=code, indicator="资产负债表", period="年度"), label=f"hk_balance:{ticker}")

    years = _parse_hk_statements(income, cash, balance)
    out = {
        "ticker": ticker, "currency": currency, "source": "eastmoney_hk_statements",
        "fetched_at": _now(), "years": years[-6:],
    }
    _write_json(path, out)
    return out


# ---------------------------------------------------------------------------
# 7. 组装公司 JSON
# ---------------------------------------------------------------------------
def classify_track(market_cap: float | None, net_margin: float | None, financial: bool) -> str:
    if market_cap is None:
        return "OTHER"
    if market_cap >= GIANT_MARKET_CAP:
        return "GIANT"
    if (not financial and market_cap <= STONE_MAX_MARKET_CAP and net_margin is not None
            and net_margin >= STONE_MIN_NET_MARGIN):
        return "STONE"
    return "OTHER"


def _period_label(year: int) -> str:
    return f"FY{year}"


def resolve_issuer_id(ticker: str, issuer_map: dict[str, str]) -> str:
    """issuer_id 解析：先查人工归并表；缺失时按 ticker 派生并警告需要人工合并。"""
    mapped = issuer_map.get(ticker)
    if mapped:
        return mapped
    slug = re.sub(r"[^a-z0-9]+", "-", ticker.lower()).strip("-")
    print(f"  ! {ticker}: data/issuer_map.json 未登记 issuer_id，暂用派生标识 '{slug}'；"
          "同一公司多个上市地点时请在 issuer_map 中人工归并。")
    return slug


def _price_document(ticker, currency, financial_currency, quote, fx):
    price_doc = None
    if quote.get("price") and quote.get("price_date"):
        price_doc = {
            "ticker": ticker,
            "currency": currency,
            "price_date": quote["price_date"],
            "price": quote["price"],
            "shares_outstanding": quote["shares_outstanding"],
            "total_shares": quote.get("total_shares") if (quote.get("total_shares") or 0) > 0 else None,
            "price_source": quote["source"],
            "trading_status":quote.get("trading_status", "UNKNOWN"),
            "price_unit": "PER_SHARE",
            "share_unit": "SHARE",
            "shares_note": ("挂牌股数或市值反推数不得用于整司定价。只取直接返回的 total_shares；"
                            "当日有成交才记交易，零成交或缺字段记未知；正式停牌公告优先。"),
        }
        if quote.get("listing_shares") and quote["listing_shares"] > 0:
            price_doc["listing_shares"] = quote["listing_shares"]
        if financial_currency and financial_currency != currency:
            if fx and fx.get("rate") and fx.get("date") and fx["date"]<=quote["price_date"]:
                price_doc["fx"] = {
                    "from_currency": financial_currency,
                    "fx_rate": fx["rate"],
                    "fx_date": fx["date"],
                    "fx_source": fx["source"],
                }
            else:
                print(f"  ! {ticker}: 缺少 {financial_currency} → {currency} 汇率，价格快照暂无 fx，发布时该证券不计算折价。")
    return price_doc


def build_layer_documents(
    *,
    issuer_id: str,
    meta: dict,
    quote: dict,
    profile: dict,
    fin: dict,
    fx: dict | None,
    synced_at: str,
) -> dict[str, dict]:
    """把名录 / 行情 / 行业 / 财报拆成四个输入层文档（不含任何估值或研究结论）。

    返回 {"issuer", "security", "financials", "price"}；趋势、初筛估值与研究结论
    由 engine.publish 在发布时统一计算，本函数不做任何数学。
    """
    ticker = meta["ticker"]
    years: list[dict] = sorted(fin.get("years") or [], key=lambda r: r["year"])
    latest = years[-1] if years else {}
    net_margin = latest.get("net_margin")
    market_cap = quote.get("market_cap")
    financial = is_financial_or_reit(profile.get("sector", ""))
    track = classify_track(market_cap, net_margin, financial)
    financial_currency = fin.get("currency") or "CNY"
    currency = "HKD" if meta["exchange"] == "HKEX" else "CNY"

    financial_rows = []
    for row in years:
        financial_rows.append({k: v for k, v in row.items() if k != "other_cash_like_excluded"}
                              | {"available_on": row.get("available_on") or synced_at[:10]})

    warnings: list[str] = []
    gaps: list[str] = []
    if currency == "CNY":
        warnings.append("A股：所有者收益 = 经营现金流净额 − 购建固定资产等支付的现金；未单独拆分 D&A 与维持性资本开支。")
    else:
        warnings.append("港股：东财标准化现金流 005007 遗漏购建固定资产等付现，不能作为总 CapEx；批量 capex 留空，质量闸门不冒充通过。")
    warnings.append("net_cash = 货币资金/现金 + 交易性金融资产/短期存款 − 有息负债；未计入长期股权投资等投资资产。")
    warnings.append("未核实披露日的历史行以本次同步日期作为 available_on；数据源仅供核对，不是研究引文。")
    excluded = latest.get("other_cash_like_excluded")
    if excluded:
        warnings.append(
            f"另有 拆出资金/一年内到期的非流动资产 合计 {excluded / 1e8:,.1f} 亿元未计入 net_cash（保守）；"
            "研究时可按年报附注决定是否加回。"
        )
    if latest.get("da") is None:
        gaps.append("未取到折旧摊销（D&A）字段：估值使用 OCF−CapEx 口径，未做 EBIT 口径还原。")
    if not years:
        gaps.append("未取到年度财报数据。")
    elif len(years) < 2:
        gaps.append("仅有 1 个年度财报，无法计算经营趋势一阶导数。")

    issuer_name = str(meta.get("name") or "").strip() or str(profile.get("name_en") or "").strip() or ticker
    issuer_doc = {
        "issuer_id": issuer_id,
        "name": issuer_name,
        "name_en": profile.get("name_en") or meta.get("name_en"),
        "sector": profile.get("sector") or "未分类",
        "is_financial_or_reit": financial,
        "ir_hosts": [],
        "total_shares": quote.get("total_shares") if (quote.get("total_shares") or 0) > 0 else None,
    }
    security_doc = {
        "issuer_id": issuer_id,
        "ticker": ticker,
        "exchange": meta["exchange"],
        "market": meta["market"],
        "currency": currency,
        "track": track,
    }
    financials_doc = {
        "issuer_id": issuer_id,
        "currency": financial_currency,
        "unit": "UNIT",
        "financials": financial_rows,
        "data_quality": {
            "sources": [
                "akshare.stock_info_a_code_name" if meta["market"] == "A_SHARE" else "sse_query.hk_connect_list",
                "tencent_qt_quote",
                profile.get("source") or "profile",
                fin.get("source") or "financials",
            ],
            "warnings": warnings + (fin.get("warnings") or []),
            "gaps": gaps,
            "synced_at": synced_at,
        },
    }
    price_doc = _price_document(ticker, currency, financial_currency, quote, fx)
    return {"issuer": issuer_doc, "security": security_doc, "financials": financials_doc, "price": price_doc}


# ---------------------------------------------------------------------------
# 8. 候选排序 & 主流程
# ---------------------------------------------------------------------------
def order_candidates(universe: dict[str, dict], quotes: dict[str, dict],
                     include: list[str], seed: str) -> list[str]:
    """候选顺序：显式 include → 中小市值 → 港股中盘 → 大市值；每个池内按 hash 确定性打乱。"""
    ordered: list[str] = []
    seen: set[str] = set()
    for t in include:
        if t in universe and t not in seen:
            ordered.append(t)
            seen.add(t)

    def shuffled(pool: list[str]) -> list[str]:
        return sorted(pool, key=lambda t: hashlib.sha256(f"{seed}:{t}".encode()).hexdigest())

    a_small, hk_mid, a_large = [], [], []
    for t, meta in universe.items():
        if t in seen:
            continue
        q = quotes.get(t)
        if not q or not q.get("market_cap"):
            continue
        mc = q["market_cap"]
        if meta["market"] == "A_SHARE" and 3e9 <= mc <= 2.5e10:
            a_small.append(t)
        elif meta["market"] == "HK_CONNECT" and 5e9 <= mc <= 2e11:
            hk_mid.append(t)
        elif meta["market"] == "A_SHARE" and mc >= 1e11:
            a_large.append(t)

    for pool in (a_small, hk_mid, a_large):
        for t in shuffled(pool):
            if t not in seen:
                ordered.append(t)
                seen.add(t)
    return ordered


def fetch_financials(ticker: str, *, refresh: bool = False) -> dict:
    return fetch_financials_hk(ticker, refresh=refresh) if ticker.endswith(".HK") else fetch_financials_a(ticker, refresh=refresh)


def quick_net_margin(ticker: str) -> float | None:
    """A 股快速预筛：只拉新浪财务摘要（快），拿最近年报的销售净利率。"""
    if ticker.endswith(".HK"):
        return None
    path = CACHE_DIR / "abstract" / f"{ticker}.json"
    if _is_fresh(path, FIN_TTL_SECONDS):
        cached = _read_json(path)
        if cached is not None:
            return cached.get("net_margin")
    import akshare as ak

    code = ticker.split(".")[0]
    try:
        df = _retry(lambda: ak.stock_financial_abstract(symbol=code), label=f"abstract:{ticker}")
    except Exception as exc:  # noqa: BLE001
        _log_failure("stock_financial_abstract", ticker, "", exc)
        return None
    net_margin = None
    try:
        date_cols = [c for c in df.columns if re.fullmatch(r"\d{8}", str(c)) and str(c).endswith("1231")]
        date_cols.sort(reverse=True)

        def _find(indicator: str, col: str) -> float | None:
            rows = df[df["指标"].astype(str) == indicator]
            for _, r in rows.iterrows():
                val = _to_float(r.get(col))
                if val is not None:
                    return val
            return None

        for col in date_cols:
            ni = _find("归母净利润", col)
            rev = _find("营业总收入", col)
            if ni is not None and rev:
                net_margin = ni / rev
                break
    except Exception:  # noqa: BLE001
        net_margin = None
    _write_json(path, {"net_margin": net_margin, "fetched_at": _now()})
    return net_margin


# ---------------------------------------------------------------------------
# 9. 全市场批量同步（批量报表 + 磁盘断点 + 输入层全量覆盖）
# ---------------------------------------------------------------------------
BULK_REPORT_YEARS = tuple(range(2021, 2026))
A_REPORT_YEARS = (2023, 2024, 2025)
EM_DATA_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
EM_HK_URL = "https://datacenter.eastmoney.com/securities/api/data/v1/get"
HK_BALANCE_ITEMS = ("004002010", "004002011", "004002013", "004011010", "004020001", "004020018")


def _bulk_rows(report: str, filter_sql: str, *, hk: bool = False, refresh: bool = False,
               cache_name: str | None = None, sleep: float = 0.05,
               sort_columns: str = "SECURITY_CODE") -> list[dict]:
    """东财批量报表分页读取；每页原始响应落盘，失败重跑跳过已完成页。"""
    cache_path = CACHE_DIR / "bulk" / f"{cache_name or report}.json"
    if not refresh and _is_fresh(cache_path, FIN_TTL_SECONDS):
        cached = _read_json(cache_path)
        if isinstance(cached, list):
            return cached
    url = EM_HK_URL if hk else EM_DATA_URL
    rows: list[dict] = []
    page = 1
    while True:
        params = {
            "reportName": report, "columns": "ALL", "filter": filter_sql,
            "pageNumber": str(page), "pageSize": "500", "sortTypes": "1",
            "sortColumns": sort_columns, "source": "F10" if hk else "WEB",
            "client": "PC" if hk else "WEB",
        }
        payload = _retry(lambda: _get_json(url, params=params, timeout=60), attempts=4,
                         delay=1.0, label=f"{report}:{page}")
        result = payload.get("result") or {}
        if not result:
            raise ValueError(f"{report} 第 {page} 页无有效报表配置: {payload.get('message')}")
        batch = result.get("data") or []
        rows.extend(batch)
        pages = int(result.get("pages") or 1)
        if not batch or page >= pages:
            break
        page += 1
        time.sleep(sleep)
    _write_json(cache_path, rows)
    return rows


def _sum_available(*values: float | None) -> float | None:
    vals = [v for v in values if v is not None]
    return float(sum(vals)) if vals else None


def _annual_roic(row: dict, previous: dict | None) -> float | None:
    explicit = _to_float(row.get("roic"))
    if explicit is not None:
        return explicit
    if not previous:
        return None
    ebit, tax = _to_float(row.get("ebit")), _to_float(row.get("tax_rate"))
    ic, prior = _to_float(row.get("invested_capital")), _to_float(previous.get("invested_capital"))
    if None in (ebit, tax, ic, prior) or ic is None or prior is None or ic <= prior:
        return None
    return ebit * (1.0 - tax) / ((ic + prior) / 2.0)


def fetch_a_bulk_financials(universe: dict[str, dict], *, refresh: bool = False) -> tuple[dict, dict]:
    """A 股 2023–2025 年报三表批次；返回 ticker→fin、ticker→行业。"""
    codes = {meta["code"]: ticker for ticker, meta in universe.items() if meta["market"] == "A_SHARE"}
    industries: dict[str, str] = {}
    summaries: dict[tuple[str, int], dict] = {}
    for year in A_REPORT_YEARS:
        rows = _bulk_rows(
            "RPT_LICO_FN_CPD", f"(REPORTDATE='{year}-12-31')",
            refresh=refresh, cache_name=f"a-summary-{year}",
            sort_columns="SECURITY_CODE",
        )
        for item in rows:
            ticker = codes.get(str(item.get("SECURITY_CODE") or "").zfill(6))
            if not ticker:
                continue
            summaries[(ticker, year)] = item
            industry = str(item.get("PUBLISHNAME") or item.get("BOARD_NAME") or "").strip()
            if industry:
                industries[ticker] = industry

    from concurrent.futures import ThreadPoolExecutor

    statements: dict[str, dict[int, dict]] = {}
    jobs = [(report, year) for report in
            ("RPT_DMSK_FN_INCOME", "RPT_DMSK_FN_CASHFLOW", "RPT_DMSK_FN_BALANCE")
            for year in A_REPORT_YEARS]

    def fetch_job(job):
        report, year = job
        rows = _bulk_rows(
            report,
            '(SECURITY_TYPE_CODE in ("058001001","058001008"))(TRADE_MARKET_CODE!="069001017")'
            f"(REPORT_DATE='{year}-12-31')",
            refresh=refresh, cache_name=f"a-{report}-{year}",
        )
        return report, year, rows

    with ThreadPoolExecutor(max_workers=4) as pool:
        for report, year, rows in pool.map(fetch_job, jobs):
            for item in rows:
                ticker = codes.get(str(item.get("SECURITY_CODE") or "").zfill(6))
                if ticker:
                    statements.setdefault(ticker, {}).setdefault(year, {})[report] = item

    out: dict[str, dict] = {}
    for ticker in codes.values():
        by_year = statements.get(ticker, {})
        years: list[dict] = []
        for year in sorted(by_year):
            parts = by_year[year]
            inc = parts.get("RPT_DMSK_FN_INCOME") or {}
            cash = parts.get("RPT_DMSK_FN_CASHFLOW") or {}
            balance = parts.get("RPT_DMSK_FN_BALANCE") or {}
            if not inc or not cash:
                continue
            revenue = _to_float(inc.get("OPERATE_INCOME")) or _to_float(inc.get("TOTAL_OPERATE_INCOME"))
            operate_cost = _to_float(inc.get("OPERATE_COST"))
            gross_margin = (
                round((revenue - operate_cost) / revenue, 6)
                if (revenue and revenue > 0 and operate_cost is not None)
                else None
            )
            ni = _to_float(inc.get("PARENT_NETPROFIT"))
            pbt = _to_float(inc.get("TOTAL_PROFIT"))
            finance_exp = _to_float(inc.get("FINANCE_EXPENSE"))
            ebit = (pbt + max(finance_exp or 0.0, 0.0)) if pbt is not None else _to_float(inc.get("OPERATE_PROFIT"))
            tax_exp = _to_float(inc.get("INCOME_TAX"))
            tax_rate = min(max(tax_exp / pbt, 0.0), 0.6) if tax_exp is not None and pbt and pbt > 0 else None
            ocf = _to_float(cash.get("NETCASH_OPERATE"))
            capex = _to_float(cash.get("CONSTRUCT_LONG_ASSET"))
            equity = _to_float(balance.get("TOTAL_EQUITY"))
            cash_like = _sum_available(_to_float(balance.get("MONETARYFUNDS")),
                                       _to_float(balance.get("TRADE_FINASSET_NOTFVTPL")))
            debt = _sum_available(*(_to_float(balance.get(k)) for k in
                                    ("SHORT_LOAN", "LONG_LOAN", "BORROW_FUND", "BOND_PAYABLE",
                                     "NONCURRENT_LIAB_1YEAR")))
            net_cash = ((cash_like or 0.0) - (debt or 0.0)) if cash_like is not None or debt is not None else None
            ic = ((equity or 0.0) + (debt or 0.0) - (cash_like or 0.0)) if equity is not None else None
            ar = _to_float(balance.get("ACCOUNTS_RECE"))
            inventory = _to_float(balance.get("INVENTORY"))
            ap = _to_float(balance.get("ACCOUNTS_PAYABLE"))
            wc = (ar or 0.0) + (inventory or 0.0) - (ap or 0.0) if any(v is not None for v in (ar, inventory, ap)) else None
            notice = max(str(x.get("NOTICE_DATE") or "")[:10] for x in (inc, cash, balance) if x)
            summary = summaries.get((ticker, year), {})
            roe = _to_float(summary.get("WEIGHTAVG_ROE"))
            years.append({
                "year": year, "period_end": f"{year}-12-31", "available_on": notice or f"{year + 1}-04-30",
                "revenue": revenue, "net_income": ni,
                "deduct_net_income": _to_float(inc.get("DEDUCT_PARENT_NETPROFIT")),
                "ebit": ebit, "tax_rate": round(tax_rate, 6) if tax_rate is not None else None,
                "ocf": ocf, "capex": capex, "da": None, "working_capital": wc,
                "invested_capital": ic, "equity": equity, "net_cash": net_cash,
                "gross_margin": gross_margin,
                "net_margin": ni / revenue if ni is not None and revenue else None,
                "roe": roe / 100.0 if roe is not None else None,
            })
        for index, item in enumerate(years):
            item["roic"] = _annual_roic(item, years[index - 1] if index else None)
        if years:
            out[ticker] = {"ticker": ticker, "currency": "CNY", "source": "eastmoney_bulk_annual_reports",
                           "fetched_at": _now(), "years": years[-6:],
                           "warnings": ["批量报表字段为标准化代理口径；研究引文仍须核对法定年报原文。",
                                        "净现金仅计入货币资金/交易性金融资产与标准化有息负债字段。"]}
    return out, industries


def fetch_hk_bulk_financials(universe: dict[str, dict], *, refresh: bool = False) -> dict:
    """港股通年度指标 + Capex + 净现金项目批次；保留币种与 ROIC/ROE。"""
    codes = {meta["code"]: ticker for ticker, meta in universe.items() if meta["market"] == "HK_CONNECT"}
    main_rows: dict[tuple[str, str], dict] = {}
    for year in BULK_REPORT_YEARS:
        rows = _bulk_rows(
            "RPT_HKF10_FN_MAININDICATOR", f'(DATE_TYPE_CODE="001")(REPORT_TYPE="{year}年年报")',
            hk=True, refresh=refresh, cache_name=f"hk-main-{year}",
        )
        for item in rows:
            ticker = codes.get(str(item.get("SECURITY_CODE") or "").zfill(5))
            if ticker:
                main_rows[(ticker, str(item.get("REPORT_DATE") or "")[:10])] = item

    def hk_code_batches(size: int = 100):
        tickers = sorted(codes.values())
        for index in range(0, len(tickers), size):
            yield index // size, tickers[index:index + size]

    # 东财港股标准化现金流只提供「购建无形资产及其他资产」（005007），
    # 经核对腾讯 2025 年报，该字段遗漏「购建固定资产、在建工程及投资物业」，
    # 不能冒充总 CapEx。宁缺毋滥：批量同步将 capex 留空，质量闸门判为证据不足；
    # 已核对官方年报的个别主体可由研究流程按原件修正。

    balance_rows: dict[tuple[str, str], dict[str, float]] = {}
    item_sql = ",".join(f'"{code}"' for code in HK_BALANCE_ITEMS)
    for batch_no, tickers in hk_code_batches():
        code_sql = ",".join(f'"{t}"' for t in tickers)
        rows = _bulk_rows(
            "RPT_HKF10_FN_BALANCE_PC",
            f'(SECUCODE in ({code_sql}))(DATE_TYPE_CODE="001")(STD_ITEM_CODE in ({item_sql}))',
            hk=True, refresh=refresh, cache_name=f"hk-balance-net-cash-{batch_no}",
        )
        for item in rows:
            ticker = codes.get(str(item.get("SECURITY_CODE") or "").zfill(5))
            amount = _to_float(item.get("AMOUNT"))
            if ticker and amount is not None:
                balance_rows.setdefault((ticker, str(item.get("REPORT_DATE") or "")[:10]), {})[
                    str(item.get("STD_ITEM_CODE"))] = amount

    grouped: dict[str, list[dict]] = {}
    for (ticker, period), item in sorted(main_rows.items()):
        balance = balance_rows.get((ticker, period), {})
        cash_like = _sum_available(*(balance.get(code) for code in HK_BALANCE_ITEMS[:3]))
        debt = _sum_available(*(balance.get(code) for code in HK_BALANCE_ITEMS[3:]))
        net_cash = ((cash_like or 0.0) - (debt or 0.0)) if cash_like is not None or debt is not None else None
        roic, roe = _to_float(item.get("ROIC_YEARLY")), _to_float(item.get("ROE_AVG"))
        tax = _to_float(item.get("TAX_EBT"))
        revenue, ni = _to_float(item.get("OPERATE_INCOME")), _to_float(item.get("HOLDER_PROFIT"))
        gm_ratio = _to_float(item.get("GROSS_PROFIT_RATIO"))
        gp = _to_float(item.get("GROSS_PROFIT"))
        gross_margin = (
            round(gm_ratio / 100.0, 6) if gm_ratio is not None
            else (round(gp / revenue, 6) if gp is not None and revenue and revenue > 0 else None)
        )
        grouped.setdefault(ticker, []).append({
            "year": int(period[:4]), "period_end": period,
            "revenue": revenue, "net_income": ni,
            "deduct_net_income": None,  # 数据源不提供扣非；闸门显式使用净利润代理。
            "ebit": _to_float(item.get("OPERATE_PROFIT")),
            "tax_rate": round(tax / 100.0, 6) if tax is not None else None,
            "ocf": _to_float(item.get("NETCASH_OPERATE")),
            "capex": None, "da": None,
            "working_capital": None, "invested_capital": None,
            "equity": _to_float(item.get("TOTAL_PARENT_EQUITY")), "net_cash": net_cash,
            "gross_margin": gross_margin,
            "net_margin": ni / revenue if ni is not None and revenue else None,
            "roic": roic / 100.0 if roic is not None else None,
            "roe": roe / 100.0 if roe is not None else None,
        })
    out: dict[str, dict] = {}
    for ticker, years in grouped.items():
        years = sorted(years, key=lambda r: r["period_end"])[-6:]
        currency = str(main_rows[(ticker, years[-1]["period_end"])].get("CURRENCY") or "HKD")
        currency = CURRENCY_MAP.get(currency, currency if re.fullmatch(r"[A-Z]{3}", currency) else "HKD")
        out[ticker] = {"ticker": ticker, "currency": currency, "source": "eastmoney_bulk_hk_annual",
                       "fetched_at": _now(), "years": years,
                       "warnings": ["港股年度指标未提供扣非净利润，质量闸门显式使用归母净利润代理并标注。",
                                    "港股历史行以本次同步日作为 available_on；研究引文仍须核对原件披露日。",
                                    "东财标准化现金流 005007 遗漏购建固定资产等付现，不能作为总 CapEx；批量 capex 留空，质量闸门不冒充通过。",
                                    "净现金按现金/短期存款/流动金融资产减标准化有息负债，未含长期股权投资。"]}
    return out


def _resolved_issuer_map(universe: dict[str, dict], existing: dict[str, str]) -> dict[str, str]:
    """Same-name mainland & offshore companies may be parents or subsidiaries.

    Only the dated register (engine.identity) may change the existing physical mapping.
    """
    return dict(existing)


def sync_full_market(universe: dict[str, dict], quotes: dict[str, dict], *, refresh: bool = False,
                     workers: int = 8) -> int:
    """全市场输入层同步；批量原始响应可断点续跑，价格历史只追加不覆盖。"""
    from concurrent.futures import ThreadPoolExecutor

    print("→ 批量拉取 A 股年度三表与行业…")
    a_fin, a_industries = fetch_a_bulk_financials(universe, refresh=refresh)
    print(f"  A 股财务：{len(a_fin)} 家")
    print("→ 批量拉取港股通年度指标、Capex 与净现金项目…")
    hk_fin = fetch_hk_bulk_financials(universe, refresh=refresh)
    print(f"  港股通财务：{len(hk_fin)} 家")
    financials = a_fin | hk_fin

    hk_tickers = [t for t, meta in universe.items() if meta["market"] == "HK_CONNECT"]
    profiles: dict[str, dict] = {}

    def profile_one(ticker: str) -> tuple[str, dict]:
        try:
            return ticker, fetch_profile(ticker, refresh=refresh)
        except Exception as exc:  # noqa: BLE001
            _log_failure("bulk_profile", ticker, "", exc)
            return ticker, {"sector": "未分类", "name_en": None, "source": "profile_unavailable"}

    print(f"→ 补充港股通行业（{workers} 并发，缓存断点）…")
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for ticker, profile in pool.map(profile_one, hk_tickers):
            profiles[ticker] = profile

    issuer_map = _resolved_issuer_map(universe, _read_json(ISSUER_MAP_PATH, {}) or {})
    _write_json(ISSUER_MAP_PATH, issuer_map)
    synced_at = _now()
    written: list[str] = []
    failed: list[dict] = []
    financial_by_issuer: dict[str, dict] = {}
    primary_by_issuer: dict[str, str] = {}
    for ticker, meta in universe.items():
        issuer_id = resolve_issuer_id(ticker, issuer_map)
        if issuer_id not in primary_by_issuer or meta["market"] == "A_SHARE":
            primary_by_issuer[issuer_id] = ticker
            financial_by_issuer[issuer_id] = financials.get(ticker)

    fx_cache: dict[tuple[str, str], dict | None] = {}
    for ticker in sorted(universe):
        meta = universe[ticker]
        quote = quotes.get(ticker)
        if not quote:
            failed.append({"ticker": ticker, "error": "no_quote"})
            continue
        issuer_id = resolve_issuer_id(ticker, issuer_map)
        primary = primary_by_issuer[issuer_id]
        fin = financial_by_issuer.get(issuer_id)
        if meta["market"] == "A_SHARE":
            profile = {"sector": a_industries.get(ticker) or "未分类", "name_en": None,
                       "source": "eastmoney_bulk_industry"}
        else:
            profile = profiles.get(ticker) or {"sector": "未分类", "name_en": None, "source": "profile"}
        try:
            financial_currency = (fin or {}).get("currency") or ("HKD" if meta["exchange"] == "HKEX" else "CNY")
            currency = "HKD" if meta["exchange"] == "HKEX" else "CNY"
            fx = None
            if financial_currency != currency:
                key = (financial_currency, currency)
                if key not in fx_cache:
                    fx_cache[key] = fetch_fx(*key, refresh=refresh)
                fx = fx_cache[key]
            docs = build_layer_documents(
                issuer_id=issuer_id, meta=meta, quote=quote, profile=profile,
                fin=fin or {"currency": financial_currency, "years": [], "source": "unavailable"},
                fx=fx, synced_at=synced_at,
            )
            docs["issuer"]["is_st"] = docs["issuer"]["name"].upper().startswith(("ST", "*ST", "SST", "S*ST"))
            _write_json(ISSUERS_DIR / f"{issuer_id}.json", docs["issuer"])
            _write_json(SECURITIES_DIR / f"{ticker}.json", docs["security"])
            if primary == ticker or not (FINANCIALS_DIR / f"{issuer_id}.json").exists():
                _write_json(FINANCIALS_DIR / f"{issuer_id}.json", docs["financials"])
            if docs["price"]:
                price_path = PRICES_DIR / ticker / f"{docs['price']['price_date']}.json"
                if not price_path.exists():
                    _write_json(price_path, docs["price"])
            written.append(ticker)
        except Exception as exc:  # noqa: BLE001
            _log_failure("bulk_sync_company", ticker, "", exc)
            failed.append({"ticker": ticker, "error": f"{type(exc).__name__}: {exc}"[:200]})
        if len(written) % 500 == 0:
            print(f"  已写入 {len(written)}/{len(universe)} 只证券")
    state = {"finished_at": _now(), "mode": "full_bulk", "universe": len(universe),
             "written": written, "failed": failed, "issuer_map_entries": len(issuer_map)}
    _write_json(CACHE_DIR / "sync_state.json", state)
    print(f"✓ 全市场写入 {len(written)} 只证券 / {len(primary_by_issuer)} 家主体 · 失败 {len(failed)}")
    return 0


def refresh_total_shares_snapshot(*, refresh: bool = True) -> int:
    """用腾讯批量行情的 total_shares / listing_shares 补全现有价格快照与发行主体档案。

    仅补全总股本/挂牌股本口径字段，不改变现有 price / 财务历史 / 研究与复核文件。
    """
    securities = {}
    for path in sorted(SECURITIES_DIR.glob("*.json")):
        doc = _read_json(path)
        if doc and "ticker" in doc:
            securities[doc["ticker"]] = doc
    if not securities:
        print("! 未找到证券档案，请先执行同步")
        return 1

    print(f"→ 刷新 {len(securities)} 只证券的腾讯行情总股本口径…")
    quotes = fetch_quotes(sorted(securities), refresh=refresh)
    by_issuer: dict[str, list[tuple[str, dict, dict]]] = {}
    updated_prices = 0
    for ticker, sec in sorted(securities.items()):
        q = quotes.get(ticker)
        pdir = PRICES_DIR / ticker
        files = sorted(pdir.glob("*.json")) if pdir.is_dir() else []
        if not files or not q:
            continue
        latest_path = files[-1]
        pdoc = _read_json(latest_path)
        if not pdoc:
            continue
        ts = q.get("total_shares")
        ls = q.get("listing_shares")
        changed = False
        if ts and ts > 0 and pdoc.get("total_shares") != ts:
            pdoc["total_shares"] = ts
            changed = True
        if ls and ls > 0 and pdoc.get("listing_shares") != ls:
            pdoc["listing_shares"] = ls
            changed = True
        if changed:
            pdoc["shares_note"] = (
                "shares_outstanding 为本地挂牌股本（港股 H 股分额或 A 股总股本）；"
                "total_shares 为行情源返回的全公司总股本，全公司估值分母统一取 total_shares。"
            )
            _write_json(latest_path, pdoc)
            updated_prices += 1
        by_issuer.setdefault(sec["issuer_id"], []).append((ticker, sec, pdoc))

    updated_issuers = 0
    for issuer_id, items in sorted(by_issuer.items()):
        ipath = ISSUERS_DIR / f"{issuer_id}.json"
        idoc = _read_json(ipath)
        if not idoc:
            continue
        explicit = [(sec, pdoc, float(pdoc["total_shares"]))
                    for _, sec, pdoc in items if (pdoc.get("total_shares") or 0) > 0]
        if not explicit:
            continue
        vals = [v for _, _, v in explicit]
        if (max(vals) - min(vals)) / max(vals) > 0.05:
            # 冲突时保留 null，让 publish 判为 ambiguous_total_shares
            target_ts = None
        else:
            explicit.sort(key=lambda x: (x[1]["price_date"], x[0]["market"] == "A_SHARE", x[0]["ticker"]),
                          reverse=True)
            target_ts = explicit[0][2]
        if idoc.get("total_shares") != target_ts:
            idoc["total_shares"] = target_ts
            _write_json(ipath, idoc)
            updated_issuers += 1

    print(f"✓ 补全完成：更新 {updated_prices} 份价格总股本，{updated_issuers} 家发行主体 total_shares")
    return 0


def append_quotes(root: Path, package: str | None = None, *, missing_fx: bool = False) -> int:
    """Refresh only the existing universe, no sampling or changes to frozen fundamentals."""
    from . import reading, records

    s = records.load(root)
    plan = reading.plan(s, selected=package)
    if package or missing_fx:
        records.require(plan['frozen'], '须先冻结当前名册')
    members = {iid for p in plan['packages'] for iid in p['issuer_ids']}
    if missing_fx:
        # A corrected identity can change the required pair. Re-observe every
        # affected issuer (all counters), never graft today's FX onto an old quote.
        affected = {
            sec['issuer_id']
            for t, sec in s.securities.items()
            if sec['issuer_id'] in s.financials
            and s.financials[sec['issuer_id']]['currency'] != sec['currency']
            and not s.prices.get(t, {}).get('fx')
        }
        members &= affected
    tickers = sorted(t for t, sec in s.securities.items() if sec['issuer_id'] in members)
    if not tickers:
        print('本次范围内无需追加。')
        return 0
    quotes = fetch_quotes(tickers, refresh=True)
    fx_rates, additions = {}, {}
    for ticker in tickers:
        sec = s.securities[ticker]
        q = quotes.get(ticker)
        if not q or q.get('price_date') != records.today():
            continue  # no invented update date
        path = root / 'prices' / ticker / f"{q['price_date']}.json"
        if path.exists():
            continue
        ccy = s.financials.get(sec['issuer_id'], {}).get('currency')
        pair = (ccy, sec['currency'])
        if ccy and ccy != sec['currency'] and pair not in fx_rates:
            fx_rates[pair] = fetch_fx(*pair, refresh=True)
        price = _price_document(ticker, sec['currency'], ccy, q, fx_rates.get(pair))
        if missing_fx and ccy != sec['currency'] and not price.get('fx'):
            continue  # leave the hole open for a verified same-day retry
        records.validate('price', price)
        additions[path] = price
    with records.locked(root):
        current = records.load(root)
        records.require(
            current.securities == s.securities and current.financials == s.financials,
            '取价期间证券归属或财报变动，须重新取价',
        )
        for path, price in additions.items():
            records.save(path, records.encode(price), append=True)
    print(f'新增 {len(additions)} 条当日价格；范围 {len(tickers)} 只。未覆盖任何旧快照。')
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m engine.sync_universe",
        description="只写输入层；已冻结名册请用 --prices-only 追加行情。",
    )
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT,
                        help="本次最多写入/更新多少家公司（默认 30；0 = 不限量）")
    parser.add_argument("--include", nargs="+", default=list(DEFAULT_INCLUDE),
                        help="旧库初始化：强制纳入的 ticker（默认无）")
    parser.add_argument("--market", choices=["all", "A", "HK"], default="all",
                        help="限定市场：all / A=沪深A股 / HK=港股通")
    parser.add_argument("--min-net-margin", type=float, default=DEFAULT_MIN_NET_MARGIN,
                        help="自动采样候选的最低净利率（0 表示不过滤）")
    parser.add_argument("--max-financials", type=int, default=MAX_FINANCIAL_FIRMS,
                        help="自动采样里最多纳入几家金融/地产（演示估值不适用）")
    parser.add_argument("--seed", default="20261217", help="确定性采样的种子")
    parser.add_argument("--refresh", action="store_true", help="忽略缓存，重抓财务 / 简介 / 行情")
    parser.add_argument("--refresh-universe", action="store_true", help="忽略缓存，重抓名录")
    parser.add_argument("--refresh-shares", action="store_true",
                        help="仅补全现有价格与发行主体的 total_shares/listing_shares（不改历史财务或研究）")
    parser.add_argument("--sleep", type=float, default=0.25, help="每家公司之间的礼貌间隔（秒）")
    parser.add_argument("--workers", type=int, default=8, help="全市场批量模式的行业补全并发数（默认 8）")
    parser.add_argument('--prices-only',action='store_true',help='只为现有名册追加当日价格、交易状态、股本及汇率')
    parser.add_argument('--package',help='只为指定已冻结包取价，如 p-0001')
    parser.add_argument('--missing-fx',action='store_true',help='只取财报币种与报价币种不同且尚缺外汇快照的主体，全柜台同步')
    args = parser.parse_args(argv)
    if args.prices_only:
        if args.refresh_shares or args.include:
            parser.error('固定名册只支持 --prices-only [--package p-0001]')
        return append_quotes(DATA_DIR, args.package, missing_fx=args.missing_fx)
    if args.package or args.missing_fx:
        parser.error('--package、--missing-fx 仅与 --prices-only 配合使用')

    if any((DATA_DIR/'rosters').glob('*.json')):
        parser.error('本库已冻结名册。行情请使用 --prices-only；新财报用 records submit-statement，禁止采样或覆盖历史。')
    if args.refresh_shares:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        return refresh_total_shares_snapshot(refresh=True)

    ISSUERS_DIR.mkdir(parents=True, exist_ok=True)
    SECURITIES_DIR.mkdir(parents=True, exist_ok=True)
    FINANCIALS_DIR.mkdir(parents=True, exist_ok=True)
    PRICES_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    issuer_map: dict[str, str] = _read_json(ISSUER_MAP_PATH, {}) or {}

    include: list[str] = []
    for item in args.include or []:
        include.extend([x.strip() for x in str(item).split(",") if x.strip()])

    print("→ 拉取名录…")
    uni_a = fetch_universe_a(refresh=args.refresh_universe) if args.market in ("all", "A") else []
    uni_hk = fetch_universe_hk(refresh=args.refresh_universe) if args.market in ("all", "HK") else []
    universe = {r["ticker"]: r for r in (uni_a + uni_hk)}
    print(f"  名录：A股 {len(uni_a)} · 港股通 {len(uni_hk)}")

    print("→ 拉取行情快照（腾讯批量）…")
    quotes = fetch_quotes(list(universe), refresh=args.refresh)
    ok_quotes = sum(1 for q in quotes.values() if q.get("price"))
    print(f"  行情：{ok_quotes}/{len(universe)} 家有价格")

    for t in include:
        if t not in universe:
            print(f"  ! include 中的 {t} 不在名录内（市场范围过滤？）")

    if args.limit == 0:
        return sync_full_market(universe, quotes, refresh=args.refresh, workers=args.workers)

    candidates = order_candidates(universe, quotes, include, args.seed)
    limit = args.limit if args.limit and args.limit > 0 else len(candidates)
    target = min(limit, len(candidates))

    written: list[str] = []
    skipped: list[dict] = []
    failed: list[dict] = []
    financial_written = 0
    include_set = set(include)
    synced_at = _now()
    started = time.time()

    for idx, ticker in enumerate(candidates):
        if len(written) >= target:
            break
        meta = universe[ticker]
        quote = quotes.get(ticker)
        if not quote:
            failed.append({"ticker": ticker, "error": "no_quote"})
            continue

        try:
            profile = fetch_profile(ticker, refresh=args.refresh)
            financial = is_financial_or_reit(profile.get("sector", ""))

            # 自动采样预筛：净利率不达标 / 金融地产超额 → 跳过（include 永远不看预筛）
            if ticker not in include_set:
                if financial and financial_written >= args.max_financials:
                    skipped.append({"ticker": ticker, "reason": "financial_quota"})
                    continue
                if args.min_net_margin > 0 and not financial:
                    pre = quick_net_margin(ticker)
                    if pre is not None and pre < args.min_net_margin:
                        skipped.append({"ticker": ticker, "reason": "low_net_margin", "net_margin": round(pre, 4)})
                        time.sleep(args.sleep)
                        continue

            fin = fetch_financials(ticker, refresh=args.refresh)
            if not fin.get("years"):
                failed.append({"ticker": ticker, "error": "no_financials"})
                continue

            fx = None
            if fin.get("currency") != ("HKD" if meta["exchange"] == "HKEX" else "CNY"):
                fx = fetch_fx(fin["currency"], "HKD" if meta["exchange"] == "HKEX" else "CNY", refresh=args.refresh)

            issuer_id = resolve_issuer_id(ticker, issuer_map)
            docs = build_layer_documents(
                issuer_id=issuer_id, meta=meta, quote=quote, profile=profile, fin=fin, fx=fx,
                synced_at=synced_at,
            )
            _write_json(ISSUERS_DIR / f"{issuer_id}.json", docs["issuer"])
            _write_json(SECURITIES_DIR / f"{ticker}.json", docs["security"])
            _write_json(FINANCIALS_DIR / f"{issuer_id}.json", docs["financials"])
            if docs["price"]:
                price_path = PRICES_DIR / ticker / f"{docs['price']['price_date']}.json"
                if not price_path.exists():  # 已观测的历史价格是记录，不覆盖
                    _write_json(price_path, docs["price"])
            written.append(ticker)
            if docs["issuer"]["is_financial_or_reit"]:
                financial_written += 1
            mcap = quote.get("market_cap")
            print(f"  [{len(written):>2}/{target}] {ticker} {docs['issuer']['name']}  "
                  f"mcap={mcap / 1e8 if mcap else None:,.0f}亿  "
                  f"fin_years={len(docs['financials']['financials'])}"
                  + ("  price=✓" if docs["price"] else "  price=✗(无日期)"))
        except Exception as exc:  # noqa: BLE001
            _log_failure("sync_company", ticker, "", exc)
            failed.append({"ticker": ticker, "error": f"{type(exc).__name__}: {exc}"[:200]})
            print(f"  ! {ticker} 失败: {type(exc).__name__}: {str(exc)[:120]}")
        time.sleep(args.sleep)

    state = {
        "finished_at": _now(),
        "elapsed_seconds": round(time.time() - started, 1),
        "limit": args.limit,
        "written": written,
        "skipped": skipped[:200],
        "skipped_count": len(skipped),
        "failed": failed,
    }
    _write_json(CACHE_DIR / "sync_state.json", state)
    print(f"✓ 写入 {len(written)} 家 · 预筛跳过 {len(skipped)} · 失败 {len(failed)} · 耗时 {state['elapsed_seconds']}s")
    if skipped:
        print(f"  （预筛跳过示例：{skipped[:5]}）")
    print("下一步：python3 -m engine.records check && python3 -m engine.publish 生成公开结果。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
