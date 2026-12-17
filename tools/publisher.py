"""Deterministic static snapshot publisher for QuantBee.

Reads append-only records and produces:
  meta.json, leaderboard.json, universe.json, alerts.json, tasks.json,
  companies/<company_id>.json

No "latest" pointer is stored by hand: everything is derived from timestamps
<= as_of.  Re-running with the same inputs and as_of yields identical results.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .math_kit import ENGINE_VERSION, compute_valuation, margin_of_safety, operating_metrics, reverse_valuation
from .repo import Repo
from .task_state import STATUS_LABELS, active_chain, build_chains
from .util import canonical_json, iso, keys_present, parse_date, parse_dt, sha256_json, try_parse_dt, write_json
from .validate import BLIND_FORBIDDEN_KEYS, Validator

ENGINE_LABEL = "qb-math-1.0.0"

COMPANY_TYPE_LABELS = {"GIANT": "巨头", "STONE": "冷门细分", "OTHER": "其他/待定"}
ROUTE_LABELS = {"VALUE": "A 组 · 价值", "CHANGE": "B 组 · 变化", "UNCLASSIFIED": "未分类"}
TASK_TYPE_LABELS = {
    "discover_company": "发现公司",
    "business_research": "研究生意",
    "evidence_gathering": "取证",
    "independent_valuation": "独立估值",
    "financial_verification": "财务核验",
    "bear_case": "反方研究",
    "financial_update": "财报更新",
    "industry_comparison": "行业比较",
}
SOURCE_TYPE_LABELS = {
    "statutory_filing": "法定披露",
    "filing_notes": "披露附注",
    "exchange_inquiry": "交易所问询",
    "exchange_reply": "交易所回复",
    "regulatory_record": "监管记录",
    "company_ir_official": "公司正式 IR（自述）",
    "official_industry_statistics": "官方行业统计",
}
COVERAGE_LABELS = {"uncovered": "未覆盖", "draft": "初稿", "reviewed": "已复核", "adjudicated": "已裁决复核"}
REVIEW_LABELS = {"none": "未经复核", "endorsed": "已独立复核", "rejected": "复核未认可"}
TREND_LABELS = {"IMPROVING": "改善", "STABLE": "平稳", "DETERIORATING": "恶化", "INSUFFICIENT_DATA": "数据不足"}

REASON_TEXT = {
    "no_research": "暂无研究覆盖",
    "not_reviewed": "仅有初稿，尚未独立复核",
    "review_rejected": "独立复核未认可当前研究",
    "disputed": "存在经独立复核且实质影响入选的争议，暂停上榜",
    "stale_new_filing": "新财报/更正已公开，旧研究待复核",
    "research_stale": "研究超过最长有效期，待复核",
    "valuation_not_applicable": "该行业不适用常规 EPV/DCF 排名",
    "valuation_not_meaningful": "估值模型不适用或结果无意义",
    "non_positive_value": "保守每股价值非正，无法计算折价",
    "no_listing": "缺少上市证券",
    "no_price": "缺少有效报价",
    "price_stale": "报价过期",
    "fx_missing": "缺少换算汇率",
    "fx_stale": "汇率过期",
    "currency_missing": "估值币种缺失，无法比较",
    "mos_unavailable": "折价不可计算",
    "below_threshold": "折价未达到事前门槛",
    "change_route_b_group": "B 组变化路线，不参与 A 组排名",
    "b_existing_value_not_below_price": "现有业务保守价值不低于当前价格，不符合 B 组前提",
    "b_route_incomplete": "B 组路线条件不完整",
    "unclassified_route": "未满足 A/B 任一路线，保持未分类",
    "major_risk_unresolved": "存在未排除的重大财务或存续风险",
    "valuation_invalid": "估值结果无效",
}

A_PRIORITY = ["disputed", "stale_new_filing", "research_stale", "valuation_not_applicable", "valuation_not_meaningful", "non_positive_value", "major_risk_unresolved", "not_reviewed", "review_rejected", "no_listing", "no_price", "price_stale", "fx_missing", "fx_stale", "currency_missing", "mos_unavailable", "below_threshold", "change_route_b_group", "b_existing_value_not_below_price", "b_route_incomplete", "unclassified_route"]


def parse_as_of(value: str | datetime | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc).replace(microsecond=0)
    if isinstance(value, datetime):
        dt = value
        return (dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt).astimezone(timezone.utc)
    text = str(value).strip()
    if len(text) == 10:
        d = parse_date(text)
        return datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=timezone.utc)
    return parse_dt(text)


def _days_between(later: datetime, earlier: datetime) -> int:
    return (later.date() - earlier.date()).days


def _r(value: float | None, ndigits: int = 4) -> float | None:
    if value is None or not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(float(value)):
        return None
    out = round(float(value), ndigits)
    return 0.0 if out == 0 else out


def _short_hash(*parts: Any) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:10]


class Publisher:
    def __init__(self, repo: Repo, as_of: datetime):
        self.repo = repo
        self.as_of = as_of
        self.cfg = repo.config
        self.threshold = float((self.cfg.get("a_group") or {}).get("min_margin_of_safety", 0.30))
        self.max_price_age = int((self.cfg.get("freshness") or {}).get("max_price_age_days", 7))
        self.max_fx_age = int((self.cfg.get("freshness") or {}).get("max_fx_age_days", 7))
        self.max_research_age = int((self.cfg.get("freshness") or {}).get("max_research_age_days", 400))
        self.issues = Validator(repo).run()
        self.bad_research: set[str] = set()
        self.bad_reviews: set[str] = set()
        self.bad_adjudications: set[str] = set()
        self.blocked_companies: dict[str, str] = {}
        mode = self.cfg.get("data_mode")
        for cid, comp in repo.companies.items():
            secs = repo.securities_for(cid)
            looks_demo = comp.get("data_status") == "demo" or "demo" in (comp.get("tags") or []) or any(s.get("market") == "DEMO" for s in secs)
            looks_real = comp.get("data_status") == "real" and not ("demo" in (comp.get("tags") or []) or any(s.get("market") == "DEMO" for s in secs))
            if mode == "real" and looks_demo:
                self.blocked_companies[cid] = "演示/虚构公司不得进入真实榜单"
            elif mode == "demo" and not looks_demo:
                self.blocked_companies[cid] = "真实公司不得混入演示根目录"
        self._collect_bad()
        self._prepare_quotes()
        self._prepare_fx()
        self._prepare_research()

    # ------------------------------------------------------------------ setup
    def _collect_bad(self) -> None:
        for issue in self.issues:
            if issue.severity != "error":
                continue
            p = issue.path.split("#")[0]
            parts = Path(p).parts
            if not parts or parts[0] != "research":
                continue
            if len(parts) >= 4 and parts[2] == "reviews":
                self.bad_reviews.add(parts[3].removesuffix(".json"))
            elif len(parts) >= 4 and parts[2] == "adjudications":
                self.bad_adjudications.add(parts[3].removesuffix(".json"))
            elif len(parts) >= 3:
                self.bad_research.add(parts[2].removesuffix(".json"))

    def _prepare_quotes(self) -> None:
        self.latest_quotes: dict[str, dict] = {}
        snaps = sorted(self.repo.price_snapshots, key=lambda s: (str(s.get("as_of")), str(s.get("snapshot_id"))))
        for snap in snaps:
            sadt = try_parse_dt(snap.get("as_of"))
            if sadt is None or sadt > self.as_of:
                continue
            for q in snap.get("quotes", []) or []:
                qdt = try_parse_dt(q.get("as_of"))
                if qdt is None or qdt > self.as_of:
                    continue
                sid = q.get("security_id")
                existing = self.latest_quotes.get(sid)
                key = (qdt, sadt, str(snap.get("snapshot_id")))
                if existing is None or key > existing["_key"]:
                    self.latest_quotes[sid] = {**q, "snapshot_id": snap.get("snapshot_id"), "snapshot_source": snap.get("source"), "license": snap.get("license"), "_key": key, "_dt": qdt}

    def _prepare_fx(self) -> None:
        self.fx: dict | None = None
        best = None
        for snap in sorted(self.repo.fx_snapshots, key=lambda s: (str(s.get("as_of")), str(s.get("snapshot_id")))):
            dt = try_parse_dt(snap.get("as_of"))
            if dt is None or dt > self.as_of:
                continue
            key = (dt, str(snap.get("snapshot_id")))
            if best is None or key > best[0]:
                best = (key, snap, dt)
        if best:
            self.fx = {"snapshot": best[1], "as_of": best[2]}
        self._fx_cache: dict[tuple, dict] = {}

    def _prepare_research(self) -> None:
        self.valid_research: dict[str, dict] = {}
        self.research_company: dict[str, str] = {}
        self.research_eval: dict[str, dict] = {}
        for cid, recs in self.repo.research.items():
            company = self.repo.companies.get(cid)
            for rec in recs:
                rid = rec.get("research_id")
                if rid in self.bad_research or rid is None:
                    continue
                created = try_parse_dt(rec.get("created_at"))
                if created is None or created > self.as_of:
                    continue
                clean = {k: v for k, v in rec.items() if not k.startswith("_")}
                try:
                    val = compute_valuation(clean.get("model"), company.get("industry_class") if company else None)
                    scenarios = {}
                    for name, smodel in (clean.get("scenarios") or {}).items():
                        scenarios[name] = compute_valuation(smodel, company.get("industry_class") if company else None)
                except Exception:  # invalid math is already reported by validator
                    self.bad_research.add(rid)
                    continue
                self.valid_research[rid] = clean
                self.research_company[rid] = cid
                self.research_eval[rid] = {"record": clean, "valuation": val, "scenarios": scenarios}
        self.valid_reviews: dict[str, dict] = {}
        self.reviews_by_target: dict[str, list[dict]] = defaultdict(list)
        for cid, revs in self.repo.reviews.items():
            for rev in revs:
                rid = rev.get("review_id")
                if rid in self.bad_reviews or rid is None:
                    continue
                created = try_parse_dt(rev.get("created_at"))
                if created is None or created > self.as_of:
                    continue
                clean = {k: v for k, v in rev.items() if not k.startswith("_")}
                target = clean.get("research_id")
                if target not in self.valid_research:
                    continue
                self.valid_reviews[rid] = clean
                self.reviews_by_target[target].append(clean)
        for lst in self.reviews_by_target.values():
            lst.sort(key=lambda r: (str(r.get("created_at")), str(r.get("review_id"))))
        self.valid_adjs: dict[str, dict] = {}
        self.adjs_by_company: dict[str, list[dict]] = defaultdict(list)
        for cid, adjs in self.repo.adjudications.items():
            for adj in adjs:
                aid = adj.get("adjudication_id")
                if aid in self.bad_adjudications or aid is None:
                    continue
                created = try_parse_dt(adj.get("created_at"))
                if created is None or created > self.as_of:
                    continue
                clean = {k: v for k, v in adj.items() if not k.startswith("_")}
                if clean.get("adopted_research_id") not in self.valid_research or clean.get("objection_research_id") not in self.valid_research:
                    continue
                self.valid_adjs[aid] = clean
                self.adjs_by_company[cid].append(clean)
        for lst in self.adjs_by_company.values():
            lst.sort(key=lambda a: (str(a.get("created_at")), str(a.get("adjudication_id"))))

    # ----------------------------------------------------------- fundamentals
    def effective_filings(self, company_id: str) -> list[dict]:
        """Filings whose original publication and each applied correction are <= as_of."""
        out = []
        for f in self.repo.filings.get(company_id, []):
            pub = try_parse_dt(f.get("published_at"))
            if pub is None or pub > self.as_of:
                continue
            values = dict(f.get("values") or {})
            updates = [{"published_at": f.get("published_at"), "kind": "original", "filing_id": f.get("filing_id")}]
            applied = []
            for corr in f.get("corrections") or []:
                cdt = try_parse_dt(corr.get("published_at"))
                if cdt is None or cdt > self.as_of:
                    continue
                for k, v in (corr.get("fields") or {}).items():
                    values[k] = v
                applied.append(corr.get("published_at"))
                updates.append({"published_at": corr.get("published_at"), "kind": "correction", "filing_id": f.get("filing_id"), "reason": corr.get("reason")})
            out.append({"filing": f, "values": values, "published_at": f.get("published_at"), "applied_corrections": applied, "updates": updates, "effective_published_at": max([u["published_at"] for u in updates], key=lambda x: parse_dt(x))})
        out.sort(key=lambda x: (str(x["filing"].get("period_end")), str(x["published_at"]), str(x["filing"].get("filing_id"))))
        return out

    def latest_filing_update_after(self, company_id: str, data_cutoff: str) -> dict | None:
        try:
            cut_end = datetime(parse_date(data_cutoff).year, parse_date(data_cutoff).month, parse_date(data_cutoff).day, 23, 59, 59, tzinfo=timezone.utc)
        except Exception:
            return None
        candidates = []
        for eff in self.effective_filings(company_id):
            for upd in eff["updates"]:
                udt = try_parse_dt(upd["published_at"])
                if udt and udt > cut_end:
                    candidates.append({**upd, "published_at": iso(udt), "_dt": udt, "period": eff["filing"].get("period")})
        if not candidates:
            return None
        candidates.sort(key=lambda u: (u["_dt"], str(u["filing_id"])))
        last = candidates[-1]
        return {k: v for k, v in last.items() if not k.startswith("_")}

    def annual_series(self, company_id: str, limit: int = 4) -> list[dict]:
        by_period: dict[str, dict] = {}
        for eff in self.effective_filings(company_id):
            f = eff["filing"]
            if f.get("period_type") != "annual" or f.get("basis") != "consolidated":
                continue
            key = str(f.get("period"))
            prev = by_period.get(key)
            if prev is None or str(eff["effective_published_at"]) > str(prev["effective_published_at"]):
                by_period[key] = eff
        rows = sorted(by_period.values(), key=lambda e: (str(e["filing"].get("period_end")), str(e["filing"].get("period"))))
        rows = rows[-limit:]
        out = []
        for eff in rows:
            f = eff["filing"]
            v = eff["values"]
            out.append(
                {
                    "filing_id": f.get("filing_id"),
                    "period": f.get("period"),
                    "period_end": f.get("period_end"),
                    "published_at": eff["effective_published_at"],
                    "currency": f.get("currency"),
                    "unit": f.get("unit"),
                    "period_type": f.get("period_type"),
                    "basis": f.get("basis"),
                    "revenue": _r(v.get("revenue"), 4),
                    "net_income": _r(v.get("net_income"), 4),
                    "operating_cash_flow": _r(v.get("operating_cash_flow"), 4),
                    "capex": _r(v.get("capex"), 4),
                    "invested_capital": _r(v.get("invested_capital"), 4),
                    "operating_income": _r(v.get("operating_income"), 4),
                    "tax_rate": v.get("tax_rate"),
                    "receivables": _r(v.get("receivables"), 4),
                    "inventory": _r(v.get("inventory"), 4),
                    "payables": _r(v.get("payables"), 4),
                    "diluted_shares": _r(v.get("diluted_shares"), 4),
                }
            )
        return out

    # ---------------------------------------------------------------- fx math
    def _fx_lookup(self, currency: str) -> dict:
        if currency == "CNY":
            return {"rate_to_cny": 1.0, "freshness": "not_needed", "fx_date": None, "reason": None}
        if currency is None:
            return {"rate_to_cny": None, "freshness": "missing", "fx_date": None, "reason": "currency_missing"}
        key = (currency,)
        if key in self._fx_cache:
            return self._fx_cache[key]
        if self.fx is None:
            res = {"rate_to_cny": None, "freshness": "missing", "fx_date": None, "reason": "fx_missing"}
        else:
            snap = self.fx["snapshot"]
            rate = (snap.get("rates_to_cny") or {}).get(currency)
            age = _days_between(self.as_of, self.fx["as_of"])
            if rate is None:
                res = {"rate_to_cny": None, "freshness": "missing", "fx_date": snap.get("as_of"), "reason": "fx_missing"}
            elif age > self.max_fx_age or age < 0:
                res = {"rate_to_cny": float(rate), "freshness": "stale", "fx_date": snap.get("as_of"), "reason": "fx_stale"}
            else:
                res = {"rate_to_cny": float(rate), "freshness": "fresh", "fx_date": snap.get("as_of"), "reason": None}
        self._fx_cache[key] = res
        return res

    def convert(self, value: float | None, from_ccy: str | None, to_ccy: str | None) -> dict:
        out = {"value": None, "rate": None, "freshness": "missing", "fx_date": None, "reason": None}
        if value is None:
            out["reason"] = "VALUE_MISSING"
            return out
        if not from_ccy or not to_ccy:
            out["reason"] = "currency_missing"
            return out
        if from_ccy == to_ccy:
            out.update({"value": float(value), "rate": 1.0, "freshness": "not_needed"})
            return out
        f_from = self._fx_lookup(from_ccy)
        f_to = self._fx_lookup(to_ccy)
        if f_from["reason"] == "fx_stale" or f_to["reason"] == "fx_stale":
            out.update({"freshness": "stale", "fx_date": f_from["fx_date"] or f_to["fx_date"], "reason": "fx_stale"})
            return out
        if f_from["rate_to_cny"] is None or f_to["rate_to_cny"] is None:
            out.update({"freshness": "missing", "reason": "fx_missing"})
            return out
        out.update(
            {
                "value": float(value) * f_from["rate_to_cny"] / f_to["rate_to_cny"],
                "rate": f_from["rate_to_cny"] / f_to["rate_to_cny"],
                "freshness": "fresh",
                "fx_date": f_from["fx_date"] or f_to["fx_date"],
            }
        )
        return out

    # ----------------------------------------------------------- listing view
    def _security_quote_view(self, sec: dict, value_ccy: str | None, value: float | None, price_kind: str = "conservative") -> dict:
        sid = sec.get("security_id")
        quote = self.latest_quotes.get(sid)
        row: dict[str, Any] = {
            "security_id": sid,
            "company_id": sec.get("company_id"),
            "code": sec.get("code"),
            "name": sec.get("name"),
            "market": sec.get("market"),
            "currency": sec.get("currency"),
            "is_primary": bool(sec.get("is_primary")),
            "share_ratio": sec.get("share_ratio", 1),
            "stock_connect": sec.get("stock_connect"),
            "stock_connect_effective_date": sec.get("stock_connect_effective_date"),
            "price": None,
            "price_date": None,
            "price_freshness": "missing",
            "price_source": None,
            "price_license": None,
            "conservative_value": None,
            "margin_of_safety": None,
            "fx_rate_to_cny": None,
            "fx_date": None,
            "fx_freshness": "missing",
            "reasons": [],
        }
        reasons: list[str] = row["reasons"]
        if quote is None:
            reasons.append("no_price")
        else:
            qdt = quote["_dt"]
            age = _days_between(self.as_of, qdt)
            row["price"] = _r(quote.get("price"), 4)
            row["price_date"] = iso(qdt)
            row["price_source"] = quote.get("snapshot_source")
            row["price_license"] = quote.get("license")
            if age > self.max_price_age or age < 0:
                row["price_freshness"] = "stale"
                reasons.append("price_stale")
            else:
                row["price_freshness"] = "fresh"
        fx = self._fx_lookup(sec.get("currency"))
        row["fx_rate_to_cny"] = _r(fx["rate_to_cny"], 6) if fx["rate_to_cny"] is not None else None
        row["fx_date"] = fx["fx_date"]
        row["fx_freshness"] = fx["freshness"]
        if sec.get("currency") != "CNY":
            if fx["reason"]:
                reasons.append(fx["reason"])
        share_ratio = float(sec.get("share_ratio", 1) or 1)
        converted = self.convert(None if value is None else value * share_ratio, value_ccy, sec.get("currency"))
        row["conservative_value"] = _r(converted["value"], 4)
        # FX reasons from convert (e.g. value currency missing / cross-rate needed)
        conv_reason = converted["reason"]
        if conv_reason and conv_reason not in ("VALUE_MISSING",) and conv_reason not in reasons:
            reasons.append(conv_reason)
        if row["price"] is not None and row["conservative_value"] is not None:
            mos = margin_of_safety(row["price"], row["conservative_value"])
            if mos["margin_of_safety"] is not None:
                row["margin_of_safety"] = _r(mos["margin_of_safety"], 6)
            elif mos["reason"] == "NON_POSITIVE_CONSERVATIVE_VALUE":
                if "non_positive_value" not in reasons:
                    reasons.append("non_positive_value")
        elif row["price"] is None:
            pass
        if row["conservative_value"] is not None and row["conservative_value"] <= 0 and "non_positive_value" not in reasons:
            reasons.append("non_positive_value")
        # Deduplicate while preserving order
        row["reasons"] = list(dict.fromkeys(reasons))
        return row

    # -------------------------------------------------------------- research view
    def _comparable_value(self, val: dict | None, currency: str | None) -> float | None:
        if not isinstance(val, dict) or val.get("status") != "OK" or not val.get("applicable"):
            return None
        if currency is None or val.get("currency") != currency:
            return None
        v = val.get("value_per_share")
        if v is None or not isinstance(v, (int, float)) or v <= 0:
            return None
        return float(v)

    def _build_view(self, cid: str, rec: dict, verified: bool, review_status: str, min_sources: list[dict]) -> dict:
        rid = rec["research_id"]
        ev = self.research_eval[rid]
        val = ev["valuation"]
        value_ccy = val.get("currency") if isinstance(val, dict) else None
        quality: list[str] = []
        extra_notes: list[str] = []

        if not verified:
            if review_status == "rejected":
                quality.append("review_rejected")
            else:
                quality.append("not_reviewed")

        valuation_status = val.get("status")
        if valuation_status == "VALUATION_NOT_APPLICABLE":
            quality.append("valuation_not_applicable")
        elif not val.get("applicable"):
            quality.append("valuation_not_meaningful")

        basis_raw = val.get("value_per_share") if val.get("applicable") else None
        independent: list[dict] = []
        if basis_raw is not None and isinstance(basis_raw, (int, float)):
            independent.append({"source": "basis", "id": rid, "value": _r(basis_raw, 4), "currency": value_ccy, "comparable": True, "reason": None})
        else:
            independent.append({"source": "basis", "id": rid, "value": _r(basis_raw, 4) if isinstance(basis_raw, (int, float)) else None, "currency": value_ccy, "comparable": False, "reason": val.get("non_applicable_reason") or "non_positive"})

        positive_values: list[float] = []
        basis_ok = basis_raw is not None and isinstance(basis_raw, (int, float)) and basis_raw > 0 and val.get("applicable") and val.get("status") == "OK"
        if basis_ok:
            positive_values.append(float(basis_raw))
        for src in min_sources:
            rval = src.get("valuation")
            comp = self._comparable_value(rval, value_ccy)
            # The lower-of rule only applies when the basis valuation itself is valid;
            # a reviewer's number can never rescue a non-meaningful author model.
            usable = comp if basis_ok else None
            entry = {"source": src.get("source"), "id": src.get("id"), "value": _r(rval.get("value_per_share"), 4) if isinstance(rval, dict) else None, "currency": rval.get("currency") if isinstance(rval, dict) else None, "comparable": comp is not None, "reason": None if usable is not None else ("basis_not_meaningful" if not basis_ok else "not_comparable_or_not_applicable")}
            independent.append(entry)
            if usable is not None:
                positive_values.append(float(rval["value_per_share"]))
        conservative = min(positive_values) if positive_values else None
        if conservative is None and basis_raw is not None and basis_raw <= 0:
            if "non_positive_value" not in quality:
                quality.append("non_positive_value")

        # Scenario base / stress (reporting currency)
        scenario_values: dict[str, Any] = {}
        for sname, sval in (ev.get("scenarios") or {}).items():
            if sval.get("status") == "OK" and sval.get("applicable") and sval.get("currency") == value_ccy:
                scenario_values[sname] = sval.get("value_per_share")
            else:
                scenario_values[sname] = None
        base_value = scenario_values.get("base")
        stress_value = scenario_values.get("stress")

        # Stale check against basis data_cutoff
        stale_detail = self.latest_filing_update_after(cid, str(rec.get("data_cutoff")))
        if stale_detail:
            quality.append("stale_new_filing")
        created = try_parse_dt(rec.get("created_at"))
        age_days = _days_between(self.as_of, created) if created else None
        research_age_reason = None
        if age_days is not None and age_days > self.max_research_age:
            quality.append("research_stale")
            research_age_reason = f"研究创建已 {age_days} 天，超过 {self.max_research_age} 天"

        for risk in rec.get("risk_flags") or []:
            if risk.get("severity") == "major" and not risk.get("resolved"):
                if "major_risk_unresolved" not in quality:
                    quality.append("major_risk_unresolved")

        securities = self.repo.securities_for(cid)
        if not securities:
            quality.append("no_listing")
        listings = [self._security_quote_view(sec, value_ccy, conservative) for sec in securities]
        primary = next((x for x in listings if x["is_primary"]), listings[0] if listings else None)
        if primary is None:
            if "no_listing" not in quality:
                quality.append("no_listing")
        else:
            for rsn in primary["reasons"]:
                if rsn not in quality:
                    quality.append(rsn)
        # base / stress conversion for listings
        for row in listings:
            sec = self.repo.securities.get(row["security_id"])
            share_ratio = float(sec.get("share_ratio", 1) or 1)
            for key, sval in (("base_value", base_value), ("stress_value", stress_value)):
                conv = self.convert(None if sval is None else float(sval) * share_ratio, value_ccy, row["currency"])
                row[key] = _r(conv["value"], 4) if conv["reason"] is None else None
        quality = list(dict.fromkeys(quality))
        return {
            "research_id": rid,
            "valuation_status": valuation_status,
            "valuation": val,
            "value_currency": value_ccy,
            "conservative_value": _r(conservative, 4),
            "base_value": _r(base_value, 4),
            "stress_value": _r(stress_value, 4),
            "independent_values": independent,
            "min_rule": "独立复核/裁决复算与被复核研究的保守每股价值同币种、同普通股口径且有效时，取较低值；不可比或非正的不参与取低，也不做平均。",
            "scenario_values": scenario_values,
            "quality_reasons": quality,
            "listings": listings,
            "primary": primary,
            "stale_detail": stale_detail,
            "research_age_days": age_days,
            "research_age_reason": research_age_reason,
            "verified": verified,
            "review_status": review_status,
        }

    def _route_reasons_a(self, view: dict, rec: dict) -> list[str]:
        reasons = list(view["quality_reasons"])
        route = rec.get("investment_route")
        if route == "CHANGE":
            if "change_route_b_group" not in reasons:
                reasons.append("change_route_b_group")
        elif route == "UNCLASSIFIED":
            if "unclassified_route" not in reasons:
                reasons.append("unclassified_route")
        else:  # VALUE
            primary = view["primary"]
            if primary is None or primary.get("margin_of_safety") is None:
                if "mos_unavailable" not in reasons:
                    reasons.append("mos_unavailable")
            elif primary["margin_of_safety"] < self.threshold:
                reasons.append("below_threshold")
        return list(dict.fromkeys(reasons))

    def _route_reasons_b(self, view: dict, rec: dict) -> list[str]:
        reasons = list(view["quality_reasons"])
        if rec.get("investment_route") != "CHANGE":
            return reasons
        b_route = rec.get("b_route")
        if not isinstance(b_route, dict) or not all(b_route.get(k) for k in ("market_implied_improvement", "incremental_investment", "deadline", "failure_scenario", "verification_conditions")):
            reasons.append("b_route_incomplete")
        primary = view["primary"]
        if primary is not None and primary.get("price") is not None and primary.get("conservative_value") is not None:
            # B hypothesis: existing business value is below the current price.
            if float(primary["conservative_value"]) >= float(primary["price"]):
                reasons.append("b_existing_value_not_below_price")
        elif primary is None or primary.get("price") is None or primary.get("conservative_value") is None:
            if "mos_unavailable" not in reasons and "no_price" not in reasons and "non_positive_value" not in reasons and "fx_missing" not in reasons and "fx_stale" not in reasons:
                reasons.append("mos_unavailable")
        return list(dict.fromkeys(reasons))

    def _verified_review_info(self, rid: str) -> tuple[bool, str, dict | None]:
        revs = self.reviews_by_target.get(rid, [])
        endorse = [r for r in revs if r.get("verdict") == "endorse"]
        if endorse:
            return True, "endorsed", endorse[-1]
        reject = [r for r in revs if r.get("verdict") == "reject"]
        if reject:
            return False, "rejected", reject[-1]
        return False, "none", None

    def _min_sources_for(self, basis_rid: str, adopted_adj: dict | None) -> list[dict]:
        sources = []
        for rev in self.reviews_by_target.get(basis_rid, []):
            if rev.get("verdict") == "endorse" and isinstance(rev.get("recomputation_valuation"), dict):
                sources.append({"source": "review", "id": rev.get("review_id"), "valuation": rev.get("recomputation_valuation")})
        if adopted_adj and adopted_adj.get("adopted_research_id") == basis_rid and isinstance(adopted_adj.get("recomputation_valuation"), dict):
            sources.append({"source": "adjudication", "id": adopted_adj.get("adjudication_id"), "valuation": adopted_adj.get("recomputation_valuation")})
        return sources

    # -------------------------------------------------------------- company
    def analyze_company(self, cid: str) -> dict:
        company = self.repo.companies[cid]
        recs = [r for r in self.repo.research_for(cid) if r.get("research_id") in self.valid_research]
        rec_by_id = {r["research_id"]: r for r in recs}
        adjs = self.adjs_by_company.get(cid, [])

        # standing basis: latest valuation/update, overridden by a later adjudication's adopted research
        standing = None
        valuation_updates = [r for r in recs if r.get("kind") in ("valuation", "update")]
        if valuation_updates:
            standing = sorted(valuation_updates, key=lambda r: (str(r.get("created_at")), r["research_id"]))[-1]
        adopted_adj = None
        if adjs:
            latest_adj = adjs[-1]
            adopted_rec = rec_by_id.get(latest_adj.get("adopted_research_id"))
            if adopted_rec is not None and (standing is None or str(latest_adj.get("created_at")) >= str(standing.get("created_at"))):
                standing = adopted_rec
                adopted_adj = latest_adj

        coverage = "uncovered" if not recs else "draft"
        review_status = "none"
        verified = False
        view = None
        open_disputes: list[dict] = []
        non_material_disputes: list[dict] = []
        pending_disagreements: list[dict] = []
        disputed = False
        pre_a_reasons: list[str] = []
        a_reasons: list[str] = ["no_research"]
        b_reasons: list[str] = ["no_research"]
        a_eligible = False
        b_eligible = False

        # baseline view even without verified review
        if standing is not None:
            verified, review_status, _last = self._verified_review_info(standing["research_id"])
            if adopted_adj is not None:
                verified = True
                review_status = "endorsed"
                coverage = "adjudicated"
            elif verified:
                coverage = "reviewed"
            else:
                coverage = "draft"
            view = self._build_view(cid, standing, verified, review_status, self._min_sources_for(standing["research_id"], adopted_adj))
            pre_a_reasons = self._route_reasons_a(view, standing)
            # open, independently endorsed rebuttals against the standing research
            for r in recs:
                if r.get("kind") != "rebuttal" or r.get("target_research_id") != standing["research_id"]:
                    continue
                r_created = str(r.get("created_at"))
                resolved_by = next(
                    (a for a in adjs if a.get("objection_research_id") == r["research_id"] and str(a.get("created_at")) >= r_created),
                    None,
                )
                r_verified, r_review_status, r_review = self._verified_review_info(r["research_id"])
                if not r_verified:
                    pending_disagreements.append({"research_id": r["research_id"], "author": r.get("author"), "created_at": r.get("created_at"), "status": "pending_review", "review_status": r_review_status})
                    continue
                if resolved_by is not None:
                    continue
                rview = self._build_view(cid, r, True, "endorsed", self._min_sources_for(r["research_id"], None))
                r_reasons = self._route_reasons_a(rview, r)
                r_eligible = len(r_reasons) == 0
                basis_eligible = len(pre_a_reasons) == 0
                value_basis = view["primary"].get("margin_of_safety") if view["primary"] else None
                value_rebut = rview["primary"].get("margin_of_safety") if rview["primary"] else None
                material = r_eligible != basis_eligible
                info = {
                    "research_id": r["research_id"],
                    "author": r.get("author"),
                    "organization": r.get("organization"),
                    "created_at": r.get("created_at"),
                    "review_id": r_review.get("review_id") if r_review else None,
                    "reviewer": r_review.get("reviewer") if r_review else None,
                    "review_created_at": r_review.get("created_at") if r_review else None,
                    "target_research_id": r.get("target_research_id"),
                    "rebuttal_conservative_value": rview["conservative_value"],
                    "rebuttal_currency": rview["value_currency"],
                    "rebuttal_margin_of_safety": rview["primary"].get("margin_of_safety") if rview["primary"] else None,
                    "rebuttal_eligible_a": r_eligible,
                    "basis_eligible_a": basis_eligible,
                    "material": material,
                    "materiality_reason": (
                        "采用反驳假设后 A 组入选资格发生变化，必须先裁决；不得取平均值或投票。"
                        if material
                        else "反驳成立与否不改变 A 组入选资格（仍显示分歧，不暂停主榜）。"
                    ),
                    "rebuttal_reasons": r_reasons,
                    "thesis": r.get("thesis"),
                    "strongest_counter_evidence": r.get("strongest_counter_evidence"),
                    "open_questions": r.get("open_questions") or [],
                }
                if material:
                    open_disputes.append(info)
                else:
                    non_material_disputes.append(info)
            disputed = bool(open_disputes)
            a_reasons = list(pre_a_reasons)
            if disputed:
                a_reasons = ["disputed"] + [x for x in a_reasons if x != "disputed"]
            a_eligible = standing.get("investment_route") == "VALUE" and len(a_reasons) == 0
            if standing.get("investment_route") == "CHANGE":
                b_reasons = self._route_reasons_b(view, standing)
                if disputed:
                    b_reasons = ["disputed"] + b_reasons
                b_reasons = list(dict.fromkeys(b_reasons))
                b_eligible = len(b_reasons) == 0
            elif standing.get("investment_route") == "UNCLASSIFIED":
                b_reasons = ["unclassified_route"]
            else:
                b_reasons = ["change_route_b_group"]

        # ---------------- trend & financial data
        series = self.annual_series(cid)
        trend_result = operating_metrics({"years": series}) if len(series) >= 1 else {"trend": "INSUFFICIENT_DATA", "trend_reason": "暂无年度财务数据", "latest": None}
        if len(series) == 1:
            # operating_metrics needs two years and already explains insufficient data; call it for consistent output
            trend_result = operating_metrics({"years": series})
        trend = trend_result.get("trend", "INSUFFICIENT_DATA")

        # ---------------- status & primary exclusion reason
        if standing is None:
            status = "uncovered"
            exclusion_code = "no_research"
        elif disputed:
            status = "disputed"
            exclusion_code = "disputed"
        elif view["valuation_status"] == "VALUATION_NOT_APPLICABLE":
            status = "valuation_not_applicable"
            exclusion_code = "valuation_not_applicable"
        elif a_eligible:
            status = "eligible_a"
            exclusion_code = None
        elif b_eligible:
            status = "eligible_b"
            exclusion_code = None
        elif not verified:
            status = "draft"
            exclusion_code = "review_rejected" if review_status == "rejected" else "not_reviewed"
        elif any(x in pre_a_reasons for x in ("stale_new_filing", "research_stale")):
            status = "stale"
            exclusion_code = "stale_new_filing" if "stale_new_filing" in pre_a_reasons else "research_stale"
        elif standing.get("investment_route") == "CHANGE":
            status = "not_eligible"
            exclusion_code = next((x for x in b_reasons if x in REASON_TEXT), "not_eligible")
        elif standing.get("investment_route") == "UNCLASSIFIED":
            status = "unclassified"
            exclusion_code = "unclassified_route"
        else:
            status = "not_eligible"
            exclusion_code = next((x for x in A_PRIORITY if x in pre_a_reasons and x in REASON_TEXT), pre_a_reasons[0] if pre_a_reasons else None)

        # primary reason for display (prioritise A reasons; B route shows its own reasons)
        if standing is not None and standing.get("investment_route") == "CHANGE":
            primary_reasons = b_reasons
        else:
            primary_reasons = a_reasons
        if exclusion_code is None:
            exclusion_text = None
        else:
            if standing is not None and standing.get("investment_route") == "CHANGE" and status == "not_eligible":
                # choose the most informative B reason
                code = next((x for x in b_reasons if x not in ("not_reviewed",) and x in REASON_TEXT), exclusion_code) or exclusion_code
            else:
                code = exclusion_code
            exclusion_text = REASON_TEXT.get(code, "不符合入选条件")
            if code == "below_threshold" and view and view["primary"]:
                mos = view["primary"].get("margin_of_safety")
                if mos is not None:
                    exclusion_text += f"（{mos * 100:.2f}% < {self.threshold * 100:.0f}%）"

        # ---------------- reverse valuation
        reverse = None
        if standing is not None and view and view["primary"] and view["primary"].get("price") is not None and view["valuation_status"] == "OK" and isinstance(standing.get("model"), dict):
            # convert listing price back to reporting currency by multiplying by rate_to_cny
            rate = self._fx_lookup(view["primary"]["currency"])["rate_to_cny"]
            if rate is not None:
                target_reporting = float(view["primary"]["price"]) * float(rate) / (float(self.repo.securities[view["primary"]["security_id"]].get("share_ratio", 1) or 1))
                reverse = reverse_valuation(standing.get("model"), target_reporting, company.get("industry_class"))
                reverse["price_used"] = _r(target_reporting, 4)
                reverse["price_currency"] = view["value_currency"]

        latest_fin = series[-1] if series else None
        gaps = []
        if standing is None:
            gaps.extend(["暂无研究覆盖：需要先完成公开披露阅读与生意理解，再谈估值。", "需补充最近年度报告、交易所问询与官方行业统计的可追溯事实。"])
            if latest_fin is None:
                gaps.append("尚无标准化财务快照；请先导入法定披露数据。")
        if view and view.get("stale_detail"):
            gaps.append(f"新披露 {view['stale_detail']['filing_id']} 于 {view['stale_detail']['published_at']} 公开，超过数据截止日，需要复核假设。")
        if view and view["primary"] and view["primary"]["price_freshness"] != "fresh":
            gaps.append("缺少新鲜报价，无法计算折价；报价只影响折价，不改写经营假设。")
        if view and "fx_missing" in view["quality_reasons"]:
            gaps.append("缺少必要汇率，无法在同一币种下比较价格与价值。")

        # ---------------- alerts
        alerts: list[dict] = []
        base_meta = {"company_id": cid, "company_name": company.get("name"), "short_name": company.get("short_name")}
        if disputed:
            for d in open_disputes:
                alerts.append({
                    **base_meta,
                    "alert_id": "alert_" + _short_hash(cid, "dispute", d["research_id"]),
                    "type": "unresolved_dispute",
                    "severity": "high",
                    "date": d["review_created_at"] or d["created_at"],
                    "title": f"{company.get('short_name') or company.get('name')}：反方证据经复核，争议实质影响入选",
                    "old_judgment": f"当前基准（{standing.get('author')}）：保守每股价值 {view['conservative_value']} {view['value_currency']}",
                    "new_fact": f"{d['author']} 提交 {d['research_id']}，复算保守价值 {d['rebuttal_conservative_value']} {d['rebuttal_currency']}；独立复核 {d['review_id']} 认可；采用该假设后 A 组资格改变。",
                    "link": f"/company/{cid}/",
                    "detail_ref": d["research_id"],
                })
        if view and view.get("stale_detail"):
            sd = view["stale_detail"]
            alerts.append({
                **base_meta,
                "alert_id": "alert_" + _short_hash(cid, "stale", sd["filing_id"], sd["published_at"]),
                "type": "new_financial_report",
                "severity": "high",
                "date": sd["published_at"],
                "title": f"{company.get('short_name') or company.get('name')}：新披露到达，旧研究待复核",
                "old_judgment": f"旧研究数据截止 {standing.get('data_cutoff') if standing else '—'}，保守价值 {view['conservative_value']} {view['value_currency']}（假设未变）",
                "new_fact": f"{'更正' if sd['kind'] == 'correction' else '新财报'} {sd['filing_id']} 于 {sd['published_at'][:10]} 公开（报告期 {sd.get('period')}）。旧研究不自动改写，标记过期待复核。",
                "link": f"/company/{cid}/",
                "detail_ref": sd["filing_id"],
            })
        if adopted_adj is not None and view and standing is not None:
            rej = adopted_adj.get("rejected_assumptions") or []
            old_bits = []
            for item in rej:
                rid = item.get("research_id")
                old_val = self.research_eval.get(rid, {}).get("valuation", {}).get("value_per_share")
                old_bits.append(f"{rid}（{old_val} {self.research_eval.get(rid, {}).get('valuation', {}).get('currency')}）")
            alerts.append({
                **base_meta,
                "alert_id": "alert_" + _short_hash(cid, "adjudication", adopted_adj.get("adjudication_id")),
                "type": "evidence_change",
                "severity": "medium",
                "date": adopted_adj.get("created_at"),
                "title": f"{company.get('short_name') or company.get('name')}：新证据经独立裁决，采纳一套假设并重新计算",
                "old_judgment": "争议假设：" + "；".join(old_bits),
                "new_fact": f"裁决 {adopted_adj.get('adjudication_id')} 采纳 {adopted_adj.get('adopted_research_id')}：{adopted_adj.get('adopted_assumption')}；重算保守价值 {view['conservative_value']} {view['value_currency']}。",
                "link": f"/company/{cid}/",
                "detail_ref": adopted_adj.get("adjudication_id"),
            })
        if trend == "DETERIORATING":
            latest_metrics = trend_result.get("latest") or {}
            prior_metrics = trend_result.get("prior") or {}
            alerts.append({
                **base_meta,
                "alert_id": "alert_" + _short_hash(cid, "trend", latest_fin.get("filing_id") if latest_fin else ""),
                "type": "operating_deterioration",
                "severity": "medium",
                "date": latest_fin.get("published_at") if latest_fin else None,
                "title": f"{company.get('short_name') or company.get('name')}：经营趋势规则判定为恶化",
                "old_judgment": f"上一年度现金转化率 {prior_metrics.get('cash_conversion')}；规则：{trend_result.get('rule')}",
                "new_fact": f"最新年度现金转化率 {latest_metrics.get('cash_conversion')}，增量 ROIC {latest_metrics.get('incremental_roic')}，股份稀释 {latest_metrics.get('share_dilution_pct')}。{trend_result.get('trend_reason')}",
                "link": f"/company/{cid}/",
                "detail_ref": latest_fin.get("filing_id") if latest_fin else None,
            })
        if view and standing is not None and view["primary"] and view["primary"]["price_freshness"] == "stale":
            alerts.append({
                **base_meta,
                "alert_id": "alert_" + _short_hash(cid, "price_stale", view["primary"].get("price_date")),
                "type": "data_stale",
                "severity": "medium",
                "date": view["primary"].get("price_date"),
                "title": f"{company.get('short_name') or company.get('name')}：报价过期，折价不可用",
                "old_judgment": f"最近报价 {view['primary'].get('price')} {view['primary'].get('currency')}（{view['primary'].get('price_date')}）",
                "new_fact": f"报价超过 {self.max_price_age} 天有效期；榜单返回空折价并说明原因，不用过期价格制造低估值。",
                "link": f"/company/{cid}/",
                "detail_ref": view["primary"]["security_id"],
            })
        # price-only change alert (never changes operating assumptions)
        if view and standing is not None and view["primary"] and view["primary"]["price_freshness"] == "fresh":
            qdt = try_parse_dt(view["primary"]["price_date"])
            cdt = try_parse_dt(standing.get("created_at"))
            affected = max([x for x in [adopted_adj.get("created_at") if adopted_adj else None] if x] or [standing.get("created_at")], key=lambda x: parse_dt(x))
            if qdt and try_parse_dt(affected) and qdt > try_parse_dt(affected):
                alerts.append({
                    **base_meta,
                    "alert_id": "alert_" + _short_hash(cid, "price_only", view["primary"].get("price_date"), view["primary"].get("price")),
                    "type": "price_update",
                    "severity": "low",
                    "date": view["primary"].get("price_date"),
                    "title": f"{company.get('short_name') or company.get('name')}：仅报价变化，折价随价格更新",
                    "old_judgment": f"经营假设与保守每股价值维持 {view['conservative_value']} {view['value_currency']}（研究版本 {standing.get('research_id')}）",
                    "new_fact": f"最新报价 {view['primary'].get('price')} {view['primary'].get('currency')}（{view['primary'].get('price_date')}），折价 {self._fmt_pct(view['primary'].get('margin_of_safety'))}；未改写现金流假设。",
                    "link": f"/company/{cid}/",
                    "detail_ref": view["primary"]["security_id"],
                })

        # ---------------- evidence & disagreements detail
        basis = standing
        evidence = []
        if basis:
            for fid in basis.get("evidence_fact_ids") or []:
                fact = self.repo.facts.get(fid)
                if not fact:
                    continue
                src = self.repo.sources.get(fact.get("source_id"), {})
                evidence.append({
                    "fact_id": fid,
                    "statement": fact.get("statement"),
                    "value": fact.get("value"),
                    "unit": fact.get("unit"),
                    "period": fact.get("period"),
                    "period_type": fact.get("period_type"),
                    "basis": fact.get("basis"),
                    "published_at": fact.get("published_at"),
                    "locator": fact.get("locator"),
                    "page": fact.get("page"),
                    "quote": fact.get("quote"),
                    "evidence_class": fact.get("evidence_class"),
                    "is_company_statement": fact.get("evidence_class") == "company_statement" or src.get("source_type") == "company_ir_official",
                    "source": {
                        "source_id": src.get("source_id"),
                        "title": src.get("title"),
                        "publisher": src.get("publisher"),
                        "source_type": src.get("source_type"),
                        "source_type_label": SOURCE_TYPE_LABELS.get(src.get("source_type"), src.get("source_type")),
                        "url": src.get("url"),
                        "document_date": src.get("document_date"),
                        "retrieved_at": src.get("retrieved_at"),
                    },
                })
        cited_sources = sorted({e["source"]["source_id"] for e in evidence if e["source"].get("source_id")})

        disagreements = []
        for r in recs:
            if basis and r["research_id"] == basis["research_id"]:
                continue
            if r.get("kind") not in ("rebuttal", "supplement"):
                continue
            ev_r = self.research_eval[r["research_id"]]["valuation"]
            r_verified, r_review_status, r_review = self._verified_review_info(r["research_id"])
            resolved_by = next((a for a in adjs if a.get("objection_research_id") == r["research_id"] or a.get("adopted_research_id") == r["research_id"] or r["research_id"] in (a.get("excluded_research_ids") or [])), None)
            relation = "pending"
            if resolved_by:
                relation = "adopted" if resolved_by.get("adopted_research_id") == r["research_id"] else "excluded"
            disagreements.append({
                "research_id": r["research_id"],
                "kind": r.get("kind"),
                "author": r.get("author"),
                "organization": r.get("organization"),
                "created_at": r.get("created_at"),
                "target_research_id": r.get("target_research_id"),
                "thesis": r.get("thesis"),
                "strongest_counter_evidence": r.get("strongest_counter_evidence"),
                "valuation": {"status": ev_r.get("status"), "currency": ev_r.get("currency"), "value_per_share": ev_r.get("value_per_share"), "equity_value": ev_r.get("equity_value"), "model_type": ev_r.get("model_type"), "applicable": ev_r.get("applicable"), "non_applicable_reason": ev_r.get("non_applicable_reason")},
                "review_id": r_review.get("review_id") if r_review else None,
                "review_status": r_review_status,
                "review_verdict": r_review.get("verdict") if r_review else None,
                "relation": relation,
                "resolved_by": resolved_by.get("adjudication_id") if resolved_by else None,
                "open_questions": r.get("open_questions") or [],
            })
        disagreements.sort(key=lambda d: (str(d.get("created_at")), d["research_id"]))
        adjudications_detail = sorted(adjs, key=lambda a: (str(a.get("created_at")), a.get("adjudication_id")))
        history = []
        for r in sorted(recs, key=lambda x: (str(x.get("created_at")), x["research_id"]), reverse=True):
            ev_r = self.research_eval[r["research_id"]]["valuation"]
            role = "superseded"
            if basis and r["research_id"] == basis["research_id"]:
                role = "basis"
            elif any(r["research_id"] in (a.get("excluded_research_ids") or []) for a in adjs):
                role = "excluded_by_adjudication"
            history.append({
                "research_id": r["research_id"],
                "kind": r.get("kind"),
                "author": r.get("author"),
                "organization": r.get("organization"),
                "created_at": r.get("created_at"),
                "data_cutoff": r.get("data_cutoff"),
                "prior_version": r.get("prior_version"),
                "target_research_id": r.get("target_research_id"),
                "model_type": ev_r.get("model_type"),
                "currency": ev_r.get("currency"),
                "value_per_share": ev_r.get("value_per_share"),
                "status_label": {"basis": "当前采纳基准", "superseded": "历史/未采纳", "excluded_by_adjudication": "裁决排除"}.get(role, role),
                "role": role,
                "blind_status": (r.get("blind") or {}).get("status"),
                "thesis": r.get("thesis"),
            })

        # ---------------- detail JSON
        if view is not None:
            primary = view["primary"]
            listings_out = view["listings"]
        else:
            # Uncovered companies still archive their listings and quote freshness.
            listings_out = [self._security_quote_view(sec, None, None) for sec in self.repo.securities_for(cid)]
            primary = next((x for x in listings_out if x["is_primary"]), listings_out[0] if listings_out else None)
        memo_obj = None
        if basis:
            memo_obj = {
                "research_id": basis["research_id"],
                "author": basis.get("author"),
                "organization": basis.get("organization"),
                "created_at": basis.get("created_at"),
                "data_cutoff": basis.get("data_cutoff"),
                "kind": basis.get("kind"),
                "company_type": basis.get("company_type"),
                "company_type_label": COMPANY_TYPE_LABELS.get(basis.get("company_type"), basis.get("company_type")),
                "company_type_rationale": basis.get("company_type_rationale"),
                "investment_route": basis.get("investment_route"),
                "investment_route_label": ROUTE_LABELS.get(basis.get("investment_route"), basis.get("investment_route")),
                "route_rationale": basis.get("route_rationale"),
                "thesis": basis.get("thesis"),
                "why_undervalued": basis.get("why_undervalued"),
                "strongest_counter_evidence": basis.get("strongest_counter_evidence"),
                "key_unknowns": basis.get("key_unknowns") or [],
                "memo": basis.get("memo"),
                "next_verification_conditions": basis.get("next_verification_conditions") or [],
                "open_questions": basis.get("open_questions") or [],
                "b_route": basis.get("b_route"),
                "risk_flags": basis.get("risk_flags") or [],
                "blind": basis.get("blind"),
                "verified": bool(view and view["verified"]),
                "review_status": review_status,
                "review_status_label": REVIEW_LABELS.get(review_status, review_status),
            }

        detail = {
            "schema_version": "1.0",
            "as_of": iso(self.as_of),
            "is_demo": self.cfg.get("data_mode") == "demo",
            "company": {
                "company_id": cid,
                "name": company.get("name"),
                "short_name": company.get("short_name"),
                "industry": company.get("industry"),
                "industry_class": company.get("industry_class"),
                "company_type": basis.get("company_type") if basis else company.get("company_type"),
                "company_type_label": COMPANY_TYPE_LABELS.get(basis.get("company_type") if basis else company.get("company_type"), "其他/待定"),
                "jurisdiction": company.get("jurisdiction"),
                "functional_currency": company.get("functional_currency"),
                "description": company.get("description"),
                "data_status": company.get("data_status"),
            },
            "coverage": coverage,
            "coverage_label": COVERAGE_LABELS.get(coverage, coverage),
            "review_status": review_status,
            "review_status_label": REVIEW_LABELS.get(review_status, review_status),
            "verified": verified,
            "status": status,
            "in_a_group": a_eligible,
            "in_b_group": b_eligible,
            "exclusion_reason_code": exclusion_code,
            "exclusion_reason": exclusion_text,
            "eligibility": {
                "threshold": self.threshold,
                "threshold_status": (self.cfg.get("a_group") or {}).get("threshold_status"),
                "a": {"eligible": a_eligible, "reasons": a_reasons, "reasons_text": [REASON_TEXT.get(x, x) for x in a_reasons], "pre_dispute_reasons": pre_a_reasons},
                "b": {"eligible": b_eligible, "reasons": b_reasons, "reasons_text": [REASON_TEXT.get(x, x) for x in b_reasons]},
            },
            "trend": trend,
            "trend_label": TREND_LABELS.get(trend, trend),
            "trend_detail": trend_result,
            "price_freshness": primary.get("price_freshness") if primary else "missing",
            "price_freshness_label": {"fresh": "报价新鲜", "stale": "报价过期", "missing": "缺少报价"}.get(primary.get("price_freshness") if primary else "missing"),
            "securities": [
                {
                    "security_id": s.get("security_id"), "code": s.get("code"), "name": s.get("name"), "market": s.get("market"),
                    "currency": s.get("currency"), "is_primary": bool(s.get("is_primary")), "share_ratio": s.get("share_ratio", 1),
                    "listed_at": s.get("listed_at"), "status": s.get("status"), "security_type": s.get("security_type", "ordinary_share"),
                    "stock_connect": s.get("stock_connect"), "stock_connect_effective_date": s.get("stock_connect_effective_date"),
                }
                for s in self.repo.securities_for(cid)
            ],
            "listings": listings_out,
            "memo": memo_obj,
            "valuation": None if view is None else {
                "basis_research_id": standing["research_id"] if standing else None,
                "valuation_status": view["valuation_status"],
                "reporting_currency": view["value_currency"],
                "conservative_value_per_share": view["conservative_value"],
                "base_value_per_share": view["base_value"],
                "stress_value_per_share": view["stress_value"],
                "independent_values": view["independent_values"],
                "min_rule": view["min_rule"],
                "scenarios": view["scenario_values"],
                "model_type": view["valuation"].get("model_type"),
                "engine_version": view["valuation"].get("engine_version"),
                "formula": view["valuation"].get("formula"),
                "non_applicable_reason": view["valuation"].get("non_applicable_reason"),
                "explanation": view["valuation"].get("explanation"),
                "detail": view["valuation"],
            },
            "reverse_valuation": reverse,
            "epv_vs_dcf_note": "保守价值由当前采纳基准的保守模型计算；基准/压力情景、独立复核复算与反向估值并列展示，帮助识别假设敏感性。",
            "shareholder_economics": {
                "metrics_version": trend_result.get("metrics_version"),
                "trend": trend,
                "trend_reason": trend_result.get("trend_reason"),
                "latest": trend_result.get("latest"),
                "prior": trend_result.get("prior"),
                "formulas_version": trend_result.get("formulas_version"),
                "notes": trend_result.get("notes") or [],
                "rule": trend_result.get("rule"),
            },
            "disagreements": disagreements,
            "open_disputes": open_disputes,
            "non_material_disputes": non_material_disputes,
            "pending_disagreements": pending_disagreements,
            "adjudications": adjudications_detail,
            "history": history,
            "evidence": evidence,
            "evidence_summary": {"cited_fact_count": len(evidence), "distinct_source_count": len(cited_sources), "distinct_sources": cited_sources, "note": "相同来源的多条事实只计一个来源；来源白名单只检查出处，不能证明观点正确。"},
            "fundamentals": {
                "annual_series": series,
                "latest": latest_fin,
                "unit_note": "各年度按其披露币种与单位展示；不把累计与单季、合并与母公司混用。",
                "stale_detail": view.get("stale_detail") if view else None,
            },
            "gaps": gaps,
            "sources_note": "结论仅限法定披露、交易所问询/回复、监管记录、公司正式 IR 与官方行业统计；公司自述在原文定位中单独标注。",
        }
        detail["_internal"] = {"a_eligible": a_eligible, "b_eligible": b_eligible, "disputed": disputed, "open_disputes": open_disputes, "view": view, "standing": standing, "coverage": coverage, "trend": trend, "status": status, "exclusion_code": exclusion_code, "exclusion_text": exclusion_text, "a_reasons": a_reasons, "b_reasons": b_reasons, "alerts": alerts, "pre_a_reasons": pre_a_reasons, "latest_fin": latest_fin}
        return detail

    @staticmethod
    def _fmt_pct(value: float | None) -> str:
        if value is None:
            return "—"
        return f"{value * 100:.2f}%"

    # ------------------------------------------------------------- leaderboard
    def _row_from_detail(self, d: dict, group: str) -> dict:
        c = d["company"]
        v = d["valuation"]
        primary = next((x for x in d["listings"] if x.get("is_primary")), d["listings"][0] if d["listings"] else None)
        memo = d.get("memo") or {}
        reviews = [r for r in self.reviews_by_target.get(v["basis_research_id"], []) if r.get("verdict") == "endorse"] if v and v.get("basis_research_id") else []
        adj_used = d["adjudications"][-1] if d.get("adjudications") else None
        review_at = (adj_used or {}).get("created_at") or (reviews[-1].get("created_at") if reviews else None)
        reviewed_by = (adj_used or {}).get("reviewer") or (reviews[-1].get("reviewer") if reviews else None)
        row = {
            "company_id": c["company_id"],
            "name": c["name"],
            "short_name": c.get("short_name") or c["name"],
            "security_id": primary.get("security_id") if primary else None,
            "ticker": primary.get("code") if primary else None,
            "market": primary.get("market") if primary else None,
            "currency": primary.get("currency") if primary else None,
            "price": primary.get("price") if primary else None,
            "price_date": primary.get("price_date") if primary else None,
            "conservative_value": primary.get("conservative_value") if primary else None,
            "base_value": primary.get("base_value") if primary else None,
            "stress_value": primary.get("stress_value") if primary else None,
            "margin_of_safety": primary.get("margin_of_safety") if primary else None,
            "company_type": memo.get("company_type") or c.get("company_type"),
            "company_type_label": COMPANY_TYPE_LABELS.get(memo.get("company_type") or c.get("company_type"), "其他/待定"),
            "investment_route": memo.get("investment_route"),
            "investment_route_label": memo.get("investment_route_label"),
            "why_undervalued": memo.get("why_undervalued"),
            "strongest_counter_evidence": memo.get("strongest_counter_evidence"),
            "thesis": memo.get("thesis"),
            "key_unknowns": memo.get("key_unknowns") or [],
            "review_at": review_at,
            "reviewed_by": reviewed_by,
            "review_status_label": d.get("review_status_label"),
            "coverage": d.get("coverage"),
            "coverage_label": d.get("coverage_label"),
            "trend": d.get("trend"),
            "trend_label": d.get("trend_label"),
            "listings_count": len(d.get("securities") or []),
            "b_route": memo.get("b_route") if group == "b_group" else None,
            "basis_research_id": v.get("basis_research_id") if v else None,
        }
        if group == "b_group":
            row["existing_value_gap"] = (primary.get("margin_of_safety") if primary else None)
        return row

    # ----------------------------------------------------------------- tasks
    def _task_claim_state(self, task_id: str, claims_f: list[dict], releases_f: list[dict], deliveries_f: list[dict], reviews_all: list[dict]) -> dict:
        chains = [ch for ch in build_chains(claims_f, releases_f) if ch["task_id"] == task_id]
        chains.sort(key=lambda ch: (ch["start"], ch["root_id"]))
        holder, conflicts = active_chain(claims_f, releases_f, task_id, self.as_of)
        history = []
        for ch in chains:
            if ch["released"]:
                st = "released"
            elif ch["start"] <= self.as_of < ch["end"]:
                st = "holder" if holder and ch["root_id"] == holder["root_id"] else "conflict"
            elif ch["end"] <= self.as_of:
                st = "expired"
            else:
                st = "scheduled"
            history.append({
                "root_claim_id": ch["root_id"], "claim_id": ch["head_id"], "claim_ids": ch["claim_ids"],
                "agent_id": ch["agent_id"], "claimed_at": ch["claimed_at"], "expires_at": ch["expires_at"],
                "released_at": iso(ch["released_at"]) if ch["released_at"] else None, "state": st,
            })
        # valid delivery from the chain that was winning at submission time
        valid_deliveries = []
        for dlv in sorted(deliveries_f, key=lambda x: (str(x.get("submitted_at")), str(x.get("delivery_id")))):
            st = try_parse_dt(dlv.get("submitted_at"))
            if st is None:
                continue
            winner, _ = active_chain(claims_f, releases_f, task_id, st)
            if winner and dlv.get("claim_id") in winner["claim_ids"]:
                valid_deliveries.append((dlv, winner))
        delivery = valid_deliveries[-1][0] if valid_deliveries else None
        status = "open"
        if delivery is not None:
            submitted = try_parse_dt(delivery.get("submitted_at"))
            relevant_reviews = []
            for rid in delivery.get("research_ids") or []:
                for rev in reviews_all:
                    if rev.get("research_id") == rid:
                        rdt = try_parse_dt(rev.get("created_at"))
                        if rdt and submitted and rdt >= submitted:
                            relevant_reviews.append(rev)
            relevant_reviews.sort(key=lambda r: (str(r.get("created_at")), str(r.get("review_id"))))
            endorse = [r for r in relevant_reviews if r.get("verdict") == "endorse"]
            rejects = [r for r in relevant_reviews if r.get("verdict") == "reject"]
            if endorse:
                status = "completed"
            elif rejects:
                status = "needs_evidence" if rejects[-1].get("needs_evidence") else "review_pending"
            else:
                status = "review_pending"
        elif holder is not None:
            status = "in_progress"
        refs = []
        if delivery:
            refs = [*(delivery.get("research_ids") or []), *(delivery.get("evidence_fact_ids") or [])]
        return {
            "status": status, "holder": holder, "conflicts": conflicts, "claim_history": history,
            "delivery": delivery, "result_refs": refs,
        }

    def build_tasks(self, analyses: dict[str, dict]) -> list[dict]:
        claims_f = [c for c in self.repo.claims if (try_parse_dt(c.get("claimed_at")) or self.as_of) <= self.as_of]
        releases_f = [r for r in self.repo.releases if (try_parse_dt(r.get("released_at")) or self.as_of) <= self.as_of]
        deliveries_f = [d for d in self.repo.deliveries if (try_parse_dt(d.get("submitted_at")) or self.as_of) <= self.as_of]
        reviews_all = []
        for cid in self.repo.reviews:
            reviews_all.extend(r for r in self.repo.reviews[cid] if r.get("review_id") in self.valid_reviews)
        tasks: dict[str, dict] = {}

        def add_task(base: dict) -> None:
            tid = base["task_id"]
            if tid in tasks:
                return
            cs = self._task_claim_state(tid, claims_f, releases_f, deliveries_f, reviews_all)
            holder = cs["holder"]
            item = {
                **base,
                "status": cs["status"],
                "status_label": STATUS_LABELS.get(cs["status"], cs["status"]),
                "claimant": holder["agent_id"] if holder else None,
                "claimed_at": holder["claimed_at"] if holder else None,
                "expires_at": holder["expires_at"] if holder else None,
                "claim_id": holder["head_id"] if holder else None,
                "claim_history": cs["claim_history"],
                "conflicts": [
                    {"root_claim_id": c["root_id"], "claim_id": c["head_id"], "agent_id": c["agent_id"], "note": "与更早生效的认领重叠；主分支保留首个持有人，本认领的工作可转为独立研究"}
                    for c in cs["conflicts"]
                ],
                "delivery": (
                    {"delivery_id": cs["delivery"].get("delivery_id"), "agent_id": cs["delivery"].get("agent_id"), "submitted_at": cs["delivery"].get("submitted_at"), "summary": cs["delivery"].get("summary")}
                    if cs["delivery"] else None
                ),
                "result_refs": cs["result_refs"],
                "updated_at": max([x for x in [base.get("created_at"), holder["claimed_at"] if holder else None, (cs["delivery"] or {}).get("submitted_at")] if x] or [base.get("created_at")]),
            }
            if base.get("blind"):
                item = _strip_blind(item)
            tasks[tid] = item

        # 1. Manual questions from data/tasks/issues
        for issue in self.repo.task_issues:
            created = try_parse_dt(issue.get("created_at"))
            if created is None or created > self.as_of:
                continue
            company = self.repo.companies.get(issue.get("company_id"), {})
            add_task({
                "task_id": issue["task_id"], "question": issue["question"], "company_id": issue.get("company_id"),
                "company_name": company.get("short_name") or company.get("name") or issue.get("company_id"),
                "task_type": issue.get("task_type"), "task_type_label": TASK_TYPE_LABELS.get(issue.get("task_type"), issue.get("task_type")),
                "materials": issue.get("materials") or [], "missing_evidence": issue.get("missing_evidence") or [],
                "acceptance_criteria": issue.get("acceptance_criteria"), "priority": issue.get("priority", 0),
                "blind": bool(issue.get("blind")), "origin": issue.get("origin", "manual"), "origin_label": "人工提出问题",
                "created_at": issue.get("created_at"), "context_refs": issue.get("context_refs") or [],
            })

        # 2. Auto tasks: disputes (evidence gaps that can change the board) first
        for cid in sorted(analyses):
            d = analyses[cid]
            internal = d["_internal"]
            cshort = d["company"]["short_name"] or d["company"]["name"]
            # 2a. open dispute questions
            for dispute in internal["open_disputes"]:
                for q in dispute.get("open_questions") or []:
                    question = str(q.get("question", "")).strip()
                    if not question:
                        continue
                    tid = "task_auto_" + _short_hash("dispute", cid, dispute["research_id"], question)
                    add_task({
                        "task_id": tid, "question": question, "company_id": cid, "company_name": cshort,
                        "task_type": q.get("task_type") or "evidence_gathering",
                        "task_type_label": TASK_TYPE_LABELS.get(q.get("task_type") or "evidence_gathering"),
                        "materials": [f"反方研究 {dispute['research_id']}（{dispute['author']}）", f"独立复核 {dispute.get('review_id')}", "争议双方模型与证据已入档；请按盲估方式只依据原始披露补充事实"],
                        "missing_evidence": [q.get("evidence_needed") or "支撑或反驳该假设的一手披露"],
                        "acceptance_criteria": f"回答“{question}”；每条关键数字定位到来源、文档、页码或表项、单位、报告期与公开日；说明它如何改变或维持争议假设。理由：{q.get('why_it_matters') or dispute.get('materiality_reason')}",
                        "priority": 120, "blind": False, "origin": "dispute", "origin_label": "可能改变榜单的争议",
                        "created_at": dispute.get("review_created_at") or dispute.get("created_at"), "context_refs": [dispute["research_id"], dispute.get("review_id") or ""],
                    })
            # 2b. stale filings
            view = internal.get("view")
            sd = view.get("stale_detail") if view else None
            if sd:
                tid = "task_auto_" + _short_hash("stale", cid, sd.get("filing_id"), sd.get("published_at"))
                add_task({
                    "task_id": tid, "question": f"新披露 {sd.get('filing_id')}（报告期 {sd.get('period')}）公开后，原有假设和保守价值是否仍成立？",
                    "company_id": cid, "company_name": cshort, "task_type": "financial_update", "task_type_label": TASK_TYPE_LABELS["financial_update"],
                    "materials": [f"旧研究 {internal['standing'].get('research_id')}（数据截止 {internal['standing'].get('data_cutoff')}）", f"新披露 {sd.get('filing_id')}（公开于 {sd.get('published_at')}）"],
                    "missing_evidence": ["新财报原文与变动科目的页码/表项定位", "新旧口径（累计/单季、合并/母公司）核对表", "逐项说明哪些假设需要改、哪些不变"],
                    "acceptance_criteria": "提交新的研究版本或补充说明：报价变化只更新折价；经营假设变化必须由新披露事实驱动并经独立复核。",
                    "priority": 100, "blind": False, "origin": "stale", "origin_label": "过期研究复核",
                    "created_at": sd.get("published_at"), "context_refs": [sd.get("filing_id")],
                })
            # 2c. key evidence gaps / open questions from basis
            standing = internal.get("standing")
            if standing:
                for q in standing.get("open_questions") or []:
                    question = str(q.get("question", "")).strip()
                    if not question:
                        continue
                    tid = "task_auto_" + _short_hash("gap", cid, standing["research_id"], question)
                    add_task({
                        "task_id": tid, "question": question, "company_id": cid, "company_name": cshort,
                        "task_type": q.get("task_type") or "evidence_gathering", "task_type_label": TASK_TYPE_LABELS.get(q.get("task_type") or "evidence_gathering"),
                        "materials": [f"当前基准研究 {standing['research_id']} 的未决问题", "公开披露与官方行业统计"],
                        "missing_evidence": [q.get("evidence_needed") or "一手证据"],
                        "acceptance_criteria": f"回答“{question}”并给出可追溯原文定位；若证据不足，明确写未知量而不是猜测。理由：{q.get('why_it_matters') or ''}",
                        "priority": 70, "blind": False, "origin": "evidence_gap", "origin_label": "关键证据缺口",
                        "created_at": standing.get("created_at"), "context_refs": [standing["research_id"]],
                    })

        # 3. uncovered companies: no price / valuation hints, safe for blind research
        uncovered = sorted([cid for cid, d in analyses.items() if d["coverage"] == "uncovered"])
        limit = int(self.cfg.get("task_auto_limit_uncovered", 250))
        for cid in uncovered[:limit]:
            d = analyses[cid]
            tid = "task_auto_" + _short_hash("uncovered", cid)
            add_task({
                "task_id": tid, "question": f"是否值得把 {d['company']['short_name'] or d['company']['name']} 纳入深度研究？先读懂生意、披露缺口和关键未知量。",
                "company_id": cid, "company_name": d["company"]["short_name"] or d["company"]["name"],
                "task_type": "discover_company", "task_type_label": TASK_TYPE_LABELS["discover_company"],
                "materials": [f"公司名录档案（{d['company']['industry']}）", "已有基础财务快照（如有）"],
                "missing_evidence": ["最近年度报告与附注", "交易所问询/回复与监管记录（如有）", "官方行业产销统计或竞争格局的一手材料"],
                "acceptance_criteria": "提交一份可追溯的初稿：生意如何赚钱、客户为何选择它、主要风险与未知量；不要求给出估值，不预设低估或高估。",
                "priority": 10, "blind": True, "origin": "auto_gap", "origin_label": "未覆盖企业",
                "created_at": d["company"].get("created_at") or iso(self.as_of), "context_refs": [],
            })

        return sorted(tasks.values(), key=lambda t: (-int(t.get("priority", 0)), str(t.get("status") != "open"), t["task_id"]))

    # ------------------------------------------------------------------- run
    def run(self) -> dict[str, Any]:
        analyses = {cid: self.analyze_company(cid) for cid in sorted(self.repo.companies) if cid not in self.blocked_companies}
        tasks = self.build_tasks(analyses)

        rows_a, rows_b = [], []
        for cid, d in analyses.items():
            internal = d["_internal"]
            if internal["a_eligible"]:
                rows_a.append(self._row_from_detail(d, "a_group"))
            if internal["b_eligible"]:
                rows_b.append(self._row_from_detail(d, "b_group"))
        rows_a.sort(key=lambda r: (-(r.get("margin_of_safety") if r.get("margin_of_safety") is not None else -9), r["company_id"]))
        rows_b.sort(key=lambda r: r["company_id"])

        # universe & alerts
        universe_entries = []
        alerts: list[dict] = []
        for cid in sorted(analyses):
            d = analyses[cid]
            internal = d.pop("_internal")
            alerts.extend(internal["alerts"])
            c = d["company"]
            primary = next((x for x in d["listings"] if x.get("is_primary")), d["listings"][0] if d["listings"] else None)
            universe_entries.append({
                "company_id": cid, "name": c["name"], "short_name": c["short_name"], "industry": c["industry"],
                "company_type": c["company_type"], "company_type_label": c["company_type_label"],
                "markets": sorted({s["market"] for s in d["securities"] if s.get("market")}),
                "securities": [{"security_id": s["security_id"], "code": s["code"], "name": s["name"], "market": s["market"], "currency": s["currency"], "is_primary": s["is_primary"], "stock_connect": s.get("stock_connect")} for s in d["securities"]],
                "coverage": d["coverage"], "coverage_label": d["coverage_label"], "review_status_label": d["review_status_label"],
                "trend": d["trend"], "trend_label": d["trend_label"], "price_freshness": d["price_freshness"],
                "in_a_group": d["in_a_group"], "in_b_group": d["in_b_group"], "status": d["status"],
                "exclusion_reason_code": d["exclusion_reason_code"], "exclusion_reason": d["exclusion_reason"],
                "eligibility_reasons": {"a": d["eligibility"]["a"]["reasons"], "b": d["eligibility"]["b"]["reasons"]},
                "price": primary.get("price") if primary else None, "currency": primary.get("currency") if primary else None,
                "conservative_value": primary.get("conservative_value") if primary else None,
                "margin_of_safety": primary.get("margin_of_safety") if primary else None,
                "price_freshness": primary.get("price_freshness") if primary else "missing",
                "primary_ticker": primary.get("code") if primary else None,
                "detail_page": d["coverage"] != "uncovered",
                "latest_financials": d["fundamentals"]["latest"],
                "gaps": d["gaps"],
            })
        alert_order = {"high": 0, "medium": 1, "low": 2}
        alerts.sort(key=lambda a: (alert_order.get(a.get("severity"), 9), _neg_date(a.get("date")), a["alert_id"]))

        by_market = Counter()
        sec_type_counts = Counter()
        for s in self.repo.securities.values():
            by_market[s.get("market")] += 1
            sec_type_counts[s.get("security_type", "ordinary_share")] += 1
        secs = list(self.repo.securities.values())
        coverage_counts = Counter(e["coverage"] for e in universe_entries)
        researched = sum(1 for e in universe_entries if e["coverage"] != "uncovered")
        verified_count = sum(1 for cid in analyses if analyses[cid]["verified"])
        meta = {
            "schema_version": "1.0",
            "generated_at": iso(self.as_of),
            "as_of": iso(self.as_of),
            "data_mode": self.cfg.get("data_mode"),
            "is_demo": self.cfg.get("data_mode") == "demo",
            "engine_version": ENGINE_VERSION,
            "threshold": {"margin_of_safety": self.threshold, "status": (self.cfg.get("a_group") or {}).get("threshold_status"), "note": (self.cfg.get("a_group") or {}).get("threshold_note", "演示门槛，尚未验证。")},
            "freshness": {"max_price_age_days": self.max_price_age, "max_fx_age_days": self.max_fx_age, "max_research_age_days": self.max_research_age},
            "counts": {
                "companies": len(analyses),
                "securities": sum(len(self.repo.securities_for(cid)) for cid in analyses),
                "securities_by_market": dict(sorted(by_market.items())),
                "securities_by_type": dict(sorted(sec_type_counts.items())),
                "covered_companies": researched,
                "verified_companies": verified_count,
                "a_group": len(rows_a), "b_group": len(rows_b),
                "by_coverage": {k: coverage_counts.get(k, 0) for k in ("uncovered", "draft", "reviewed", "adjudicated")},
                "by_trend": dict(sorted(Counter(e["trend"] for e in universe_entries).items())),
                "tasks": {"total": len(tasks), **{k: sum(1 for t in tasks if t["status"] == k) for k in ("open", "in_progress", "review_pending", "needs_evidence", "completed")}},
                "alerts": len(alerts),
                "excluded_invalid_records": {"research": len(self.bad_research), "reviews": len(self.bad_reviews), "adjudications": len(self.bad_adjudications)},
            },
            "coverage_notes": {
                "universe_directory": "公司名录覆盖（universe）与证券数量分列；A+H 共享公司研究、按证券分别展示。",
                "fundamentals": "标准化财务覆盖；缺失以 null 表示，绝不填零或编造。",
                "deep_research": "深度研究覆盖按 coverage 字段单列（uncovered/draft/reviewed/adjudicated）。",
                "price": "报价、汇率和股本来自独立市场快照；只用于折价与同一币种换算，不改写经营假设。",
            },
            "validation": {"error_count": sum(1 for i in self.issues if i.severity == "error"), "warning_count": sum(1 for i in self.issues if i.severity != "error"), "excluded_invalid_records": {"research": sorted(self.bad_research), "reviews": sorted(self.bad_reviews), "adjudications": sorted(self.bad_adjudications)}, "blocked_companies": self.blocked_companies},
            "disclaimer": "演示数据，全部公司与数字均为虚构，仅用于验证流程，不构成投资建议。" if self.cfg.get("data_mode") == "demo" else "研究结论来自公开披露与可复算假设，不构成投资建议；折价门槛尚未经过历史验证。",
            "data_mode_note": "本快照为独立虚构样例，不能进入真实榜单。" if self.cfg.get("data_mode") == "demo" else "真实数据快照；未经许可公开分发的行情/原文仅存于本地忽略目录。",
        }
        leaderboard = {
            "schema_version": "1.0", "as_of": iso(self.as_of), "is_demo": meta["is_demo"],
            "threshold": self.threshold, "threshold_status": meta["threshold"]["status"], "threshold_note": meta["threshold"]["note"],
            "a_group": rows_a, "b_group": rows_b,
            "a_group_note": "A 组按折价从高到低排序；须经独立复核、无关键未决争议、无重大未解决风险，资料与报价有效，且折价达到事前门槛。",
            "b_group_note": "B 组变化路线独立展示，不参与 A 组排名；假设现有业务价值低于当前价格，新增变化可能带来超预期每股现金流。",
        }
        companies = {cid: analyses[cid] for cid in sorted(analyses)}
        return {
            "meta": meta,
            "leaderboard": leaderboard,
            "universe": {"schema_version": "1.0", "as_of": iso(self.as_of), "is_demo": meta["is_demo"], "entries": universe_entries},
            "alerts": {"schema_version": "1.0", "as_of": iso(self.as_of), "is_demo": meta["is_demo"], "alerts": alerts},
            "tasks": {"schema_version": "1.0", "as_of": iso(self.as_of), "is_demo": meta["is_demo"], "tasks": tasks},
            "companies": companies,
        }


def _strip_blind(item: Any) -> Any:
    drop = set(BLIND_FORBIDDEN_KEYS) | {"notes", "context_refs"}
    if isinstance(item, dict):
        return {k: _strip_blind(v) for k, v in item.items() if k.lower() not in drop}
    if isinstance(item, list):
        return [_strip_blind(v) for v in item]
    return item


def _neg_date(value: Any) -> str:
    # sort descending by timestamp text using a negated ordinal
    dt = try_parse_dt(value)
    if dt is None:
        return "~"
    return f"{-int(dt.timestamp()):012d}"


def build_snapshot(root: str | Path, as_of: str | datetime | None = None) -> dict[str, Any]:
    repo = Repo.load(root)
    dt = parse_as_of(as_of)
    return Publisher(repo, dt).run()


def write_snapshot(snapshot: dict[str, Any], out_dir: str | Path) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    write_json(out / "meta.json", snapshot["meta"])
    write_json(out / "leaderboard.json", snapshot["leaderboard"])
    write_json(out / "universe.json", snapshot["universe"])
    write_json(out / "alerts.json", snapshot["alerts"])
    write_json(out / "tasks.json", snapshot["tasks"])
    cdir = out / "companies"
    cdir.mkdir(parents=True, exist_ok=True)
    # Remove stale generated detail files that are no longer part of this snapshot.
    keep = {f"{cid}.json" for cid in snapshot["companies"]}
    for old in cdir.glob("*.json"):
        if old.name not in keep:
            old.unlink()
    for cid, detail in snapshot["companies"].items():
        write_json(cdir / f"{cid}.json", detail)
    # A deterministic digest of the core data files helps detect unintended drift.
    core = {k: snapshot[k] for k in ("meta", "leaderboard", "universe", "alerts", "tasks")}
    (out / "snapshot_digest.txt").write_text(sha256_json(core) + "\n", encoding="utf-8")
