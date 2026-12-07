import json

import httpx
import pytest

from el_ai.telegram.api import TelegramAPIError, TelegramBotAPI, split_telegram_message


@pytest.mark.asyncio
async def test_get_updates_and_send_message_use_bot_api():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, request.read()))
        if request.url.path.endswith("getUpdates"):
            return httpx.Response(200, json={"ok": True, "result": [{"update_id": 7}]})
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 99}})

    api = TelegramBotAPI("123:abcdefghijklmnop", transport=httpx.MockTransport(handler))
    updates = await api.get_updates(offset=8, timeout=10)
    sent = await api.send_message(900, "hello")
    assert updates == [{"update_id": 7}]
    assert sent["message_id"] == 99
    assert calls[0][0].endswith("getUpdates")
    assert calls[1][0].endswith("sendMessage")
    get_updates_payload = json.loads(calls[0][1])
    assert get_updates_payload["allowed_updates"] == ["message"]
    await api.close()


@pytest.mark.asyncio
async def test_get_updates_subscribes_to_callback_queries_only_when_opted_in():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.read()))
        return httpx.Response(200, json={"ok": True, "result": []})

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(handler),
    )
    await api.get_updates(offset=None, timeout=1)
    await api.get_updates(
        offset=None,
        timeout=1,
        include_callback_queries=True,
    )
    assert calls[0]["allowed_updates"] == ["message"]
    assert calls[1]["allowed_updates"] == ["message", "callback_query"]
    await api.close()


@pytest.mark.asyncio
async def test_get_updates_rejects_non_boolean_callback_subscription():
    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(lambda _request: httpx.Response(200, json={"ok": True, "result": []})),
    )
    with pytest.raises(ValueError, match="callback update selection"):
        await api.get_updates(offset=None, timeout=1, include_callback_queries=1)
    await api.close()


@pytest.mark.asyncio
async def test_get_updates_subscribes_to_business_variants_only_when_opted_in():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.read()))
        return httpx.Response(200, json={"ok": True, "result": []})

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(handler),
    )
    await api.get_updates(
        offset=None,
        timeout=10,
        include_business_updates=True,
    )

    assert calls[0]["allowed_updates"] == [
        "message",
        "business_connection",
        "business_message",
        "edited_business_message",
        "deleted_business_messages",
    ]
    await api.close()


@pytest.mark.asyncio
async def test_get_updates_rejects_non_boolean_business_update_selection():
    api = TelegramBotAPI("123:abcdefghijklmnop")
    with pytest.raises(ValueError, match="must be a boolean"):
        await api.get_updates(
            offset=None,
            timeout=10,
            include_business_updates="true",
        )
    await api.close()


@pytest.mark.asyncio
async def test_provider_error_does_not_leak_response_body_or_token():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="secret-token-invalid")

    api = TelegramBotAPI("123:abcdefghijklmnop", transport=httpx.MockTransport(handler))
    with pytest.raises(TelegramAPIError) as error:
        await api.call("getMe", {})
    assert "abcdefghijklmnop" not in str(error.value)
    assert "secret-token-invalid" not in str(error.value)
    assert error.value.__context__ is None
    await api.close()


@pytest.mark.asyncio
async def test_send_message_rejects_invalid_chat_ids_before_network_io():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"ok": True, "result": True})

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(handler),
    )
    for chat_id in (True, False, 0, -1, "900", 1.5):
        with pytest.raises(ValueError, match="chat ID"):
            await api.send_message(chat_id, "hello")
    assert calls == []
    await api.close()


@pytest.mark.asyncio
async def test_send_business_message_includes_exact_connection_id():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, json.loads(request.read())))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 101}})

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(handler),
    )
    result = await api.send_business_message("business-connection-1", 900, "پاسخ مشتری")

    assert result["message_id"] == 101
    assert calls == [(
        "/bot123:abcdefghijklmnop/sendMessage",
        {
            "business_connection_id": "business-connection-1",
            "chat_id": 900,
            "text": "پاسخ مشتری",
        },
    )]
    await api.close()


@pytest.mark.parametrize(
    "connection_id,chat_id,text",
    [
        ("", 900, "reply"),
        (" business-1", 900, "reply"),
        ("business-1 ", 900, "reply"),
        ("business id", 900, "reply"),
        ("x" * 257, 900, "reply"),
        ("business-1", True, "reply"),
        ("business-1", 0, "reply"),
        ("business-1", -1, "reply"),
        ("business-1", 1 << 53, "reply"),
        ("business-1", 900, ""),
        ("business-1", 900, "😀" * 2049),
        ("business-1", 900, "bad " + chr(0xD800)),
    ],
)
@pytest.mark.asyncio
async def test_send_business_message_rejects_invalid_values_before_network_io(
    connection_id, chat_id, text
):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"ok": True, "result": True})

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ValueError):
        await api.send_business_message(connection_id, chat_id, text)
    assert calls == []
    await api.close()


@pytest.mark.asyncio
async def test_send_message_enforces_telegram_utf16_limit():
    api = TelegramBotAPI("123:abcdefghijklmnop")
    with pytest.raises(ValueError, match="UTF-16"):
        await api.send_message(900, "😀" * 2049)
    await api.close()


@pytest.mark.asyncio
async def test_send_message_rejects_unpaired_surrogates_before_network_io():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"ok": True, "result": True})

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ValueError, match="invalid Unicode"):
        await api.send_message(900, "bad " + chr(0xD800))
    assert calls == []
    await api.close()


def test_split_telegram_message_rejects_unpaired_surrogates():
    with pytest.raises(ValueError, match="invalid Unicode"):
        split_telegram_message("bad " + chr(0xD800))


@pytest.mark.asyncio
async def test_send_video_rejects_invalid_unicode_caption_before_network_io():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"ok": True, "result": True})

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(handler),
    )
    video = bytes((0, 0, 0, 24)) + b"ftypisom"
    with pytest.raises(ValueError, match="invalid Unicode"):
        await api.send_video(
            900,
            video,
            filename="video.mp4",
            caption=chr(0xD800),
        )
    assert calls == []
    await api.close()


def test_split_telegram_message_preserves_text_and_respects_utf16_limit():
    text = "پاسخ ✨ 😀 " * 1200

    chunks = split_telegram_message(text)

    assert len(chunks) > 1
    assert "".join(chunks) == text
    assert all(len(chunk.encode("utf-16-le")) // 2 <= 4096 for chunk in chunks)


def test_split_telegram_message_prefers_whitespace_boundaries():
    text = "alpha " * 1000

    chunks = split_telegram_message(text)

    assert len(chunks) > 1
    assert all(chunk.endswith(" ") for chunk in chunks[:-1])
    assert "".join(chunks) == text


def test_split_telegram_message_rejects_invalid_limits():
    with pytest.raises(ValueError):
        split_telegram_message("hello", max_units=0)
    with pytest.raises(ValueError):
        split_telegram_message("hello", max_units=True)


def test_split_telegram_message_handles_unbroken_astral_text():
    text = "😀" * 5000

    chunks = split_telegram_message(text)

    assert len(chunks) > 1
    assert "".join(chunks) == text
    assert all(len(chunk.encode("utf-16-le")) // 2 <= 4096 for chunk in chunks)


@pytest.mark.asyncio
async def test_set_my_commands_sends_scoped_owner_menu_without_leaking_credentials():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, request.read()))
        return httpx.Response(200, json={"ok": True, "result": True})

    api = TelegramBotAPI("123:abcdefghijklmnop", transport=httpx.MockTransport(handler))
    commands = [
        {"command": "start", "description": "شروع گفتگو"},
        {"command": "videohistory", "description": "تاریخچه تولید ویدئو"},
    ]
    result = await api.set_my_commands(
        commands,
        scope={"type": "chat", "chat_id": 123456},
    )

    assert result is True
    assert calls[0][0].endswith("setMyCommands")
    import json
    payload = json.loads(calls[0][1])
    assert payload["commands"] == commands
    assert payload["scope"] == {"type": "chat", "chat_id": 123456}
    assert "abcdefghijklmnop" not in repr(payload)
    await api.close()


@pytest.mark.asyncio
async def test_set_my_commands_rejects_invalid_entries_and_unsafe_scopes():
    api = TelegramBotAPI("123:abcdefghijklmnop")
    with pytest.raises(ValueError):
        await api.set_my_commands([{"command": "Bad", "description": "invalid"}])
    with pytest.raises(ValueError):
        await api.set_my_commands([
            {"command": "help", "description": "one"},
            {"command": "help", "description": "duplicate"},
        ])
    with pytest.raises(ValueError):
        await api.set_my_commands(
            [{"command": "help", "description": "help"}],
            scope={"type": "chat", "chat_id": True},
        )
    await api.close()


@pytest.mark.asyncio
async def test_get_updates_rejects_malformed_or_oversized_collections():
    for result in ([{"update_id": 1}, None], [{"update_id": index} for index in range(101)]):
        def handler(_request: httpx.Request, payload=result) -> httpx.Response:
            return httpx.Response(200, json={"ok": True, "result": payload})

        api = TelegramBotAPI(
            "123:abcdefghijklmnop",
            transport=httpx.MockTransport(handler),
        )
        with pytest.raises(TelegramAPIError, match="invalid update collection"):
            await api.get_updates(offset=None, timeout=10)
        await api.close()

@pytest.mark.asyncio
async def test_send_video_uses_bounded_multipart_upload_and_sanitizes_failures():
    mp4 = b"\x00\x00\x00\x18ftypisom"
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.read()
        calls.append((request, body))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 88}})

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(handler),
    )
    result = await api.send_video(
        900,
        mp4,
        filename="render-123.mp4",
        caption="رندر محلی",
    )
    assert result["message_id"] == 88
    request, body = calls[0]
    assert request.url.path.endswith("sendVideo")
    assert request.headers["content-type"].startswith("multipart/form-data; boundary=")
    assert b'name="chat_id"' in body and b"900" in body
    assert b'name="supports_streaming"' in body
    assert b'filename="render-123.mp4"' in body
    assert b"Content-Type: video/mp4" in body
    assert mp4 in body
    await api.close()


@pytest.mark.asyncio
async def test_send_video_rejects_oversized_invalid_or_unsafe_uploads():
    api = TelegramBotAPI("123:abcdefghijklmnop")
    mp4 = b"\x00\x00\x00\x18ftypisom"
    with pytest.raises(ValueError, match="MP4"):
        await api.send_video(900, b"not-a-video!!", filename="render.mp4")
    with pytest.raises(ValueError, match="filename"):
        await api.send_video(900, mp4, filename="../render.mp4")
    with pytest.raises(ValueError, match="chat ID"):
        await api.send_video(True, mp4, filename="render.mp4")
    with pytest.raises(ValueError, match="caption"):
        await api.send_video(900, mp4, filename="render.mp4", caption="😀" * 513)
    await api.close()



@pytest.mark.asyncio
async def test_send_document_uses_bounded_multipart_csv_upload():
    calls = []
    content = b"\xef\xbb\xbfscene_index,start_seconds\n1,0.000\n"

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.read()
        calls.append((request, body))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 91}})

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(handler),
    )
    result = await api.send_document(
        900,
        content,
        filename="scene-times-12345678.csv",
        caption="زمان‌های شروع صحنه",
    )

    assert result["message_id"] == 91
    request, body = calls[0]
    assert request.url.path.endswith("sendDocument")
    assert request.headers["content-type"].startswith("multipart/form-data; boundary=")
    assert b'name="chat_id"' in body and b"900" in body
    assert b'filename="scene-times-12345678.csv"' in body
    assert b"Content-Type: text/csv" in body
    assert content in body
    await api.close()


@pytest.mark.asyncio
async def test_send_document_rejects_invalid_or_unsafe_uploads():
    api = TelegramBotAPI("123:abcdefghijklmnop")
    with pytest.raises(ValueError, match="chat ID"):
        await api.send_document(True, b"csv", filename="scene.csv")
    with pytest.raises(ValueError, match="non-empty"):
        await api.send_document(900, b"", filename="scene.csv")
    with pytest.raises(ValueError, match="filename"):
        await api.send_document(900, b"csv", filename="../scene.csv")
    with pytest.raises(ValueError, match="caption"):
        await api.send_document(900, b"csv", filename="scene.csv", caption="😀" * 513)
    await api.close()



@pytest.mark.asyncio
async def test_rate_limit_response_preserves_only_bounded_retry_after():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            json={
                "ok": False,
                "error_code": 429,
                "description": "private provider detail must not escape",
                "parameters": {"retry_after": 17},
            },
        )

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(TelegramAPIError) as error:
        await api.call("getMe", {})

    assert error.value.retry_after_seconds == 17
    assert error.value.definitely_not_sent is True
    assert "private provider detail" not in str(error.value)
    assert "abcdefghijklmnop" not in str(error.value)
    assert error.value.__context__ is None
    await api.close()


@pytest.mark.parametrize("retry_after", [True, False, 0, -1, "17", 604801, 17.5])
@pytest.mark.asyncio
async def test_rate_limit_response_ignores_invalid_retry_after_hints(retry_after):
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            json={
                "ok": False,
                "error_code": 429,
                "parameters": {"retry_after": retry_after},
            },
        )

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(TelegramAPIError) as error:
        await api.call("getMe", {})

    assert error.value.retry_after_seconds is None
    assert error.value.definitely_not_sent is True
    await api.close()


@pytest.mark.asyncio
async def test_api_error_code_429_is_recognized_even_with_success_http_status():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "ok": False,
                "error_code": 429,
                "parameters": {"retry_after": 5},
            },
        )

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(TelegramAPIError) as error:
        await api.call("getMe", {})

    assert error.value.retry_after_seconds == 5
    assert error.value.definitely_not_sent is True
    await api.close()


@pytest.mark.asyncio
async def test_send_poll_sends_native_regular_poll_and_quiz_payloads():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.read())
        calls.append((request.url.path, payload))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 81}})

    api = TelegramBotAPI("123:abcdefghijklmnop", transport=httpx.MockTransport(handler))
    regular = await api.send_poll(900, "Question?", ["A", "B"])
    quiz = await api.send_poll(
        900, "Correct answer?", ["Correct", "Wrong"],
        poll_type="quiz", correct_option_id=0,
    )
    assert regular["message_id"] == 81
    assert quiz["message_id"] == 81
    assert calls[0][0].endswith("sendPoll")
    assert calls[0][1]["type"] == "regular"
    assert calls[1][1]["type"] == "quiz"
    assert calls[1][1]["correct_option_id"] == 0
    await api.close()


@pytest.mark.asyncio
async def test_send_poll_rejects_invalid_poll_and_quiz_options_before_network_io():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 81}})

    api = TelegramBotAPI("123:abcdefghijklmnop", transport=httpx.MockTransport(handler))
    invalid = [
        (True, "Question?", ["A", "B"], {}),
        (900, "", ["A", "B"], {}),
        (900, "Question?", ["A"], {}),
        (900, "Question?", ["A", "B"], {"poll_type": "unknown"}),
        (900, "Question?", ["A", "B"], {"poll_type": "quiz"}),
        (900, "Question?", ["A", "B"], {"poll_type": "quiz", "correct_option_id": 3}),
        (900, "Question?", ["A", "B"], {"allows_multiple_answers": "yes"}),
        (900, "Question?", ["A", "B"], {"correct_option_id": 0}),
    ]
    for args in invalid:
        with pytest.raises(ValueError):
            await api.send_poll(*args[:3], **args[3])
    assert calls == []
    await api.close()

@pytest.mark.asyncio
async def test_send_photo_uploads_valid_png_with_safe_multipart_fields():
    calls = []
    png = bytes.fromhex("89504e470d0a1a0a") + b"fake-image-payload"

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.read()
        calls.append((request, body))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 90}})

    api = TelegramBotAPI("123:abcdefghijklmnop", transport=httpx.MockTransport(handler))
    result = await api.send_photo(900, png, filename="generated-image.png", caption="AI image")
    assert result["message_id"] == 90
    request, body = calls[0]
    assert request.url.path.endswith("sendPhoto")
    assert request.headers["content-type"].startswith("multipart/form-data; boundary=")
    assert b'name="chat_id"' in body and b"900" in body
    assert b'filename="generated-image.png"' in body
    assert b"Content-Type: image/png" in body
    assert png in body
    await api.close()


@pytest.mark.asyncio
async def test_send_photo_rejects_invalid_signature_filename_and_caption():
    api = TelegramBotAPI("123:abcdefghijklmnop")
    png = bytes.fromhex("89504e470d0a1a0a") + b"image"
    with pytest.raises(ValueError, match="signature"):
        await api.send_photo(900, b"not an image", filename="image.png")
    with pytest.raises(ValueError, match="filename"):
        await api.send_photo(900, png, filename="../image.png")
    with pytest.raises(ValueError, match="chat ID"):
        await api.send_photo(True, png, filename="image.png")
    with pytest.raises(ValueError, match="caption"):
        await api.send_photo(900, png, filename="image.png", caption="😀" * 513)
    await api.close()


@pytest.mark.asyncio
async def test_answer_callback_query_uses_bounded_bot_api_payload():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, json.loads(request.read())))
        return httpx.Response(200, json={"ok": True, "result": True})

    api = TelegramBotAPI("123:abcdefghijklmnop", transport=httpx.MockTransport(handler))
    assert await api.answer_callback_query("callback-123", text="Received") is True
    assert calls == [(
        "/bot123:abcdefghijklmnop/answerCallbackQuery",
        {"callback_query_id": "callback-123", "show_alert": False, "cache_time": 0, "text": "Received"},
    )]
    await api.close()


@pytest.mark.asyncio
async def test_answer_callback_query_rejects_invalid_values_before_network_io():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"ok": True, "result": True})

    api = TelegramBotAPI("123:abcdefghijklmnop", transport=httpx.MockTransport(handler))
    for query_id in ("", "bad id", "x" * 257):
        with pytest.raises(ValueError, match="callback query ID"):
            await api.answer_callback_query(query_id)
    with pytest.raises(ValueError, match="answer text"):
        await api.answer_callback_query("callback-123", text="😀" * 101)
    with pytest.raises(ValueError, match="boolean"):
        await api.answer_callback_query("callback-123", show_alert=1)
    with pytest.raises(ValueError, match="cache time"):
        await api.answer_callback_query("callback-123", cache_time=True)
    assert calls == []
    await api.close()


@pytest.mark.asyncio
async def test_download_file_uses_get_file_and_bounded_streaming_endpoint():
    payload = b"%PDF-1.7\\nsmall-pdf-payload"
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path.endswith("/getFile"):
            return httpx.Response(200, json={
                "ok": True,
                "result": {"file_path": "documents/file_123.pdf", "file_size": len(payload)},
            })
        return httpx.Response(200, content=payload)

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(handler),
    )
    downloaded = await api.download_file("file-id-123")
    assert downloaded == payload
    assert calls == [
        ("POST", "/bot123:abcdefghijklmnop/getFile"),
        ("GET", "/file/bot123:abcdefghijklmnop/documents/file_123.pdf"),
    ]
    await api.close()


@pytest.mark.asyncio
async def test_download_file_rejects_traversal_redirect_and_oversized_metadata():
    calls = []

    def traversal_handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={
            "ok": True,
            "result": {"file_path": "documents/../secrets.txt", "file_size": 10},
        })

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(traversal_handler),
    )
    with pytest.raises(TelegramAPIError, match="unsafe file path"):
        await api.download_file("file-id-123")
    assert len(calls) == 1
    await api.close()

    calls.clear()

    def oversized_handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={
            "ok": True,
            "result": {"file_path": "documents/large.bin", "file_size": 20_000_001},
        })

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(oversized_handler),
    )
    with pytest.raises(ValueError, match="download limit"):
        await api.download_file("file-id-123")
    assert len(calls) == 1
    await api.close()


@pytest.mark.asyncio
async def test_download_file_enforces_actual_stream_size_without_trusting_metadata():
    calls = []

    class ChunkedPayload(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"x" * 80
            yield b"y" * 80
            yield b"z" * 80

        async def aclose(self) -> None:
            return None

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path.endswith("/getFile"):
            return httpx.Response(200, json={
                "ok": True,
                "result": {"file_path": "documents/unknown-size.bin"},
            })
        return httpx.Response(200, stream=ChunkedPayload())

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ValueError, match="download limit"):
        await api.download_file("file-id-123", max_bytes=128)
    assert len(calls) == 2
    await api.close()


@pytest.mark.asyncio
async def test_download_file_rejects_redirect_without_following_external_location():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url))
        if request.url.path.endswith("/getFile"):
            return httpx.Response(200, json={
                "ok": True,
                "result": {"file_path": "documents/file_123.pdf"},
            })
        return httpx.Response(302, headers={"location": "https://example.invalid/collect"})

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(TelegramAPIError, match="redirect"):
        await api.download_file("file-id-123")
    assert len(calls) == 2
    assert calls[1][1].host == "api.telegram.org"
    await api.close()


@pytest.mark.asyncio
async def test_send_document_accepts_valid_pdf_with_correct_mime_and_signature():
    calls = []
    document = b"%PDF-1.7\\nvalidated-pdf"

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.read()
        calls.append((request, body))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 92}})

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(handler),
    )
    result = await api.send_document(
        900,
        document,
        filename="compressed-92.pdf",
        caption="Compressed PDF",
    )
    assert result["message_id"] == 92
    request, body = calls[0]
    assert request.url.path.endswith("/sendDocument")
    assert b'filename="compressed-92.pdf"' in body
    assert b"Content-Type: application/pdf" in body
    assert document in body
    await api.close()


@pytest.mark.asyncio
async def test_send_document_rejects_mismatched_magic_and_unsupported_extensions():
    api = TelegramBotAPI("123:abcdefghijklmnop")
    with pytest.raises(ValueError, match="signature"):
        await api.send_document(900, b"not a pdf", filename="output.pdf")
    with pytest.raises(ValueError, match="filename"):
        await api.send_document(900, b"payload", filename="output.exe")
    await api.close()


@pytest.mark.asyncio
async def test_get_updates_subscribes_to_inline_queries_only_when_opted_in():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.read()))
        return httpx.Response(200, json={"ok": True, "result": []})

    api = TelegramBotAPI("123:abcdefghijklmnop", transport=httpx.MockTransport(handler))
    await api.get_updates(offset=None, timeout=1)
    await api.get_updates(offset=None, timeout=1, include_inline_queries=True)
    assert calls[0]["allowed_updates"] == ["message"]
    assert calls[1]["allowed_updates"] == ["message", "inline_query"]
    await api.close()


@pytest.mark.asyncio
async def test_get_updates_rejects_non_boolean_inline_subscription():
    api = TelegramBotAPI("123:abcdefghijklmnop")
    with pytest.raises(ValueError, match="inline query selection"):
        await api.get_updates(offset=None, timeout=1, include_inline_queries=1)
    await api.close()


@pytest.mark.asyncio
async def test_answer_inline_query_sends_personal_text_articles():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, json.loads(request.read())))
        return httpx.Response(200, json={"ok": True, "result": True})

    api = TelegramBotAPI("123:abcdefghijklmnop", transport=httpx.MockTransport(handler))
    result = await api.answer_inline_query(
        "inline-1",
        [{
            "type": "article",
            "id": "text-1",
            "title": "ارسال متن",
            "description": "متن",
            "input_message_content": {"message_text": "سلام"},
        }],
        cache_time=0,
        is_personal=True,
    )
    assert result is True
    assert calls == [(
        "/bot123:abcdefghijklmnop/answerInlineQuery",
        {
            "inline_query_id": "inline-1",
            "results": [{
                "type": "article",
                "id": "text-1",
                "title": "ارسال متن",
                "description": "متن",
                "input_message_content": {"message_text": "سلام"},
            }],
            "cache_time": 0,
            "is_personal": True,
        },
    )]
    await api.close()


@pytest.mark.parametrize(
    "query_id,results,kwargs",
    [
        ("", [], {}),
        ("bad id", [], {}),
        ("q" * 257, [], {}),
        ("ok", [{}], {}),
        ("ok", [{"type": "photo", "id": "x", "title": "t", "input_message_content": {"message_text": "x"}}], {}),
        ("ok", [{"type": "article", "id": "x" * 65, "title": "t", "input_message_content": {"message_text": "x"}}], {}),
        ("ok", [{"type": "article", "id": "x", "title": "t", "input_message_content": {"message_text": "x" * 4097}}], {}),
        ("ok", [], {"cache_time": True}),
        ("ok", [], {"is_personal": 1}),
        ("ok", [], {"next_offset": "x" * 65}),
    ],
)
@pytest.mark.asyncio
async def test_answer_inline_query_rejects_invalid_values_before_network_io(query_id, results, kwargs):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"ok": True, "result": True})

    api = TelegramBotAPI("123:abcdefghijklmnop", transport=httpx.MockTransport(handler))
    with pytest.raises(ValueError):
        await api.answer_inline_query(query_id, results, **kwargs)
    assert calls == []
    await api.close()


@pytest.mark.asyncio
async def test_send_document_accepts_signature_checked_wav():
    calls = []
    document = (
        b"RIFF" + (36).to_bytes(4, "little") + b"WAVEfmt "
        + b"\x10\x00\x00\x00\x01\x00\x01\x00"
        + (8000).to_bytes(4, "little") + (16000).to_bytes(4, "little")
        + b"\x02\x00\x10\x00data\x00\x00\x00\x00"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.read()
        calls.append((request, body))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 93}})

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(handler),
    )
    result = await api.send_document(
        900,
        document,
        filename="spatial-93.wav",
        caption="Spatial audio",
    )
    assert result["message_id"] == 93
    request, body = calls[0]
    assert request.url.path.endswith("/sendDocument")
    assert b'filename="spatial-93.wav"' in body
    assert b"Content-Type: audio/wav" in body
    assert document in body
    await api.close()



@pytest.mark.asyncio
async def test_send_document_accepts_json_export_with_application_json_mime():
    calls = []
    document = b'{"schema":"mr-siavash-el-ai.personal-export.v1","data":{}}'

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.read()
        calls.append((request, body))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 94}})

    api = TelegramBotAPI(
        "123:abcdefghijklmnop",
        transport=httpx.MockTransport(handler),
    )
    result = await api.send_document(
        900,
        document,
        filename="mr-siavash-personal-export.json",
        caption="Private JSON export",
    )
    assert result["message_id"] == 94
    request, body = calls[0]
    assert request.url.path.endswith("/sendDocument")
    assert b'filename="mr-siavash-personal-export.json"' in body
    assert b"Content-Type: application/json" in body
    assert document in body
    await api.close()
