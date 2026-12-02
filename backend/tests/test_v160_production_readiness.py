"""v1.6.0 生产准入门禁回归：缺证据、外部未验证、无提交身份、脏工作树都必须阻断。

Phase 0 修正后：提交身份由运行时传入（commit_sha），manifest 不再保存 Git SHA，
因此不会出现「文件内容必须等于其自身所在提交 SHA」的自引用问题。
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = REPO_ROOT / "scripts" / "production_readiness.py"
SHA = "a" * 40


def _load():
    spec = importlib.util.spec_from_file_location("production_readiness", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def gate(monkeypatch):
    module = _load()
    evidence = REPO_ROOT / "docs" / "evidence" / "v1.6.0" / "financial_audit_sample.json"
    # 隔离环境变量与真实工作树，保证用例可重复且不依赖 CI 变量。
    monkeypatch.delenv("GITHUB_SHA", raising=False)
    monkeypatch.setattr(module, "_git_sha", lambda: SHA)
    monkeypatch.setattr(module, "_git_dirty", lambda: False)
    return module, evidence


def _manifest(evidence: Path, **overrides) -> dict:
    checks = []
    for cid in ["code", "migration", "ci", "security", "real_payment", "real_ai_billing",
                "disaster_recovery", "financial_audit", "release_gate"]:
        checks.append({"id": cid, "status": "PASS",
                       "evidence": str(evidence.relative_to(REPO_ROOT))})
    return {"version": "1.6.0", "checks": checks, **overrides}


def test_all_required_pass_with_evidence_is_production_ready(gate):
    module, evidence = gate
    report = module.evaluate(_manifest(evidence), evidence.parent, commit_sha=SHA)
    assert report["production_ready"] is True
    assert report["failed"] == []
    assert report["sha_consistent"] is True
    assert report["commit_sha"] == SHA


def test_missing_evidence_blocks_pass(gate):
    module, evidence = gate
    manifest = _manifest(evidence)
    manifest["checks"][0]["evidence"] = "docs/evidence/v1.6.0/does-not-exist.json"
    report = module.evaluate(manifest, evidence.parent, commit_sha=SHA)
    assert report["production_ready"] is False
    assert "code" in report["failed"]


def test_external_not_verified_blocks_production_ready(gate):
    module, evidence = gate
    manifest = _manifest(evidence)
    for item in manifest["checks"]:
        if item["id"] == "real_payment":
            item["status"] = "NOT_VERIFIED"
    report = module.evaluate(manifest, evidence.parent, commit_sha=SHA)
    assert report["production_ready"] is False
    assert "real_payment" in report["not_verified"]
    assert any("real_payment" in b for b in report["blockers"])


def test_missing_commit_identity_blocks(gate, monkeypatch):
    module, evidence = gate
    monkeypatch.setattr(module, "_git_sha", lambda: "")
    report = module.evaluate(_manifest(evidence), evidence.parent, commit_sha="")
    assert report["production_ready"] is False
    assert report["sha_consistent"] is False
    assert any("Git SHA" in b for b in report["blockers"])


def test_manifest_legacy_git_sha_is_ignored(gate):
    """仓库内 git_sha 不得参与一致性判定（否则构成哈希自引用）。"""
    module, evidence = gate
    report = module.evaluate(_manifest(evidence, git_sha="b" * 40), evidence.parent,
                             commit_sha=SHA)
    assert report["production_ready"] is True
    assert report["sha_consistent"] is True
    assert report["manifest_git_sha_legacy"] == "b" * 40
    assert report["warnings"]


def test_dirty_worktree_blocks(gate, monkeypatch):
    module, evidence = gate
    monkeypatch.setattr(module, "_git_dirty", lambda: True)
    report = module.evaluate(_manifest(evidence), evidence.parent, commit_sha=SHA)
    assert report["production_ready"] is False
    assert report["sha_consistent"] is False


def test_run_identity_is_recorded(gate):
    module, evidence = gate
    report = module.evaluate(_manifest(evidence), evidence.parent, commit_sha=SHA,
                             run_id="123456", run_url="https://github.com/o/r/actions/runs/123456")
    assert report["run_id"] == "123456"
    assert report["run_url"].endswith("/runs/123456")
