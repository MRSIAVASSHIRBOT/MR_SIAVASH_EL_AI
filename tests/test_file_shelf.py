from __future__ import annotations

import hashlib

import pytest

from el_ai.telegram.file_shelf import (
    FileShelfError,
    FileShelfStore,
    parse_shelf_command,
    parse_shelf_save_caption,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
KEY = b"\x17" * 32


def store_at(tmp_path):
    return FileShelfStore(tmp_path / "private-vault", key_provider=lambda: KEY)


def test_save_encrypts_file_and_owner_can_list_search_read_and_reload(tmp_path):
    store = store_at(tmp_path)
    item, created = store.save(
        123,
        PNG,
        filename="../../photo.png",
        title="تصویر پروژه",
        tags=("Projects", "AI"),
        now=1_800_000_000,
    )

    assert created is True
    assert item.filename == "photo.png"
    assert item.tags == ("projects", "ai")
    assert item.sha256 == hashlib.sha256(PNG).hexdigest()
    blob = tmp_path / "private-vault" / "blobs" / f"{item.file_id}.bin"
    assert blob.exists()
    assert PNG not in blob.read_bytes()

    assert store.list_for_owner(123) == (item,)
    assert store.list_for_owner(456) == ()
    assert store.search_for_owner(123, "PROJECTS") == (item,)
    assert store.search_for_owner(456, "photo") == ()

    payload, loaded_item = store.read_for_owner(123, item.file_id)
    assert payload == PNG
    assert loaded_item == item
    assert store.read_for_owner(456, item.file_id) is None

    reloaded = store_at(tmp_path)
    assert reloaded.list_for_owner(123) == (item,)
    assert reloaded.read_for_owner(123, item.file_id) == (PNG, item)


def test_duplicate_payload_is_not_stored_twice(tmp_path):
    store = store_at(tmp_path)
    first, created = store.save(123, PNG, title="اول", tags=("docs",), now=100)
    second, duplicate = store.save(123, PNG, title="دوم", tags=("other",), now=200)
    assert created is True
    assert duplicate is False
    assert second == first
    assert len(store.list_for_owner(123)) == 1


def test_delete_is_owner_scoped_and_removes_encrypted_blob(tmp_path):
    store = store_at(tmp_path)
    item, _ = store.save(123, PNG, title="حذف", now=100)
    blob = tmp_path / "private-vault" / "blobs" / f"{item.file_id}.bin"

    assert store.delete_for_owner(456, item.file_id) is False
    assert blob.exists()
    assert store.delete_for_owner(123, item.file_id) is True
    assert not blob.exists()
    assert store.list_for_owner(123) == ()


def test_rejects_unsupported_or_oversized_content(tmp_path):
    store = store_at(tmp_path)
    with pytest.raises(FileShelfError, match="not supported"):
        store.save(123, b"MZ" + b"\x00" * 40, title="برنامه")
    with pytest.raises(FileShelfError, match="20 MB"):
        store.save(123, b"x" * 20_000_001, title="بزرگ")


@pytest.mark.parametrize(
    "tags",
    [
        ("has space",),
        ("same", "SAME"),
        tuple(f"tag{i}" for i in range(9)),
    ],
)
def test_rejects_invalid_tags(tmp_path, tags):
    with pytest.raises(ValueError):
        store_at(tmp_path).save(123, PNG, title="عنوان", tags=tags)


def test_detects_encrypted_blob_tampering(tmp_path):
    store = store_at(tmp_path)
    item, _ = store.save(123, PNG, title="تمامیت", now=100)
    blob = tmp_path / "private-vault" / "blobs" / f"{item.file_id}.bin"
    data = bytearray(blob.read_bytes())
    data[-1] ^= 0x01
    blob.write_bytes(data)

    with pytest.raises(FileShelfError, match="could not be verified"):
        store.read_for_owner(123, item.file_id)


def test_rejects_symlinked_blob_directory(tmp_path):
    root = tmp_path / "private-vault"
    root.mkdir()
    target = tmp_path / "outside"
    target.mkdir()
    (root / "blobs").symlink_to(target, target_is_directory=True)
    with pytest.raises(FileShelfError, match="real directory"):
        FileShelfStore(root, key_provider=lambda: KEY)


def test_parse_explicit_save_caption_and_command_grammar():
    parsed = parse_shelf_save_caption("/shelf save docs,python | راهنمای پایتون")
    assert parsed == (("docs", "python"), "راهنمای پایتون")
    assert parse_shelf_save_caption("/shelf list") is None
    with pytest.raises(ValueError):
        parse_shelf_save_caption("/shelf save docs")

    assert parse_shelf_command("/shelf") == ("list", "")
    assert parse_shelf_command("/shelf search python") == ("search", "python")
    assert parse_shelf_command("/shelf get abc123") == ("get", "abc123")
    assert parse_shelf_command("/shelf delete abc123") == ("delete", "abc123")
    assert parse_shelf_command("/shelf nonsense") == ("help", "")


def test_index_encrypts_metadata_and_authenticates_integrity(tmp_path):
    store = store_at(tmp_path)
    item, _ = store.save(123, PNG, filename="private-photo.png", title="عنوان محرمانه", tags=("private",), now=100)
    index = tmp_path / "private-vault" / "index.json"
    stored = index.read_bytes()

    assert stored.startswith(b"ELAI-FILE-SHELF-INDEX:v1\\n")
    assert "عنوان محرمانه".encode("utf-8") not in stored
    assert b"private-photo.png" not in stored
    assert b"owner_id" not in stored
    assert store_at(tmp_path).list_for_owner(123) == (item,)

    tampered = bytearray(stored)
    tampered[-1] ^= 0x01
    index.write_bytes(tampered)
    with pytest.raises(FileShelfError, match="authentication failed"):
        store_at(tmp_path)


def test_rejects_legacy_plaintext_index(tmp_path):
    root = tmp_path / "private-vault"
    root.mkdir()
    (root / "index.json").write_text('{"version":1,"items":[]}', encoding="utf-8")
    with pytest.raises(FileShelfError, match="not encrypted"):
        FileShelfStore(root, key_provider=lambda: KEY)
