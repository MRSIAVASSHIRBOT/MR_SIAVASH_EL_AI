import json
from datetime import date, datetime, time as datetime_time, timezone
from pathlib import Path

import pytest

from el_ai.telegram.analytics import AnalyticsError, AnalyticsStore, category_for_command


def _timestamp(day: date) -> int:
    return int(datetime.combine(day, datetime_time(12, 0), tzinfo=timezone.utc).timestamp())


def test_analytics_store_persists_only_daily_category_counts(tmp_path: Path):
    path = tmp_path / "analytics.json"
    store = AnalyticsStore(path)
    today = date(2026, 11, 29)
    store.record_event("games", now=_timestamp(today))
    store.record_event("games", now=_timestamp(today))
    store.record_event("productivity", now=_timestamp(today))

    restored = AnalyticsStore(path)
    summary = restored.summary(now=_timestamp(today), days=30)
    assert summary["total_events"] == 3
    assert summary["by_category"]["games"] == 2
    assert summary["by_category"]["productivity"] == 1
    assert "telegram_user_id" not in path.read_text(encoding="utf-8")
    assert "message_text" not in path.read_text(encoding="utf-8")


def test_analytics_prunes_records_older_than_retention_window(tmp_path: Path):
    store = AnalyticsStore(tmp_path / "analytics.json")
    store.record_event("games", now=_timestamp(date(2025, 11, 28)))
    store.record_event("games", now=_timestamp(date(2026, 11, 29)))
    assert len(store.load()) == 1


def test_analytics_rejects_unknown_category_and_invalid_window(tmp_path: Path):
    store = AnalyticsStore(tmp_path / "analytics.json")
    with pytest.raises(ValueError):
        store.record_event("telegram-user-123", now=_timestamp(date(2026, 11, 29)))
    with pytest.raises(ValueError):
        store.summary(now=_timestamp(date(2026, 11, 29)), days=0)


def test_analytics_category_mapper_uses_only_bounded_domain_labels():
    assert category_for_command("/wordle") == "games"
    assert category_for_command("/bookmark") == "productivity"
    assert category_for_command("/zip") == "files"
    assert category_for_command("/unknown-personal-command") == "general"


def test_corrupt_analytics_state_fails_closed(tmp_path: Path):
    path = tmp_path / "analytics.json"
    path.write_text(json.dumps({"version": True, "aggregates": []}), encoding="utf-8")
    with pytest.raises(AnalyticsError):
        AnalyticsStore(path).load()
