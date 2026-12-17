from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from conftest import load, save
from tools import check_pr

ROOT = Path(__file__).resolve().parents[1]


def git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)
    return proc.stdout.strip()


def make_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "prcheck"
    shutil.copytree(ROOT / "fixtures/demo/data", repo / "data")
    (repo / "README.md").write_text("base\n", encoding="utf-8")
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "user.name", "test")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "base")
    base = git(repo, "rev-parse", "HEAD")
    return repo, base


def test_external_pr_with_new_claim_passes_trusted_validation(tmp_path: Path, capsys):
    repo, base = make_repo(tmp_path)
    save(repo / "data/tasks/claims/claim_external.json", {
        "schema_version": "1.0", "claim_id": "claim_external", "task_id": "task_auto_c512914235", "agent_id": "external-agent",
        "claimed_at": "2026-01-21T12:00:00Z", "expires_at": "2026-01-24T12:00:00Z", "base_commit": base, "renewal_of": None,
    })
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "claim")
    head = git(repo, "rev-parse", "HEAD")
    rc = check_pr.main(["--repo-dir", str(repo), "--base-ref", base, "--head-ref", head, "--data-root", str(repo / "data")])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["ok"] is True
    assert out["path_issues"] == [] and out["validation_errors"] == []
    # A conflicting overlapping claim added on top must fail both path-level data validation.
    save(repo / "data/tasks/claims/claim_conflict.json", {
        "schema_version": "1.0", "claim_id": "claim_conflict", "task_id": "task_auto_c512914235", "agent_id": "other-agent",
        "claimed_at": "2026-01-21T13:00:00Z", "expires_at": "2026-01-24T13:00:00Z", "base_commit": base, "renewal_of": None,
    })
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "conflicting claim")
    head2 = git(repo, "rev-parse", "HEAD")
    rc2 = check_pr.main(["--repo-dir", str(repo), "--base-ref", base, "--head-ref", head2, "--data-root", str(repo / "data")])
    out2 = json.loads(capsys.readouterr().out)
    assert rc2 == 1 and any(e["code"] == "CLAIM_CONFLICT" for e in out2["validation_errors"])


def test_modifying_history_or_tools_is_rejected_without_executing_scripts(tmp_path: Path, capsys):
    repo, base = make_repo(tmp_path)
    # Modify an existing research record (trying to rewrite someone else's history).
    rec_path = repo / "data/research/demo_jia_consumer/res_jia_a_initial.json"
    rec = load(rec_path)
    rec["notes"] = "tampered history"
    save(rec_path, rec)
    # Add a malicious tool that would create a marker if anyone executed it.
    marker = tmp_path / "pwned.txt"
    (repo / "tools").mkdir(exist_ok=True)
    (repo / "tools/evil.py").write_text(f"from pathlib import Path\nPath({str(marker)!r}).write_text('pwned')\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "tamper")
    head = git(repo, "rev-parse", "HEAD")
    rc = check_pr.main(["--repo-dir", str(repo), "--base-ref", base, "--head-ref", head, "--data-root", str(repo / "data")])
    out = json.loads(capsys.readouterr().out)
    assert rc == 2
    codes = {i["code"] for i in out["path_issues"]}
    assert "MODIFIED_OR_DELETED_IMMUTABLE" in codes
    assert "MAINTAINER_ONLY_CHANGE" in codes
    assert any(i["path"].endswith("res_jia_a_initial.json") for i in out["path_issues"])
    assert not marker.exists()  # untrusted scripts are never executed
    # Deletion of an immutable record is also caught.
    git(repo, "checkout", "-q", base, "--", "data/research/demo_jia_consumer/res_jia_a_initial.json")
    (repo / "data/research/demo_jia_consumer/res_jia_c_rebuttal.json").unlink()
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "delete")
    head2 = git(repo, "rev-parse", "HEAD")
    rc2 = check_pr.main(["--repo-dir", str(repo), "--base-ref", base, "--head-ref", head2, "--data-root", str(repo / "data")])
    out2 = json.loads(capsys.readouterr().out)
    assert rc2 == 2
    assert any(i["code"] == "MODIFIED_OR_DELETED_IMMUTABLE" and "res_jia_c_rebuttal" in i["path"] for i in out2["path_issues"])


def test_file_size_limit_and_disallowed_data_paths(tmp_path: Path, capsys):
    repo, base = make_repo(tmp_path)
    # Generated snapshot or universe edits are not accepted from external PRs.
    comp = load(repo / "data/universe/companies/demo_bing_materials.json")
    comp["short_name"] = "改名"
    save(repo / "data/universe/companies/demo_bing_materials.json", comp)
    # Oversized "fact" file.
    (repo / "data/evidence/facts/fact_huge.json").write_text("{\"schema_version\":\"1.0\",\"fact_id\":\"fact_huge\",\"pad\":\"" + "x" * 600000 + "\"}", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "bad paths")
    head = git(repo, "rev-parse", "HEAD")
    rc = check_pr.main(["--repo-dir", str(repo), "--base-ref", base, "--head-ref", head, "--data-root", str(repo / "data"), "--max-file-bytes", "100000"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 2
    codes = {i["code"] for i in out["path_issues"]}
    assert "MODIFIED_OR_DELETED_IMMUTABLE" in codes  # universe edits by external PRs
    assert "FILE_TOO_LARGE" in codes
