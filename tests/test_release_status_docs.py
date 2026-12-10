from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_readme_records_the_active_production_worker_v64():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "main is `6bbe1a1d88daca2e48f0d42f4d967b7c4c27bcc7`" in readme
    assert "Worker version 64" in readme
    assert "production-release-checkpoint-2026-12-10-telegram-mini-app.md" in readme
    assert "0a770531-42ce-46ff-9a2e-bf55904d68f8" in readme
    assert "539b74c9-9ca3-4c24-9c45-c6c8f8f0b7f6" in readme
    assert "serving 100% of traffic" in readme
    assert "CLOUDFLARE_API_TOKEN" in readme
    assert "CLOUDFLARE_ACCOUNT_ID" in readme
    assert "a separate direct Cloudflare API version upload and traffic deployment succeeded" in readme


def test_phase_audit_separates_failed_actions_preflight_from_successful_cloudflare_release():
    audit = (ROOT / "docs" / "roadmap" / "EL_AI_E0_E21_PHASE_AUDIT_2026-12-09.md").read_text(encoding="utf-8")
    assert "6bbe1a1d88daca2e48f0d42f4d967b7c4c27bcc7" in audit
    assert "Worker v64" in audit
    assert "539b74c9-9ca3-4c24-9c45-c6c8f8f0b7f6" in audit
    assert "serving 100% of traffic" in audit
    assert "latest main is not proven deployed" not in audit

def test_mini_app_docs_record_the_owner_menu_and_device_acceptance_gate():
    mini_app = (ROOT / "docs" / "telegram" / "MINI_APP.md").read_text(encoding="utf-8")
    assert "Worker version `64`" in mini_app
    assert "`setChatMenuButton`" in mini_app
    assert "actual owner-device menu visibility" in mini_app
    assert "task/note/reminder CRUD acceptance remain outstanding" in mini_app
