"""Import and verify core financial fields from real statutory disclosures.

Only two real disclosures are wired here on purpose (one A-share, one HK
Connect), and every metric is extracted from the raw PDF with an explicit
label pattern + page locator.  The script is bounded by ``--limit``.

Usage::

    python -m tools.adapters.filings --company all --limit 2 --as-of 2026-12-17

Outputs:
- ``data/evidence/sources/<source_id>.json`` (statutory filing source)
- ``data/evidence/facts/<fact_id>.json`` (raw disclosed value + page + quote)
- ``data/fundamentals/<company_id>/filings/<filing_id>.json`` (normalized CNY million)
- ``docs/real_data_verification.json`` (re-extraction comparison report)
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from .common import AdapterError, HttpClient, cutoff_iso, require_limit, utcnow, write_json_if_changed
from ..util import sha256_file

ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# Profiles: page numbers are 1-based PDF pages; patterns run on whitespace-
# stripped page text.  ``scale`` converts the disclosed raw value to the
# filing's normalized unit (CNY million / million shares).
# ---------------------------------------------------------------------------
PROFILES: dict[str, dict] = {
    "gz_moutai": {
        "company_id": "gz_moutai",
        "security_id": "sec_sh600519",
        "source_id": "src_moutai_ar2025_summary",
        "filing_id": "fin_moutai_fy2025",
        "title": "贵州茅台酒股份有限公司 2025 年年度报告摘要",
        "publisher": "贵州茅台酒股份有限公司（巨潮资讯网 / 上海证券交易所披露）",
        "url": "http://static.cninfo.com.cn/finalpage/2026-04-17/1225114731.PDF",
        "referer": "http://www.cninfo.com.cn/",
        "document_date": "2026-04-17",
        "published_at": "2026-04-17T00:00:00Z",
        "access": "public",
        "language": "zh-CN",
        "form": "annual_report",
        "period": "FY2025",
        "period_end": "2025-12-31",
        "period_type": "annual",
        "basis": "consolidated",
        "currency": "CNY",
        "unit": "CNY million (shares: million shares)",
        "notes": "原披露单位为元；filing 中统一折算为 CNY million（除以 1e6），股数折算为 million shares；证据事实保留原披露数值与单位。",
        "metrics": [
            {"key": "revenue", "page": 4, "pattern": r"营业收入([\d,]+\.\d{2})", "unit": "CNY", "scale": 1e-6,
             "statement": "贵州茅台 FY2025 营业收入（合并口径，全年累计）为 {raw:,} 元。"},
            {"key": "profit_before_tax", "page": 4, "pattern": r"利润总额([\d,]+\.\d{2})", "unit": "CNY", "scale": 1e-6,
             "statement": "贵州茅台 FY2025 利润总额（合并口径）为 {raw:,} 元。"},
            {"key": "net_income", "page": 4, "pattern": r"归属于上市公司股东的净利润([\d,]+\.\d{2})", "unit": "CNY", "scale": 1e-6,
             "statement": "贵州茅台 FY2025 归属于上市公司股东的净利润（合并口径）为 {raw:,} 元。"},
            {"key": "net_income_deducted_nonrecurring", "page": 4, "pattern": r"归属于上市公司股东的扣除非经常性损益的净利润([\d,]+\.\d{2})", "unit": "CNY", "scale": 1e-6,
             "statement": "贵州茅台 FY2025 归属于上市公司股东的扣除非经常性损益的净利润为 {raw:,} 元。"},
            {"key": "operating_cash_flow", "page": 4, "pattern": r"经营活动产生的现金流量净额([\d,]+\.\d{2})", "unit": "CNY", "scale": 1e-6,
             "statement": "贵州茅台 FY2025 经营活动产生的现金流量净额（合并口径，全年累计）为 {raw:,} 元。"},
            {"key": "total_assets", "page": 4, "pattern": r"总资产([\d,]+\.\d{2})", "unit": "CNY", "scale": 1e-6,
             "statement": "贵州茅台 FY2025 期末总资产（合并口径）为 {raw:,} 元。"},
            {"key": "equity_attributable", "page": 4, "pattern": r"归属于上市公司股东的净资产([\d,]+\.\d{2})", "unit": "CNY", "scale": 1e-6,
             "statement": "贵州茅台 FY2025 期末归属于上市公司股东的净资产为 {raw:,} 元。"},
            {"key": "basic_eps", "page": 4, "pattern": r"基本每股收益（元／股）([\d.]+?)68\.64", "unit": "CNY/share", "scale": 1.0,
             "statement": "贵州茅台 FY2025 基本每股收益为 {raw} 元/股。"},
            {"key": "shares_outstanding", "page": 2, "pattern": r"总股本为([\d,]+)股", "unit": "shares", "scale": 1e-6,
             "period": "2026-03-31", "period_type": "point_in_time",
             "statement": "截至 2026-03-31，贵州茅台总股本为 {raw:,} 股（含回购专用证券账户股份 794,176 股）。"},
        ],
    },
    "tencent_holdings": {
        "company_id": "tencent_holdings",
        "security_id": "sec_hk00700",
        "source_id": "src_tencent_ar2025",
        "filing_id": "fin_tencent_fy2025",
        "title": "腾讯控股有限公司 2025 年報（中文版）",
        "publisher": "腾讯控股有限公司（香港交易所披露易 HKEXnews）",
        "url": "https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0409/2026040901232_c.pdf",
        "referer": None,
        "document_date": "2026-04-09",
        "published_at": "2026-04-09T09:21:00Z",
        "access": "public",
        "language": "zh-HK",
        "form": "annual_report",
        "period": "FY2025",
        "period_end": "2025-12-31",
        "period_type": "annual",
        "basis": "consolidated",
        "currency": "CNY",
        "unit": "CNY million (shares: million shares)",
        "notes": "原披露单位人民币百万元；filing 直接沿用 CNY million；股数由股折算为 million shares。年报第 138 页（PDF 第 139 页）现金流量表、第 129 页综合收益表、第 131-133 页财务状况表、第 243 页附注 33。",
        "metrics": [
            {"key": "revenue", "page": 130, "pattern": r"其他8,0777,7596?([\d,]+)660,257", "unit": "CNY million", "scale": 1.0,
             "statement": "腾讯控股 FY2025 收入（合并口径，全年）为 {raw:,} 百万元人民币。"},
            {"key": "gross_profit", "page": 130, "pattern": r"毛利([\d,]+)349,246", "unit": "CNY million", "scale": 1.0,
             "statement": "腾讯控股 FY2025 毛利为 {raw:,} 百万元人民币。"},
            {"key": "operating_income", "page": 130, "pattern": r"經營盈利([\d,]+)208,099", "unit": "CNY million", "scale": 1.0,
             "statement": "腾讯控股 FY2025 经营盈利为 {raw:,} 百万元人民币。"},
            {"key": "profit_before_tax", "page": 130, "pattern": r"除稅前盈利([\d,]+)241,485", "unit": "CNY million", "scale": 1.0,
             "statement": "腾讯控股 FY2025 除税前盈利为 {raw:,} 百万元人民币。"},
            {"key": "net_income_total", "page": 130, "pattern": r"年度盈利([\d,]+)196,467", "unit": "CNY million", "scale": 1.0,
             "statement": "腾讯控股 FY2025 年度盈利（含非控制性权益）为 {raw:,} 百万元人民币。"},
            {"key": "net_income", "page": 130, "pattern": r"本公司權益持有人([\d,]+)194,073", "unit": "CNY million", "scale": 1.0,
             "statement": "腾讯控股 FY2025 本公司权益持有人应占盈利为 {raw:,} 百万元人民币。"},
            {"key": "basic_eps", "page": 130, "pattern": r"基本13\(a\)([\d.]+)20\.938", "unit": "CNY/share", "scale": 1.0,
             "statement": "腾讯控股 FY2025 基本每股盈利为 {raw} 元人民币。"},
            {"key": "diluted_eps", "page": 130, "pattern": r"攤薄13\(b\)([\d.]+)20\.486", "unit": "CNY/share", "scale": 1.0,
             "statement": "腾讯控股 FY2025 摊薄每股盈利为 {raw} 元人民币。"},
            {"key": "operating_cash_flow", "page": 139, "pattern": r"經營活動所得現金流量淨額([\d,]+)258,521", "unit": "CNY million", "scale": 1.0,
             "statement": "腾讯控股 FY2025 经营活动所得现金流量净额为 {raw:,} 百万元人民币。"},
            {"key": "total_assets", "page": 132, "pattern": r"資產總額([\d,]+)1,780,995", "unit": "CNY million", "scale": 1.0,
             "statement": "腾讯控股 FY2025 期末资产总额为 {raw:,} 百万元人民币。"},
            {"key": "equity_attributable", "page": 133, "pattern": r"1,010,436892,030([\d,]+)973,548", "unit": "CNY million", "scale": 1.0,
             "statement": "腾讯控股 FY2025 期末本公司权益持有人应占权益为 {raw:,} 百万元人民币。"},
            {"key": "total_equity", "page": 133, "pattern": r"權益總額([\d,]+)1,053,896", "unit": "CNY million", "scale": 1.0,
             "statement": "腾讯控股 FY2025 期末权益总额为 {raw:,} 百万元人民币。"},
            {"key": "total_liabilities", "page": 134, "pattern": r"負債總額([\d,]+)727,099", "unit": "CNY million", "scale": 1.0,
             "statement": "腾讯控股 FY2025 期末负债总额为 {raw:,} 百万元人民币。"},
            {"key": "shares_outstanding", "page": 244, "pattern": r"於二零二五年十二月三十一日([\d,]+)", "unit": "shares", "scale": 1e-6,
             "period": "2025-12-31", "period_type": "point_in_time",
             "statement": "于 2025-12-31，腾讯控股已发行及缴足普通股数目为 {raw:,} 股（含股份奖励计划所持 81,092,614 股）。"},
        ],
    },
}

FILING_VALUE_KEYS = {
    "revenue", "gross_profit", "operating_income", "profit_before_tax", "net_income", "net_income_total",
    "net_income_deducted_nonrecurring", "operating_cash_flow", "total_assets", "equity_attributable",
    "total_equity", "total_liabilities", "basic_eps", "diluted_eps", "shares_outstanding",
}


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def extract_pdf_pages(path: Path) -> list[str]:
    """Extract page text; uses PyMuPDF when available, pypdf as fallback."""
    try:
        import pymupdf  # type: ignore
        doc = pymupdf.open(str(path))
        return [doc[i].get_text() or "" for i in range(doc.page_count)]
    except ImportError:
        from pypdf import PdfReader  # type: ignore
        reader = PdfReader(str(path))
        return [p.extract_text() or "" for p in reader.pages]


def extract_metric(pages: list[str], metric: dict) -> dict:
    idx = int(metric["page"]) - 1
    if idx < 0 or idx >= len(pages):
        raise AdapterError(f"page {metric['page']} out of range (pages={len(pages)})")
    compact = _compact(pages[idx])
    m = re.search(metric["pattern"], compact)
    if not m:
        raise AdapterError(f"pattern not found on page {metric['page']}: {metric['pattern']}")
    raw_text = m.group(1)
    raw = float(raw_text.replace(",", ""))
    if metric["unit"] == "shares":
        raw = int(round(raw))
    snippet = compact[max(0, m.start() - 15): m.end() + 25]
    return {
        "raw": raw,
        "raw_text": raw_text,
        "matched": m.group(0),
        "snippet": snippet,
        "pdf_page": metric["page"],
        "value_normalized": raw * float(metric.get("scale", 1.0)),
    }


def import_one(hc: HttpClient, profile: dict, as_of_date: str, data_root: Path) -> dict:
    adapter = "filings"
    cid = profile["company_id"]
    pdf_path = hc.fetch_bytes(profile["url"], adapter=adapter, item=cid, referer=profile.get("referer"), suffix=".pdf")
    pages = extract_pdf_pages(pdf_path)
    sha = sha256_file(pdf_path)
    retrieved_at = utcnow()
    extracted: dict[str, dict] = {}
    for metric in profile["metrics"]:
        try:
            extracted[metric["key"]] = {**metric, **extract_metric(pages, metric)}
        except Exception as exc:  # noqa: BLE001
            hc.failure_log.record(adapter, f"{cid}:{metric['key']}", profile["url"], str(exc))
            raise
    source = {
        "schema_version": "1.0",
        "source_id": profile["source_id"],
        "title": profile["title"],
        "publisher": profile["publisher"],
        "source_type": "statutory_filing",
        "url": profile["url"],
        "document_date": profile["document_date"],
        "retrieved_at": retrieved_at,
        "access": profile["access"],
        "company_ids": [cid],
        "market": "SSE" if cid == "gz_moutai" else "HKEX",
        "language": profile["language"],
        "notes": profile["notes"],
        "license": "公开法定披露文件；本地研究引用原文页码与链接",
        "cache_policy": "raw PDF cached under data/local/raw (gitignored); normalized JSON is committed",
        "page_count": len(pages),
        "content_sha256": sha,
    }
    # write source (schema allows additionalProperties false -> content_sha256 is NOT in schema!)
    source.pop("content_sha256", None)

    facts = []
    fact_ids = []
    for key, ex in extracted.items():
        fact_id = f"fact_{cid}_fy2025_{key}"
        metric = ex
        statement = metric["statement"].format(raw=ex["raw"])
        fact = {
            "schema_version": "1.0",
            "fact_id": fact_id,
            "source_id": profile["source_id"],
            "company_id": cid,
            "statement": statement,
            "value": ex["raw"],
            "unit": metric["unit"],
            "period": metric.get("period", profile["period"]),
            "period_type": metric.get("period_type", profile["period_type"]),
            "basis": profile["basis"],
            "published_at": profile["published_at"],
            "locator": f"PDF 第 {ex['pdf_page']} 页；{profile['title']}；匹配文本：{ex['matched'][:120]}",
            "page": ex["pdf_page"],
            "retrieved_at": retrieved_at,
            "evidence_class": "external",
            "quote": ex["snippet"],
            "notes": "PDF 文本经 PyMuPDF 提取并去除空白后按标签匹配；原始数值与页码见 locator。",
        }
        facts.append(fact)
        fact_ids.append(fact_id)

    values = {}
    for key, ex in extracted.items():
        if key in FILING_VALUE_KEYS:
            v = ex["value_normalized"]
            # Keep exact disclosed decimals in CNY million without float noise.
            values[key] = round(v, 6) if abs(v) < 1e12 else float(v)
    filing = {
        "schema_version": "1.0",
        "filing_id": profile["filing_id"],
        "company_id": cid,
        "form": profile["form"],
        "period": profile["period"],
        "period_end": profile["period_end"],
        "published_at": profile["published_at"],
        "period_type": profile["period_type"],
        "basis": profile["basis"],
        "currency": profile["currency"],
        "unit": profile["unit"],
        "values": values,
        "source_fact_ids": fact_ids,
        "corrections": [],
        "notes": profile["notes"],
    }

    # Persist canonical records.
    write_json_if_changed(data_root / "evidence" / "sources" / f"{profile['source_id']}.json", source)
    for fact in facts:
        write_json_if_changed(data_root / "evidence" / "facts" / f"{fact['fact_id']}.json", fact)
    write_json_if_changed(data_root / "fundamentals" / cid / "filings" / f"{profile['filing_id']}.json", filing)

    # Shares import record (normalized, traceable to the verified filing).
    shares_key = "shares_outstanding"
    if shares_key in extracted:
        ex = extracted[shares_key]
        shares_record = {
            "schema_version": "1.0",
            "company_id": cid,
            "security_id": profile["security_id"],
            "as_of": as_of_date,
            "trade_date": ex.get("period", profile["period"]),
            "shares_total": int(ex["raw"]),
            "unit": "shares",
            "source": {
                "name": profile["title"],
                "url": profile["url"],
                "field": shares_key,
                "raw_value": ex["raw"],
                "raw_unit": "shares",
                "conversion": "raw shares; filing value in million shares = raw / 1e6",
                "document_page": ex["pdf_page"],
                "document_sha256": sha,
                "retrieved_at": retrieved_at,
            },
            "notes": "股本数取自年报原文指定页；与年报日之后可能发生的回购注销不同，使用时须注明日期口径。",
        }
        write_json_if_changed(data_root / "fundamentals" / "imports" / cid / f"shares_from_filing_{profile['period']}.json", shares_record)

    return {
        "company_id": cid,
        "source_id": profile["source_id"],
        "filing_id": profile["filing_id"],
        "url": profile["url"],
        "document_sha256": sha,
        "page_count": len(pages),
        "retrieved_at": retrieved_at,
        "facts_extracted": len(extracted),
        "raw_extract": {k: {"raw": v["raw"], "unit": v["unit"], "pdf_page": v["pdf_page"], "snippet": v["snippet"]} for k, v in extracted.items()},
        "filing_values": values,
    }


def verify_one(hc: HttpClient, profile: dict, data_root: Path, import_result: dict) -> dict:
    """Re-open the raw PDF and compare re-extracted values with stored filing facts."""
    checks = []
    pdf_path = hc.fetch_bytes(profile["url"], adapter="filings.verify", item=profile["company_id"], referer=profile.get("referer"), suffix=".pdf")
    pages = extract_pdf_pages(pdf_path)
    sha = sha256_file(pdf_path)
    for metric in profile["metrics"]:
        key = metric["key"]
        fact_path = data_root / "evidence" / "facts" / f"fact_{profile['company_id']}_fy2025_{key}.json"
        filing_path = data_root / "fundamentals" / profile["company_id"] / "filings" / f"{profile['filing_id']}.json"
        missing = None
        status = "fail"
        try:
            ex = extract_metric(pages, metric)
            stored_fact = json.loads(fact_path.read_text(encoding="utf-8"))
            stored_filing = json.loads(filing_path.read_text(encoding="utf-8"))
            filing_value = stored_filing["values"].get(key)
            ok_fact = float(stored_fact["value"]) == float(ex["raw"])
            ok_filing = filing_value is not None and abs(float(filing_value) - float(ex["value_normalized"])) <= max(1e-6, abs(float(ex["value_normalized"])) * 1e-12)
            status = "pass" if (ok_fact and ok_filing) else "fail"
            checks.append({
                "field": key, "status": status, "unit": metric["unit"], "pdf_page": ex["pdf_page"],
                "raw_value": ex["raw"], "stored_fact_value": stored_fact["value"], "filing_value_normalized": filing_value,
                "expected_normalized": round(float(ex["value_normalized"]), 6), "snippet": ex["snippet"],
            })
        except Exception as exc:  # noqa: BLE001
            checks.append({"field": key, "status": "missing", "error": str(exc), "pdf_page": metric.get("page")})
    passed = sum(1 for c in checks if c["status"] == "pass")
    failed = sum(1 for c in checks if c["status"] == "fail")
    missing = sum(1 for c in checks if c["status"] == "missing")
    return {
        "company_id": profile["company_id"],
        "document_sha256": sha,
        "document_sha256_matches_import": sha == import_result["document_sha256"],
        "checks": checks,
        "summary": {"requested": len(checks), "passed": passed, "failed": failed, "missing": missing,
                    "pass_ratio": round(passed / len(checks), 4) if checks else 0.0},
        "method": "在验证时重新从原始 PDF 提取标签对应数值，与已写入的 evidence fact（原披露值）和 filing（归一化 CNY million / million shares）逐项比对；不是引用缓存值。",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import/verify real statutory disclosure fields")
    parser.add_argument("--company", choices=["all", *PROFILES.keys()], default="all")
    parser.add_argument("--as-of", default=utcnow()[:10])
    parser.add_argument("--repo", default=str(ROOT))
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--min-interval", type=float, default=0.5)
    require_limit(parser)
    args = parser.parse_args(argv)
    repo = Path(args.repo)
    hc = HttpClient(root=repo, refresh=args.refresh, min_interval=args.min_interval)
    names = list(PROFILES) if args.company == "all" else [args.company]
    names = names[: args.limit]
    data_root = repo / "data"
    report_path = repo / "docs" / "real_data_verification.json"
    report = {"generated_at": utcnow(), "as_of": cutoff_iso(args.as_of), "companies": {}}
    if report_path.exists():
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except Exception:
            pass
        report.setdefault("companies", {})
        report["generated_at"] = utcnow()
    all_ok = True
    for cid in names:
        profile = PROFILES[cid]
        try:
            imp = import_one(hc, profile, args.as_of, data_root)
            ver = verify_one(hc, profile, data_root, imp)
            ok = ver["summary"]["failed"] == 0 and ver["summary"]["missing"] == 0 and ver["document_sha256_matches_import"]
            all_ok = all_ok and ok
            report["companies"][cid] = {
                "company_id": cid, "source_id": profile["source_id"], "filing_id": profile["filing_id"],
                "url": profile["url"], "source_type": "statutory_filing", "published_at": profile["published_at"],
                "document_pages": imp["page_count"], "facts_extracted": imp["facts_extracted"],
                "filing_values": imp["filing_values"], "verification": ver,
            }
            print(f"{cid}: facts={imp['facts_extracted']} verification={ver['summary']} sha_ok={ver['document_sha256_matches_import']}")
        except Exception as exc:  # noqa: BLE001
            all_ok = False
            report["companies"][cid] = {"company_id": cid, "error": str(exc), "failed_at": utcnow()}
            hc.failure_log.record("filings", cid, profile["url"], str(exc))
            print(f"{cid}: FAILED — {exc}")
    report["all_passed"] = all_ok
    report["summary"] = {
        "companies_requested": len(names),
        "companies_present": sum(1 for v in report["companies"].values() if "verification" in v),
        "failed_companies": sum(1 for v in report["companies"].values() if "error" in v),
    }
    write_json_if_changed(report_path, report)
    print(f"report: {report_path}")
    return 0 if all_ok else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
