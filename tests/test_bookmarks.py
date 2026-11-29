import json
import os
import time
from pathlib import Path

import pytest

from el_ai.telegram.bookmarks import BookmarkError, BookmarkStore, handle_bookmark_command


def test_add_list_search_delete_and_reload(tmp_path: Path):
    path = tmp_path / "private" / "bookmarks.json"
    store = BookmarkStore(path)
    item, created = store.add(
        123,
        "https://example.com/guide",
        ["Learning", "python"],
        title="راهنمای یادگیری",
        now=1_800_000_000,
    )
    assert created is True
    assert item.tags == ("learning", "python")
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600

    reloaded = BookmarkStore(path)
    assert reloaded.load() == (item,)
    assert reloaded.list_for_user(123, tag="PYTHON") == (item,)
    assert reloaded.search_for_user(123, "راهنمای") == (item,)
    assert reloaded.search_for_user(123, "example.com") == (item,)
    assert reloaded.list_for_user(456) == ()
    assert reloaded.delete(456, item.bookmark_id) is False
    assert reloaded.delete(123, item.bookmark_id) is True
    assert reloaded.list_for_user(123) == ()


def test_duplicate_links_do_not_create_duplicate_records(tmp_path: Path):
    store = BookmarkStore(tmp_path / "bookmarks.json")
    first, created = store.add(123, "https://example.com/a", ["docs"], now=1_800_000_000)
    second, duplicate = store.add(123, "https://example.com/a", ["docs"], now=1_800_000_100)
    assert created is True
    assert duplicate is False
    assert first == second
    assert len(store.list_for_user(123)) == 1


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "file:///etc/passwd",
        "https://user:password@example.com/",
        "https://example.com/a b",
        "https://example.com:99999/",
        "https:///missing-host",
    ],
)
def test_unsafe_or_malformed_urls_are_rejected(tmp_path: Path, url: str):
    with pytest.raises(ValueError):
        BookmarkStore(tmp_path / "bookmarks.json").add(123, url, ["safe"])


def test_tags_are_bounded_unique_and_unicode_aware(tmp_path: Path):
    store = BookmarkStore(tmp_path / "bookmarks.json")
    item, _ = store.add(123, "https://example.com", ["یادگیری", "AI"], now=1_800_000_000)
    assert "یادگیری" in item.tags
    with pytest.raises(ValueError):
        store.add(123, "https://example.org", ["same", "SAME"])
    with pytest.raises(ValueError):
        store.add(123, "https://example.net", ["bad tag"])


def test_owner_data_isolation_and_command_grammar(tmp_path: Path):
    store = BookmarkStore(tmp_path / "bookmarks.json")
    now = int(time.time()) + 100
    added = handle_bookmark_command(
        store,
        123,
        "/bookmark add docs,python | https://example.com/docs | مستندات",
        now=now,
    )
    assert "ذخیره شد" in added
    assert "مستندات" in handle_bookmark_command(store, 123, "/bookmark search docs", now=now)
    assert "پیدا نشد" in handle_bookmark_command(
        store, 456, "/bookmark list", now=now
    )
    item = store.list_for_user(123)[0]
    assert "نشانک پیدا نشد" in handle_bookmark_command(
        store, 456, f"/bookmark delete {item.bookmark_id}", now=now
    )
    assert "نشانک حذف شد" in handle_bookmark_command(
        store, 123, f"/bookmark delete {item.bookmark_id}", now=now
    )


def test_corrupt_or_invalid_bookmark_state_fails_closed(tmp_path: Path):
    path = tmp_path / "bookmarks.json"
    path.write_text(json.dumps({"version": True, "bookmarks": []}), encoding="utf-8")
    with pytest.raises(BookmarkError):
        BookmarkStore(path).load()


def test_bookmark_command_help_and_invalid_grammar(tmp_path: Path):
    store = BookmarkStore(tmp_path / "bookmarks.json")
    assert "/bookmark add" in handle_bookmark_command(store, 123, "/bookmark")
    assert "روش استفاده" in handle_bookmark_command(
        store, 123, "/bookmark add not-enough-parts"
    )
