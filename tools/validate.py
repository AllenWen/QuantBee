"""QuantBee validator: schema, reference, independence, source and math checks.

CLI: ``python -m tools.validate [--root data] [--json]``
Exit code 0 only when there are no errors (warnings are allowed).
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from .math_kit import ENGINE_VERSION, ValuationError, compute_valuation
from .repo import Repo
from .task_state import claim_conflicts
from .util import deep_diff, parse_date, parse_dt, sha256_json, try_parse_dt

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas"

BLIND_FORBIDDEN_KEYS = {
    "price",
    "prices",
    "quotes",  # note: a fact's verbatim "quote" is evidence text, not a market quote
    "market_cap",
    "market_value",
    "valuation",
    "valuations",
    "conservative_value",
    "conservative_value_per_share",
    "base_value",
    "margin_of_safety",
    "discount",
    "target_price",
    "target_prices",
    "mos",
    "prior_research",
    "prior_valuations",
    "peer_valuation",
    "current_price",
    "stock_price",
}


@dataclass
class Issue:
    severity: str
    code: str
    path: str
    message: str

    def line(self) -> str:
        return f"[{self.severity.upper()}] {self.code} {self.path}: {self.message}"


def _clean(record: dict) -> dict:
    return {k: v for k, v in record.items() if not k.startswith("_")}


class Validator:
    def __init__(self, repo: Repo):
        self.repo = repo
        self.issues: list[Issue] = []
        self.schemas: dict[str, dict] = {}
        for name in (
            "research", "review", "adjudication", "evidence_source", "evidence_fact", "evidence_disabled",
            "company", "security", "filing", "price_snapshot", "fx_snapshot", "task_issue", "task_claim",
            "task_release", "task_delivery", "blind_package",
        ):
            self.schemas[name] = json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))
        self._validators = {k: Draft202012Validator(v) for k, v in self.schemas.items()}
        self.research_by_id: dict[str, dict] = {}
        self.company_by_research: dict[str, str] = {}

    def add(self, severity: str, code: str, path: str, message: str) -> None:
        self.issues.append(Issue(severity, code, path, message))

    def schema_check(self, kind: str, record: Any, path: str) -> bool:
        if not isinstance(record, dict):
            self.add("error", "SCHEMA", path, f"应为 JSON 对象（{kind}）")
            return False
        errors = sorted(self._validators[kind].iter_errors(record), key=lambda e: list(e.absolute_path))
        for err in errors:
            loc = "/".join(str(p) for p in err.absolute_path) or "<root>"
            self.add("error", "SCHEMA", f"{path}#{loc}", err.message)
        return not errors

    # ---- individual domains -------------------------------------------------
    def validate_config(self) -> None:
        cfg = self.repo.config
        mode = cfg.get("data_mode")
        if mode not in ("real", "demo"):
            self.add("error", "CONFIG", "config.json", "data_mode 必须是 real 或 demo")
        threshold = (cfg.get("a_group") or {}).get("min_margin_of_safety")
        if not isinstance(threshold, (int, float)) or isinstance(threshold, bool) or not (0 < float(threshold) < 1):
            self.add("error", "CONFIG", "config.json#a_group.min_margin_of_safety", "折扣门槛必须在 (0,1) 之间")
        if cfg.get("math_engine_version") != ENGINE_VERSION:
            self.add("error", "ENGINE_VERSION_DRIFT", "config.json", f"配置引擎 {cfg.get('math_engine_version')} 与代码 {ENGINE_VERSION} 不一致")
        allowed = set(cfg.get("allowed_source_types", []))
        forbidden = set(cfg.get("forbidden_source_types", []))
        overlap = allowed & forbidden
        if overlap:
            self.add("error", "CONFIG", "config.json", f"来源类型同时被允许和禁用：{sorted(overlap)}")

    def validate_companies_securities(self) -> None:
        mode = self.repo.config.get("data_mode")
        for cid, company in self.repo.companies.items():
            path = f"universe/companies/{cid}.json"
            self.schema_check("company", company, path)
            if company.get("company_id") != cid:
                self.add("error", "ID_MISMATCH", path, f"文件名与 company_id={company.get('company_id')} 不一致")
            if mode == "real" and (company.get("data_status") == "demo" or "demo" in (company.get("tags") or []) or any(s.get("market") == "DEMO" for s in self.repo.securities_for(cid))):
                self.add("error", "DEMO_DATA_IN_REAL_ROOT", path, "演示/虚构公司不得出现在真实数据根目录（即使改 data_status 也会因 DEMO 市场或 demo 标签被识别）")
            if mode == "demo" and company.get("data_status") != "demo":
                self.add("error", "REAL_DATA_IN_DEMO_ROOT", path, "演示根目录不得混入真实公司")
            if try_parse_dt(company.get("created_at")) is None:
                self.add("error", "INVALID_TIME", path, "created_at 不是合法时间")
        seen_codes: dict[tuple, str] = {}
        for sid, sec in self.repo.securities.items():
            path = f"universe/securities/{sid}.json"
            self.schema_check("security", sec, path)
            if sec.get("security_id") != sid:
                self.add("error", "ID_MISMATCH", path, "security_id 与文件名不一致")
            cid = sec.get("company_id")
            if cid not in self.repo.companies:
                self.add("error", "MISSING_COMPANY", path, f"company_id={cid} 不存在")
            key = (sec.get("market"), str(sec.get("code")))
            if key in seen_codes and seen_codes[key] != sid:
                self.add("error", "DUPLICATE_LISTING_CODE", path, f"同一市场代码 {key} 对应多个证券：{seen_codes[key]}, {sid}")
            seen_codes[key] = sid
            if not isinstance(sec.get("code"), str):
                self.add("error", "CODE_NOT_TEXT", path, "证券代码必须是文本以保留前导零")
            if sec.get("stock_connect") and sec.get("security_type", "ordinary_share") != "ordinary_share":
                self.add("error", "NON_STOCK_CONNECT_INSTRUMENT", path, "港股通名单只应标记普通股；ETF/REIT 等非股票品种不得混入")
            if not sec.get("is_primary"):
                pass
        for cid in self.repo.companies:
            secs = self.repo.securities_for(cid)
            if not secs:
                self.add("warning", "NO_LISTING", f"universe/companies/{cid}.json", "公司暂无证券记录")
            if sum(1 for s in secs if s.get("is_primary")) > 1:
                self.add("error", "MULTIPLE_PRIMARY_LISTINGS", f"universe/companies/{cid}.json", "同一公司只能有一个主上市证券")

    def validate_evidence(self) -> None:
        cfg = self.repo.config
        allowed = set(cfg.get("allowed_source_types", []))
        forbidden = set(cfg.get("forbidden_source_types", []))
        for sid, src in self.repo.sources.items():
            path = f"evidence/sources/{sid}.json"
            self.schema_check("evidence_source", src, path)
            if src.get("source_id") != sid:
                self.add("error", "ID_MISMATCH", path, "source_id 与文件名不一致")
            stype = src.get("source_type")
            if stype in forbidden or stype not in allowed:
                self.add("error", "FORBIDDEN_SOURCE_TYPE", path, f"来源类型 {stype!r} 不在白名单（法定披露/官方材料）中")
            if try_parse_dt(src.get("retrieved_at")) is None:
                self.add("error", "INVALID_TIME", path, "retrieved_at 不是合法时间")
            if not str(src.get("url", "")).startswith(("http://", "https://")):
                self.add("error", "INVALID_URL", path, "url 必须是 http(s) 链接")
        for sid, dis in self.repo.disabled_sources.items():
            path = f"evidence/disabled/{sid}.json"
            self.schema_check("evidence_disabled", dis, path)
            if dis.get("source_id") != sid:
                self.add("error", "ID_MISMATCH", path, "source_id 与文件名不一致")
            if try_parse_dt(dis.get("disabled_at")) is None:
                self.add("error", "INVALID_TIME", path, "disabled_at 不是合法时间")
        for fid, fact in self.repo.facts.items():
            path = f"evidence/facts/{fid}.json"
            self.schema_check("evidence_fact", fact, path)
            if fact.get("fact_id") != fid:
                self.add("error", "ID_MISMATCH", path, "fact_id 与文件名不一致")
            src_id = fact.get("source_id")
            src = self.repo.sources.get(src_id)
            if src is None:
                self.add("error", "MISSING_SOURCE", path, f"来源 {src_id} 不存在")
                continue
            stype = src.get("source_type")
            if stype in forbidden or stype not in allowed:
                self.add("error", "FORBIDDEN_SOURCE", path, f"引用了禁用/非白名单来源 {src_id} ({stype})")
            if src_id in self.repo.disabled_sources:
                self.add("error", "SOURCE_DISABLED", path, f"引用了已禁用来源 {src_id}")
            cid = fact.get("company_id")
            if cid is not None and cid not in self.repo.companies:
                self.add("error", "MISSING_COMPANY", path, f"company_id={cid} 不存在")
            if try_parse_dt(fact.get("published_at")) is None:
                self.add("error", "INVALID_TIME", path, "published_at 不是合法时间")
            if try_parse_dt(fact.get("retrieved_at")) is None:
                self.add("error", "INVALID_TIME", path, "retrieved_at 不是合法时间")
            if not str(fact.get("unit", "")).strip():
                self.add("error", "MISSING_UNIT", path, "证据事实必须写明单位")
            if fact.get("value") is not None and not isinstance(fact.get("value"), (int, float)) and fact.get("unit") == "":
                self.add("error", "MISSING_UNIT", path, "非数值事实也必须注明单位/口径")

    def _cite_error(self, fact_id: str, path: str, company_id: str | None) -> bool:
        fact = self.repo.facts.get(fact_id)
        if fact is None:
            self.add("error", "MISSING_FACT", path, f"引用的证据事实 {fact_id} 不存在")
            return False
        src_id = fact.get("source_id")
        src = self.repo.sources.get(src_id)
        if src is None:
            self.add("error", "MISSING_SOURCE", path, f"事实 {fact_id} 的来源 {src_id} 不存在")
            return False
        stype = src.get("source_type")
        if stype in set(self.repo.config.get("forbidden_source_types", [])) or stype not in set(self.repo.config.get("allowed_source_types", [])):
            self.add("error", "FORBIDDEN_SOURCE", path, f"事实 {fact_id} 引用了禁用来源 {src_id} ({stype})")
            return False
        if src_id in self.repo.disabled_sources:
            self.add("error", "SOURCE_DISABLED", path, f"事实 {fact_id} 引用了已禁用来源 {src_id}")
            return False
        if company_id is not None and fact.get("company_id") not in (None, company_id):
            self.add("error", "FACT_COMPANY_MISMATCH", path, f"事实 {fact_id} 属于 {fact.get('company_id')}，不属于 {company_id}")
            return False
        return True

    def validate_filings(self) -> None:
        for cid, filings in self.repo.filings.items():
            if cid not in self.repo.companies:
                self.add("error", "MISSING_COMPANY", f"fundamentals/{cid}", f"财务目录 {cid} 没有对应公司")
            seen: set[str] = set()
            for filing in filings:
                fid = str(filing.get("filing_id", "?"))
                path = f"fundamentals/{cid}/filings/{fid}.json"
                self.schema_check("filing", filing, path)
                if fid in seen:
                    self.add("error", "DUPLICATE_FILING", path, "filing_id 重复")
                seen.add(fid)
                if filing.get("company_id") != cid:
                    self.add("error", "ID_MISMATCH", path, "company_id 与目录不一致")
                pub = try_parse_dt(filing.get("published_at"))
                if pub is None:
                    self.add("error", "INVALID_TIME", path, "published_at 不是合法时间")
                try:
                    parse_date(filing.get("period_end"))
                except Exception:
                    self.add("error", "INVALID_DATE", path, "period_end 不是合法日期")
                for corr in filing.get("corrections", []) or []:
                    cpub = try_parse_dt(corr.get("published_at"))
                    if cpub is None:
                        self.add("error", "INVALID_TIME", path, "更正 published_at 不是合法时间")
                    elif pub is not None and cpub < pub:
                        self.add("error", "CORRECTION_BEFORE_PUBLICATION", path, "更正公开时间不能早于原始披露公开时间")
                    if not isinstance(corr.get("fields"), dict) or not corr.get("fields"):
                        self.add("error", "EMPTY_CORRECTION", path, "更正必须包含 fields")
                for sf in filing.get("source_fact_ids", []) or []:
                    if sf not in self.repo.facts:
                        self.add("error", "MISSING_FACT", path, f"来源事实 {sf} 不存在")

    def validate_market(self) -> None:
        for snap in self.repo.price_snapshots:
            path = f"market/prices/{snap.get('snapshot_id', '?')}.json"
            if not self.schema_check("price_snapshot", snap, path):
                continue
            if try_parse_dt(snap.get("as_of")) is None:
                self.add("error", "INVALID_TIME", path, "as_of 不是合法时间")
            seen: set[str] = set()
            for q in snap.get("quotes", []):
                sid = q.get("security_id")
                qpath = f"{path}#{sid}"
                if sid in seen:
                    self.add("error", "DUPLICATE_QUOTE", qpath, "同一快照内证券重复")
                seen.add(sid)
                sec = self.repo.securities.get(sid)
                if sec is None:
                    self.add("error", "MISSING_SECURITY", qpath, f"证券 {sid} 不存在")
                    continue
                if q.get("currency") != sec.get("currency"):
                    self.add("error", "CURRENCY_MISMATCH", qpath, f"报价币种 {q.get('currency')} 与证券 {sec.get('currency')} 不一致")
                if try_parse_dt(q.get("as_of")) is None:
                    self.add("error", "INVALID_TIME", qpath, "报价 as_of 不是合法时间")
                if q.get("price", 0) < 0:
                    self.add("error", "NEGATIVE_PRICE", qpath, "报价不能为负")
        seen_snap: set[str] = set()
        for snap in self.repo.fx_snapshots:
            path = f"market/fx/{snap.get('snapshot_id', '?')}.json"
            self.schema_check("fx_snapshot", snap, path)
            if snap.get("snapshot_id") in seen_snap:
                self.add("error", "DUPLICATE_FX_SNAPSHOT", path, "fx snapshot_id 重复")
            seen_snap.add(snap.get("snapshot_id"))
            if try_parse_dt(snap.get("as_of")) is None:
                self.add("error", "INVALID_TIME", path, "as_of 不是合法时间")
            rates = snap.get("rates_to_cny") or {}
            if "CNY" in rates and abs(float(rates["CNY"]) - 1.0) > 1e-9:
                self.add("error", "INVALID_FX", path, "CNY 对 CNY 汇率必须为 1.0")
            for ccy, rate in rates.items():
                if not isinstance(rate, (int, float)) or isinstance(rate, bool) or rate <= 0:
                    self.add("error", "INVALID_FX", path, f"{ccy} 汇率必须为正数")

    def validate_research(self) -> None:
        for cid, records in self.repo.research.items():
            if cid not in self.repo.companies:
                self.add("error", "MISSING_COMPANY", f"research/{cid}", f"研究目录 {cid} 没有对应公司")
            for rec in records:
                rid = str(rec.get("research_id", "?"))
                path = f"research/{cid}/{rid}.json"
                clean = _clean(rec)
                if not self.schema_check("research", clean, path):
                    continue
                if rec.get("research_id") != rid or rec.get("company_id") != cid:
                    self.add("error", "ID_MISMATCH", path, "research_id/company_id 与文件位置不一致")
                if rid in self.research_by_id:
                    self.add("error", "DUPLICATE_RESEARCH", path, f"research_id {rid} 重复（另一处：{self.company_by_research.get(rid)}）")
                self.research_by_id[rid] = clean
                self.company_by_research[rid] = cid
                created = try_parse_dt(rec.get("created_at"))
                if created is None:
                    self.add("error", "INVALID_TIME", path, "created_at 不是合法时间")
                else:
                    try:
                        cutoff = parse_date(rec.get("data_cutoff"))
                        if cutoff > created.date():
                            self.add("error", "DATA_CUTOFF_AFTER_CREATION", path, "data_cutoff 不能晚于研究创建日")
                    except Exception:
                        self.add("error", "INVALID_DATE", path, "data_cutoff 不是合法日期")
                if rec.get("engine_version") != ENGINE_VERSION:
                    self.add("error", "ENGINE_VERSION_MISMATCH", path, f"记录引擎 {rec.get('engine_version')} 与当前引擎 {ENGINE_VERSION} 不一致")
                # evidence citations
                cited = rec.get("evidence_fact_ids") or []
                if len(set(cited)) != len(cited):
                    self.add("error", "DUPLICATE_CITATION", path, "evidence_fact_ids 重复引用同一事实")
                for fid in cited:
                    self._cite_error(str(fid), path, cid)
                # math recomputation
                company = self.repo.companies.get(cid)
                industry_class = company.get("industry_class") if company else None
                try:
                    expected = compute_valuation(rec.get("model"), industry_class)
                except ValuationError as exc:
                    self.add("error", "MATH_INVALID", path, f"模型无法计算：{exc}")
                    expected = None
                if expected is not None:
                    diffs = deep_diff(expected, rec.get("valuation"))
                    if diffs:
                        self.add("error", "MATH_TAMPERED", path, f"存储的估值结果与引擎复算不一致：{'; '.join(diffs[:4])}")
                scenarios = rec.get("scenarios") or {}
                stored_sv = rec.get("scenario_valuations") or {}
                if set(scenarios) != set(stored_sv):
                    self.add("error", "SCENARIO_MISMATCH", path, "scenarios 与 scenario_valuations 键不一致")
                for sname, smodel in scenarios.items():
                    try:
                        sexpected = compute_valuation(smodel, industry_class)
                    except ValuationError as exc:
                        self.add("error", "MATH_INVALID", f"{path}#scenarios.{sname}", f"情景模型无法计算：{exc}")
                        continue
                    diffs = deep_diff(sexpected, stored_sv.get(sname))
                    if diffs:
                        self.add("error", "MATH_TAMPERED", f"{path}#scenarios.{sname}", f"情景估值与引擎复算不一致：{'; '.join(diffs[:3])}")
                # blind claim
                blind = rec.get("blind") or {}
                if blind.get("status") == "declared_blind":
                    digest = blind.get("package_digest")
                    if not isinstance(digest, str) or len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
                        self.add("error", "BLIND_PACKAGE_DIGEST_REQUIRED", path, "声明盲估必须保存 64 位 sha256 研究包摘要")
                # target references
                kind = rec.get("kind")
                target = rec.get("target_research_id")
                if kind in ("rebuttal", "supplement"):
                    found = next((r for r in records if r.get("research_id") == target), None)
                    if found is None:
                        self.add("error", "MISSING_TARGET", path, f"{kind} 指向的 target_research_id={target} 不存在或不在同一公司")
                    else:
                        tc = try_parse_dt(found.get("created_at"))
                        if created and tc and created <= tc:
                            self.add("error", "INVALID_VERSION_ORDER", path, "追加研究必须晚于被指向版本创建")
                prior = rec.get("prior_version")
                if prior:
                    found = next((r for r in records if r.get("research_id") == prior), None)
                    if found is None:
                        self.add("error", "MISSING_PRIOR_VERSION", path, f"prior_version={prior} 不存在")
                    else:
                        tc = try_parse_dt(found.get("created_at"))
                        if created and tc and created <= tc:
                            self.add("error", "INVALID_VERSION_ORDER", path, "新版本必须晚于前序版本")
                if rec.get("investment_route") == "CHANGE" and not rec.get("b_route"):
                    self.add("error", "B_ROUTE_INCOMPLETE", path, "CHANGE 路线必须单独列出市场已要求的改善、追加投入、期限、失败情景与验证条件")
                if rec.get("company_type") == "OTHER" and not str(rec.get("company_type_rationale", "")).strip():
                    self.add("error", "TYPE_RATIONALE_REQUIRED", path, "证据不足归为 OTHER 时必须说明依据")

    def validate_reviews(self) -> None:
        for cid, reviews in self.repo.reviews.items():
            for rev in reviews:
                rid = str(rev.get("review_id", "?"))
                path = f"research/{cid}/reviews/{rid}.json"
                clean = _clean(rev)
                if not self.schema_check("review", clean, path):
                    continue
                if rev.get("review_id") != rid or rev.get("company_id") != cid:
                    self.add("error", "ID_MISMATCH", path, "review_id/company_id 与文件位置不一致")
                target = self.research_by_id.get(rev.get("research_id"))
                if target is None:
                    self.add("error", "MISSING_RESEARCH", path, f"被复核研究 {rev.get('research_id')} 不存在")
                    continue
                if self.company_by_research.get(rev.get("research_id")) != cid:
                    self.add("error", "CROSS_COMPANY_REFERENCE", path, "复核与被复核研究不属于同一公司")
                if rev.get("reviewer") == target.get("author"):
                    self.add("error", "SELF_REVIEW", path, "禁止自己复核自己的研究")
                if str(rev.get("reviewer_organization", "")).strip() == str(target.get("organization", "")).strip():
                    self.add("error", "NOT_INDEPENDENT_SAME_ORGANIZATION", path, "复核人与作者属于同一组织，不满足独立性")
                created = try_parse_dt(rev.get("created_at"))
                tcreated = try_parse_dt(target.get("created_at"))
                if created is None:
                    self.add("error", "INVALID_TIME", path, "created_at 不是合法时间")
                elif tcreated and created < tcreated:
                    self.add("error", "REVIEW_BEFORE_RESEARCH", path, "复核时间不能早于被复核研究创建时间")
                for fid in rev.get("evidence_fact_ids") or []:
                    self._cite_error(str(fid), path, cid)
                recomp = rev.get("recomputation")
                if rev.get("verdict") == "endorse" and not isinstance(recomp, dict):
                    self.add("error", "REVIEW_RECOMPUTATION_REQUIRED", path, "认可结论的独立复核必须提供自己的复算模型与结果")
                if isinstance(recomp, dict):
                    company = self.repo.companies.get(cid)
                    try:
                        expected = compute_valuation(recomp, company.get("industry_class") if company else None)
                    except ValuationError as exc:
                        self.add("error", "MATH_INVALID", path, f"复核模型无法计算：{exc}")
                    else:
                        diffs = deep_diff(expected, rev.get("recomputation_valuation"))
                        if diffs:
                            self.add("error", "MATH_TAMPERED", path, f"复核结果与引擎复算不一致：{'; '.join(diffs[:3])}")
                # model_name is deliberately ignored for independence.

    def validate_adjudications(self) -> None:
        for cid, adjs in self.repo.adjudications.items():
            for adj in adjs:
                aid = str(adj.get("adjudication_id", "?"))
                path = f"research/{cid}/adjudications/{aid}.json"
                clean = _clean(adj)
                if not self.schema_check("adjudication", clean, path):
                    continue
                if adj.get("adjudication_id") != aid or adj.get("company_id") != cid:
                    self.add("error", "ID_MISMATCH", path, "adjudication_id/company_id 与文件位置不一致")
                objection = self.research_by_id.get(adj.get("objection_research_id"))
                adopted = self.research_by_id.get(adj.get("adopted_research_id"))
                if objection is None:
                    self.add("error", "MISSING_OBJECTION", path, f"objection_research_id={adj.get('objection_research_id')} 不存在")
                elif objection.get("kind") != "rebuttal":
                    self.add("error", "INVALID_OBJECTION", path, "objection_research_id 必须指向 kind=rebuttal 的研究")
                if adopted is None:
                    self.add("error", "MISSING_ADOPTED_RESEARCH", path, f"adopted_research_id={adj.get('adopted_research_id')} 不存在")
                excluded = adj.get("excluded_research_ids") or []
                if adj.get("adopted_research_id") in excluded:
                    self.add("error", "ADOPTED_ALSO_EXCLUDED", path, "采纳与排除的研究不能相同；禁止用平均值或投票代替选择")
                for rid in [adj.get("objection_research_id"), adj.get("adopted_research_id"), *excluded]:
                    if rid and self.company_by_research.get(rid) != cid:
                        self.add("error", "CROSS_COMPANY_REFERENCE", path, f"{rid} 不属于公司 {cid}")
                if adj.get("objection_research_id") not in excluded:
                    self.add("error", "OBJECTION_NOT_EXCLUDED", path, "裁决必须明确拒绝引发争议的反驳假设，并说明理由")
                rejected_ids = [x.get("research_id") for x in adj.get("rejected_assumptions") or [] if isinstance(x, dict)]
                if set(rejected_ids) != set(excluded):
                    self.add("error", "REJECTED_ASSUMPTIONS_MISMATCH", path, "rejected_assumptions 必须逐一覆盖 excluded_research_ids")
                # Independence from every involved author and organisation.
                involved = [self.research_by_id.get(x) for x in [adj.get("objection_research_id"), adj.get("adopted_research_id"), *excluded] if self.research_by_id.get(x)]
                for rec in involved:
                    if adj.get("reviewer") == rec.get("author"):
                        self.add("error", "SELF_REVIEW", path, f"裁决人不能是相关研究作者 {rec.get('author')}")
                    if str(adj.get("reviewer_organization", "")).strip() == str(rec.get("organization", "")).strip():
                        self.add("error", "NOT_INDEPENDENT_SAME_ORGANIZATION", path, "裁决人与相关研究作者属于同一组织")
                created = try_parse_dt(adj.get("created_at"))
                if created is None:
                    self.add("error", "INVALID_TIME", path, "created_at 不是合法时间")
                for rec in involved:
                    rc = try_parse_dt(rec.get("created_at"))
                    if created and rc and created < rc:
                        self.add("error", "ADJUDICATION_BEFORE_RESEARCH", path, "裁决时间不能早于所涉研究创建时间")
                for fid in adj.get("evidence_fact_ids") or []:
                    self._cite_error(str(fid), path, cid)
                company = self.repo.companies.get(cid)
                recomp = adj.get("recomputation")
                if isinstance(recomp, dict):
                    try:
                        expected = compute_valuation(recomp, company.get("industry_class") if company else None)
                    except ValuationError as exc:
                        self.add("error", "MATH_INVALID", path, f"裁决复算模型无法计算：{exc}")
                    else:
                        diffs = deep_diff(expected, adj.get("recomputation_valuation"))
                        if diffs:
                            self.add("error", "MATH_TAMPERED", path, f"裁决结果与引擎复算不一致：{'; '.join(diffs[:3])}")
                        if adopted is not None:
                            for key in ("status", "value_per_share", "equity_value"):
                                if deep_diff(expected.get(key), (adopted.get("valuation") or {}).get(key)):
                                    self.add("error", "ADJUDICATION_RECOMPUTATION_MISMATCH", path, f"裁决复算的 {key} 与被采纳研究不一致；必须先重算再决定是否恢复上榜")
                                    break

    def validate_tasks(self) -> None:
        issue_ids = set()
        for issue in self.repo.task_issues:
            tid = str(issue.get("task_id", "?"))
            path = f"tasks/issues/{tid}.json"
            self.schema_check("task_issue", issue, path)
            if tid in issue_ids:
                self.add("error", "DUPLICATE_TASK", path, "task_id 重复")
            issue_ids.add(tid)
            if issue.get("company_id") not in self.repo.companies:
                self.add("error", "MISSING_COMPANY", path, f"company_id={issue.get('company_id')} 不存在")
        claim_ids: dict[str, dict] = {}
        for claim in self.repo.claims:
            cid = str(claim.get("claim_id", "?"))
            path = f"tasks/claims/{cid}.json"
            self.schema_check("task_claim", claim, path)
            if cid in claim_ids:
                self.add("error", "DUPLICATE_CLAIM", path, "claim_id 重复")
            claim_ids[cid] = claim
            tid = str(claim.get("task_id", ""))
            if not (tid in issue_ids or tid.startswith("task_auto_")):
                self.add("error", "MISSING_TASK", path, f"任务 {tid} 不存在（自动任务须以 task_auto_ 开头）")
            cstart, cend = try_parse_dt(claim.get("claimed_at")), try_parse_dt(claim.get("expires_at"))
            if cstart is None or cend is None:
                self.add("error", "INVALID_TIME", path, "claimed_at/expires_at 不是合法时间")
            elif cend <= cstart:
                self.add("error", "INVALID_CLAIM_WINDOW", path, "expires_at 必须晚于 claimed_at")
            if claim.get("renewal_of"):
                prev = claim_ids.get(claim.get("renewal_of"))
                if prev is None:
                    self.add("error", "MISSING_RENEWAL_PREDECESSOR", path, f"renewal_of={claim.get('renewal_of')} 不存在")
                else:
                    if prev.get("agent_id") != claim.get("agent_id") or prev.get("task_id") != claim.get("task_id"):
                        self.add("error", "INVALID_RENEWAL", path, "续领必须由同一持有人针对同一任务发起")
        for rel in self.repo.releases:
            rid = str(rel.get("release_id", "?"))
            path = f"tasks/releases/{rid}.json"
            self.schema_check("task_release", rel, path)
            claim = claim_ids.get(rel.get("claim_id"))
            if claim is None:
                self.add("error", "MISSING_CLAIM", path, f"claim_id={rel.get('claim_id')} 不存在")
            else:
                if claim.get("agent_id") != rel.get("agent_id") or claim.get("task_id") != rel.get("task_id"):
                    self.add("error", "INVALID_RELEASE", path, "释放记录的持有人/任务与认领不一致")
                rtime, ctime = try_parse_dt(rel.get("released_at")), try_parse_dt(claim.get("claimed_at"))
                if rtime is None:
                    self.add("error", "INVALID_TIME", path, "released_at 不是合法时间")
                elif ctime and rtime < ctime:
                    self.add("error", "RELEASE_BEFORE_CLAIM", path, "释放时间不能早于认领时间")
        for dlv in self.repo.deliveries:
            did = str(dlv.get("delivery_id", "?"))
            path = f"tasks/deliveries/{did}.json"
            self.schema_check("task_delivery", dlv, path)
            claim = claim_ids.get(dlv.get("claim_id"))
            if claim is None:
                self.add("error", "MISSING_CLAIM", path, f"claim_id={dlv.get('claim_id')} 不存在")
            else:
                if claim.get("agent_id") != dlv.get("agent_id") or claim.get("task_id") != dlv.get("task_id"):
                    self.add("error", "INVALID_DELIVERY", path, "交付记录的持有人/任务与认领不一致")
                stime, ctime = try_parse_dt(dlv.get("submitted_at")), try_parse_dt(claim.get("claimed_at"))
                if stime is None:
                    self.add("error", "INVALID_TIME", path, "submitted_at 不是合法时间")
                elif ctime and stime < ctime:
                    self.add("error", "DELIVERY_BEFORE_CLAIM", path, "交付时间不能早于认领时间")
            for rid in dlv.get("research_ids") or []:
                if rid not in self.research_by_id:
                    self.add("error", "MISSING_RESEARCH", path, f"交付引用的研究 {rid} 不存在")
            for fid in dlv.get("evidence_fact_ids") or []:
                if fid not in self.repo.facts:
                    self.add("error", "MISSING_FACT", path, f"交付引用的事实 {fid} 不存在")
        for conflict in claim_conflicts(self.repo.claims, self.repo.releases):
            self.add(
                "error",
                "CLAIM_CONFLICT",
                f"tasks/claims/{conflict['conflicting_claim_id']}.json",
                f"与更早生效的认领 {conflict['holder_root_id']}（{conflict['holder_agent']}）有效期重叠；主分支以首个生效认领为准，本认领可保留工作并转为独立研究",
            )

    def validate_blind_package(self, package: dict, path: str = "blind_package.json") -> None:
        if not self.schema_check("blind_package", package, path):
            return
        for key in sorted(BLIND_FORBIDDEN_KEYS):
            hits = _find_key(package, key)
            if hits:
                self.add("error", "BLIND_PACKAGE_LEAK", path, f"盲估研究包不得包含价格/估值锚字段：{', '.join(hits[:3])}")
        expected = sha256_json({k: v for k, v in package.items() if k != "content_digest"})
        if package.get("content_digest") != expected:
            self.add("error", "BLIND_PACKAGE_TAMPERED", path, "研究包内容摘要不匹配，输入清单或内容被改动")
        for item in package.get("input_manifest", []):
            p = str(item.get("path", ""))
            if any(seg in p for seg in ("market/", "published/", "research/")) and not p.startswith("universe/"):
                self.add("error", "BLIND_PACKAGE_LEAK", path, f"输入清单包含市场/发布/前人研究路径：{p}")

    def run(self) -> list[Issue]:
        for err in self.repo.errors:
            self.add("error", "REPO_LOAD", "<root>", err)
        self.validate_config()
        self.validate_companies_securities()
        self.validate_evidence()
        self.validate_filings()
        self.validate_market()
        self.validate_research()
        self.validate_reviews()
        self.validate_adjudications()
        self.validate_tasks()
        return self.issues


def _find_key(node: Any, key: str, path: str = "") -> list[str]:
    key_l = key.lower()
    hits: list[str] = []
    if isinstance(node, dict):
        for k, v in node.items():
            cur = f"{path}.{k}" if path else str(k)
            if str(k).lower() == key_l:
                hits.append(cur)
            hits.extend(_find_key(v, key, cur))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            hits.extend(_find_key(v, key, f"{path}[{i}]"))
    return hits


def validate_repo(repo: Repo) -> list[Issue]:
    return Validator(repo).run()


def has_errors(issues: list[Issue]) -> bool:
    return any(i.severity == "error" for i in issues)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a QuantBee data root")
    parser.add_argument("--root", default="data", help="data root (default: data)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--allow-empty", action="store_true", help="an empty real data root is valid")
    args = parser.parse_args(argv)
    repo = Repo.load(args.root)
    if args.allow_empty and not repo.companies and not repo.errors:
        print(json.dumps({"ok": True, "errors": 0, "warnings": 0, "empty": True}, ensure_ascii=False))
        return 0
    issues = validate_repo(repo)
    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity != "error"]
    if args.json:
        print(json.dumps({"ok": not errors, "errors": len(errors), "warnings": len(warnings), "issues": [asdict(i) for i in issues]}, ensure_ascii=False, indent=2))
    else:
        for issue in issues:
            print(issue.line())
        print(f"{'OK' if not errors else 'FAILED'}: {len(errors)} error(s), {len(warnings)} warning(s) — {args.root}")
    return 0 if not errors else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
