"""Load a QuantBee data root into memory.  Read-only; no hidden latest pointers."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .util import iter_json_files, read_json

DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": "1.0",
    "data_mode": "real",
    "math_engine_version": "qb-math-1.0.0",
    "a_group": {"min_margin_of_safety": 0.30, "threshold_status": "demonstration_only_unvalidated"},
    "freshness": {"max_price_age_days": 7, "max_fx_age_days": 7, "max_research_age_days": 400},
    "valuation_not_applicable_industry_classes": ["bank", "insurance", "broker", "diversified_financial", "real_estate_development"],
    "allowed_source_types": ["statutory_filing", "filing_notes", "exchange_inquiry", "exchange_reply", "regulatory_record", "company_ir_official", "official_industry_statistics"],
    "forbidden_source_types": ["financial_news", "self_media", "forum", "sell_side_research", "target_price", "other"],
    "task_auto_limit_uncovered": 250,
}


@dataclass
class Repo:
    root: Path
    config: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_CONFIG))
    companies: dict[str, dict] = field(default_factory=dict)
    securities: dict[str, dict] = field(default_factory=dict)
    filings: dict[str, list[dict]] = field(default_factory=dict)
    price_snapshots: list[dict] = field(default_factory=list)
    fx_snapshots: list[dict] = field(default_factory=list)
    sources: dict[str, dict] = field(default_factory=dict)
    facts: dict[str, dict] = field(default_factory=dict)
    disabled_sources: dict[str, dict] = field(default_factory=dict)
    research: dict[str, list[dict]] = field(default_factory=dict)
    reviews: dict[str, list[dict]] = field(default_factory=dict)
    adjudications: dict[str, list[dict]] = field(default_factory=dict)
    task_issues: list[dict] = field(default_factory=list)
    claims: list[dict] = field(default_factory=list)
    releases: list[dict] = field(default_factory=list)
    deliveries: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @classmethod
    def load(cls, root: str | Path) -> "Repo":
        root = Path(root)
        repo = cls(root=root)
        if not root.exists():
            repo.errors.append(f"数据目录不存在：{root}")
            return repo

        def load_one(path: Path, label: str) -> Any | None:
            try:
                return read_json(path)
            except Exception as exc:  # noqa: BLE001 - report invalid JSON as data error
                repo.errors.append(f"{label}: 无法读取 JSON ({exc})")
                return None

        config_path = root / "config.json"
        if config_path.exists():
            data = load_one(config_path, "config.json")
            if isinstance(data, dict):
                merged = dict(DEFAULT_CONFIG)
                merged.update(data)
                merged["a_group"] = {**DEFAULT_CONFIG["a_group"], **(data.get("a_group") or {})}
                merged["freshness"] = {**DEFAULT_CONFIG["freshness"], **(data.get("freshness") or {})}
                repo.config = merged
        else:
            repo.errors.append("缺少 config.json；使用默认配置")

        for path in iter_json_files(root / "universe" / "companies"):
            data = load_one(path, str(path.relative_to(root)))
            if isinstance(data, dict) and isinstance(data.get("company_id"), str):
                if data["company_id"] in repo.companies:
                    repo.errors.append(f"重复 company_id：{data['company_id']} ({path})")
                repo.companies[data["company_id"]] = data
        for path in iter_json_files(root / "universe" / "securities"):
            data = load_one(path, str(path.relative_to(root)))
            if isinstance(data, dict) and isinstance(data.get("security_id"), str):
                if data["security_id"] in repo.securities:
                    repo.errors.append(f"重复 security_id：{data['security_id']} ({path})")
                repo.securities[data["security_id"]] = data

        fund_dir = root / "fundamentals"
        if fund_dir.exists():
            for company_dir in sorted(p for p in fund_dir.iterdir() if p.is_dir() and p.name != "imports"):
                repo.filings.setdefault(company_dir.name, [])
                for path in iter_json_files(company_dir / "filings"):
                    data = load_one(path, str(path.relative_to(root)))
                    if isinstance(data, dict):
                        repo.filings[company_dir.name].append(data)

        for path in iter_json_files(root / "market" / "prices"):
            data = load_one(path, str(path.relative_to(root)))
            if isinstance(data, dict):
                repo.price_snapshots.append(data)
        for path in iter_json_files(root / "market" / "fx"):
            data = load_one(path, str(path.relative_to(root)))
            if isinstance(data, dict):
                repo.fx_snapshots.append(data)
        repo.price_snapshots.sort(key=lambda s: str(s.get("as_of", "")))
        repo.fx_snapshots.sort(key=lambda s: str(s.get("as_of", "")))

        for path in iter_json_files(root / "evidence" / "sources"):
            data = load_one(path, str(path.relative_to(root)))
            if isinstance(data, dict) and isinstance(data.get("source_id"), str):
                repo.sources[data["source_id"]] = data
        for path in iter_json_files(root / "evidence" / "facts"):
            data = load_one(path, str(path.relative_to(root)))
            if isinstance(data, dict) and isinstance(data.get("fact_id"), str):
                repo.facts[data["fact_id"]] = data
        for path in iter_json_files(root / "evidence" / "disabled"):
            data = load_one(path, str(path.relative_to(root)))
            if isinstance(data, dict) and isinstance(data.get("source_id"), str):
                repo.disabled_sources[data["source_id"]] = data

        research_dir = root / "research"
        if research_dir.exists():
            for company_dir in sorted(p for p in research_dir.iterdir() if p.is_dir()):
                cid = company_dir.name
                repo.research.setdefault(cid, [])
                repo.reviews.setdefault(cid, [])
                repo.adjudications.setdefault(cid, [])
                for path in sorted(company_dir.glob("*.json")):
                    data = load_one(path, str(path.relative_to(root)))
                    if isinstance(data, dict):
                        data["_path"] = str(path.relative_to(root))
                        repo.research[cid].append(data)
                for path in iter_json_files(company_dir / "reviews"):
                    data = load_one(path, str(path.relative_to(root)))
                    if isinstance(data, dict):
                        data["_path"] = str(path.relative_to(root))
                        repo.reviews[cid].append(data)
                for path in iter_json_files(company_dir / "adjudications"):
                    data = load_one(path, str(path.relative_to(root)))
                    if isinstance(data, dict):
                        data["_path"] = str(path.relative_to(root))
                        repo.adjudications[cid].append(data)

        for path in iter_json_files(root / "tasks" / "issues"):
            data = load_one(path, str(path.relative_to(root)))
            if isinstance(data, dict):
                repo.task_issues.append(data)
        for path in iter_json_files(root / "tasks" / "claims"):
            data = load_one(path, str(path.relative_to(root)))
            if isinstance(data, dict):
                repo.claims.append(data)
        for path in iter_json_files(root / "tasks" / "releases"):
            data = load_one(path, str(path.relative_to(root)))
            if isinstance(data, dict):
                repo.releases.append(data)
        for path in iter_json_files(root / "tasks" / "deliveries"):
            data = load_one(path, str(path.relative_to(root)))
            if isinstance(data, dict):
                repo.deliveries.append(data)
        return repo

    # ---- convenience helpers -------------------------------------------------
    def securities_for(self, company_id: str) -> list[dict]:
        out = [s for s in self.securities.values() if s.get("company_id") == company_id]
        out.sort(key=lambda s: (not bool(s.get("is_primary")), str(s.get("security_id"))))
        return out

    def research_for(self, company_id: str) -> list[dict]:
        return sorted(self.research.get(company_id, []), key=lambda r: (str(r.get("created_at")), str(r.get("research_id"))))

    def reviews_for(self, company_id: str) -> list[dict]:
        return sorted(self.reviews.get(company_id, []), key=lambda r: (str(r.get("created_at")), str(r.get("review_id"))))

    def adjudications_for(self, company_id: str) -> list[dict]:
        return sorted(self.adjudications.get(company_id, []), key=lambda r: (str(r.get("created_at")), str(r.get("adjudication_id"))))

    def filing_series(self, company_id: str) -> list[dict]:
        return sorted(self.filings.get(company_id, []), key=lambda f: (str(f.get("period_end", "")), str(f.get("published_at", "")), str(f.get("filing_id", ""))))

    def enabled_sources(self) -> set[str]:
        return {sid for sid, src in self.sources.items() if src.get("source_type") in set(self.config.get("allowed_source_types", [])) and sid not in self.disabled_sources}
