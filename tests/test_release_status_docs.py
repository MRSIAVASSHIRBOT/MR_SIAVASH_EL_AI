from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_readme_records_the_active_production_worker_v64():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "current `main` is `6d143f4f7f8cd459933a18238327e698e7105ad5`" in readme
    assert "runtime source commit `6bbe1a1d88daca2e48f0d42f4d967b7c4c27bcc7`" in readme
    assert "Worker version 64" in readme
    assert "0a770531-42ce-46ff-9a2e-bf55904d68f8" in readme
    assert "539b74c9-9ca3-4c24-9c45-c6c8f8f0b7f6" in readme
    assert "serving 100% of traffic" in readme
    assert "CLOUDFLARE_API_TOKEN" in readme
    assert "CLOUDFLARE_ACCOUNT_ID" in readme
    assert "A separate Cloudflare API version upload/deployment is visible in production read-back" in readme


def test_phase_audit_separates_failed_actions_preflight_from_successful_cloudflare_release():
    audit = (ROOT / "docs" / "roadmap" / "EL_AI_E0_E21_PHASE_AUDIT_2026-12-09.md").read_text(encoding="utf-8")
    assert "cde975493cb8958a8b5e09369d9cc984eeb24460" in audit
    assert "Worker v64" in audit
    assert "539b74c9-9ca3-4c24-9c45-c6c8f8f0b7f6" in audit
    assert "serving 100% of traffic" in audit
    assert "latest main is not proven deployed" not in audit
