from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_readme_records_the_active_production_worker_v82():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "current `main` is `7837ffda89dfd0f0d8961817cabd45129264318c`" in readme
    assert "Worker version 82" in readme
    assert "52462bc0-3099-48d5-81e3-6c6b10ec3b6a" in readme
    assert "4a7ea621-7d1d-4185-9c81-c3bc3b62620f" in readme
    assert "serving 100% of traffic" in readme
    assert "production D1 file-bridge schema preflight" in readme
    assert "48974755481" in readme
    assert "No D1 migration was applied" in readme
    assert "owner-side OpenMontage import/export" in readme


def test_phase_audit_records_worker_v82_deployment_and_owner_acceptance_gates():
    audit = (ROOT / "docs" / "roadmap" / "EL_AI_E0_E21_PHASE_AUDIT_2026-12-09.md").read_text(encoding="utf-8")
    assert "7837ffda89dfd0f0d8961817cabd45129264318c" in audit
    assert "Worker v82" in audit
    assert "4a7ea621-7d1d-4185-9c81-c3bc3b62620f" in audit
    assert "serving 100% of traffic" in audit
    assert "physical-device acceptance remain" in audit
