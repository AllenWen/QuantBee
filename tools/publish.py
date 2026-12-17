"""CLI: validate a data root and write a deterministic static snapshot.

    python -m tools.publish --root data --out data/published --as-of 2026-01-21
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .publisher import build_snapshot, parse_as_of, write_snapshot
from .repo import Repo
from .util import iso, sha256_json
from .validate import validate_repo


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build and write a QuantBee published snapshot")
    parser.add_argument("--root", default="data", help="data root (default: data)")
    parser.add_argument("--out", default=None, help="output directory (default: <root>/published)")
    parser.add_argument("--as-of", default=None, help="snapshot cutoff (ISO timestamp or YYYY-MM-DD = end of that UTC day); default now")
    parser.add_argument("--allow-invalid-records", action="store_true", help="publish while excluding records that fail validation; claim conflicts are still resolved by first effective claim")
    args = parser.parse_args(argv)

    root = Path(args.root)
    out = Path(args.out) if args.out else root / "published"
    repo = Repo.load(root)
    issues = validate_repo(repo)
    errors = [i for i in issues if i.severity == "error"]
    if errors and not args.allow_invalid_records:
        for issue in errors:
            print(issue.line(), file=sys.stderr)
        print(f"REFUSED: validation reported {len(errors)} error(s). Fix data or use --allow-invalid-records to exclude invalid records.", file=sys.stderr)
        return 2
    as_of = parse_as_of(args.as_of)
    snapshot = build_snapshot(root, as_of)
    write_snapshot(snapshot, out)
    meta = snapshot["meta"]
    digest = sha256_json({k: snapshot[k] for k in ("meta", "leaderboard", "universe", "alerts", "tasks")})
    summary = {
        "ok": True,
        "out": str(out),
        "as_of": iso(as_of),
        "is_demo": meta["is_demo"],
        "companies": meta["counts"]["companies"],
        "securities": meta["counts"]["securities"],
        "a_group": meta["counts"]["a_group"],
        "b_group": meta["counts"]["b_group"],
        "tasks": meta["counts"]["tasks"]["total"],
        "alerts": meta["counts"]["alerts"],
        "validation_errors_ignored": len(errors) if args.allow_invalid_records else 0,
        "excluded_invalid_records": meta["validation"]["excluded_invalid_records"],
        "snapshot_digest": digest,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
