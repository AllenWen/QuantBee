from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from conftest import apply_later, load, save
from tools import tasks as tasks_cli
from tools.math_kit import compute_valuation
from tools.publisher import _strip_blind, build_snapshot
from tools.repo import Repo
from tools.util import keys_present
from tools.validate import BLIND_FORBIDDEN_KEYS, validate_repo

TASK_JIA = "task_auto_c512914235"
TASK_YI = "task_auto_3678c17baa"
TASK_BING = "task_auto_c650ecc717"
E = "research/demo_jia_consumer/res_jia_e_supplement.json"


def run_cli(root: Path, *args: str) -> int:
    return tasks_cli.main(["--data-root", str(root), *args])


def task_at(root: Path, task_id: str, at: str) -> dict:
    snap = build_snapshot(root, at)
    return next(t for t in snap["tasks"]["tasks"] if t["task_id"] == task_id)


def only_claim_ids(root: Path) -> list[str]:
    return sorted(p.stem for p in (root / "tasks/claims").glob("*.json"))


def test_claim_renew_release_timeout_and_reclaim_lifecycle(demo_root: Path, capsys):
    # Claim the highest-priority open question for Jia.
    assert run_cli(demo_root, "claim", TASK_JIA, "--agent", "agent-x", "--hours", "24", "--now", "2026-01-21T12:00:00Z") == 0
    capsys.readouterr()
    assert len(only_claim_ids(demo_root)) == 1
    claim1 = only_claim_ids(demo_root)[0]
    t = task_at(demo_root, TASK_JIA, "2026-01-21T15:00:00Z")
    assert t["status"] == "in_progress" and t["status_label"] == "研究中"
    assert t["claimant"] == "agent-x" and t["claim_id"] == claim1
    assert t["expires_at"] == "2026-01-22T12:00:00Z"
    assert t["claimed_at"] == "2026-01-21T12:00:00Z"

    # A second agent cannot claim while the holder's window is valid (checked against current baseline).
    assert run_cli(demo_root, "claim", TASK_JIA, "--agent", "agent-y", "--hours", "24", "--now", "2026-01-21T13:00:00Z") == 1
    err = capsys.readouterr().err
    assert "主分支以首个生效认领为准" in err
    assert len(only_claim_ids(demo_root)) == 1

    # Only the holder can renew; renewal extends the same chain without self-conflict.
    assert run_cli(demo_root, "renew", TASK_JIA, "--agent", "agent-y", "--hours", "48", "--now", "2026-01-21T14:00:00Z") == 1
    assert run_cli(demo_root, "renew", TASK_JIA, "--agent", "agent-x", "--hours", "48", "--now", "2026-01-21T14:00:00Z") == 0
    capsys.readouterr()
    claims = only_claim_ids(demo_root)
    assert len(claims) == 2
    claim2 = next(c for c in claims if c != claim1)
    t = task_at(demo_root, TASK_JIA, "2026-01-21T15:00:00Z")
    assert t["status"] == "in_progress" and t["claim_id"] == claim2 and t["claimant"] == "agent-x"
    assert t["expires_at"] == "2026-01-23T14:00:00Z"
    assert t["claimed_at"] == "2026-01-21T12:00:00Z"  # chain keeps first effective start
    assert not [i for i in validate_repo(Repo.load(demo_root)) if i.code == "CLAIM_CONFLICT"]
    assert len(t["claim_history"]) == 1 and t["claim_history"][0]["claim_ids"] == [claim1, claim2]

    # Only the holder can release; after release the question is open again.
    assert run_cli(demo_root, "release", claim2, "--agent", "agent-y", "--now", "2026-01-21T16:00:00Z") == 1
    assert run_cli(demo_root, "release", claim1, "--agent", "agent-x", "--now", "2026-01-21T16:00:00Z") == 1  # superseded old claim
    assert run_cli(demo_root, "release", claim2, "--agent", "agent-x", "--reason", "需要其他证据", "--now", "2026-01-21T16:00:00Z") == 0
    capsys.readouterr()
    t = task_at(demo_root, TASK_JIA, "2026-01-21T17:00:00Z")
    assert t["status"] == "open" and t["claimant"] is None and t["claim_id"] is None
    assert t["claim_history"][0]["state"] == "released"

    # Re-claim for one hour, let it time out, then someone else may claim.
    assert run_cli(demo_root, "claim", TASK_JIA, "--agent", "agent-y", "--hours", "1", "--now", "2026-01-21T18:00:00Z") == 0
    capsys.readouterr()
    claim_y = task_at(demo_root, TASK_JIA, "2026-01-21T19:30:00Z")  # expired at 19:00, no active chain
    assert claim_y["status"] == "open" and claim_y["claimant"] is None
    assert run_cli(demo_root, "claim", TASK_JIA, "--agent", "agent-z", "--hours", "1", "--now", "2026-01-21T19:30:00Z") == 0
    capsys.readouterr()
    t = task_at(demo_root, TASK_JIA, "2026-01-21T19:45:00Z")
    assert t["status"] == "in_progress" and t["claimant"] == "agent-z"
    # Expired and new intervals do not overlap -> no claim conflict.
    assert not [i for i in validate_repo(Repo.load(demo_root)) if i.code == "CLAIM_CONFLICT"]


def test_offline_duplicate_claim_first_effective_wins_and_work_is_preserved(demo_root: Path):
    # z claims at 19:30 through the CLI (baseline had no competing claim).
    assert run_cli(demo_root, "claim", TASK_JIA, "--agent", "agent-z", "--hours", "1", "--now", "2026-01-21T19:30:00Z") == 0
    # w's claim was made offline against an older baseline and arrives later on main with an earlier timestamp.
    offline = {
        "schema_version": "1.0", "claim_id": "claim_offline_w", "task_id": TASK_JIA, "agent_id": "agent-w",
        "claimed_at": "2026-01-21T19:20:00Z", "expires_at": "2026-01-21T20:30:00Z", "base_commit": "offline-fork-base", "renewal_of": None,
    }
    save(demo_root / "tasks/claims/claim_offline_w.json", offline)
    t = task_at(demo_root, TASK_JIA, "2026-01-21T19:45:00Z")
    # First effective claim on main wins; the later overlapping claim is flagged, not silently dropped.
    assert t["status"] == "in_progress"
    assert t["claimant"] == "agent-w" and t["claim_id"] == "claim_offline_w"
    assert len(t["conflicts"]) == 1
    assert t["conflicts"][0]["agent_id"] == "agent-z"
    assert "转为独立研究" in t["conflicts"][0]["note"]
    # Both claim files and the agent's work are preserved.
    assert (demo_root / "tasks/claims/claim_offline_w.json").exists()
    assert any(c.get("agent_id") == "agent-z" for c in Repo.load(demo_root).claims)
    errors = [i for i in validate_repo(Repo.load(demo_root)) if i.severity == "error"]
    conflict_issue = next(i for i in errors if i.code == "CLAIM_CONFLICT")
    # Offline w started 10 minutes earlier, so on main w wins and the z claim already on disk is flagged.
    assert "claim_offline_w" not in conflict_issue.path
    assert conflict_issue.path.endswith(".json")


def test_delivery_review_statuses_pending_needs_evidence_completed(demo_root: Path, capsys):
    # A new research version authored by the claiming agent (appended, never overwriting E).
    rec = load(demo_root / E)
    rec = copy.deepcopy(rec)
    rec["research_id"] = "res_jia_task_delivery"
    rec["author"] = "agent-tasker"
    rec["organization"] = "任务交付组"
    rec["created_at"] = "2026-01-22T08:00:00Z"
    rec["data_cutoff"] = "2026-01-19"
    rec["prior_version"] = "res_jia_e_supplement"
    rec["target_research_id"] = "res_jia_e_supplement"
    rec["kind"] = "supplement"
    rec["thesis"] = "补证交付：二期剩余支出 1.05 亿元/年的逐年分布仍需生产线清单核对。"
    save(demo_root / "research/demo_jia_consumer/res_jia_task_delivery.json", rec)

    assert run_cli(demo_root, "claim", TASK_JIA, "--agent", "agent-tasker", "--hours", "24", "--now", "2026-01-22T07:00:00Z") == 0
    capsys.readouterr()
    claim_id = only_claim_ids(demo_root)[-1]
    # Deliver before the claim exists / by the wrong agent is impossible.
    assert run_cli(demo_root, "deliver", TASK_JIA, "--claim-id", claim_id, "--agent", "someone-else", "--research-id", "res_jia_task_delivery", "--summary", "x", "--now", "2026-01-22T09:00:00Z") == 1
    assert run_cli(demo_root, "deliver", TASK_JIA, "--claim-id", claim_id, "--agent", "agent-tasker", "--research-id", "res_jia_task_delivery", "--fact-id", "fact_jia_exchange_reply_phase1", "--summary", "提交二期支出证据与模型", "--now", "2026-01-22T09:00:00Z") == 0
    capsys.readouterr()
    t = task_at(demo_root, TASK_JIA, "2026-01-22T10:00:00Z")
    assert t["status"] == "review_pending" and t["status_label"] == "待复核"
    assert t["result_refs"] == ["res_jia_task_delivery", "fact_jia_exchange_reply_phase1"]
    assert t["delivery"]["agent_id"] == "agent-tasker"

    # An independent reject asking for more evidence -> 待补证.
    base_review = {
        "schema_version": "1.0", "review_id": "rev_task_reject", "company_id": "demo_jia_consumer", "research_id": "res_jia_task_delivery",
        "reviewer": "reviewer-one", "reviewer_organization": "外部复核一", "created_at": "2026-01-22T11:00:00Z", "verdict": "reject",
        "independence_attestation": "本人未参与该交付研究，与作者无雇佣、合作或指示关系；仅依据公开披露核对。",
        "reasoning": "尚未给出二期逐年更新生产线清单，无法确认年度分布与 1.05 亿元年均值一致。",
        "strongest_counter_evidence": "若二期支出集中在前期，实际自由现金流将低于年均值。",
        "issues": ["缺少逐年生产线更新清单"], "needs_evidence": True, "recomputation": None, "recomputation_valuation": None,
        "evidence_fact_ids": [], "model_name": None, "notes": None,
    }
    save(demo_root / "research/demo_jia_consumer/reviews/rev_task_reject.json", base_review)
    t = task_at(demo_root, TASK_JIA, "2026-01-22T12:00:00Z")
    assert t["status"] == "needs_evidence" and t["status_label"] == "待补证"

    # A later independent endorsement with independent recomputation -> 已完成.
    endorse = {
        **base_review, "review_id": "rev_task_endorse", "reviewer": "reviewer-two", "reviewer_organization": "外部复核二",
        "created_at": "2026-01-22T13:00:00Z", "verdict": "endorse", "needs_evidence": False,
        "reasoning": "核对交易所回复与附注后，按 1.05 亿元剩余维护性支出口径独立复算，结果与交付一致。",
        "strongest_counter_evidence": "二期年度分布仍可能前高后低，但不改变年均 1.05 亿元的证据基础。",
        "issues": [], "recomputation": rec["model"], "recomputation_valuation": compute_valuation(rec["model"], "non_financial"),
        "evidence_fact_ids": ["fact_jia_exchange_reply_phase1"],
    }
    save(demo_root / "research/demo_jia_consumer/reviews/rev_task_endorse.json", endorse)
    t = task_at(demo_root, TASK_JIA, "2026-01-22T14:00:00Z")
    assert t["status"] == "completed" and t["status_label"] == "已完成"
    assert t["result_refs"] and "res_jia_task_delivery" in t["result_refs"]
    # Completed persists after the claim expires.
    t_later = task_at(demo_root, TASK_JIA, "2026-01-24T00:00:00Z")
    assert t_later["status"] == "completed"
    # Delivery cannot be submitted on an expired claim.
    assert run_cli(demo_root, "deliver", TASK_JIA, "--claim-id", claim_id, "--agent", "agent-tasker", "--research-id", "res_jia_task_delivery", "--summary", "late", "--now", "2026-01-24T00:00:00Z") == 1
    assert not [i for i in validate_repo(Repo.load(demo_root)) if i.severity == "error"]


def test_task_order_prioritises_disputes_stale_then_gaps_then_uncovered(demo_root: Path):
    s3 = build_snapshot(demo_root, "2026-01-16T23:59:59Z")
    tasks = s3["tasks"]["tasks"]
    assert tasks[0]["question"] == "未来五年哪些生产线必须更新？"
    assert tasks[0]["priority"] == 120 and tasks[0]["origin"] == "dispute"
    priorities = [t["priority"] for t in tasks]
    assert priorities == sorted(priorities, reverse=True)
    assert all(t["status"] == "open" for t in tasks)
    # Stage 6: stale filing task (100) comes before evidence gaps (70) and uncovered names (10).
    apply_later(demo_root)
    s6 = build_snapshot(demo_root, "2026-03-17T23:59:59Z")
    t6 = s6["tasks"]["tasks"]
    assert t6[0]["task_type"] == "financial_update" and t6[0]["priority"] == 100
    assert t6[0]["company_id"] == "demo_jia_consumer"
    assert "fin_jia_fy2025" in t6[0]["question"]
    assert t6[0]["origin"] == "stale"
    assert [t["priority"] for t in t6] == sorted([t["priority"] for t in t6], reverse=True)
    lowest = [t for t in t6 if t["priority"] == 10]
    assert {t["company_id"] for t in lowest} == {"demo_bing_materials"}
    # Blind uncovered task never exposes discount/valuation anchors.
    bing_task = next(t for t in t6 if t["company_id"] == "demo_bing_materials")
    assert bing_task["blind"] is True
    assert keys_present(bing_task, BLIND_FORBIDDEN_KEYS) == []
    dumped = json.dumps(bing_task, ensure_ascii=False)
    assert "12.34" not in dumped and "折价" not in dumped


def test_blind_sanitizer_strips_hint_fields():
    dirty = {"task_id": "x", "question": "q", "price": 7.8, "margin_of_safety": 0.4, "notes": "折价 60%", "context_refs": ["res_x"], "ok": 1, "nested": {"valuation": 12, "safe": "yes"}}
    clean = _strip_blind(dirty)
    assert clean == {"task_id": "x", "question": "q", "ok": 1, "nested": {"safe": "yes"}}
    assert keys_present(clean, BLIND_FORBIDDEN_KEYS) == []


def test_tasks_show_is_read_only_and_reports_claim_command(demo_root: Path, capsys):
    assert run_cli(demo_root, "show", TASK_BING, "--now", "2026-01-21T12:00:00Z") == 0
    out = capsys.readouterr().out
    assert "是否值得把 丙材料 纳入深度研究" in out
    assert "python -m tools.tasks claim task_auto_c650ecc717 --agent" in out
    assert "missing_evidence" in out
    # Showing a task must not write claim files.
    assert only_claim_ids(demo_root) == []
