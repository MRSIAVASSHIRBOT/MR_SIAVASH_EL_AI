import pytest

from el_ai.telegram.updates import TelegramUpdateError, parse_telegram_update


def test_parser_projects_only_bounded_message_fields():
    parsed = parse_telegram_update({
        "update_id": 12,
        "message": {
            "message_id": 99,
            "chat": {"id": 123, "type": "private", "title": "ignored"},
            "from": {"id": 123, "username": "ignored"},
            "text": "/help",
            "unexpected": "ignored",
        },
    })
    assert parsed.update_id == 12
    assert parsed.event_type == "message"
    assert parsed.message == {
        "chat": {"id": 123, "type": "private"},
        "from": {"id": 123},
        "text": "/help",
    }
    assert parsed.ignored_reason is None
    assert parsed.business_event is None


def test_parser_keeps_valid_non_text_messages_for_the_router():
    parsed = parse_telegram_update({
        "update_id": 15,
        "message": {
            "chat": {"id": 123, "type": "private"},
            "from": {"id": 123},
            "photo": [{"file_id": "opaque"}],
        },
    })
    assert parsed.message == {
        "chat": {"id": 123, "type": "private"},
        "from": {"id": 123},
        "photo": {"file_id": "opaque"},
    }
    assert parsed.ignored_reason is None


def test_parser_preserves_acknowledgeable_unsupported_update_ids():
    parsed = parse_telegram_update({"update_id": 13, "callback_query": {"id": "opaque"}})
    assert parsed.update_id == 13
    assert parsed.message is None
    assert parsed.ignored_reason == "invalid_callback_query"
    assert parsed.event_type == "callback_query"


def test_explicit_null_regular_message_keeps_legacy_unsupported_behavior():
    parsed = parse_telegram_update({"update_id": 17, "message": None})
    assert parsed.update_id == 17
    assert parsed.message is None
    assert parsed.ignored_reason == "unsupported_update"
    assert parsed.event_type == "unsupported"


@pytest.mark.parametrize(
    "message",
    [
        None,
        {"chat": {"id": True, "type": "private"}, "text": "hello"},
        {"chat": {"id": 123, "type": "unknown"}, "text": "hello"},
        {"chat": {"id": 123, "type": "private"}, "from": {"id": True}, "text": "hello"},
        {"chat": {"id": 123, "type": "private"}, "text": 42},
        {"chat": {"id": 123, "type": "private"}, "text": "😀" * 2049},
    ],
)
def test_parser_ignores_malformed_nested_message_without_losing_update_id(message):
    parsed = parse_telegram_update({"update_id": 14, "message": message})
    assert parsed.update_id == 14
    assert parsed.message is None
    assert parsed.ignored_reason is not None


@pytest.mark.parametrize(
    "value",
    [
        None,
        {},
        {"update_id": True},
        {"update_id": -1},
        {"update_id": "15"},
    ],
)
def test_parser_rejects_unacknowledgeable_update_envelopes(value):
    with pytest.raises(TelegramUpdateError):
        parse_telegram_update(value)


def test_parser_ignores_text_with_unpaired_surrogates():
    parsed = parse_telegram_update({
        "update_id": 16,
        "message": {
            "chat": {"id": 123, "type": "private"},
            "text": chr(0xD800),
        },
    })
    assert parsed.message is None
    assert parsed.ignored_reason == "invalid_text"


def _business_message(**overrides):
    value = {
        "business_connection_id": "connection-123",
        "message_id": 51,
        "date": 1_800_000_000,
        "chat": {"id": 200, "type": "private", "first_name": "ignored"},
        "from": {"id": 300, "is_bot": False, "username": "ignored"},
        "text": "سلام",
    }
    value.update(overrides)
    return value


def test_business_connection_null_rights_are_treated_as_no_grants():
    parsed = parse_telegram_update({
        "update_id": 112,
        "business_connection": {
            "id": "connection-123",
            "user": {"id": 200},
            "user_chat_id": 200,
            "date": 1_800_000_000,
            "is_enabled": True,
            "rights": None,
        },
    })
    assert parsed.business_event["rights"] == {}


def test_business_connection_is_normalized_with_only_known_rights():
    parsed = parse_telegram_update({
        "update_id": 100,
        "business_connection": {
            "id": "connection-123",
            "user": {"id": 200, "username": "ignored"},
            "user_chat_id": 200,
            "date": 1_800_000_000,
            "is_enabled": True,
            "rights": {
                "can_reply": True,
                "can_read_messages": False,
                "future_unknown_permission": True,
            },
        },
    })
    assert parsed.event_type == "business_connection"
    assert parsed.message is None
    assert parsed.ignored_reason is None
    assert parsed.business_event == {
        "contract_version": "telegram-business-event.v1",
        "event_type": "business_connection",
        "connection_id": "connection-123",
        "business_user_id": 200,
        "user_chat_id": 200,
        "connected_at": 1_800_000_000,
        "is_enabled": True,
        "rights": {"can_reply": True, "can_read_messages": False},
    }


@pytest.mark.parametrize(
    "connection",
    [
        None,
        {"id": "", "user": {"id": 200}, "user_chat_id": 200, "date": 1, "is_enabled": True},
        {"id": "connection-123", "user": {"id": True}, "user_chat_id": 200, "date": 1, "is_enabled": True},
        {"id": "connection-123", "user": {"id": 200}, "user_chat_id": True, "date": 1, "is_enabled": True},
        {"id": "connection-123", "user": {"id": 200}, "user_chat_id": 200, "date": 1, "is_enabled": 1},
        {
            "id": "connection-123",
            "user": {"id": 200},
            "user_chat_id": 200,
            "date": 1,
            "is_enabled": True,
            "rights": {"can_reply": "true"},
        },
    ],
)
def test_malformed_business_connection_is_not_forwarded(connection):
    parsed = parse_telegram_update({"update_id": 101, "business_connection": connection})
    assert parsed.update_id == 101
    assert parsed.event_type == "business_connection"
    assert parsed.business_event is None
    assert parsed.ignored_reason == "invalid_business_connection"


def test_business_message_is_normalized_and_separated_from_owner_message():
    parsed = parse_telegram_update({
        "update_id": 102,
        "business_message": _business_message(),
    })
    assert parsed.event_type == "business_message"
    assert parsed.message is None
    assert parsed.ignored_reason is None
    assert parsed.business_event == {
        "contract_version": "telegram-business-event.v1",
        "event_type": "business_message",
        "connection_id": "connection-123",
        "message": {
            "message_id": 51,
            "date": 1_800_000_000,
            "chat": {"id": 200, "type": "private"},
            "sender": {"id": 300, "is_bot": False},
            "text": "سلام",
        },
    }


def test_edited_business_message_has_its_own_event_type():
    parsed = parse_telegram_update({
        "update_id": 103,
        "edited_business_message": _business_message(caption="نسخهٔ ویرایش‌شده", text=None),
    })
    assert parsed.event_type == "edited_business_message"
    assert parsed.business_event["event_type"] == "edited_business_message"
    assert parsed.business_event["message"]["caption"] == "نسخهٔ ویرایش‌شده"


def test_business_media_is_classified_without_exposing_file_ids():
    parsed = parse_telegram_update({
        "update_id": 104,
        "business_message": _business_message(
            text=None,
            photo=[{"file_id": "do-not-copy", "file_unique_id": "also-do-not-copy"}],
        ),
    })
    assert parsed.business_event["message"]["media_kind"] == "photo"
    assert "file_id" not in str(parsed.business_event)
    assert "file_unique_id" not in str(parsed.business_event)


@pytest.mark.parametrize(
    "message",
    [
        _business_message(chat={"id": -200, "type": "private"}),
        _business_message(chat={"id": 200, "type": "group"}),
        _business_message(business_connection_id=""),
        _business_message(message_id=True),
        _business_message(date=False),
        _business_message(text="😀" * 2049),
        _business_message(text=42),
        _business_message(text="both", caption="invalid"),
        _business_message(**{"from": {"id": True}}),
        _business_message(**{"from": None}),
    ],
)
def test_invalid_business_message_is_not_forwarded(message):
    parsed = parse_telegram_update({"update_id": 105, "business_message": message})
    assert parsed.event_type == "business_message"
    assert parsed.business_event is None
    assert parsed.ignored_reason == "invalid_business_message"


def test_business_message_preserves_business_account_direction_flag():
    parsed = parse_telegram_update({
        "update_id": 110,
        "business_message": _business_message(is_from_business_account=True),
    })
    assert parsed.business_event["message"]["is_from_business_account"] is True


def test_business_message_rejects_non_boolean_business_account_direction_flag():
    parsed = parse_telegram_update({
        "update_id": 111,
        "business_message": _business_message(is_from_business_account="true"),
    })
    assert parsed.business_event is None
    assert parsed.ignored_reason == "invalid_business_message"


def test_deleted_business_messages_are_normalized():
    parsed = parse_telegram_update({
        "update_id": 106,
        "deleted_business_messages": {
            "business_connection_id": "connection-123",
            "chat": {"id": 200, "type": "private"},
            "message_ids": [51, 52],
        },
    })
    assert parsed.event_type == "deleted_business_messages"
    assert parsed.business_event == {
        "contract_version": "telegram-business-event.v1",
        "event_type": "deleted_business_messages",
        "connection_id": "connection-123",
        "chat": {"id": 200, "type": "private"},
        "message_ids": [51, 52],
    }


@pytest.mark.parametrize(
    "deleted",
    [
        None,
        {"business_connection_id": "connection-123", "chat": {"id": 200, "type": "group"}, "message_ids": [1]},
        {"business_connection_id": "connection-123", "chat": {"id": 200, "type": "private"}, "message_ids": []},
        {"business_connection_id": "connection-123", "chat": {"id": 200, "type": "private"}, "message_ids": [1, True]},
        {"business_connection_id": "connection-123", "chat": {"id": 200, "type": "private"}, "message_ids": [1, 1]},
    ],
)
def test_invalid_deleted_business_messages_are_not_forwarded(deleted):
    parsed = parse_telegram_update({"update_id": 107, "deleted_business_messages": deleted})
    assert parsed.business_event is None
    assert parsed.ignored_reason == "invalid_deleted_business_messages"


def test_update_with_multiple_event_variants_is_rejected():
    with pytest.raises(TelegramUpdateError, match="multiple event variants"):
        parse_telegram_update({
            "update_id": 108,
            "message": {"chat": {"id": 123, "type": "private"}, "text": "hello"},
            "business_message": _business_message(),
        })


def test_business_events_never_populate_regular_message_field():
    parsed = parse_telegram_update({
        "update_id": 109,
        "business_message": _business_message(),
    })
    assert parsed.message is None
    assert parsed.business_event is not None


def test_callback_query_is_projected_without_forwarding_raw_message_or_user_fields():
    parsed = parse_telegram_update({
        "update_id": 220,
        "callback_query": {
            "id": "callback-opaque-220",
            "from": {"id": 123, "username": "must-not-leak"},
            "message": {
                "message_id": 9,
                "chat": {"id": 123, "type": "private", "title": "must-not-leak"},
                "text": "private source text",
            },
            "data": "menu:help",
            "chat_instance": "must-not-leak",
        },
    })
    assert parsed.event_type == "callback_query"
    assert parsed.message is None
    assert parsed.callback_query == {
        "id": "callback-opaque-220",
        "from": {"id": 123},
        "data": "menu:help",
        "chat": {"id": 123, "type": "private"},
        "message_id": 9,
    }
    assert "must-not-leak" not in repr(parsed.callback_query)
    assert "private source text" not in repr(parsed.callback_query)


@pytest.mark.parametrize(
    "callback",
    [
        None,
        {"id": "q", "from": {"id": 1}, "data": ""},
        {"id": "q", "from": {"id": True}, "data": "menu:help"},
        {"id": "q", "from": {"id": 1}, "data": "😀" * 17},
        {"id": "q", "from": {"id": 1}, "data": "menu:help", "message": {"message_id": True, "chat": {"id": 1, "type": "private"}}},
        {"id": "q", "from": {"id": 1}, "data": "menu:help", "inline_message_id": "inline", "message": {"message_id": 1, "chat": {"id": 1, "type": "private"}}},
    ],
)
def test_invalid_callback_query_is_ignored_without_losing_update_id(callback):
    parsed = parse_telegram_update({"update_id": 221, "callback_query": callback})
    assert parsed.update_id == 221
    assert parsed.event_type == "callback_query"
    assert parsed.callback_query is None
    assert parsed.ignored_reason == "invalid_callback_query"


def test_callback_query_must_be_the_only_update_variant():
    with pytest.raises(TelegramUpdateError, match="multiple event variants"):
        parse_telegram_update({
            "update_id": 222,
            "message": {"chat": {"id": 1, "type": "private"}, "text": "hello"},
            "callback_query": {"id": "q", "from": {"id": 1}, "data": "menu:help"},
        })


def test_parser_preserves_bounded_document_metadata_and_caption():
    parsed = parse_telegram_update({
        "update_id": 18,
        "message": {
            "chat": {"id": 123, "type": "private"},
            "from": {"id": 123},
            "caption": "/pdfcompress",
            "document": {
                "file_id": "file-id-123",
                "file_size": 1024,
                "file_name": "secret-name.pdf",
                "mime_type": "application/pdf",
            },
        },
    })
    assert parsed.message == {
        "chat": {"id": 123, "type": "private"},
        "from": {"id": 123},
        "caption": "/pdfcompress",
        "document": {"file_id": "file-id-123", "file_size": 1024},
    }
    assert "secret-name.pdf" not in str(parsed.message)
    assert "application/pdf" not in str(parsed.message)


def test_parser_uses_pixel_dimensions_when_photo_file_sizes_are_missing():
    parsed = parse_telegram_update({
        "update_id": 22,
        "message": {
            "chat": {"id": 123, "type": "private"},
            "from": {"id": 123},
            "photo": [
                {"file_id": "small", "width": 90, "height": 90},
                {"file_id": "large", "width": 1280, "height": 720},
            ],
        },
    })
    assert parsed.message["photo"] == {"file_id": "large"}


def test_parser_selects_largest_photo_metadata_without_retaining_extra_fields():
    parsed = parse_telegram_update({
        "update_id": 19,
        "message": {
            "chat": {"id": 123, "type": "private"},
            "from": {"id": 123},
            "photo": [
                {"file_id": "small", "file_size": 100},
                {"file_id": "large", "file_size": 900, "width": 1000, "height": 900},
            ],
        },
    })
    assert parsed.message["photo"] == {"file_id": "large", "file_size": 900}


@pytest.mark.parametrize(
    "media",
    [
        {"document": {"file_id": "bad id"}},
        {"document": {"file_id": "x", "file_size": True}},
        {"photo": [{"file_id": "x"}, {"file_id": "bad id"}]},
        {"photo": []},
        {"document": {"file_id": "x"}, "photo": [{"file_id": "y"}]},
    ],
)
def test_parser_rejects_malformed_file_metadata(media):
    parsed = parse_telegram_update({
        "update_id": 20,
        "message": {
            "chat": {"id": 123, "type": "private"},
            **media,
        },
    })
    assert parsed.message is None
    assert parsed.ignored_reason is not None


def test_parser_rejects_oversized_media_caption():
    parsed = parse_telegram_update({
        "update_id": 21,
        "message": {
            "chat": {"id": 123, "type": "private"},
            "caption": "😀" * 513,
            "document": {"file_id": "file-id-123"},
        },
    })
    assert parsed.message is None
    assert parsed.ignored_reason == "invalid_text"


def test_parser_projects_inline_query_without_profile_or_location_data():
    parsed = parse_telegram_update({
        "update_id": 510,
        "inline_query": {
            "id": "inline-query-510",
            "from": {"id": 123, "username": "ignored"},
            "query": "سلام دنیا",
            "offset": "",
            "chat_type": "group",
            "location": {"latitude": 51.0, "longitude": 9.0},
        },
    })
    assert parsed.event_type == "inline_query"
    assert parsed.message is None
    assert parsed.inline_query == {
        "id": "inline-query-510",
        "from": {"id": 123},
        "query": "سلام دنیا",
        "offset": "",
    }


@pytest.mark.parametrize(
    "inline_query",
    [
        None,
        {},
        {"id": "query", "from": {"id": True}, "query": "hello"},
        {"id": "query", "from": {"id": 123}, "query": "x" * 257},
        {"id": "query", "from": {"id": 123}, "query": "bad\\x00query"},
        {"id": "query", "from": {"id": 123}, "query": "hello", "offset": "x" * 65},
    ],
)
def test_parser_ignores_invalid_inline_query_without_losing_update_id(inline_query):
    parsed = parse_telegram_update({"update_id": 511, "inline_query": inline_query})
    assert parsed.update_id == 511
    assert parsed.event_type == "inline_query"
    assert parsed.inline_query is None
    assert parsed.ignored_reason == "invalid_inline_query"


def test_inline_query_must_be_the_only_update_variant():
    with pytest.raises(TelegramUpdateError, match="multiple event variants"):
        parse_telegram_update({
            "update_id": 512,
            "inline_query": {
                "id": "inline-query-512",
                "from": {"id": 123},
                "query": "hello",
            },
            "message": {"chat": {"id": 123, "type": "private"}, "text": "hello"},
        })
