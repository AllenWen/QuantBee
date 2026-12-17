"""Researcher CLI: prepare blind inputs → run model → freeze → submit.

    python -m tools.research prepare --company-id C --task-id T --data-cutoff 2026-01-20 --out blind.json
    python -m tools.research run-model --input assumptions.json --out valuation.json
    python -m tools.research freeze --root data --package blind.json --draft draft.json --created-at 2026-01-20T08:00:00Z --out research.json
    python -m tools.research submit --root data --record research.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .blind import BLIND_LIMITATIONS, build_blind_package
from .math_kit import ENGINE_VERSION, ValuationError, compute_valuation
from .publisher import Publisher, parse_as_of
from .repo import Repo
from .util import keys_present, parse_date, read_json, try_parse_dt, write_json
from .validate import BLIND_FORBIDDEN_KEYS, Validator, validate_repo

DRAFT_ONLY_KEYS = {
    "research_id", "company_id", "author", "organization", "kind", "prior_version", "target_research_id",
    "company_type", "company_type_rationale", "investment_route", "route_rationale", "thesis", "why_undervalued",
    "strongest_counter_evidence", "key_unknowns", "memo", "evidence_fact_ids", "model", "scenarios", "risk_flags",
    "open_questions", "next_verification_conditions", "b_route", "notes", "blind_status",
}
REQUIRED_DRAFT_KEYS = [
    "research_id", "company_id", "author", "organization", "kind", "company_type", "company_type_rationale",
    "investment_route", "route_rationale", "thesis", "why_undervalued", "strongest_counter_evidence", "key_unknowns",
    "memo", "evidence_fact_ids", "next_verification_conditions",
]


def cmd_prepare(args) -> int:
    root = Path(args.root)
    repo = Repo.load(root)
    at = parse_as_of(args.as_of)
    snap = Publisher(repo, at).run()
    task = next((t for t in snap["tasks"]["tasks"] if t.get("task_id") == args.task_id), None) if args.task_id else None
    if args.task_id and task is None:
        print(f"问题 {args.task_id} 不存在。请先运行 python -m tools.tasks list", file=sys.stderr)
        return 1
    cutoff = args.data_cutoff or at.date().isoformat()
    try:
        parse_date(cutoff)
    except Exception:
        print("--data-cutoff 必须是 YYYY-MM-DD", file=sys.stderr)
        return 1
    if task and task.get("company_id") != args.company_id:
        print(f"问题 {args.task_id} 属于 {task.get('company_id')}，与 --company-id 不一致。", file=sys.stderr)
        return 1
    package = build_blind_package(repo, args.company_id, task, cutoff, at, package_id=args.package_id)
    # Self-check: the generated package must not leak anchors.
    leaks = keys_present(package, BLIND_FORBIDDEN_KEYS)
    if leaks:
        print(f"内部错误：盲估包包含禁用字段 {leaks}", file=sys.stderr)
        return 2
    write_json(Path(args.out), package)
    print(json.dumps({
        "ok": True, "out": args.out, "package_id": package["package_id"], "content_digest": package["content_digest"],
        "company_id": args.company_id, "task_id": args.task_id, "data_cutoff": cutoff,
        "facts": len(package["evidence"]["facts"]), "fundamentals": len(package["fundamentals"]),
        "exclusions": package["exclusions"],
        "limitations": BLIND_LIMITATIONS,
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_run_model(args) -> int:
    model = read_json(Path(args.input))
    try:
        result = compute_valuation(model, args.industry_class)
    except ValuationError as exc:
        print(f"MODEL_INVALID {exc}", file=sys.stderr)
        return 2
    text = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(json.dumps({"ok": True, "out": args.out, "status": result.get("status"), "value_per_share": result.get("value_per_share"), "currency": result.get("currency"), "engine_version": result.get("engine_version")}, ensure_ascii=False))
    else:
        print(text)
    return 0


def cmd_freeze(args) -> int:
    root = Path(args.root)
    repo = Repo.load(root)
    package = read_json(Path(args.package))
    draft = read_json(Path(args.draft))
    # Package validation is independent of repo-wide validation issues.
    v = Validator(repo)
    v.issues = []
    v.validate_blind_package(package, path=str(args.package))
    if any(i.severity == "error" for i in v.issues):
        for i in v.issues:
            print(i.line(), file=sys.stderr)
        print("冻结失败：盲估包校验未通过。", file=sys.stderr)
        return 2
    if not isinstance(draft, dict):
        print("draft 必须是 JSON 对象", file=sys.stderr)
        return 2
    missing = [k for k in REQUIRED_DRAFT_KEYS if k not in draft]
    if missing:
        print(f"draft 缺少字段：{missing}", file=sys.stderr)
        return 2
    unknown = sorted(set(draft) - DRAFT_ONLY_KEYS)
    if unknown:
        print(f"draft 含未知字段（避免夹带价格/估值锚）：{unknown}", file=sys.stderr)
        return 2
    if draft.get("company_id") != package.get("company_id"):
        print("draft.company_id 与盲估包不一致。", file=sys.stderr)
        return 2
    forbidden = BLIND_FORBIDDEN_KEYS - {"valuation"}  # "valuation" is rejected explicitly below
    leaks = keys_present(draft, forbidden)
    if leaks:
        print(f"draft 含价格/估值锚字段，不能用于盲估冻结：{leaks}", file=sys.stderr)
        return 2
    if "scenario_valuations" in draft or "valuation" in draft:
        print("draft 不得自带 valuation/scenario_valuations；结果只能由引擎计算。", file=sys.stderr)
        return 2
    created = try_parse_dt(args.created_at)
    if created is None:
        print("--created-at 必须是 ISO 时间（例如 2026-01-20T08:00:00Z）", file=sys.stderr)
        return 2
    pkg_generated = try_parse_dt(package.get("generated_at"))
    if pkg_generated and created < pkg_generated:
        print("--created-at 不能早于盲估包生成时间。", file=sys.stderr)
        return 2
    company = repo.companies.get(draft["company_id"])
    if company is None:
        print(f"公司 {draft['company_id']} 不存在于 {root}", file=sys.stderr)
        return 2
    model = draft.get("model")
    scenarios = draft.get("scenarios") or {}
    try:
        valuation = compute_valuation(model, company.get("industry_class"))
        scenario_valuations = {name: compute_valuation(m, company.get("industry_class")) for name, m in scenarios.items()}
    except ValuationError as exc:
        print(f"MODEL_INVALID {exc}", file=sys.stderr)
        return 2
    blind_status = args.blind_status or draft.get("blind_status") or "declared_blind"
    if blind_status not in ("declared_blind", "price_known", "price_unknown"):
        print("blind_status 必须是 declared_blind / price_known / price_unknown", file=sys.stderr)
        return 2
    record = {
        "schema_version": "1.0",
        "research_id": draft["research_id"], "company_id": draft["company_id"], "author": draft["author"], "organization": draft["organization"],
        "created_at": created.strftime("%Y-%m-%dT%H:%M:%SZ"), "data_cutoff": package["data_cutoff"],
        "prior_version": draft.get("prior_version"), "kind": draft["kind"], "company_type": draft["company_type"],
        "company_type_rationale": draft["company_type_rationale"], "investment_route": draft["investment_route"],
        "route_rationale": draft["route_rationale"], "thesis": draft["thesis"], "why_undervalued": draft["why_undervalued"],
        "strongest_counter_evidence": draft["strongest_counter_evidence"], "key_unknowns": draft["key_unknowns"],
        "memo": draft["memo"], "evidence_fact_ids": draft["evidence_fact_ids"], "model": model, "valuation": valuation,
        "risk_flags": draft.get("risk_flags") or [], "open_questions": draft.get("open_questions") or [],
        "next_verification_conditions": draft["next_verification_conditions"],
        "blind": {"status": blind_status, "package_digest": package.get("content_digest") if blind_status == "declared_blind" else package.get("content_digest"), "limitations": BLIND_LIMITATIONS},
        "engine_version": ENGINE_VERSION, "target_research_id": draft.get("target_research_id"), "b_route": draft.get("b_route"),
        "scenarios": scenarios, "scenario_valuations": scenario_valuations, "notes": draft.get("notes"),
    }
    write_json(Path(args.out), record)
    print(json.dumps({
        "ok": True, "out": args.out, "research_id": record["research_id"], "blind_status": blind_status,
        "package_digest": record["blind"]["package_digest"], "engine_version": ENGINE_VERSION,
        "valuation": {"status": valuation.get("status"), "value_per_share": valuation.get("value_per_share"), "equity_value": valuation.get("equity_value"), "currency": valuation.get("currency"), "applicable": valuation.get("applicable")},
        "scenarios": {k: {"status": v.get("status"), "value_per_share": v.get("value_per_share"), "currency": v.get("currency")} for k, v in scenario_valuations.items()},
        "next": "检查后运行 python -m tools.research submit --root data --record <file>",
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_submit(args) -> int:
    root = Path(args.root)
    record = read_json(Path(args.record))
    cid, rid = record.get("company_id"), record.get("research_id")
    if not isinstance(cid, str) or not isinstance(rid, str):
        print("记录缺少 company_id 或 research_id", file=sys.stderr)
        return 2
    dest = root / "research" / cid / f"{rid}.json"
    if dest.exists():
        print(f"目标已存在，禁止覆盖历史：{dest}。请使用新的 research_id（追加版本）。", file=sys.stderr)
        return 1
    write_json(dest, record)
    issues = validate_repo(Repo.load(root))
    own = [i for i in issues if i.severity == "error" and i.path.startswith(f"research/{cid}/")]
    if own:
        for i in own:
            print(i.line(), file=sys.stderr)
        dest.unlink()
        print("提交失败：记录未通过校验，已撤回写入。", file=sys.stderr)
        return 1
    print(json.dumps({"ok": True, "written": str(dest), "errors_in_root": sum(1 for i in issues if i.severity == "error"), "next": "git add 后提交 PR；未经独立复核不会改变正式榜单。"}, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QuantBee researcher CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("prepare", help="build a blind research package (no price/valuation anchors)")
    p.add_argument("--root", default="data")
    p.add_argument("--company-id", required=True)
    p.add_argument("--task-id", default=None)
    p.add_argument("--data-cutoff", default=None)
    p.add_argument("--as-of", default=None, help="snapshot time used to reveal the task question (default now)")
    p.add_argument("--package-id", default=None)
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_prepare)

    p = sub.add_parser("run-model", help="run EPV/DCF on a JSON model")
    p.add_argument("--input", required=True)
    p.add_argument("--out", default=None)
    p.add_argument("--industry-class", default=None)
    p.set_defaults(func=cmd_run_model)

    p = sub.add_parser("freeze", help="compute valuation via engine and freeze a research record")
    p.add_argument("--root", default="data")
    p.add_argument("--package", required=True)
    p.add_argument("--draft", required=True)
    p.add_argument("--created-at", required=True)
    p.add_argument("--blind-status", default=None)
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_freeze)

    p = sub.add_parser("submit", help="append a frozen record under data/research (never overwrite)")
    p.add_argument("--root", default="data")
    p.add_argument("--record", required=True)
    p.set_defaults(func=cmd_submit)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
