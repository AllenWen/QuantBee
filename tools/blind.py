"""Blind research packages: inputs with no price, valuation or prior-research anchors.

Honesty limitation: a public Git repository cannot prove what a researcher has
or has not seen elsewhere.  The package removes anchors from the *inputs*, and
every research record must declare one of ``declared_blind``, ``price_known``
or ``price_unknown``.  No absolute isolation is claimed.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from .repo import Repo
from .util import parse_date, parse_dt, sha256_file, sha256_json, try_parse_dt

BLIND_LIMITATIONS = (
    "公开仓库无法证明研究者从未在别处看过报价或他人估值；本包只保证研究输入不含价格、市场估值、折价、前人估值及目标价。"
    "研究记录必须如实声明状态：declared_blind（声明盲估）、price_known（已知价格）或 price_unknown（未知）。"
)
EXCLUSIONS = [
    "market prices / quotes / FX",
    "market capitalisation and valuation multiples",
    "margin of safety and target prices",
    "prior research valuations and reviewer conclusions",
    "published leaderboards and alerts",
]


def _cutoff_end(data_cutoff: str) -> datetime:
    d = parse_date(data_cutoff)
    return datetime(d.year, d.month, d.day, 23, 59, 59)


def _effective_fundamentals(repo: Repo, company_id: str, cutoff: datetime) -> list[dict]:
    out = []
    for f in sorted(repo.filings.get(company_id, []), key=lambda x: str(x.get("filing_id"))):
        pub = try_parse_dt(f.get("published_at"))
        if pub is None or pub.replace(tzinfo=None) > cutoff:
            continue
        values = dict(f.get("values") or {})
        applied_corrections = []
        for corr in f.get("corrections") or []:
            cdt = try_parse_dt(corr.get("published_at"))
            if cdt is None or cdt.replace(tzinfo=None) > cutoff:
                continue
            values.update(corr.get("fields") or {})
            applied_corrections.append({"published_at": corr.get("published_at"), "reason": corr.get("reason")})
        out.append({
            "filing_id": f.get("filing_id"), "form": f.get("form"), "period": f.get("period"), "period_end": f.get("period_end"),
            "published_at": f.get("published_at"), "period_type": f.get("period_type"), "basis": f.get("basis"),
            "currency": f.get("currency"), "unit": f.get("unit"), "values": values, "applied_corrections": applied_corrections,
        })
    return out


def build_blind_package(
    repo: Repo,
    company_id: str,
    task: dict | None,
    data_cutoff: str,
    generated_at: datetime,
    *,
    package_id: str | None = None,
) -> dict[str, Any]:
    company = repo.companies.get(company_id)
    if company is None:
        raise ValueError(f"公司 {company_id} 不存在")
    cutoff = _cutoff_end(data_cutoff)
    allowed = set(repo.config.get("allowed_source_types", []))
    enabled = repo.enabled_sources()
    facts = []
    for fid, fact in sorted(repo.facts.items()):
        if fact.get("company_id") != company_id:
            continue
        if fact.get("source_id") not in enabled:
            continue
        pdt = try_parse_dt(fact.get("published_at"))
        if pdt is None or pdt.replace(tzinfo=None) > cutoff:
            continue
        facts.append({"fact_id": fid, **{k: v for k, v in fact.items() if k != "fact_id"}})
    source_ids = sorted({f.get("source_id") for f in facts if f.get("source_id")})
    sources = []
    for sid in source_ids:
        src = repo.sources.get(sid)
        if src and src.get("source_type") in allowed:
            sources.append(src)
    fundamentals = _effective_fundamentals(repo, company_id, cutoff)

    # Manifest hashes only the inputs actually included (no market/published/research).
    manifest_paths: list[str] = []
    for sec in repo.securities_for(company_id):
        manifest_paths.append(f"universe/securities/{sec.get('security_id')}.json")
    manifest_paths.append(f"universe/companies/{company_id}.json")
    for f in fundamentals:
        manifest_paths.append(f"fundamentals/{company_id}/filings/{f.get('filing_id')}.json")
    for sid in source_ids:
        manifest_paths.append(f"evidence/sources/{sid}.json")
    for fact in facts:
        manifest_paths.append(f"evidence/facts/{fact.get('fact_id')}.json")
    manifest = []
    for rel in sorted(set(manifest_paths)):
        path = repo.root / rel
        if path.exists():
            manifest.append({"path": rel, "sha256": sha256_file(path)})

    safe_task = None
    if isinstance(task, dict):
        # Keep the question and what evidence is missing; drop claimant, status,
        # prior research references and any conclusion-bearing material strings.
        safe_task = {
            "task_id": task.get("task_id"), "question": task.get("question"), "task_type": task.get("task_type"),
            "missing_evidence": task.get("missing_evidence") or [],
            "acceptance_criteria": task.get("acceptance_criteria") if task.get("blind") else "按盲估协议提交：只依据本包内的公开披露输入；关键数字定位到来源、页码/表项、单位、报告期与公开日；模型假设写入 draft 并由引擎计算。",
        }
    safe_company = {
        k: company.get(k) for k in ("company_id", "name", "short_name", "industry", "industry_class", "company_type", "company_type_rationale", "jurisdiction", "functional_currency", "description", "data_status")
    }
    safe_company["securities"] = [
        {k: s.get(k) for k in ("security_id", "code", "name", "market", "currency", "is_primary", "share_ratio", "listed_at", "security_type", "stock_connect", "stock_connect_effective_date")}
        for s in repo.securities_for(company_id)
    ]
    package = {
        "schema_version": "1.0",
        "package_type": "blind_research_package",
        "package_id": package_id or f"blind_{company_id}_{data_cutoff}",
        "company_id": company_id,
        "task_id": (task or {}).get("task_id"),
        "generated_at": generated_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_cutoff": data_cutoff,
        "company": safe_company,
        "task": safe_task,
        "fundamentals": fundamentals,
        "evidence": {"sources": sources, "facts": facts},
        "exclusions": list(EXCLUSIONS),
        "limitations": BLIND_LIMITATIONS,
        "input_manifest": manifest,
    }
    package["content_digest"] = sha256_json(package)
    return package


def verify_package_digest(package: dict) -> bool:
    return package.get("content_digest") == sha256_json({k: v for k, v in package.items() if k != "content_digest"})
