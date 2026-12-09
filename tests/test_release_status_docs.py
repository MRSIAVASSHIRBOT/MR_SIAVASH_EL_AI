from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_readme_records_the_active_production_worker_v63():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "main is `dd96b7dd68ae59b4aa80b2788a155fbf4bf178dc`" in readme
    assert "Worker version 63" in readme
    assert "4743a19b-c909-4ac9-b7e6-29a5366a430a" in readme
    assert "94010af9-cdd3-48c1-aa31-8668e8b49d41" in readme
    assert "serving 100% of traffic" in readme
    assert "CLOUDFLARE_API_TOKEN" in readme
    assert "CLOUDFLARE_ACCOUNT_ID" in readme
    assert "a separate direct Cloudflare API version upload and traffic deployment succeeded" in readme


def test_phase_audit_separates_failed_actions_preflight_from_successful_cloudflare_release():
    audit = (ROOT / "docs" / "roadmap" / "EL_AI_E0_E21_PHASE_AUDIT_2026-12-09.md").read_text(encoding="utf-8")
    assert "cde975493cb8958a8b5e09369d9cc984eeb24460" in audit
    assert "Worker v63" in audit
    assert "94010af9-cdd3-48c1-aa31-8668e8b49d41" in audit
    assert "serving 100% of traffic" in audit
    assert "latest main is not proven deployed" not in audit
