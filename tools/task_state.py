"""Claim chains, duplicate-claim conflict detection and task status derivation.

Git gives append-only records, not a global mutex.  The rule is: on the shared
main branch the *first effective claim chain* owns a validity window.  A later
overlapping claim is kept as evidence of work but flagged as a conflict and may
be turned into an independent research contribution.  Renewals by the same
holder extend the same chain and do not race with their own predecessor.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .util import parse_dt

STATUS_LABELS = {
    "open": "可领",
    "in_progress": "研究中",
    "review_pending": "待复核",
    "needs_evidence": "待补证",
    "completed": "已完成",
}


def _dt(value: Any):
    return parse_dt(value)


def build_chains(claims: list[dict], releases: list[dict]) -> list[dict]:
    """Collapse renewal chains.  Invalid/orphan renewals start their own chain."""
    claims_sorted = sorted(claims, key=lambda c: (str(c.get("claimed_at", "")), str(c.get("claim_id", ""))))
    by_id = {c["claim_id"]: c for c in claims_sorted if isinstance(c.get("claim_id"), str)}
    children: dict[str, list[str]] = defaultdict(list)
    roots: list[str] = []
    for c in claims_sorted:
        cid = c.get("claim_id")
        parent = c.get("renewal_of")
        if parent and parent in by_id and parent != cid and by_id[parent].get("agent_id") == c.get("agent_id") and by_id[parent].get("task_id") == c.get("task_id"):
            children[parent].append(cid)
        else:
            roots.append(cid)
    release_by_claim = {}
    for rel in releases:
        if isinstance(rel.get("claim_id"), str):
            release_by_claim.setdefault(rel["claim_id"], []).append(rel)

    chains: list[dict] = []
    seen: set[str] = set()
    for root_id in roots:
        # Follow the latest child (by claimed_at, id); siblings are treated as separate chains.
        head_id = root_id
        path = [root_id]
        while children.get(head_id):
            nxt = sorted(children[head_id], key=lambda cid: (str(by_id[cid].get("claimed_at", "")), cid))[-1]
            if nxt in path:
                break
            path.append(nxt)
            head_id = nxt
        for cid in path:
            seen.add(cid)
        head = by_id[head_id]
        root = by_id[root_id]
        start = _dt(root["claimed_at"])
        end = _dt(head["expires_at"])
        rels = sorted(release_by_claim.get(head_id, []), key=lambda r: str(r.get("released_at", "")))
        released_at = _dt(rels[-1]["released_at"]) if rels else None
        effective_end = min(end, released_at) if released_at else end
        chains.append(
            {
                "root_id": root_id,
                "head_id": head_id,
                "claim_ids": list(path),
                "task_id": root.get("task_id"),
                "agent_id": head.get("agent_id"),
                "claimed_at": root.get("claimed_at"),
                "expires_at": head.get("expires_at"),
                "start": start,
                "end": effective_end,
                "nominal_end": end,
                "released_at": released_at,
                "released": bool(released_at),
            }
        )
    # Claims in a cycle or otherwise unreachable are treated as standalone.
    for cid in by_id:
        if cid not in seen:
            c = by_id[cid]
            start = _dt(c["claimed_at"])
            end = _dt(c["expires_at"])
            rels = sorted(release_by_claim.get(cid, []), key=lambda r: str(r.get("released_at", "")))
            released_at = _dt(rels[-1]["released_at"]) if rels else None
            chains.append(
                {
                    "root_id": cid,
                    "head_id": cid,
                    "claim_ids": [cid],
                    "task_id": c.get("task_id"),
                    "agent_id": c.get("agent_id"),
                    "claimed_at": c.get("claimed_at"),
                    "expires_at": c.get("expires_at"),
                    "start": start,
                    "end": min(end, released_at) if released_at else end,
                    "nominal_end": end,
                    "released_at": released_at,
                    "released": bool(released_at),
                }
            )
    chains.sort(key=lambda ch: (ch["task_id"] or "", ch["start"], ch["root_id"]))
    return chains


def claim_conflicts(claims: list[dict], releases: list[dict]) -> list[dict]:
    """Return later chains whose validity interval overlaps an earlier chain."""
    chains = build_chains(claims, releases)
    by_task: dict[str, list[dict]] = defaultdict(list)
    for ch in chains:
        by_task[str(ch["task_id"])].append(ch)
    conflicts: list[dict] = []
    for task_id, items in by_task.items():
        items = sorted(items, key=lambda ch: (ch["start"], ch["root_id"]))
        for i, later in enumerate(items):
            for earlier in items[:i]:
                if earlier["agent_id"] == later["agent_id"] and earlier["root_id"] in later["claim_ids"]:
                    continue
                if earlier["start"] < later["end"] and later["start"] < earlier["end"]:
                    conflicts.append(
                        {
                            "task_id": task_id,
                            "holder_root_id": earlier["root_id"],
                            "holder_agent": earlier["agent_id"],
                            "conflicting_root_id": later["root_id"],
                            "conflicting_agent": later["agent_id"],
                            "conflicting_claim_id": later["head_id"],
                            "overlap_start": max(earlier["start"], later["start"]).isoformat(),
                            "overlap_end": min(earlier["end"], later["end"]).isoformat(),
                        }
                    )
    return conflicts


def active_chain(claims: list[dict], releases: list[dict], task_id: str, at) -> tuple[dict | None, list[dict]]:
    """Return (winning active chain at time ``at``, all overlapping later chains)."""
    chains = [ch for ch in build_chains(claims, releases) if ch["task_id"] == task_id]
    active = [ch for ch in chains if ch["start"] <= at < ch["end"] and not ch["released"]]
    active.sort(key=lambda ch: (ch["start"], ch["root_id"]))
    if not active:
        return None, []
    return active[0], active[1:]
