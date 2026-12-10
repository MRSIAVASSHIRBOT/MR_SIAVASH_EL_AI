
"""Tests for owner-only OpenMontage import command and Telegram MP4 validation."""

import pytest

from el_ai.telegram.openmontage_import import (
    MAX_OPENMONTAGE_IMPORT_BYTES,
    OpenMontageImportError,
    has_openmontage_import_command,
    format_openmontage_import_response,
    import_openmontage_bytes,
    import_openmontage_document,
    parse_openmontage_import_caption,
)


DRAFT_ID = "12345678-1234-4234-8234-123456789abc"
MP4 = b"\x00\x00\x00\x18ftypisom-openmontage"


def test_openmontage_import_caption_is_strict_and_canonical():
    assert has_openmontage_import_command("/openmontageimport " + DRAFT_ID)
    assert parse_openmontage_import_caption("/openmontageimport " + DRAFT_ID) == DRAFT_ID
    assert parse_openmontage_import_caption("/openmontageimport@siavash_bot " + DRAFT_ID) == DRAFT_ID
    assert not has_openmontage_import_command("/openmontage " + DRAFT_ID)
    with pytest.raises(OpenMontageImportError):
        parse_openmontage_import_caption("/openmontageimport not-a-uuid")
    with pytest.raises(OpenMontageImportError):
        parse_openmontage_import_caption("/openmontageimport " + DRAFT_ID + " extra")


@pytest.mark.asyncio
async def test_openmontage_import_downloads_document_with_telegram_limit_then_uploads_to_hub():
    class FakeAPI:
        async def download_file(self, file_id, *, max_bytes):
            assert file_id == "telegram-file-id"
            assert max_bytes == MAX_OPENMONTAGE_IMPORT_BYTES
            return MP4

    class FakeHub:
        async def upload_openmontage_media(
            self, telegram_user_id, draft_id, content, *, idempotency_key
        ):
            assert telegram_user_id == 123456
            assert draft_id == DRAFT_ID
            assert content == MP4
            assert idempotency_key == "el-ai:123456:77:openmontage-import"
            return {"draft_version": 4, "approval": "cleared"}

    result = await import_openmontage_document(
        FakeAPI(),
        FakeHub(),
        telegram_user_id=123456,
        draft_id=DRAFT_ID,
        update_id=77,
        document={"file_id": "telegram-file-id", "file_size": len(MP4)},
    )
    assert result["draft_version"] == 4


@pytest.mark.asyncio
async def test_openmontage_import_rejects_oversized_or_invalid_documents_before_upload():
    class FakeAPI:
        calls = 0

        async def download_file(self, file_id, *, max_bytes):
            self.calls += 1
            return b"not an mp4 container"

    class FakeHub:
        async def upload_openmontage_media(self, *args):
            raise AssertionError("Invalid bytes must never reach HUB")

    api = FakeAPI()
    with pytest.raises(OpenMontageImportError, match="20 MB"):
        await import_openmontage_document(
            api, FakeHub(), telegram_user_id=123, draft_id=DRAFT_ID, update_id=78,
            document={"file_id": "too-large", "file_size": MAX_OPENMONTAGE_IMPORT_BYTES + 1},
        )
    assert api.calls == 0

    with pytest.raises(OpenMontageImportError, match="MP4"):
        await import_openmontage_document(
            api, FakeHub(), telegram_user_id=123, draft_id=DRAFT_ID, update_id=79,
            document={"file_id": "bad-signature", "file_size": 100},
        )
    assert api.calls == 1


@pytest.mark.asyncio
async def test_openmontage_import_rejects_missing_document_and_invalid_owner_identity():
    class FakeAPI:
        async def download_file(self, *_args, **_kwargs):
            raise AssertionError("No Telegram download should be attempted")

    class FakeHub:
        async def upload_openmontage_media(self, *_args):
            raise AssertionError("No HUB upload should be attempted")

    with pytest.raises(OpenMontageImportError, match="Document"):
        await import_openmontage_document(
            FakeAPI(), FakeHub(), telegram_user_id=123, draft_id=DRAFT_ID, update_id=80, document=None
        )
    with pytest.raises(OpenMontageImportError, match="identity"):
        await import_openmontage_document(
            FakeAPI(), FakeHub(), telegram_user_id=True, draft_id=DRAFT_ID, update_id=81,
            document={"file_id": "id"},
        )



def test_openmontage_import_response_distinguishes_new_import_from_replay():
    replay = format_openmontage_import_response({
        "idempotent_replay": True,
        "draft_version": 9,
        "approval": "current_state_not_replayed",
    })
    assert "قبلاً پردازش شده" in replay
    assert "دوباره ذخیره نشد" in replay
    assert "نسخهٔ جدید" not in replay
    assert "تأیید قبلی پاک شد" not in replay

    imported = format_openmontage_import_response({
        "idempotent_replay": False,
        "draft_version": 4,
    })
    assert "نسخهٔ جدید Draft: 4" in imported
    assert "تأیید قبلی پاک شد" in imported


@pytest.mark.asyncio
async def test_openmontage_bridge_bytes_upload_uses_stable_idempotency_and_hub_scope():
    calls = []

    class FakeHub:
        async def upload_openmontage_media(
            self, telegram_user_id, draft_id, content, *, idempotency_key
        ):
            calls.append((telegram_user_id, draft_id, content, idempotency_key))
            return {"draft_version": 5}

    result = await import_openmontage_bytes(
        FakeHub(),
        telegram_user_id=123456,
        draft_id=DRAFT_ID,
        update_id=901,
        content=MP4,
    )

    assert result == {"draft_version": 5}
    assert calls == [(
        123456,
        DRAFT_ID,
        MP4,
        "el-ai:123456:901:openmontage-import",
    )]


@pytest.mark.asyncio
async def test_openmontage_bridge_bytes_reject_invalid_mp4_and_identity_before_hub():
    class FakeHub:
        async def upload_openmontage_media(self, *_args, **_kwargs):
            raise AssertionError("Invalid input must never reach HUB")

    invalid_inputs = [
        {"telegram_user_id": True, "draft_id": DRAFT_ID, "update_id": 1, "content": MP4},
        {"telegram_user_id": 123, "draft_id": "not-a-uuid", "update_id": 1, "content": MP4},
        {"telegram_user_id": 123, "draft_id": DRAFT_ID, "update_id": True, "content": MP4},
        {"telegram_user_id": 123, "draft_id": DRAFT_ID, "update_id": 1, "content": b"not an mp4"},
        {
            "telegram_user_id": 123,
            "draft_id": DRAFT_ID,
            "update_id": 1,
            "content": b"\\x00\\x00\\x00\\x18ftyp" + b"x" * MAX_OPENMONTAGE_IMPORT_BYTES,
        },
    ]
    for item in invalid_inputs:
        with pytest.raises(OpenMontageImportError):
            await import_openmontage_bytes(FakeHub(), **item)
