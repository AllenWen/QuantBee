"""Task tavern CLI: list questions, claim, renew, release, deliver.

    python -m tools.tasks list
    python -m tools.tasks claim <task_id> --agent my-agent --hours 72
    python -m tools.tasks renew <task_id> --agent my-agent --hours 72
    python -m tools.tasks release <claim_id> --agent my-agent
    python -m tools.tasks deliver <task_id> --claim-id <id> --agent my-agent --research-id <rid> --summary "..."

Git is the coordination layer: records are append-only JSON files.  A claim is
checked against the current baseline on disk.  An offline clone cannot provide
a global lock; if two offline claims collide on main, the first effective claim
wins and the later claim's work can be preserved as independent research.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .publisher import Publisher, TASK_TYPE_LABELS, parse_as_of
from .repo import Repo
from .task_state import active_chain
from .util import iso, parse_dt, try_parse_dt, write_json


def _git_head(base_ref: str) -> str:
    try:
        out = subprocess.run(["git", "rev-parse", base_ref], capture_output=True, text=True, timeout=10, check=False)
        return out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else "unversioned"
    except Exception:
        return "unversioned"


def _now(value: str | None) -> datetime:
    if value:
        return parse_as_of(value)
    return datetime.now(timezone.utc).replace(microsecond=0)


def _load_tasks(data_root: str, at: datetime) -> tuple[Repo, list[dict], list[dict], list[dict], list[dict]]:
    repo = Repo.load(data_root)
    pub = Publisher(repo, at)
    snap = pub.run()
    return repo, snap["tasks"]["tasks"], repo.claims, repo.releases, repo.deliveries


def _find_task(tasks: list[dict], task_id: str) -> dict | None:
    return next((t for t in tasks if t.get("task_id") == task_id), None)


def _short_id(prefix: str, *parts) -> str:
    return prefix + hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:10]


def cmd_list(args) -> int:
    at = _now(args.now)
    _, tasks, *_ = _load_tasks(args.data_root, at)
    if args.company:
        tasks = [t for t in tasks if t["company_id"] == args.company]
    if args.open:
        tasks = [t for t in tasks if t["status"] == "open"]
    if args.json:
        print(json.dumps(tasks, ensure_ascii=False, indent=2))
        return 0
    if not tasks:
        print("暂无可列出的问题。")
        return 0
    print(f"问题酒馆 · 时点 {iso(at)} · 共 {len(tasks)} 个问题（按优先级：争议/证据缺口 → 过期研究 → 未覆盖）\n")
    for t in tasks:
        hold = f"持有人 {t['claimant']}，至 {t['expires_at']}" if t.get("claimant") else "无人领取"
        print(f"[{t['priority']:>3}] {t['task_id']}  {t['status_label']} · {TASK_TYPE_LABELS.get(t['task_type'], t['task_type'])} · {t['company_name']} · {hold}")
        print(f"      {t['question']}")
        print(f"      所缺证据：{'；'.join(t.get('missing_evidence') or [])}")
        if t["status"] == "open":
            print(f"      领取：python -m tools.tasks claim {t['task_id']} --agent <你的agent-id> --hours 72")
        print()
    return 0


def cmd_show(args) -> int:
    at = _now(args.now)
    _, tasks, *_ = _load_tasks(args.data_root, at)
    t = _find_task(tasks, args.task_id)
    if t is None:
        print(f"问题 {args.task_id} 不存在。", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(t, ensure_ascii=False, indent=2))
        return 0
    for key in ("task_id", "question", "company_id", "company_name", "task_type", "task_type_label", "status", "status_label", "claimant", "claimed_at", "expires_at", "claim_id", "priority", "blind", "origin_label", "acceptance_criteria", "result_refs"):
        print(f"{key}: {t.get(key)}")
    print("materials:")
    for m in t.get("materials") or []:
        print(f"  - {m}")
    print("missing_evidence:")
    for m in t.get("missing_evidence") or []:
        print(f"  - {m}")
    if t.get("claim_history"):
        print("claim_history:")
        for c in t["claim_history"]:
            print(f"  - {c}")
    if t.get("conflicts"):
        print("conflicts (offline collisions; first effective claim on main wins):")
        for c in t["conflicts"]:
            print(f"  - {c}")
    if t["status"] == "open":
        print(f"\n领取：python -m tools.tasks claim {t['task_id']} --agent <你的agent-id> --hours 72")
    return 0


def cmd_claim(args) -> int:
    at = _now(args.now)
    repo, tasks, *_ = _load_tasks(args.data_root, at)
    t = _find_task(tasks, args.task_id)
    if t is None:
        print(f"问题 {args.task_id} 不存在。", file=sys.stderr)
        return 1
    if t["status"] != "open":
        holder = t.get("claimant") or "—"
        print(f"无法领取：当前状态为 {t['status_label']}（{t['status']}），持有人 {holder}，有效期至 {t.get('expires_at')}。主分支以首个生效认领为准；如你是原持有人请用 renew，冲突时请保留工作并转为独立研究。", file=sys.stderr)
        return 1
    claim_id = _short_id("claim_", args.task_id, args.agent_id, at.isoformat(), args.nonce)
    expires = at + timedelta(hours=float(args.hours))
    claim = {
        "schema_version": "1.0", "claim_id": claim_id, "task_id": args.task_id, "agent_id": args.agent_id,
        "claimed_at": iso(at), "expires_at": iso(expires), "base_commit": args.base_commit or _git_head(args.base_ref), "renewal_of": None,
    }
    out = Path(args.data_root) / "tasks" / "claims" / f"{claim_id}.json"
    if out.exists():
        print(f"认领记录已存在：{out}", file=sys.stderr)
        return 1
    write_json(out, claim)
    print(json.dumps({"ok": True, "claim": claim, "path": str(out), "note": "提交 PR 后以共享主分支首次生效的认领为准；离线副本不能提供全局锁。"}, ensure_ascii=False, indent=2))
    return 0


def cmd_renew(args) -> int:
    at = _now(args.now)
    repo, tasks, claims, releases, _ = _load_tasks(args.data_root, at)
    t = _find_task(tasks, args.task_id)
    if t is None:
        print(f"问题 {args.task_id} 不存在。", file=sys.stderr)
        return 1
    claims_f = [c for c in claims if (try_parse_dt(c.get("claimed_at")) or at) <= at]
    rel_f = [r for r in releases if (try_parse_dt(r.get("released_at")) or at) <= at]
    holder, _ = active_chain(claims_f, rel_f, args.task_id, at)
    if holder is None or holder["agent_id"] != args.agent_id:
        print("无法续领：当前没有由你持有的有效认领（已过期需重新 claim）。", file=sys.stderr)
        return 1
    claim_id = _short_id("claim_", args.task_id, args.agent_id, at.isoformat(), args.nonce)
    expires = at + timedelta(hours=float(args.hours))
    claim = {
        "schema_version": "1.0", "claim_id": claim_id, "task_id": args.task_id, "agent_id": args.agent_id,
        "claimed_at": iso(at), "expires_at": iso(expires), "base_commit": args.base_commit or _git_head(args.base_ref), "renewal_of": holder["head_id"],
    }
    out = Path(args.data_root) / "tasks" / "claims" / f"{claim_id}.json"
    write_json(out, claim)
    print(json.dumps({"ok": True, "claim": claim, "path": str(out), "previous_claim_id": holder["head_id"]}, ensure_ascii=False, indent=2))
    return 0


def cmd_release(args) -> int:
    at = _now(args.now)
    repo = Repo.load(args.data_root)
    claim = next((c for c in repo.claims if c.get("claim_id") == args.claim_id), None)
    if claim is None:
        print(f"认领 {args.claim_id} 不存在。", file=sys.stderr)
        return 1
    if claim.get("agent_id") != args.agent_id:
        print("只能释放自己持有的认领。", file=sys.stderr)
        return 1
    claims_f = [c for c in repo.claims if (try_parse_dt(c.get("claimed_at")) or at) <= at]
    rel_f = [r for r in repo.releases if (try_parse_dt(r.get("released_at")) or at) <= at]
    holder, _ = active_chain(claims_f, rel_f, claim["task_id"], at)
    if holder is None or claim["claim_id"] not in holder["claim_ids"] or holder["head_id"] != claim["claim_id"]:
        print("只能释放当前有效的认领（续领后的旧 claim 或已过期 claim 无需释放）。", file=sys.stderr)
        return 1
    rel_id = _short_id("rel_", args.claim_id, args.agent_id, at.isoformat())
    rec = {"schema_version": "1.0", "release_id": rel_id, "claim_id": args.claim_id, "task_id": claim["task_id"], "agent_id": args.agent_id, "released_at": iso(at), "reason": args.reason}
    out = Path(args.data_root) / "tasks" / "releases" / f"{rel_id}.json"
    write_json(out, rec)
    print(json.dumps({"ok": True, "release": rec, "path": str(out)}, ensure_ascii=False, indent=2))
    return 0


def cmd_deliver(args) -> int:
    at = _now(args.now)
    repo = Repo.load(args.data_root)
    claim = next((c for c in repo.claims if c.get("claim_id") == args.claim_id), None)
    if claim is None:
        print(f"认领 {args.claim_id} 不存在。", file=sys.stderr)
        return 1
    if claim.get("agent_id") != args.agent_id or claim.get("task_id") != args.task_id:
        print("交付必须由该任务的认领持有人提交，且 task_id 与认领一致。", file=sys.stderr)
        return 1
    claims_f = [c for c in repo.claims if (try_parse_dt(c.get("claimed_at")) or at) <= at]
    rel_f = [r for r in repo.releases if (try_parse_dt(r.get("released_at")) or at) <= at]
    holder, _ = active_chain(claims_f, rel_f, args.task_id, at)
    if holder is None or holder["head_id"] != args.claim_id:
        print("认领已过期、已释放或不是当前续领头记录，无法交付。", file=sys.stderr)
        return 1
    for rid in args.research_id:
        found = any(r.get("research_id") == rid for recs in repo.research.values() for r in recs)
        if not found:
            print(f"研究 {rid} 尚未提交到 data/research/，无法交付。", file=sys.stderr)
            return 1
    dlv_id = _short_id("dlv_", args.task_id, args.claim_id, at.isoformat())
    rec = {
        "schema_version": "1.0", "delivery_id": dlv_id, "task_id": args.task_id, "claim_id": args.claim_id, "agent_id": args.agent_id,
        "submitted_at": iso(at), "summary": args.summary, "research_ids": args.research_id, "evidence_fact_ids": args.fact_id or [],
    }
    out = Path(args.data_root) / "tasks" / "deliveries" / f"{dlv_id}.json"
    write_json(out, rec)
    print(json.dumps({"ok": True, "delivery": rec, "path": str(out), "next": "独立复核人需另建复核文件；待复核状态由发布器推导。"}, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QuantBee task tavern CLI")
    parser.add_argument("--data-root", default="data", help="data root (default: data)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("list", help="list questions")
    p.add_argument("--open", action="store_true")
    p.add_argument("--company", default=None)
    p.add_argument("--json", action="store_true")
    p.add_argument("--now", default=None)
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("show", help="show one question")
    p.add_argument("task_id")
    p.add_argument("--json", action="store_true")
    p.add_argument("--now", default=None)
    p.set_defaults(func=cmd_show)

    for name, fn in (("claim", cmd_claim), ("renew", cmd_renew)):
        p = sub.add_parser(name, help=f"{name} a task")
        p.add_argument("task_id")
        p.add_argument("--agent", "--agent-id", dest="agent_id", required=True)
        p.add_argument("--hours", type=float, default=72.0)
        p.add_argument("--now", default=None)
        p.add_argument("--base-ref", default="HEAD")
        p.add_argument("--base-commit", default=None)
        p.add_argument("--nonce", default="")
        p.set_defaults(func=fn)

    p = sub.add_parser("release", help="release a claim")
    p.add_argument("claim_id")
    p.add_argument("--agent", "--agent-id", dest="agent_id", required=True)
    p.add_argument("--reason", default="released by holder")
    p.add_argument("--now", default=None)
    p.set_defaults(func=cmd_release)

    p = sub.add_parser("deliver", help="deliver research for a claim")
    p.add_argument("task_id")
    p.add_argument("--claim-id", required=True)
    p.add_argument("--agent", "--agent-id", dest="agent_id", required=True)
    p.add_argument("--research-id", action="append", required=True)
    p.add_argument("--fact-id", action="append", default=[])
    p.add_argument("--summary", required=True)
    p.add_argument("--now", default=None)
    p.set_defaults(func=cmd_deliver)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
