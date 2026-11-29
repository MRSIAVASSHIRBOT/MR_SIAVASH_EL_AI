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
