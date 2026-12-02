"""v1.6.0 生产准入门禁回归：缺证据、外部未验证、SHA 不一致、脏工作树都必须阻断。"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = REPO_ROOT / "scripts" / "production_readiness.py"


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
    monkeypatch.setattr(module, "_git_sha", lambda: "a" * 40)
    monkeypatch.setattr(module, "_git_dirty", lambda: False)
    return module, evidence


def _manifest(evidence: Path, **overrides) -> dict:
    checks = []
    for cid in ["code", "migration", "ci", "security", "real_payment", "real_ai_billing",
                "disaster_recovery", "financial_audit", "release_gate"]:
        checks.append({"id": cid, "status": "PASS",
                       "evidence": str(evidence.relative_to(REPO_ROOT))})
    return {"version": "1.6.0", "git_sha": "a" * 40, "checks": checks, **overrides}


def test_all_required_pass_with_evidence_is_production_ready(gate):
    module, evidence = gate
    report = module.evaluate(_manifest(evidence), evidence.parent)
    assert report["production_ready"] is True
    assert report["failed"] == []
    assert report["sha_consistent"] is True


def test_missing_evidence_blocks_pass(gate):
    module, evidence = gate
    manifest = _manifest(evidence)
    manifest["checks"][0]["evidence"] = "docs/evidence/v1.6.0/does-not-exist.json"
    report = module.evaluate(manifest, evidence.parent)
    assert report["production_ready"] is False
    assert "code" in report["failed"]


def test_external_not_verified_blocks_production_ready(gate):
    module, evidence = gate
    manifest = _manifest(evidence)
    for item in manifest["checks"]:
        if item["id"] == "real_payment":
            item["status"] = "NOT_VERIFIED"
    report = module.evaluate(manifest, evidence.parent)
    assert report["production_ready"] is False
    assert "real_payment" in report["not_verified"]
    assert any("real_payment" in b for b in report["blockers"])


def test_sha_mismatch_blocks(gate):
    module, evidence = gate
    report = module.evaluate(_manifest(evidence, git_sha="b" * 40), evidence.parent)
    assert report["production_ready"] is False
    assert report["sha_consistent"] is False


def test_dirty_worktree_blocks(gate, monkeypatch):
    module, evidence = gate
    monkeypatch.setattr(module, "_git_dirty", lambda: True)
    report = module.evaluate(_manifest(evidence), evidence.parent)
    assert report["production_ready"] is False
    assert report["dirty_worktree"] is True
    assert any("未提交" in b for b in report["blockers"])
