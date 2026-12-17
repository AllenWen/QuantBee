"""汇总 · 校验 · 生成索引：data/companies/*.json → data/index.json

用法::

    python -m engine.build_index            # 校验全部公司 JSON 并刷新索引
    python -m engine.build_index --check    # 只校验，不写文件

校验内容
--------
1. 每个 JSON 必须通过 ``schemas/company.schema.json``。
2. 文件名必须是 ``{ticker}.json``。
3. ``citations[].url`` 必须是 http(s) 链接，且不得来自财经新闻、股吧、雪球、
   自媒体、卖方研报等禁用域名（见 ``BANNED_CITATION_DOMAINS``）。
4. 估值字段自洽：``valuation_status == OK`` 时必须给出数字型
   ``conservative_dcf`` 与 ``margin_of_safety``，且与公式一致（1 − 市值/保守 DCF）。

任何一条失败 → 非零退出码，索引不写入。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
COMPANIES_DIR = ROOT / "data" / "companies"
INDEX_PATH = ROOT / "data" / "index.json"
SCHEMA_PATH = ROOT / "schemas" / "company.schema.json"

#: 安全边际 ≥ 30% 视为“深度低估”初筛线（与 AGENTS.md / 前端首页一致）
DEEP_VALUE_THRESHOLD = 0.30

#: 严禁出现在 citations 里的域名（财经新闻 / 股吧 / 雪球 / 自媒体 / 卖方研报与目标价）。
#: 一手来源允许：cninfo.com.cn、sse.com.cn、szse.cn、hkexnews.hk、hkex.com.hk、
#: csrc.gov.cn、公司官网 IR 页面、交易所互动平台等。
BANNED_CITATION_DOMAINS = {
    # 财经新闻 / 门户
    "sina.com.cn", "sina.cn", "eastmoney.com", "wallstreetcn.com", "cls.cn",
    "yicai.com", "caixin.com", "21jingji.com", "stcn.com", "cnstock.com",
    "cs.com.cn", "nbd.com.cn", "hexun.com", "jrj.com.cn", "p5w.net",
    "thepaper.cn", "jiemian.com", "eeo.com.cn", "36kr.com", "huxiu.com",
    "tmtpost.com", "ithome.com", "laohu8.com", "gelonghui.com",
    "bloomberg.com", "reuters.com", "cnbc.com", "ft.com", "wsj.com",
    "marketwatch.com", "seekingalpha.com", "morningstar.com", "yahoo.com",
    "investing.com", "aastocks.com", "etnet.com.hk", "hket.com", "scmp.com",
    "futunn.com", "longbridge.com",
    # 社区 / 股吧 / 雪球 / 自媒体
    "xueqiu.com", "guba.com.cn", "taoguba.com.cn", "tieba.baidu.com",
    "zhihu.com", "weibo.com", "weibo.cn", "toutiao.com", "douyin.com",
    "bilibili.com", "weixin.qq.com", "xiaohongshu.com", "reddit.com",
    "twitter.com", "x.com", "youtube.com", "facebook.com",
    # 卖方研报 / 目标价聚合
    "10jqka.com.cn", "iwencai.com", "hibor.com.cn", "reportify.com",
}

CITATION_DOC_TYPES = {
    "annual_report", "interim_report", "quarterly_report", "prospectus",
    "exchange_inquiry", "exchange_reply", "announcement", "official_ir",
    "regulatory_record",
}

#: 未入选原因（前端目录页筛选用，按顺序取第一个命中的）
REASON_LABELS = {
    "financial_or_reit": "金融/地产/REIT，DCF 不适用",
    "non_positive_owner_earnings": "所有者收益非正",
    "non_positive_conservative_dcf": "保守 DCF 非正",
    "missing_market_cap": "缺市值快照",
    "missing_financials": "缺财报数据",
    "fx_unavailable": "币种折算率缺失",
    "shallow_discount": "折价不足 30%",
    "rich_valuation": "市值高于保守 DCF",
    "unresearched": "尚未深度调研",
    "researched": "已深度调研",
}


# ---------------------------------------------------------------------------
# 纯函数（被测试直接引用）
# ---------------------------------------------------------------------------
def is_banned_citation_url(url: str) -> bool:
    """URL 是否命中禁用域名（财经新闻 / 股吧 / 雪球 / 自媒体 / 卖方研报）。"""
    host = (urlparse(str(url)).hostname or "").lower().rstrip(".")
    if not host:
        return True
    return any(host == d or host.endswith("." + d) for d in BANNED_CITATION_DOMAINS)


def screen_bucket(company: dict) -> str:
    """把一家公司放进初筛桶，供首页 / 目录筛选。"""
    if company.get("valuation_status") == "VALUATION_NOT_APPLICABLE":
        return "NOT_APPLICABLE"
    mos = company.get("margin_of_safety")
    if company.get("valuation_status") != "OK" or mos is None:
        return "INSUFFICIENT_DATA"
    if mos >= DEEP_VALUE_THRESHOLD:
        return "DEEP_VALUE"
    if mos > 0:
        return "MODEST"
    return "NOT_CHEAP"


def screening_reason(company: dict) -> str:
    """机器可读的“未入选 / 风险”原因键。"""
    if company.get("valuation_status") == "VALUATION_NOT_APPLICABLE":
        return "financial_or_reit"
    if company.get("valuation_status") != "OK":
        return company.get("valuation_reason") or "missing_financials"
    mos = company.get("margin_of_safety")
    if mos is None:
        return "missing_market_cap"
    if mos >= DEEP_VALUE_THRESHOLD:
        return "researched" if company.get("research_status") == "RESEARCHED" else "unresearched"
    if mos > 0:
        return "shallow_discount"
    return "rich_valuation"


def validate_company(data: dict, schema: dict, *, file_ticker: str | None = None) -> list[str]:
    """返回错误列表（空 = 通过）。"""
    errors: list[str] = []
    validator = Draft202012Validator(schema)
    for err in sorted(validator.iter_errors(data), key=lambda e: list(e.path)):
        path = "/".join(str(p) for p in err.path) or "(root)"
        errors.append(f"schema: {path}: {err.message}")

    ticker = data.get("ticker")
    if file_ticker and ticker and f"{ticker}.json" != file_ticker:
        errors.append(f"file name {file_ticker} != ticker {ticker}.json")

    # 引用：只能是 http(s)，且不能是禁用域名
    for i, cit in enumerate(data.get("citations") or []):
        url = str(cit.get("url", ""))
        if not url.startswith(("http://", "https://")):
            errors.append(f"citations[{i}].url 不是 http(s) 链接: {url}")
        elif is_banned_citation_url(url):
            errors.append(f"citations[{i}].url 命中禁用域名: {url}")
        if cit.get("doc_type") not in CITATION_DOC_TYPES:
            errors.append(f"citations[{i}].doc_type 非法: {cit.get('doc_type')}")

    # 估值自洽
    status = data.get("valuation_status")
    if status == "OK":
        dc = data.get("conservative_dcf")
        mc = data.get("market_cap")
        mos = data.get("margin_of_safety")
        if dc is None or mc is None or mos is None:
            errors.append("valuation_status=OK 但 conservative_dcf/market_cap/margin_of_safety 缺失")
        elif dc > 0 and mc > 0:
            expected = 1.0 - mc / dc
            if abs(expected - mos) > 1e-4:
                errors.append(
                    f"margin_of_safety 与公式不一致: 记录 {mos}，1−市值/保守DCF = {expected:.6f}"
                )
    elif status == "VALUATION_NOT_APPLICABLE":
        if data.get("conservative_dcf") is not None:
            errors.append("VALUATION_NOT_APPLICABLE 时 conservative_dcf 必须为 null")
    return errors


def index_entry(company: dict) -> dict:
    """把公司 JSON 压成前端/Agent 快速消费的轻量索引条目。"""
    fin = sorted(company.get("financials") or [], key=lambda x: x.get("year") or 0)
    latest = fin[-1] if fin else {}
    ocf, capex = latest.get("ocf"), latest.get("capex")
    fcf = (ocf - capex) if (ocf is not None and capex is not None) else None
    signals = company.get("trend_signals") or {}
    gap = signals.get("ocf_capex_gap") or {}
    return {
        "ticker": company["ticker"],
        "name": company["name"],
        "market": company["market"],
        "track": company["track"],
        "sector": company["sector"],
        "currency": company["currency"],
        "is_financial_or_reit": company["is_financial_or_reit"],
        "price": company.get("price"),
        "price_date": company.get("price_date"),
        "market_cap": company.get("market_cap"),
        "marginal_trend": company.get("marginal_trend"),
        "trend_score": signals.get("score"),
        "incremental_roic": signals.get("incremental_roic"),
        "gap_delta_pct_of_revenue": gap.get("delta_pct_of_revenue"),
        "discount_rate": company.get("discount_rate"),
        "conservative_dcf": company.get("conservative_dcf"),
        "base_dcf": company.get("base_dcf"),
        "margin_of_safety": company.get("margin_of_safety"),
        "valuation_status": company.get("valuation_status"),
        "valuation_reason": company.get("valuation_reason"),
        "research_status": company.get("research_status"),
        "updated_at": company.get("updated_at"),
        "filing_period": company.get("filing_period"),
        "one_sentence_thesis": company.get("one_sentence_thesis") or "",
        "kill_switch": company.get("kill_switch") or "",
        "revenue": latest.get("revenue"),
        "net_income": latest.get("net_income"),
        "ocf": ocf,
        "capex": capex,
        "fcf": fcf,
        "net_margin": latest.get("net_margin"),
        "fy_year": latest.get("year"),
        "screen_bucket": screen_bucket(company),
        "screening_reason": screening_reason(company),
    }


def build_index(companies: list[dict], *, generated_at: str | None = None) -> dict:
    entries = [index_entry(c) for c in companies]
    entries.sort(key=lambda e: (
        e["margin_of_safety"] is None,
        -(e["margin_of_safety"] if e["margin_of_safety"] is not None else 0.0),
        e["ticker"],
    ))

    def count(key: str) -> dict:
        out: dict[str, int] = {}
        for e in entries:
            out[str(e.get(key))] = out.get(str(e.get(key)), 0) + 1
        return dict(sorted(out.items()))

    price_dates = [e["price_date"] for e in entries if e.get("price_date")]
    return {
        "generated_at": generated_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "as_of": max(price_dates) if price_dates else None,
        "thresholds": {"deep_value": DEEP_VALUE_THRESHOLD},
        "counts": {
            "total": len(entries),
            "by_market": count("market"),
            "by_track": count("track"),
            "by_trend": count("marginal_trend"),
            "by_screen_bucket": count("screen_bucket"),
            "by_research_status": count("research_status"),
            "deep_value": sum(1 for e in entries if e["screen_bucket"] == "DEEP_VALUE"),
        },
        "companies": entries,
    }


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def load_companies(companies_dir: Path = COMPANIES_DIR) -> tuple[list[dict], dict[str, list[str]]]:
    """读取全部公司 JSON，返回 (合法列表, {文件名: 错误列表})。"""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    ok: list[dict] = []
    bad: dict[str, list[str]] = {}
    paths = sorted(companies_dir.glob("*.json")) if companies_dir.exists() else []
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            bad[path.name] = [f"JSON 解析失败: {exc}"]
            continue
        errors = validate_company(data, schema, file_ticker=path.name)
        if errors:
            bad[path.name] = errors
        else:
            ok.append(data)
    return ok, bad


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="校验公司 JSON 并生成 data/index.json")
    parser.add_argument("--check", action="store_true", help="只校验，不写 index.json")
    args = parser.parse_args(argv)

    companies, bad = load_companies()
    if bad:
        print(f"✗ {len(bad)} 个公司 JSON 校验失败：", file=sys.stderr)
        for name, errs in list(bad.items())[:50]:
            for e in errs[:10]:
                print(f"  - {name}: {e}", file=sys.stderr)
        return 1

    index = build_index(companies)
    if not args.check:
        INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
        INDEX_PATH.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    counts = index["counts"]
    print(f"✓ 校验通过 {counts['total']} 家公司 · as_of {index['as_of']}")
    print(f"  market: {counts['by_market']}")
    print(f"  track:  {counts['by_track']}")
    print(f"  trend:  {counts['by_trend']}")
    print(f"  screen: {counts['by_screen_bucket']}")
    print(f"  research: {counts['by_research_status']}")
    if not args.check:
        print(f"  → 已写入 {INDEX_PATH.relative_to(ROOT)} ({INDEX_PATH.stat().st_size / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
