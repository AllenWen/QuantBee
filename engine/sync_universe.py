"""引擎 · 全市场数据底座同步：拉取 A 股（沪深）与港股通名录、行情、核心财报 → 一公司一 JSON。

用法::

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
* 合并原则：已调研（RESEARCHED / OUTDATED）的公司只刷新行情与安全边际，
  **不覆盖** 研究后的估值与趋势字段；未调研的公司每次全量重算。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import time
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
COMPANIES_DIR = DATA_DIR / "companies"
CACHE_DIR = DATA_DIR / "cache"

DEFAULT_INCLUDE = ["600519.SH", "00700.HK"]
DEFAULT_LIMIT = 30
DEFAULT_MIN_NET_MARGIN = 0.10
DEFAULT_DISCOUNT_RATE = 0.09
DEFAULT_BASE_GROWTH = 0.03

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

RESEARCH_FIELDS = (
    "research_status", "updated_at", "filing_period",
    "one_sentence_thesis", "business_moat", "forensic_check",
    "kill_switch", "citations",
)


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


def _get_text(url: str, *, headers: dict | None = None, timeout: int = 20, encoding: str | None = None) -> str:
    resp = _http().get(url, headers=headers or {}, timeout=timeout)
    resp.raise_for_status()
    if encoding:
        resp.encoding = encoding
    return resp.text


def _get_json(url: str, *, headers: dict | None = None, timeout: int = 20) -> Any:
    resp = _http().get(url, headers=headers or {}, timeout=timeout)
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
    price = _to_float(parts[3])
    mcap_yi = _to_float(parts[45]) or _to_float(parts[44])
    if price is None or price <= 0 or mcap_yi is None or mcap_yi <= 0:
        return None
    market_cap = mcap_yi * 1e8
    pe = _to_float(parts[39])

    if ticker.endswith(".HK"):
        shares = _to_float(parts[70]) if len(parts) > 70 else None
        pb = None
        stamp = parts[30] if len(parts) > 30 else ""
        m = re.match(r"(\d{4})/(\d{1,2})/(\d{1,2})", stamp)
        price_date = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else None
    else:
        shares = None
        pb = _to_float(parts[46])
        stamp = parts[30] if len(parts) > 30 else ""
        price_date = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}" if re.match(r"\d{8}", stamp or "") else None

    if shares is None or shares <= 0:
        shares = market_cap / price
    return {
        "price": price,
        "market_cap": market_cap,
        "shares_outstanding": shares,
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
        url = "http://qt.gtimg.cn/q=" + ",".join(code_to_ticker)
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


def _fy_year_from_label(label: str | None) -> int | None:
    m = re.search(r"FY(\d{4})", label or "")
    return int(m.group(1)) if m else None


def build_company_document(
    *,
    meta: dict,
    quote: dict,
    profile: dict,
    fin: dict,
    fx: dict | None,
    existing: dict | None,
    discount_rate: float,
    base_growth_rate: float,
    synced_at: str,
) -> dict:
    """把名录 / 行情 / 行业 / 财报拼成符合 schemas/company.schema.json 的公司档案。"""
    from engine import math_dcf

    ticker = meta["ticker"]
    years: list[dict] = sorted(fin.get("years") or [], key=lambda r: r["year"])
    latest = years[-1] if years else {}
    previous = years[-2] if len(years) >= 2 else None

    net_margin = latest.get("net_margin")
    market_cap = quote.get("market_cap")
    financial = is_financial_or_reit(profile.get("sector", ""))
    track = classify_track(market_cap, net_margin, financial)

    financial_currency = fin.get("currency") or "CNY"
    currency = "HKD" if meta["exchange"] == "HKEX" else "CNY"

    # --- 趋势 -------------------------------------------------------------
    cur_period = None
    prev_period = None
    if latest:
        cur_period = {"period": _period_label(latest["year"]), **{k: latest.get(k) for k in
                      ("revenue", "ocf", "capex", "ebit", "tax_rate", "working_capital", "invested_capital")}}
    if previous:
        prev_period = {"period": _period_label(previous["year"]), **{k: previous.get(k) for k in
                       ("revenue", "ocf", "capex", "ebit", "tax_rate", "working_capital", "invested_capital")}}
    trend = math_dcf.analyze_trend(cur_period, prev_period, discount_rate=discount_rate)
    marginal_trend = trend.pop("marginal_trend")

    # --- 估值 -------------------------------------------------------------
    ocf, capex, net_cash = latest.get("ocf"), latest.get("capex"), latest.get("net_cash")
    owner_earnings = math_dcf.owner_earnings_from_ocf(ocf, capex) if (ocf is not None and capex is not None) else None

    fx_rate = None
    fx_date = fx_source = None
    if financial_currency != currency:
        fx_rate = (fx or {}).get("rate")
        fx_date = (fx or {}).get("date")
        fx_source = (fx or {}).get("source")

    valuation = math_dcf.value_company(
        owner_earnings=owner_earnings,
        net_cash=net_cash if net_cash is not None else 0.0,
        market_cap=market_cap,
        discount_rate=discount_rate,
        base_growth_rate=base_growth_rate,
        is_financial_or_reit=financial,
        currency=currency,
        financial_currency=financial_currency,
        fx_rate=fx_rate,
        fx_date=fx_date,
        fx_source=fx_source,
        period=_period_label(latest["year"]) if latest else None,
    )
    # 补充估值输入的可追溯字段
    valuation["valuation_inputs"].update({
        "ocf": ocf, "capex": capex, "revenue": latest.get("revenue"),
        "net_income": latest.get("net_income"), "ebit": latest.get("ebit"),
        "da": latest.get("da"), "working_capital": latest.get("working_capital"),
        "invested_capital": latest.get("invested_capital"),
        "owner_earnings_method": "OCF − CapEx（全部资本开支视作维持性，保守）",
    })
    if fx_rate is not None:
        valuation["valuation_inputs"].update({"fx_rate": fx_rate, "fx_date": fx_date, "fx_source": fx_source})

    warnings: list[str] = []
    gaps: list[str] = []
    if currency == "CNY":
        warnings.append("A股：所有者收益 = 经营现金流净额 − 购建固定资产等支付的现金；未单独拆分 D&A 与维持性资本开支。")
    else:
        warnings.append("港股：Capex 取现金流量表「购建无形资产及其他资产」；所有者收益 = 经营业务现金净额 − 该 Capex。")
    warnings.append("net_cash = 货币资金/现金 + 交易性金融资产/短期存款 − 有息负债；未计入长期股权投资等投资资产。")
    warnings.append("shares_outstanding 由行情快照的 总市值 ÷ 最新价 反推（港股优先用行情接口总股本）。")
    if fx_rate is not None:
        warnings.append(f"财报币种 {financial_currency} → 交易币种 {currency}：按 1 {financial_currency} = {fx_rate} {currency} 折算（{fx_source}, {fx_date}）。")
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

    doc = {
        "schema_version": "1.0",
        "ticker": ticker,
        "name": meta["name"],
        "name_en": profile.get("name_en") or meta.get("name_en"),
        "market": meta["market"],
        "exchange": meta["exchange"],
        "track": track,
        "sector": profile.get("sector") or "未分类",
        "currency": currency,
        "financial_currency": financial_currency,
        "is_financial_or_reit": financial,

        "price": quote.get("price"),
        "price_date": quote.get("price_date"),
        "price_source": quote.get("source"),
        "shares_outstanding": quote.get("shares_outstanding"),
        "market_cap": market_cap,

        "marginal_trend": marginal_trend,
        "trend_signals": trend,

        "discount_rate": valuation["discount_rate"],
        "conservative_dcf": valuation["conservative_dcf"],
        "base_dcf": valuation["base_dcf"],
        "margin_of_safety": valuation["margin_of_safety"],
        "valuation_status": valuation["valuation_status"],
        "valuation_reason": valuation["valuation_reason"],
        "valuation_inputs": valuation["valuation_inputs"],

        "research_status": "UNRESEARCHED",
        "updated_at": None,
        "filing_period": None,
        "one_sentence_thesis": "",
        "business_moat": "",
        "forensic_check": "",
        "kill_switch": "",
        "citations": [],

        "financials": years,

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

    # --- 与已有研究合并 ---------------------------------------------------
    if existing and existing.get("research_status") in ("RESEARCHED", "OUTDATED"):
        merged = deepcopy(existing)
        merged["price"] = doc["price"]
        merged["price_date"] = doc["price_date"]
        merged["price_source"] = doc["price_source"]
        merged["shares_outstanding"] = doc["shares_outstanding"]
        merged["market_cap"] = doc["market_cap"]
        # 用研究后的 conservative_dcf 重算安全边际（研究估值不被覆盖）
        if merged.get("valuation_status") == "OK":
            dc = merged.get("conservative_dcf")
            if dc and dc > 0 and merged["market_cap"]:
                merged["margin_of_safety"] = round(1.0 - merged["market_cap"] / dc, 6)
        dq = merged.setdefault("data_quality", {"sources": [], "warnings": [], "gaps": []})
        dq["synced_at"] = synced_at
        # 新财年出现 → 标记 OUTDATED
        latest_fy = latest.get("year") if latest else None
        researched_fy = _fy_year_from_label(merged.get("filing_period"))
        if latest_fy and researched_fy and latest_fy > researched_fy:
            merged["research_status"] = "OUTDATED"
        return merged

    return doc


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m engine.sync_universe",
        description="同步全市场（A股 + 港股通）公司档案：名录 → 行情 → 行业 → 财报 → 数学初筛",
    )
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT,
                        help="本次最多写入/更新多少家公司（默认 30；0 = 不限量）")
    parser.add_argument("--include", nargs="+", default=list(DEFAULT_INCLUDE),
                        help="强制纳入的 ticker（默认 600519.SH 00700.HK）")
    parser.add_argument("--market", choices=["all", "A", "HK"], default="all",
                        help="限定市场：all / A=沪深A股 / HK=港股通")
    parser.add_argument("--min-net-margin", type=float, default=DEFAULT_MIN_NET_MARGIN,
                        help="自动采样候选的最低净利率（0 表示不过滤）")
    parser.add_argument("--max-financials", type=int, default=MAX_FINANCIAL_FIRMS,
                        help="自动采样里最多纳入几家金融/地产（演示估值不适用）")
    parser.add_argument("--seed", default="20261217", help="确定性采样的种子")
    parser.add_argument("--refresh", action="store_true", help="忽略缓存，重抓财务 / 简介 / 行情")
    parser.add_argument("--refresh-universe", action="store_true", help="忽略缓存，重抓名录")
    parser.add_argument("--no-index", action="store_true", help="写完后不自动跑 build_index")
    parser.add_argument("--sleep", type=float, default=0.25, help="每家公司之间的礼貌间隔（秒）")
    args = parser.parse_args(argv)

    COMPANIES_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)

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

            existing_path = COMPANIES_DIR / f"{ticker}.json"
            existing = _read_json(existing_path)

            doc = build_company_document(
                meta=meta, quote=quote, profile=profile, fin=fin, fx=fx, existing=existing,
                discount_rate=DEFAULT_DISCOUNT_RATE, base_growth_rate=DEFAULT_BASE_GROWTH,
                synced_at=synced_at,
            )
            _write_json(existing_path, doc)
            written.append(ticker)
            if doc.get("is_financial_or_reit"):
                financial_written += 1
            mos = doc.get("margin_of_safety")
            print(f"  [{len(written):>2}/{target}] {ticker} {doc['name']}  "
                  f"mcap={doc['market_cap'] / 1e8 if doc.get('market_cap') else None:,.0f}亿  "
                  f"trend={doc['marginal_trend']}  MoS={'—' if mos is None else f'{mos * 100:.1f}%'}  "
                  f"research={doc['research_status']}")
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

    if not args.no_index:
        from engine import build_index

        rc = build_index.main([])
        if rc != 0:
            return rc
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
