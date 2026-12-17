"""Full-market universe adapter: SSE, SZSE, HKEX Northbound & Southbound (港股通).

Usage::

    python -m tools.adapters.universe --market all --limit 15 --as-of 2026-12-17
    python -m tools.adapters.universe --market SSE --limit 3000 --as-of 2026-12-17

``--limit`` is a hard cap on records kept per source (the CSV/API may return
more; counts before/after the cap are recorded).  Never run without a limit.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

from .common import HttpClient, cutoff_iso, require_limit, utcnow, write_json_if_changed
from ..util import sha256_json

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "schemas" / "universe_snapshot.schema.json"

SSE_LIST_URL = (
    "https://query.sse.com.cn/sseQuery/commonQuery.do?jsonCallBack=&STOCK_TYPE=&REG_PROVINCE=&CSRC_CODE=&STOCK_CODE="
    "&sqlId=COMMON_SSE_CP_GPJCTPZ_GPLB_GP_L&COMPANY_STATUS=2%2C4%2C5%2C7%2C8&type=inParams&isPagination=true"
    "&pageHelp.cacheSize=1&pageHelp.beginPage={page}&pageHelp.pageSize=2000&pageHelp.pageNo={page}&pageHelp.endPage={page}"
)
SZSE_LIST_URL = (
    "https://www.szse.cn/api/report/ShowReport/data?SHOWTYPE=JSON&CATALOGID=1110&TABKEY=tab1&PAGENO={page}&random={nonce}"
)
HKEX_CSV = {
    "northbound_sse": "https://www.hkex.com.hk/-/media/HKEX-Market/Mutual-Market/Stock-Connect/Eligible-Stocks/View-All-Eligible-Securities/SSE_Securities.csv",
    "northbound_szse": "https://www.hkex.com.hk/-/media/HKEX-Market/Mutual-Market/Stock-Connect/Eligible-Stocks/View-All-Eligible-Securities/SZSE_Securities.csv",
}
SOUTHBOUND_LIST_URL = (
    "https://query.sse.com.cn/commonQuery.do?sqlId=COMMON_SSE_JYFW_HGT_XXPL_BDZQQD_L&isPagination=true"
    "&pageHelp.pageSize=2000&pageHelp.pageNo={page}&pageHelp.beginPage={page}&pageHelp.endPage={page}&pageHelp.cacheSize=1"
)
SOUTHBOUND_ADJ_URL = (
    "https://query.sse.com.cn/commonQuery.do?sqlId=COMMON_SSE_JYFW_HGT_XXPL_BDZQTZXX_L&isPagination=true"
    "&pageHelp.pageSize=2000&pageHelp.pageNo={page}&pageHelp.beginPage={page}&pageHelp.endPage={page}&pageHelp.cacheSize=1"
)
MONTHS = {
    m: i + 1
    for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July",
                           "August", "September", "October", "November", "December"])
}


# ---------------------------------------------------------------------------
# Pure parsing/normalisation helpers (unit-tested offline)
# ---------------------------------------------------------------------------
def _strip_html(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text or "").replace("&nbsp;", " ").strip()


def _parse_yyyymmdd(value: str | None) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    if re.fullmatch(r"\d{8}", text):
        return f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return text
    return None


def parse_hkex_header_date(text: str) -> str | None:
    """"Updated: 16 December 2026" -> 2026-12-16."""
    m = re.search(r"Updated:\s*(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", text)
    if not m:
        m = re.search(r"更新日期[：:]\s*(\d{4})年(\d{1,2})月(\d{1,2})日", text)
        if m:
            return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
        return None
    day, mon, year = int(m.group(1)), MONTHS.get(m.group(2).title()), int(m.group(3))
    if not mon:
        return None
    return f"{year:04d}-{mon:02d}-{day:02d}"


def parse_hkex_northbound_csv(raw: bytes) -> tuple[str | None, list[dict]]:
    """Parse HKEX Northbound eligible-securities CSV (tab separated, UTF-16LE).

    Returns (updated_date, rows).  Instrument Type EQTY == ordinary equity,
    TRST == ETF/trust-like instrument (non-equity; tracked but never marked
    as a stock-connect ordinary share).
    """
    text = raw.decode("utf-16")
    lines = text.splitlines()
    if not lines:
        return None, []
    updated = None
    for line in lines[:8]:
        updated = parse_hkex_header_date(line)
        if updated:
            break
    try:
        header_idx = next(i for i, line in enumerate(lines) if line.startswith("No."))
    except StopIteration:
        return updated, []
    reader = csv.DictReader(lines[header_idx:], delimiter="\t")
    rows: list[dict] = []
    for r in reader:
        code_key = next((k for k in r.keys() if k and k.strip().endswith("Stock Code")), None)
        if not code_key:
            continue
        code = str(r.get(code_key, "")).strip()
        if not code:
            continue
        itype = str(r.get("Instrument Type", "")).strip().upper()
        rows.append({
            "code": code,
            "name_en": str(r.get("Name", "")).strip(),
            "ccass_code": str(r.get("CCASS Stock Code", "")).strip(),
            "face_value": str(r.get("Face Value (RMB)", "")).strip(),
            "instrument_type": "ordinary_share" if itype == "EQTY" else ("etf" if itype == "TRST" else "other"),
            "raw_instrument_type": itype,
        })
    return updated, rows


def normalize_sse_row(r: dict) -> dict | None:
    code = str(r.get("A_STOCK_CODE") or "").strip()
    if not code or code == "-":
        return None
    stock_type = str(r.get("STOCK_TYPE") or "").strip()
    if stock_type not in ("1", "8"):
        return None  # B shares (STOCK_TYPE=2) are separately listed instruments, not A shares
    board = "STAR" if stock_type == "8" or code.startswith("688") else "main"
    return {
        "market": "SSE",
        "code": code,
        "name": str(r.get("COMPANY_ABBR") or r.get("SEC_NAME_CN") or "").strip(),
        "name_en": (str(r.get("COMPANY_ABBR_EN") or "").strip() or None),
        "currency": "CNY",
        "board": board,
        "instrument_type": "ordinary_share",
        "status": "listed",
        "listed_at": _parse_yyyymmdd(r.get("LIST_DATE")),
        "share_count_total": None,
        "share_count_unit": None,
        "stock_connect": [],
        "stock_connect_effective_date": None,
        "stock_connect_effective_date_basis": None,
        "source_ids": [],
    }


def normalize_szse_row(r: dict) -> dict | None:
    code = str(r.get("agdm") or "").strip()
    if not code:
        return None
    board_raw = str(r.get("bk") or "").strip()
    board = "ChiNext" if ("创业" in board_raw or code.startswith("30")) else "main"
    shares = None
    try:
        shares = float(str(r.get("agzgb", "")).replace(",", ""))
    except Exception:
        shares = None
    return {
        "market": "SZSE",
        "code": code,
        "name": _strip_html(str(r.get("agjc") or "")),
        "name_en": None,
        "currency": "CNY",
        "board": board,
        "instrument_type": "ordinary_share",
        "status": "listed",
        "listed_at": _parse_yyyymmdd(r.get("agssrq")),
        # SZSE 1110 reports A-share total shares in 亿股; store note in coverage, not as canonical financial fact
        "share_count_total": shares,
        "share_count_unit": "100m_shares" if shares is not None else None,
        "stock_connect": [],
        "stock_connect_effective_date": None,
        "stock_connect_effective_date_basis": None,
        "source_ids": [],
    }


def normalize_southbound_list(rows: list[dict], limit: int) -> tuple[list[dict], list[dict], dict]:
    stocks = [r for r in rows if str(r.get("SECURITY_TYPE", "")).strip() == "股票"]
    etfs = [r for r in rows if str(r.get("SECURITY_TYPE", "")).strip() == "ETF"]
    out = []
    for r in stocks[:limit]:
        out.append({
            "code": str(r.get("SECURITY_CODE", "")).strip(),
            "name": str(r.get("ABBR_CN", "")).replace("\u3000", "").strip(),
            "name_en": str(r.get("ABBR_EN", "")).strip() or None,
            "update_date": str(r.get("UPDATE_DATE", "")).strip() or None,
            "security_type": "ordinary_share",
        })
    meta = {
        "total_rows": len(rows),
        "stock_rows": len(stocks),
        "etf_rows": len(etfs),
        "included_stock_rows": len(out),
        "etf_excluded": len(etfs),
        "update_dates": sorted({str(r.get("UPDATE_DATE", "")).strip() for r in rows if r.get("UPDATE_DATE")}),
    }
    return out, etfs, meta


def normalize_southbound_adjustments(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        out.append({
            "code": str(r.get("SECURITY_CODE", "")).strip(),
            "name": str(r.get("SECURITY_ABBR", "")).strip(),
            "security_type": str(r.get("SECURITY_TYPE", "")).strip(),
            "adjust_type": str(r.get("ADJUST_TYPE", "")).strip(),
            "valid_date": str(r.get("VALID_DATE", "")).strip(),
            "file_date": str(r.get("FILE_DATE", "")).strip(),
        })
    return out


def latest_inclusion_dates(adjustments: list[dict], as_of_date: str) -> dict[str, str]:
    """code -> latest 调进 (inclusion) VALID_DATE <= as_of_date."""
    out: dict[str, str] = {}
    for a in adjustments:
        if a.get("adjust_type") != "调进":
            continue
        d = a.get("valid_date") or ""
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) or d > as_of_date:
            continue
        if d > out.get(a["code"], ""):
            out[a["code"]] = d
    return out


# ---------------------------------------------------------------------------
# Live fetch
# ---------------------------------------------------------------------------
def _paged_json(hc: HttpClient, url_tpl: str, *, adapter: str, item: str, referer: str, list_key: str, limit: int, refresh: bool = False) -> tuple[list[dict], list[dict]]:
    """Fetch pages until ``limit`` rows or total reached. Returns (rows, source_resps)."""
    rows: list[dict] = []
    resps: list[dict] = []
    page = 1
    while len(rows) < limit and page <= 200:
        url = url_tpl.format(page=page, nonce="0.123456789" if "random=" in url_tpl else page)
        resp = hc.get(url, adapter=adapter, item=item, referer=referer)
        if list_key == "szse":
            payload = json.loads(resp.text())
            block = payload[0]
            data = block.get("data") or []
            meta = block.get("metadata") or {}
            resps.append({"url": url, "retrieved_at": resp.retrieved_at, "content_sha256": resp.content_sha256,
                          "cache_path": resp.cache_path, "total": int(meta.get("recordcount") or len(data)),
                          "pagecount": int(meta.get("pagecount") or 1), "effective_date": str(meta.get("subname") or "").strip() or None})
            if not data:
                break
            rows.extend(data)
            if page >= int(meta.get("pagecount") or 1):
                break
        else:
            payload = json.loads(resp.text())
            ph = payload.get("pageHelp") or {}
            data = ph.get("data") or []
            resps.append({"url": url, "retrieved_at": resp.retrieved_at, "content_sha256": resp.content_sha256,
                          "cache_path": resp.cache_path, "total": int(ph.get("total") or len(data)),
                          "pagecount": None, "effective_date": None})
            if not data:
                break
            rows.extend(data)
            total = int(ph.get("total") or 0)
            if total and len(rows) >= total:
                break
            if len(data) < 2:  # safety against a misbehaving endpoint ignoring pageNo
                break
        page += 1
    return rows[:limit], resps


def fetch_all(hc: HttpClient, *, market: str, limit: int, as_of_date: str, refresh: bool = False) -> dict:
    instruments: dict[tuple[str, str], dict] = {}
    sources: list[dict] = []
    gaps: list[str] = []
    coverage: dict = {"requested_limit_per_source": limit}
    north_rows_by_key: dict[str, list[dict]] = {}

    if market in ("all", "SSE"):
        rows, resps = _paged_json(hc, SSE_LIST_URL, adapter="universe.sse", item="SSE A-share list", referer="https://www.sse.com.cn/", list_key="sse", limit=limit)
        kept = 0
        for r in rows:
            n = normalize_sse_row(r)
            if not n:
                continue
            instruments[("SSE", n["code"])] = n
            kept += 1
        total = resps[0]["total"] if resps else 0
        coverage["SSE"] = {
            "source_rows_total": total, "rows_seen": len(rows), "ordinary_shares_kept": kept,
            "non_a_share_rows_seen": len(rows) - kept,
            "truncated_by_limit": total > len(rows),
            "scope_note": "沪深交易所 A 股列表（不含 B 股；B 股 STOCK_TYPE=2 已排除）",
        }
        for i, rp in enumerate(resps):
            sources.append({
                "source_id": f"src_sse_list_{as_of_date}_p{i+1}", "title": "上海证券交易所 A 股股票列表",
                "publisher": "上海证券交易所", "url": rp["url"], "retrieved_at": rp["retrieved_at"],
                "content_sha256": rp["content_sha256"], "effective_date": rp["effective_date"] or as_of_date,
                "row_count": rp["total"], "included_count": min(limit, max(0, len(rows))), "raw_cache_path": rp["cache_path"],
                "license": "交易所公开信息，本地研究使用；再分发请遵循上交所网站条款", "notes": "分页大小被接口限制为 2000，需翻页",
            })

    if market in ("all", "SZSE"):
        rows, resps = _paged_json(hc, SZSE_LIST_URL, adapter="universe.szse", item="SZSE A-share list", referer="https://www.szse.cn/", list_key="szse", limit=limit)
        kept = 0
        for r in rows:
            n = normalize_szse_row(r)
            if not n:
                continue
            instruments[("SZSE", n["code"])] = n
            kept += 1
        total = resps[0]["total"] if resps else 0
        coverage["SZSE"] = {
            "source_rows_total": total, "rows_seen": len(rows), "ordinary_shares_kept": kept,
            "truncated_by_limit": total > len(rows),
            "scope_note": "深交所 A 股列表；agzgb（亿股）仅作为列表快照字段，不作为财务事实",
        }
        for i, rp in enumerate(resps):
            sources.append({
                "source_id": f"src_szse_list_{as_of_date}_p{i+1}", "title": "深圳证券交易所 A 股列表",
                "publisher": "深圳证券交易所", "url": rp["url"], "retrieved_at": rp["retrieved_at"],
                "content_sha256": rp["content_sha256"], "effective_date": rp["effective_date"] or as_of_date,
                "row_count": rp["total"], "included_count": len(rows), "raw_cache_path": rp["cache_path"],
                "license": "交易所公开信息，本地研究使用", "notes": "每页 20 条，翻页获取；接口忽略 PAGESIZE 参数",
            })

    if market in ("all", "HKEX"):
        # --- Northbound CSVs (A-share Stock Connect eligibility) -------------
        nb_counts = {}
        for key, url in HKEX_CSV.items():
            resp = hc.get(url, adapter="universe.hkex_northbound", item=key, referer="https://www.hkex.com.hk/")
            updated, rows = parse_hkex_northbound_csv(resp.body)
            eqty = [r for r in rows if r["instrument_type"] == "ordinary_share"]
            non_eq = [r for r in rows if r["instrument_type"] != "ordinary_share"]
            kept_eq = eqty[:limit]
            target_market = "SSE" if "sse" in key else "SZSE"
            matched = 0
            for r in kept_eq:
                k = (target_market, r["code"])
                if k in instruments:
                    inst = instruments[k]
                    if "northbound" not in inst["stock_connect"]:
                        inst["stock_connect"].append("northbound")
                    inst["stock_connect_effective_date"] = updated
                    inst["stock_connect_effective_date_basis"] = "hkex_csv_updated_header"
                    inst["source_ids"] = sorted(set(inst["source_ids"] + [f"src_hkex_nb_{key}_{as_of_date}"]))
                    inst["name_en"] = inst.get("name_en") or r["name_en"]
                    matched += 1
                else:
                    # Eligible per HKEX but absent from the exchange's own stock list (e.g. new listing
                    # or list-scope mismatch): keep it with an explicit basis and let coverage count it.
                    instruments[k] = {
                        "market": target_market, "code": r["code"], "name": r["name_en"], "name_en": r["name_en"],
                        "currency": "CNY", "board": "unknown", "instrument_type": "ordinary_share",
                        "status": "listed", "listed_at": None, "stock_connect": ["northbound"],
                        "stock_connect_effective_date": updated,
                        "stock_connect_effective_date_basis": "hkex_csv_updated_header",
                        "source_ids": [f"src_hkex_nb_{key}_{as_of_date}"],
                        "share_count_total": None, "share_count_unit": None,
                    }
                north_rows_by_key.setdefault(k[0], []).append(r)
            # Non-equity eligible instruments (ETFs) are tracked but never marked as
            # stock_connect ordinary shares in the snapshot.
            for r in non_eq[:limit]:
                k = (target_market, r["code"])
                if k not in instruments:
                    instruments[k] = {
                        "market": target_market, "code": r["code"], "name": r["name_en"], "name_en": r["name_en"],
                        "currency": "CNY", "board": "ETF", "instrument_type": "etf", "status": "listed",
                        "listed_at": None, "stock_connect": [], "stock_connect_effective_date": None,
                        "stock_connect_effective_date_basis": None,
                        "source_ids": [f"src_hkex_nb_{key}_{as_of_date}"],
                        "share_count_total": None, "share_count_unit": None,
                    }
            nb_counts[key] = {
                "row_count": len(rows), "ordinary_equity_rows": len(eqty), "non_equity_rows": len(non_eq),
                "kept_equity": len(kept_eq), "kept_non_equity": len(non_eq[:limit]),
                "matched_exchange_list": matched, "updated_header_date": updated,
                "truncated_by_limit": len(eqty) > limit,
            }
            sources.append({
                "source_id": f"src_hkex_nb_{key}_{as_of_date}", "title": f"HKEX Northbound eligible securities ({key})",
                "publisher": "Hong Kong Exchanges and Clearing Limited", "url": url,
                "retrieved_at": resp.retrieved_at, "content_sha256": resp.content_sha256, "effective_date": updated,
                "row_count": len(rows), "included_count": len(kept_eq), "raw_cache_path": resp.cache_path,
                "license": "HKEX website public file; local research only", "notes": "UTF-16LE, tab separated; Instrument Type EQTY/TRST",
            })
        coverage["HKEX_northbound"] = {
            "files": nb_counts,
            "non_equity_note": "TRST 为交易所买卖基金/信托类非股票品种，仅计入覆盖统计，不标记为 stock_connect 普通股",
            "rule": "北向资格以 HKEX 当前可买卖名单为准；生效日期取文件头部 Updated 日期（名单级，文件注明适用于下一北向交易日），不是逐股首次纳入日",
        }
        gaps.append("香港交易所北向名单只提供当前快照与文件头部更新日期，逐股历史纳入/剔除日期需付费数据或逐日快照累积；本快照记录名单级生效日。")

        # --- Southbound (港股通) stock list + adjustment history -------------
        sb_rows_all, sb_resps = _paged_json(hc, SOUTHBOUND_LIST_URL, adapter="universe.hkex_southbound", item="港股通标的证券名单", referer="https://www.sse.com.cn/", list_key="sse", limit=limit)
        sb_stocks, sb_etfs, sb_meta = normalize_southbound_list(sb_rows_all, limit)
        adj_rows_all, adj_resps = _paged_json(hc, SOUTHBOUND_ADJ_URL, adapter="universe.hkex_southbound", item="港股通调整信息", referer="https://www.sse.com.cn/", list_key="sse", limit=limit)
        adj_rows = normalize_southbound_adjustments(adj_rows_all)
        inclusion = latest_inclusion_dates(adj_rows, as_of_date)
        list_dates = sb_meta.get("update_dates") or [as_of_date]
        list_effective = list_dates[-1]
        for r in sb_stocks:
            eff = inclusion.get(r["code"]) or list_effective
            basis = "adjustment_history_latest_inclusion" if r["code"] in inclusion else "current_list_update_date"
            instruments[("HKEX", r["code"])] = {
                "market": "HKEX", "code": r["code"], "name": r["name"], "name_en": r["name_en"],
                "currency": "HKD", "board": "main", "instrument_type": "ordinary_share", "status": "listed",
                "listed_at": None, "stock_connect": ["southbound"],
                "stock_connect_effective_date": eff, "stock_connect_effective_date_basis": basis,
                "source_ids": [f"src_sse_southbound_list_{as_of_date}", f"src_sse_southbound_adj_{as_of_date}"],
                "share_count_total": None, "share_count_unit": None,
            }
        for r in sb_etfs[:limit]:
            etf_code = str(r.get("SECURITY_CODE", "")).strip()
            instruments[("HKEX", etf_code)] = {
                "market": "HKEX", "code": etf_code, "name": str(r.get("ABBR_CN", "")).replace("\u3000", "").strip(),
                "name_en": str(r.get("ABBR_EN", "")).strip() or None,
                "currency": "HKD", "board": "ETF", "instrument_type": "etf", "status": "listed",
                "listed_at": None, "stock_connect": [], "stock_connect_effective_date": None,
                "stock_connect_effective_date_basis": None,
                "source_ids": [f"src_sse_southbound_list_{as_of_date}"],
                "share_count_total": None, "share_count_unit": None,
            }
        coverage["HKEX_southbound"] = {
            **sb_meta,
            "list_effective_date": list_effective,
            "inclusion_dates_found": sum(1 for r in sb_stocks if r["code"] in inclusion),
            "inclusion_dates_missing": sum(1 for r in sb_stocks if r["code"] not in inclusion),
            "adjustment_rows_seen": len(adj_rows),
            "adjustment_types": {t: sum(1 for a in adj_rows if a["adjust_type"] == t) for t in sorted({a["adjust_type"] for a in adj_rows})},
            "non_equity_note": "ETF（41 只）仅作为非股票品种保留，stock_connect 为空",
            "rule": "生效日优先取上交所港股通调整信息中最近一次“调进”的 VALID_DATE；未见于调整历史（历史接口覆盖有限）则退回名单 UPDATE_DATE",
        }
        sources.append({
            "source_id": f"src_sse_southbound_list_{as_of_date}", "title": "港股通标的证券名单（股票/ETF）",
            "publisher": "上海证券交易所", "url": SOUTHBOUND_LIST_URL.format(page=1),
            "retrieved_at": sb_resps[0]["retrieved_at"] if sb_resps else utcnow(),
            "content_sha256": sb_resps[0]["content_sha256"] if sb_resps else "",
            "effective_date": list_effective, "row_count": sb_meta["total_rows"],
            "included_count": len(sb_stocks), "raw_cache_path": sb_resps[0]["cache_path"] if sb_resps else "",
            "license": "上交所公开信息，本地研究使用", "notes": "query.sse.com.cn/commonQuery.do sqlId=COMMON_SSE_JYFW_HGT_XXPL_BDZQQD_L",
        })
        sources.append({
            "source_id": f"src_sse_southbound_adj_{as_of_date}", "title": "港股通调整信息（调进/调出历史）",
            "publisher": "上海证券交易所", "url": SOUTHBOUND_ADJ_URL.format(page=1),
            "retrieved_at": adj_resps[0]["retrieved_at"] if adj_resps else utcnow(),
            "content_sha256": adj_resps[0]["content_sha256"] if adj_resps else "",
            "effective_date": max(inclusion.values()) if inclusion else None,
            "row_count": len(adj_rows), "included_count": len(adj_rows),
            "raw_cache_path": adj_resps[0]["cache_path"] if adj_resps else "",
            "license": "上交所公开信息，本地研究使用",
            "notes": "sqlId=COMMON_SSE_JYFW_HGT_XXPL_BDZQTZXX_L；接口仅返回其保存的历史调整记录",
        })
        gaps.append("港股通 A+H 双重上市主体映射未由上述来源提供：当前按市场代码分别记录，不做跨市场公司合并，也不据此重复计数估值；需人工/公告映射后才能把 A 股与 H 股归并到同一 company_id。")
        gaps.append("港股通调整历史接口覆盖有限（当前返回全部记录），早于接口留存的首次纳入日无法确认；生效日期字段标注了 basis。")
    elif market not in ("all",):
        gaps.append(f"未实现的市场：{market}")

    # --- channel overlap / coverage ----------------------------------------
    a_shares = [v for (m, _), v in instruments.items() if m in ("SSE", "SZSE") and v["instrument_type"] == "ordinary_share"]
    hk = [v for (m, _), v in instruments.items() if m == "HKEX" and v["instrument_type"] == "ordinary_share"]
    nb_a = [v for v in a_shares if "northbound" in v["stock_connect"]]
    sb_hk = [v for v in hk if "southbound" in v["stock_connect"]]
    coverage["totals"] = {
        "instruments": len(instruments),
        "ordinary_shares": len(a_shares) + len(hk),
        "a_shares": len(a_shares),
        "hkex_shares": len(hk),
        "etfs": sum(1 for v in instruments.values() if v["instrument_type"] == "etf"),
        "northbound_ordinary": len(nb_a),
        "southbound_ordinary": len(sb_hk),
        "northbound_channel_overlap_with_exchange_list": sum(
            1 for k, rows in north_rows_by_key.items() for r in rows if (k, r["code"]) in instruments
        ),
    }
    gaps.append("港股通与北向通道是不同市场方向的资格：不存在同一代码同时具有 northbound 与 southbound 的情况；A+H 双重上市识别未完成（见上）。")
    gaps.append("北向 ETF（TRST）与港股通 ETF 为非股票品种，未标记 stock_connect；其名单状态单列在 coverage 中。")

    out_instruments = []
    for k in sorted(instruments.keys(), key=lambda x: (x[0], x[1])):
        v = dict(instruments[k])
        v["instrument_key"] = f"{v['market']}:{v['code']}"
        v["stock_connect"] = sorted(set(v["stock_connect"]))
        v["source_ids"] = sorted(set(v.get("source_ids") or []))
        out_instruments.append(v)

    snapshot = {
        "schema_version": "1.0",
        "snapshot_id": "",
        "as_of": cutoff_iso(as_of_date),
        "scope": {
            "markets": ["SSE", "SZSE", "HKEX"] if market == "all" else [market],
            "limit_per_source": limit,
            "notes": "每个来源最多保留 limit 条；row_count 为来源返回总数，included_count 为实际纳入快照数。数据仅用于本地研究。",
        },
        "sources": sources,
        "instruments": out_instruments,
        "coverage": coverage,
        "gaps": gaps,
    }
    digest = sha256_json(snapshot)
    snapshot["snapshot_id"] = f"universe_{as_of_date}_{digest[:8]}"
    return snapshot


def validate_snapshot(snapshot: dict) -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    errs = sorted(Draft202012Validator(schema).iter_errors(snapshot), key=lambda e: list(e.absolute_path))
    if errs:
        raise SystemExit("universe snapshot schema error: " + "; ".join(f"{list(e.absolute_path)} {e.message}" for e in errs[:5]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QuantBee full-market universe updater (SSE/SZSE/HKEX Connect)")
    parser.add_argument("--market", choices=["all", "SSE", "SZSE", "HKEX"], default="all")
    parser.add_argument("--as-of", default=utcnow()[:10])
    parser.add_argument("--repo", default=str(ROOT))
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--min-interval", type=float, default=0.35)
    require_limit(parser)
    args = parser.parse_args(argv)
    if args.limit < 1:
        parser.error("--limit must be >= 1")
    repo = Path(args.repo)
    hc = HttpClient(root=repo, refresh=args.refresh, min_interval=args.min_interval)
    snap = fetch_all(hc, market=args.market, limit=args.limit, as_of_date=args.as_of, refresh=args.refresh)
    validate_snapshot(snap)
    out_dir = repo / "data" / "universe" / "snapshots"
    path = out_dir / f"{snap['snapshot_id']}.json"
    changed = write_json_if_changed(path, snap)
    print(json.dumps({
        "snapshot_id": snap["snapshot_id"],
        "path": str(path),
        "written": changed,
        "instruments": len(snap["instruments"]),
        "coverage": snap["coverage"].get("totals", {}),
        "gaps": len(snap["gaps"]),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
