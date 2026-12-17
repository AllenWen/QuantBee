"""Guard external research PRs before any trusted publish step.

Designed to run from the *trusted base branch checkout* while pointing at the
untrusted PR checkout by path.  It never executes files from the PR.

Checks:
  * Only append-only contributor data paths may change (new JSON records only).
  * Existing immutable records (research, evidence, claims, universe, market,
    fundamentals, published) cannot be modified, renamed or deleted.
  * Tools, workflows, web and CI files require separate maintainer review.
  * File-size limits, JSON-only data files, no symlinks.
  * The data root passes the trusted validator (schema, references, independence,
    source whitelist, math recomputation, claim conflicts).

    python -m tools.check_pr --repo-dir ../pr --base-ref <sha> --head <sha> --data-root ../pr/data
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from .repo import Repo
from .validate import validate_repo

ALLOWED_NEW_PREFIXES = (
    "data/research/",
    "data/evidence/facts/",
    "data/evidence/sources/",
    "data/tasks/claims/",
    "data/tasks/releases/",
    "data/tasks/deliveries/",
    "data/tasks/issues/",
)
IMMUTABLE_PREFIXES = (
    "data/research/",
    "data/evidence/",
    "data/tasks/claims/",
    "data/tasks/releases/",
    "data/tasks/deliveries/",
    "data/tasks/issues/",
    "data/universe/",
    "data/fundamentals/",
    "data/market/",
    "data/published/",
)
MAINTAINER_ONLY_PREFIXES = (
    "tools/",
    ".github/",
    "web/",
    "schemas/",
    "tests/",
    "pyproject.toml",
    "data/config.json",
    "data/universe/",
    "data/fundamentals/",
    "data/market/",
    "data/published/",
)


def _git(repo_dir: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo_dir), *args], capture_output=True, text=True, check=False)


def changed_files(repo_dir: Path, base_ref: str, head_ref: str) -> list[tuple[str, str]]:
    proc = _git(repo_dir, "diff", "--name-status", "-z", "--no-renames", f"{base_ref}...{head_ref}")
    if proc.returncode != 0:
        # fall back to a two-dot diff when histories are shallow/unrelated at merge-base
        proc = _git(repo_dir, "diff", "--name-status", "-z", "--no-renames", base_ref, head_ref)
    if proc.returncode != 0:
        raise RuntimeError(f"git diff failed: {proc.stderr.strip()}")
    parts = [p for p in proc.stdout.split("\0") if p != ""]
    out: list[tuple[str, str]] = []
    for i in range(0, len(parts) - 1, 2):
        out.append((parts[i].strip(), parts[i + 1]))
    return out


def check_changes(repo_dir: Path, base_ref: str, head_ref: str, *, max_file_bytes: int, max_total_bytes: int, allow_maintainer_paths: bool = False) -> tuple[list[dict], int]:
    issues: list[dict] = []
    total_new_bytes = 0
    for status, path in changed_files(repo_dir, base_ref, head_ref):
        status_first = status[0]
        normalized = path.replace("\\", "/")
        is_allowed_new = normalized.startswith(ALLOWED_NEW_PREFIXES) and normalized.endswith(".json") and not any(seg.startswith(".") for seg in Path(normalized).parts)
        is_maintainer = normalized in MAINTAINER_ONLY_PREFIXES or normalized.startswith(tuple(p for p in MAINTAINER_ONLY_PREFIXES if p.endswith("/")))
        if status_first != "A":
            if normalized.startswith(IMMUTABLE_PREFIXES):
                issues.append({"code": "MODIFIED_OR_DELETED_IMMUTABLE", "path": normalized, "message": f"状态 {status}：历史/不可变记录只能追加新版本，不能修改、重命名或删除"})
            elif is_maintainer:
                issues.append({"code": "MAINTAINER_ONLY_CHANGE", "path": normalized, "message": "工具、工作流、配置或生成快照的变更必须单独评审，不能随研究 PR 合入"})
            else:
                issues.append({"code": "DISALLOWED_PATH", "path": normalized, "message": f"不允许的变更 {status}"})
            continue
        if is_allowed_new:
            full = repo_dir / normalized
            if full.is_symlink():
                issues.append({"code": "SYMLINK_NOT_ALLOWED", "path": normalized, "message": "不允许符号链接"})
                continue
            if not full.exists():
                issues.append({"code": "MISSING_FILE", "path": normalized, "message": "diff 文件不存在于 PR 检出目录"})
                continue
            size = full.stat().st_size
            total_new_bytes += size
            if size > max_file_bytes:
                issues.append({"code": "FILE_TOO_LARGE", "path": normalized, "message": f"新增文件 {size} 字节，超过上限 {max_file_bytes}"})
            continue
        if normalized.startswith("data/") and normalized.endswith(".json") and status_first == "A":
            issues.append({"code": "DISALLOWED_DATA_PATH", "path": normalized, "message": "该数据路径不接受外部 PR 直接新增；允许：研究/复核/裁决、事实与来源、任务认领/释放/交付/问题"})
        elif is_maintainer:
            issues.append({"code": "MAINTAINER_ONLY_CHANGE", "path": normalized, "message": "工具、工作流、网站或配置变更必须单独评审"})
        else:
            issues.append({"code": "DISALLOWED_PATH", "path": normalized, "message": "外部研究 PR 不允许修改或新增该路径（不执行贡献者脚本）"})
    if total_new_bytes > max_total_bytes:
        issues.append({"code": "PR_TOO_LARGE", "path": "<total>", "message": f"新增文件合计 {total_new_bytes} 字节，超过上限 {max_total_bytes}"})
    if allow_maintainer_paths:
        issues = [i for i in issues if i["code"] != "MAINTAINER_ONLY_CHANGE"]
    code = 0 if not issues else 2
    return issues, code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate an external QuantBee research PR using trusted code")
    parser.add_argument("--repo-dir", default=".", help="path to the PR checkout (untrusted, read as data only)")
    parser.add_argument("--base-ref", required=True)
    parser.add_argument("--head-ref", default="HEAD")
    parser.add_argument("--data-root", default=None, help="data root inside the PR checkout (default: <repo-dir>/data)")
    parser.add_argument("--max-file-bytes", type=int, default=500_000)
    parser.add_argument("--max-total-bytes", type=int, default=2_000_000)
    parser.add_argument("--skip-data-validation", action="store_true")
    parser.add_argument("--allow-maintainer-paths", action="store_true", help="for maintainers reviewing tooling changes separately")
    args = parser.parse_args(argv)
    repo_dir = Path(args.repo_dir).resolve()
    try:
        issues, code = check_changes(repo_dir, args.base_ref, args.head_ref, max_file_bytes=args.max_file_bytes, max_total_bytes=args.max_total_bytes, allow_maintainer_paths=args.allow_maintainer_paths)
    except RuntimeError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    validation_errors = []
    data_root = Path(args.data_root) if args.data_root else repo_dir / "data"
    if not args.skip_data_validation and data_root.exists() and code == 0:
        for issue in validate_repo(Repo.load(data_root)):
            if issue.severity == "error":
                validation_errors.append({"code": issue.code, "path": issue.path, "message": issue.message})
    if validation_errors and code == 0:
        code = 1
    result = {"ok": code == 0, "changed_files": len(changed_files(repo_dir, args.base_ref, args.head_ref)), "path_issues": issues, "validation_errors": validation_errors, "note": "外部 PR 仅使用主分支可信校验器读取数据；不执行 PR 内脚本，不渲染任意 HTML；未经独立复核与合入不会改变正式榜单。"}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
