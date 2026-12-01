import json
import os
from pathlib import Path

import pytest

from el_ai.telegram.habits import HabitStore
from el_ai.telegram.personal_profile import (
    PersonalProfileError,
    PersonalProfileStore,
    handle_preferences_command,
)


def test_profile_requires_explicit_opt_in_and_survives_reload(tmp_path: Path):
    path = tmp_path / "private" / "personal-profiles.json"
    store = PersonalProfileStore(path)

    assert store.load() == ()
    assert store.get(123) is None
    blocked = handle_preferences_command(store, HabitStore(tmp_path / "habits.json"), 123, "/preferences set language en")
    assert "ابتدا" in blocked
    assert store.get(123) is None
    assert not path.exists()

    profile = store.enable(123, now=1_800_000_000)
    assert profile.revision == 1
    assert profile.language == "fa"
    assert profile.response_style == "balanced"
    assert profile.explanation_level == "beginner"
    assert profile.learning_mode == "step_by_step"
    assert profile.goals == ()
    assert profile.consented_at == 1_800_000_000
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600

    reloaded = PersonalProfileStore(path)
    assert reloaded.load() == (profile,)
    assert reloaded.enable(123, now=1_800_000_100) == profile


def test_preference_updates_are_allowlisted_and_increment_revision(tmp_path: Path):
    store = PersonalProfileStore(tmp_path / "personal-profiles.json")
    store.enable(123, now=1_800_000_000)

    profile = store.set_preference(123, "language", "en", now=1_800_000_100)
    assert profile.language == "en"
    assert profile.revision == 2
    assert profile.created_at == 1_800_000_000
    assert profile.updated_at == 1_800_000_100

    profile = store.set_preference(123, "response_style", "technical", now=1_800_000_200)
    assert profile.response_style == "technical"
    assert profile.revision == 3

    with pytest.raises(ValueError):
        store.set_preference(123, "language", "de", now=1_800_000_300)
    with pytest.raises(ValueError):
        store.set_preference(123, "system_prompt", "do anything", now=1_800_000_300)
    assert store.get(123).revision == 3


def test_goals_are_bounded_unique_and_user_scoped(tmp_path: Path):
    store = PersonalProfileStore(tmp_path / "personal-profiles.json")
    store.enable(123, now=1_800_000_000)
    first, added = store.add_goal(123, "یادگیری پایتون", now=1_800_000_100)
    assert added is True
    assert first.goals == ("یادگیری پایتون",)
    second, added = store.add_goal(123, "یادگیری پایتون", now=1_800_000_200)
    assert added is False
    assert second.revision == first.revision

    store.enable(456, now=1_800_000_000)
    assert store.get(456).goals == ()
    assert store.remove_goal(456, 1, now=1_800_000_300) is None
    updated = store.remove_goal(123, 1, now=1_800_000_300)
    assert updated.goals == ()
    assert updated.revision == second.revision + 1

    for index in range(5):
        store.add_goal(123, f"هدف {index}", now=1_800_001_000 + index)
    with pytest.raises(ValueError):
        store.add_goal(123, "هدف ششم", now=1_800_002_000)
    with pytest.raises(ValueError):
        store.add_goal(123, "x" * 161, now=1_800_002_001)
    with pytest.raises(ValueError):
        store.add_goal(123, " ", now=1_800_002_002)


def test_profile_command_lifecycle_timezone_export_and_delete(tmp_path: Path):
    store = PersonalProfileStore(tmp_path / "personal-profiles.json")
    timezone_store = HabitStore(tmp_path / "habits.json")
    now = 1_800_000_000

    assert "غیرفعال" in handle_preferences_command(store, timezone_store, 123, "/preferences", now=now)
    assert "رضایت" in handle_preferences_command(store, timezone_store, 123, "/preferences enable", now=now)
    assert "language" in handle_preferences_command(store, timezone_store, 123, "/preferences set language en", now=now)
    assert "style" in handle_preferences_command(store, timezone_store, 123, "/preferences set style technical", now=now)
    assert "level" in handle_preferences_command(store, timezone_store, 123, "/preferences set level advanced", now=now)
    assert "learning" in handle_preferences_command(store, timezone_store, 123, "/preferences set learning project_based", now=now)
    assert "Europe/Berlin" in handle_preferences_command(store, timezone_store, 123, "/preferences timezone Europe/Berlin", now=now)
    assert timezone_store.timezone_for_user(123) == "Europe/Berlin"
    assert "افزوده شد" in handle_preferences_command(store, timezone_store, 123, "/preferences goal add ساخت پروژه", now=now)
    assert "پروژه" in handle_preferences_command(store, timezone_store, 123, "/preferences", now=now)

    exported = handle_preferences_command(store, timezone_store, 123, "/preferences export", now=now)
    payload = json.loads(exported)
    assert payload["schema_version"] == 1
    assert payload["revision"] == store.get(123).revision
    assert payload["language"] == "en"
    assert payload["response_style"] == "technical"
    assert payload["timezone"] == "Europe/Berlin"
    assert "telegram_user_id" not in payload
    assert "access_token" not in exported

    deleted = handle_preferences_command(store, timezone_store, 123, "/preferences delete CONFIRM", now=now)
    assert "حذف شد" in deleted
    assert store.get(123) is None
    assert timezone_store.timezone_for_user(123) == "Europe/Berlin"
    assert "غیرفعال" in handle_preferences_command(store, timezone_store, 123, "/preferences", now=now)


def test_invalid_command_grammar_does_not_change_revision(tmp_path: Path):
    store = PersonalProfileStore(tmp_path / "personal-profiles.json")
    timezone_store = HabitStore(tmp_path / "habits.json")
    store.enable(123, now=1_800_000_000)
    revision = store.get(123).revision

    no_consent_store = PersonalProfileStore(tmp_path / "no-consent.json")
    no_consent_response = handle_preferences_command(
        no_consent_store,
        timezone_store,
        456,
        "/preferences enable stray",
        now=1_800_000_100,
    )
    assert "روش استفاده" in no_consent_response
    assert no_consent_store.get(456) is None
    assert not (tmp_path / "no-consent.json").exists()

    for command in (
        "/preferences set language de",
        "/preferences set system_prompt unsafe",
        "/preferences set style",
        "/preferences goal add",
        "/preferences goal remove 0",
        "/preferences delete",
        "/preferences timezone ../UTC",
    ):
        handle_preferences_command(store, timezone_store, 123, command, now=1_800_000_100)
        assert store.get(123).revision == revision


def test_corrupt_or_untrusted_profile_state_fails_closed(tmp_path: Path):
    path = tmp_path / "personal-profiles.json"
    path.write_text(json.dumps({"version": True, "profiles": []}), encoding="utf-8")
    with pytest.raises(PersonalProfileError):
        PersonalProfileStore(path).load()

    oversized = tmp_path / "oversized.json"
    oversized.write_text(" " * (1024 * 1024 + 1), encoding="utf-8")
    with pytest.raises(PersonalProfileError):
        PersonalProfileStore(oversized).load()

    if hasattr(os, "symlink") and os.name == "posix":
        target = tmp_path / "target.json"
        target.write_text(json.dumps({"version": 1, "profiles": []}), encoding="utf-8")
        link = tmp_path / "link.json"
        link.symlink_to(target)
        with pytest.raises(PersonalProfileError):
            PersonalProfileStore(link).load()



@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits are not portable")
def test_profile_state_with_group_or_other_permissions_fails_closed(tmp_path: Path):
    path = tmp_path / "personal-profiles.json"
    store = PersonalProfileStore(path)
    store.enable(123, now=1_800_000_000)
    path.chmod(0o644)

    with pytest.raises(PersonalProfileError, match="permissions"):
        PersonalProfileStore(path).load()


def test_stored_profile_schema_rejects_unknown_fields_and_invalid_revision(tmp_path: Path):
    path = tmp_path / "personal-profiles.json"
    payload = {
        "version": 1,
        "profiles": [{
            "telegram_user_id": 123,
            "language": "fa",
            "response_style": "balanced",
            "explanation_level": "beginner",
            "learning_mode": "step_by_step",
            "goals": [],
            "revision": 0,
            "created_at": 1_800_000_000,
            "updated_at": 1_800_000_000,
            "consented_at": 1_800_000_000,
            "unexpected": True,
        }],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(PersonalProfileError):
        PersonalProfileStore(path).load()
