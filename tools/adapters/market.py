"""Market data adapters: quotes, FX and share counts.

Usage::

    python -m tools.adapters.market --what all --limit 15 --as-of 2026-12-17

Reads the canonical securities in ``data/universe/securities`` (only companies
the repo actually tracks), so bounded ``--limit`` runs never touch the whole
market.  Raw responses stay in ``data/local/raw``; normalized snapshots go to
``data/market/prices`` / ``data/market/fx``; share-count imports go to
``data/fundamentals/imports/<company_id>/``.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .common import HttpClient, cutoff_iso, require_limit, utcnow, write_json_if_changed
from ..repo import Repo
from ..util import sha256_json

ROOT = Path(__file__).resolve().parents[2]

SSE_QUOTE_URL = "https://query.sse.com.cn/commonQuery.do"
SSE_QUOTE_SQL = "COMMON_SSE_CP_GPJCTPZ_GPLB_CJGK_MRGK_C"
SZSE_QUOTE_URL = "https://www.szse.cn/api/market/ssjjhq/getTimeData?marketId=1&code={code}"
SINA_QUOTE_URL = "https://hq.sinajs.cn/list={prefix}{code}"
SSE_SHARES_URL = (
    "https://query.sse.com.cn/commonQuery.do?sqlId=COMMON_SSE_CP_GPJCTPZ_GPLB_GPGK_GBJG_C"
    "&SECURITY_CODE={code}&COMPANY_CODE={code}"
)
SZSE_LIST_ROW_URL = (
    "https://www.szse.cn/api/report/ShowReport/data?SHOWTYPE=JSON&CATALOGID=1110&TABKEY=tab1"
    "&PAGENO=1&txtDMorJC={code}"
)
FX_URL = (
    "https://www.chinamoney.com.cn/ags/ms/cm-u-bk-ccpr/CcprHisNew?lang=CN&startDate={start}&endDate={end}"
    "&currency={pair}&pageNum=1&pageSize=30"
)


def _parse_sina(text: str) -> dict:
    """Parse one Sina quote line. A-share: 33 fields; HK: 19 fields."""
    m = re.search(r'="([^"]*)"', text)
    if not m:
        raise ValueError("no quote line")
    f = m.group(1).split(",")
    if len(f) < 19:
        raise ValueError(f"unexpected field count {len(f)}")
    if "/" in f[17]:
        # HK format: name_en, name_cn, open, prev_close, high, low, last, chg, pct, ...
        last = float(f[6])
        date_part, time_part = f[17].replace("/", "-"), f[18]
        name = f[1]
        iso = f"{date_part}T{time_part}:00+08:00"
    else:
        # A-share format: name, open, prev_close, last, high, low, ... date, time
        last = float(f[3])
        name = f[0]
        iso = f"{f[30]}T{f[31]}:00+08:00"
    dt = datetime.fromisoformat(iso).astimezone(timezone.utc).replace(microsecond=0)
    return {"name": name, "price": last, "as_of": dt.isoformat().replace("+00:00", "Z")}


def fetch_quote(hc: HttpClient, sec: dict, as_of_date: str) -> dict:
    market, code = sec["market"], sec["code"]
    if market == "SSE":
        # Official SSE daily quote (previous completed trading day); fall back to public Sina feed.
        try:
            resp = hc.post(
                SSE_QUOTE_URL,
                {"sqlId": SSE_QUOTE_SQL, "SEC_CODE": code, "TX_DATE": as_of_date, "TX_DATE_MON": "", "TX_DATE_YEAR": ""},
                adapter="market.quotes.sse", item=f"SSE:{code}", referer="https://www.sse.com.cn/",
            )
            payload = json.loads(resp.text())
            rows = payload.get("result") or payload.get("pageHelp", {}).get("result") or []
            if rows:
                row = rows[0]
                tx = row.get("TX_DATE")
                d = f"{tx[:4]}-{tx[4:6]}-{tx[6:8]}" if tx else as_of_date
                return {
                    "security_id": sec["security_id"], "price": float(row["CLOSE_PRICE"]), "currency": sec.get("currency", "CNY"),
                    "as_of": f"{d}T07:00:00Z", "source": f"上海证券交易所日行情接口 {SSE_QUOTE_SQL}", "is_stale_source": False,
                }
        except Exception:
            pass  # fall through to public quote feed
    if market == "SZSE":
        try:
            resp = hc.get(SZSE_QUOTE_URL.format(code=code), adapter="market.quotes.szse", item=f"SZSE:{code}",
                          referer="https://www.szse.cn/", ipv4_insecure=True)
            payload = json.loads(resp.text())
            data = payload.get("data") or {}
            last = data.get("now") or data.get("close")
            mtime = data.get("marketTime") or payload.get("datetime")
            if last and mtime:
                dt = datetime.strptime(mtime, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone(timedelta(hours=8))).astimezone(timezone.utc)
                return {
                    "security_id": sec["security_id"], "price": float(last), "currency": sec.get("currency", "CNY"),
                    "as_of": dt.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                    "source": "深圳证券交易所行情接口 getTimeData", "is_stale_source": False,
                }
        except Exception:
            pass
    # Public quote feed (Sina): used for HK and as fallback for A-shares.
    prefix = {"SSE": "sh", "SZSE": "sz", "HKEX": "hk"}[market]
    resp = hc.get(SINA_QUOTE_URL.format(prefix=prefix, code=code), adapter="market.quotes.sina", item=f"{market}:{code}",
                  referer="https://finance.sina.com.cn/")
    parsed = _parse_sina(resp.text("gb18030"))
    return {
        "security_id": sec["security_id"], "price": parsed["price"], "currency": sec.get("currency", "CNY"),
        "as_of": parsed["as_of"], "source": "新浪财经公开行情接口（本地研究缓存，发布前需交叉核对）", "is_stale_source": False,
    }


def build_price_snapshot(quotes: list[dict], as_of_date: str) -> dict:
    snap = {
        "schema_version": "1.0",
        "snapshot_id": "",
        "as_of": max(q["as_of"] for q in quotes) if quotes else cutoff_iso(as_of_date),
        "source": "mixed: exchange official endpoints where available + public quote feed (Sina) for HK",
        "license": "public quote data, local research only; redistribution not permitted without exchange license",
        "quotes": sorted(quotes, key=lambda q: q["security_id"]),
    }
    snap["snapshot_id"] = f"px_{as_of_date}_{sha256_json(snap)[:8]}"
    return snap


def fetch_fx(hc: HttpClient, as_of_date: str) -> dict:
    end = as_of_date
    start = (datetime.strptime(as_of_date, "%Y-%m-%d") - timedelta(days=10)).strftime("%Y-%m-%d")
    rates = {}
    sources = []
    for pair, key in (("HKD/CNY", "HKD"), ("USD/CNY", "USD")):
        resp = hc.get(FX_URL.format(start=start, end=end, pair=pair), adapter="market.fx", item=pair,
                      referer="https://www.chinamoney.com.cn/")
        data = json.loads(resp.text())
        recs = data.get("records") or []
        recs = [r for r in recs if str(r.get("date", "")) <= as_of_date and r.get("values")]
        if not recs:
            raise RuntimeError(f"no FX record for {pair} <= {as_of_date}")
        rec = sorted(recs, key=lambda r: r["date"])[-1]
        rates[key] = float(rec["values"][0])
        sources.append({"pair": pair, "date": rec["date"], "value": float(rec["values"][0]), "url": resp.url,
                        "content_sha256": resp.content_sha256, "retrieved_at": resp.retrieved_at})
    date_used = max(s["date"] for s in sources)
    snap = {
        "schema_version": "1.0",
        "snapshot_id": f"fx_{as_of_date}_{sha256_json(sources)[:8]}",
        "as_of": f"{date_used}T01:15:00Z",
        "base": "CNY",
        "rates_to_cny": rates,
        "source": "中国外汇交易中心/全国银行间同业拆借中心 人民币汇率中间价（chinamoney.com.cn）",
        "license": "public reference rate, local research only",
    }
    return {"snapshot": snap, "sources": sources}


def fetch_shares(hc: HttpClient, sec: dict, as_of_date: str) -> dict:
    market, code, cid = sec["market"], sec["code"], sec["company_id"]
    if market == "SSE":
        resp = hc.get(SSE_SHARES_URL.format(code=code), adapter="market.shares.sse", item=f"SSE:{code}",
                      referer="https://www.sse.com.cn/")
        rows = (json.loads(resp.text()).get("result") or [])
        if not rows:
            raise RuntimeError("SSE share structure API returned no rows")
        row = rows[0]
        raw = float(row["TOTAL_DOMESTIC_VOL"])
        shares = raw * 10000.0  # SSE reports 万股
        return {
            "schema_version": "1.0", "company_id": cid, "security_id": sec["security_id"], "as_of": as_of_date,
            "trade_date": row.get("TRADE_DATE"), "shares_total": int(round(shares)), "unit": "shares",
            "source": {"name": "上海证券交易所 股本结构接口", "url": resp.url, "field": "TOTAL_DOMESTIC_VOL",
                       "raw_value": raw, "raw_unit": "万股", "conversion": "raw * 10000", "content_sha256": resp.content_sha256,
                       "retrieved_at": resp.retrieved_at},
            "notes": "TOTAL_DOMESTIC_VOL 为上交所口径境内上市股份（不含 B 股/CDR 栏位）；与年报披露日股本可能因回购注销等变动而不同。",
        }
    if market == "SZSE":
        resp = hc.get(SZSE_LIST_ROW_URL.format(code=code), adapter="market.shares.szse", item=f"SZSE:{code}",
                      referer="https://www.szse.cn/", ipv4_insecure=True)
        data = (json.loads(resp.text())[0].get("data") or [])
        if not data:
            raise RuntimeError("SZSE list API returned no row")
        row = data[0]
        raw = float(str(row.get("agzgb", "")).replace(",", ""))
        shares = raw * 100000000.0  # 亿股
        return {
            "schema_version": "1.0", "company_id": cid, "security_id": sec["security_id"], "as_of": as_of_date,
            "trade_date": as_of_date, "shares_total": int(round(shares)), "unit": "shares",
            "source": {"name": "深圳证券交易所 A 股列表（CATALOGID=1110）", "url": resp.url, "field": "agzgb",
                       "raw_value": raw, "raw_unit": "亿股", "conversion": "raw * 1e8", "content_sha256": resp.content_sha256,
                       "retrieved_at": resp.retrieved_at},
            "notes": "深交所列表 agzgb 为 A 股总股本（亿股），与年报股本口径需另行核对。",
        }
    raise RuntimeError("HKEX 无免费官方股本接口；港股股本请通过 filings 导入并经年报原文核对")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QuantBee quotes/FX/share-count adapter")
    parser.add_argument("--what", choices=["quotes", "fx", "shares", "all"], default="all")
    parser.add_argument("--as-of", default=utcnow()[:10])
    parser.add_argument("--repo", default=str(ROOT))
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--min-interval", type=float, default=0.5)
    require_limit(parser)
    args = parser.parse_args(argv)
    repo_path = Path(args.repo)
    repo = Repo.load(repo_path / "data")
    hc = HttpClient(root=repo_path, refresh=args.refresh, min_interval=args.min_interval)
    securities = [s for s in repo.securities.values() if s.get("market") in ("SSE", "SZSE", "HKEX")]
    securities.sort(key=lambda s: s["security_id"])
    stats = {"quotes_ok": 0, "quotes_failed": 0, "shares_ok": 0, "shares_failed": 0, "failures": []}

    if args.what in ("quotes", "all"):
        quotes = []
        for sec in securities[: args.limit]:
            try:
                q = fetch_quote(hc, sec, args.as_of)
                quotes.append(q)
                stats["quotes_ok"] += 1
            except Exception as exc:  # noqa: BLE001
                stats["quotes_failed"] += 1
                stats["failures"].append({"item": f"quote:{sec['security_id']}", "error": str(exc)})
                hc.failure_log.record("market.quotes", sec["security_id"], "", str(exc))
        if quotes:
            snap = build_price_snapshot(quotes, args.as_of)
            path = repo_path / "data" / "market" / "prices" / f"{snap['snapshot_id']}.json"
            write_json_if_changed(path, snap)
            print(f"price snapshot: {path} ({len(quotes)} quotes)")

    if args.what in ("fx", "all"):
        fx = fetch_fx(hc, args.as_of)
        path = repo_path / "data" / "market" / "fx" / f"{fx['snapshot']['snapshot_id']}.json"
        write_json_if_changed(path, fx["snapshot"])
        print(f"fx snapshot: {path} rates={fx['snapshot']['rates_to_cny']}")

    if args.what in ("shares", "all"):
        for sec in securities[: args.limit]:
            try:
                rec = fetch_shares(hc, sec, args.as_of)
                path = repo_path / "data" / "fundamentals" / "imports" / sec["company_id"] / f"shares_{args.as_of}.json"
                write_json_if_changed(path, rec)
                stats["shares_ok"] += 1
            except Exception as exc:  # noqa: BLE001
                stats["shares_failed"] += 1
                stats["failures"].append({"item": f"shares:{sec['security_id']}", "error": str(exc)})
                hc.failure_log.record("market.shares", sec["security_id"], "", str(exc))
        print(f"shares: ok={stats['shares_ok']} failed={stats['shares_failed']}")

    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
