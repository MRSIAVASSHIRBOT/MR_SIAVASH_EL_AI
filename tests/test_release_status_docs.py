from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_readme_separates_main_website_command_from_production_worker():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "main is now `cde975493cb8958a8b5e09369d9cc984eeb24460`" in readme
    assert "PR #283" in readme
    assert "not yet confirmed in the active production Worker" in readme
    assert "CLOUDFLARE_API_TOKEN" in readme
    assert "CLOUDFLARE_ACCOUNT_ID" in readme


def test_phase_audit_tracks_current_main_and_unreleased_website_command():
    audit = (ROOT / "docs" / "roadmap" / "EL_AI_E0_E21_PHASE_AUDIT_2026-12-09.md").read_text(encoding="utf-8")
    assert "cde975493cb8958a8b5e09369d9cc984eeb24460" in audit
    assert "PR #283" in audit
    assert "D1 preflight and Worker deployment were skipped" in audit
    assert "not proven deployed" in audit
