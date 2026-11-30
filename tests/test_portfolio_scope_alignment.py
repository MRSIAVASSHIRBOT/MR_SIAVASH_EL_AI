from pathlib import Path


def test_telegram_capability_catalogue_respects_accepted_portfolio_scope() -> None:
    """Telegram capability planning must not reintroduce an excluded repository."""
    catalogue = (
        Path(__file__).resolve().parents[1]
        / "docs"
        / "roadmap"
        / "TELEGRAM_CAPABILITY_CATALOGUE_2026-11-29.md"
    ).read_text(encoding="utf-8")

    assert "ADR-0051" in catalogue
    assert "MR_SIAVASH_EL_IR_BOT is excluded from active scope" in catalogue
    assert "Supporting repository: MR_SIAVASH_EL_IR_BOT" not in catalogue
    assert "EL_IR_BOT maintains compatibility adapters" not in catalogue
    assert "versioned EL_AI/HUB contracts" in catalogue



def test_runtime_documentation_keeps_cloudflare_bridge_legacy_only() -> None:
    """Public setup docs must not promote the excluded Worker/Bridge to the active runtime."""
    root = Path(__file__).resolve().parents[1]
    readme = (root / "README.md").read_text(encoding="utf-8")
    runbook = (
        root / "docs" / "operations" / "cloudflare-telegram-bridge-runbook.md"
    ).read_text(encoding="utf-8")
    edge_reference = (
        root / "docs" / "architecture" / "cloudflare-telegram-edge-bridge.md"
    ).read_text(encoding="utf-8")

    assert "canonical Telegram runtime is EL_AI's local Bot API long-polling mode" in readme
    assert "legacy compatibility path for isolated migration and parity testing" in readme
    assert "not an active dependency or an accepted production target" in readme
    assert "The default zero-cost topology" in readme
    assert "TELEGRAM_TRANSPORT=local_polling" in readme
    assert "TELEGRAM_TRANSPORT=cloudflare_bridge" not in readme.split("## Zero-cost local operation", 1)[1].split("## Owner Telegram commands", 1)[0]
    assert "For the Cloudflare bridge runtime, configure the bridge variables" not in readme
    assert "Legacy Cloudflare Telegram Bridge Compatibility Runbook" in runbook
    assert "Historical compatibility procedure" in runbook
    assert "Historical Cloudflare Telegram Edge Bridge" in edge_reference
    assert "not the active four-product production architecture" in edge_reference
