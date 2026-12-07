import json
import os
import stat
import time

import pytest

from el_ai.telegram.conversations import (
    MAX_CONTEXT_CHARS,
    MAX_CONTEXT_MESSAGES,
    MAX_SESSIONS_PER_USER,
    ConversationError,
    ConversationStore as BaseConversationStore,
    handle_session_command,
)

class _StaticConversationKeyProvider:
    def __init__(self, key=b"conversation-test-key-32-bytes!!"):
        self.key = key

    def get_existing_key(self):
        return self.key

    def get_or_create_key(self):
        return self.key


def _conversation_store(path, *, key=b"conversation-test-key-32-bytes!!", provider=None):
    return BaseConversationStore(
        path,
        key_provider=provider or _StaticConversationKeyProvider(key),
    )

def test_conversations_are_not_persisted_before_explicit_consent(tmp_path):
    store = _conversation_store(tmp_path / "sessions.json")
    assert store.get(123) is None
    assert not (tmp_path / "sessions.json").exists()
    assert "خاموش" in handle_session_command(store, 123, "/session")


def test_enable_creates_private_session_and_persists_consent(tmp_path):
    path = tmp_path / "sessions.json"
    store = _conversation_store(path)
    now = int(time.time())
    state = store.enable(123, now=now)
    assert state.capture_enabled is True
    assert state.consented_at == now
    assert state.active_session_id is not None
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    loaded = _conversation_store(path).get(123)
    assert loaded is not None
    assert loaded.active_session_id == state.active_session_id


def test_exchange_capture_is_idempotent_and_auto_titles_session(tmp_path):
    store = _conversation_store(tmp_path / "sessions.json")
    store.enable(123)
    assert store.append_exchange(123, 44, "پرسش اول", "پاسخ اول") is True
    assert store.append_exchange(123, 44, "پرسش اول", "پاسخ اول") is False
    state = store.get(123)
    session = state.sessions[0]
    assert session.title == "پرسش اول"
    assert [(turn.role, turn.content) for turn in session.turns] == [
        ("user", "پرسش اول"), ("assistant", "پاسخ اول")
    ]


def test_pause_stops_capture_without_deleting_history(tmp_path):
    store = _conversation_store(tmp_path / "sessions.json")
    store.enable(123)
    store.append_exchange(123, 1, "پرسش", "پاسخ")
    store.pause(123)
    assert store.append_exchange(123, 2, "پرسش دوم", "پاسخ دوم") is False
    state = store.get(123)
    assert state.capture_enabled is False
    assert len(state.sessions[0].turns) == 2


def test_resume_requires_prior_consent(tmp_path):
    store = _conversation_store(tmp_path / "sessions.json")
    with pytest.raises(ValueError):
        store.resume(123)


def test_resume_restores_capture_after_pause(tmp_path):
    store = _conversation_store(tmp_path / "sessions.json")
    store.enable(123)
    store.pause(123)
    state = store.resume(123)
    assert state.capture_enabled is True
    assert store.append_exchange(123, 2, "پرسش", "پاسخ") is True


def test_sessions_can_be_created_listed_switched_and_renamed(tmp_path):
    store = _conversation_store(tmp_path / "sessions.json")
    first = store.enable(123).sessions[0]
    second = store.new_session(123, "پروژهٔ دوم")
    assert second.session_id != first.session_id
    assert store.get(123).active_session_id == second.session_id
    store.use_session(123, first.session_id)
    renamed = store.rename_session(123, "موضوع اول")
    assert renamed.title == "موضوع اول"
    assert store.get(123).active_session_id == first.session_id


def test_session_history_and_commands_are_owner_scoped(tmp_path):
    store = _conversation_store(tmp_path / "sessions.json")
    store.enable(123)
    store.append_exchange(123, 1, "سلام", "درود")
    rendered = handle_session_command(store, 123, "/session history")
    assert "شما: سلام" in rendered
    assert "EL_AI: درود" in rendered
    assert store.get(456) is None


def test_delete_active_session_keeps_other_sessions(tmp_path):
    store = _conversation_store(tmp_path / "sessions.json")
    first = store.enable(123).sessions[0]
    second = store.new_session(123, "دوم")
    assert store.delete_session(123)
    state = store.get(123)
    assert len(state.sessions) == 1
    assert state.active_session_id == first.session_id
    assert state.sessions[0].session_id != second.session_id


def test_delete_all_revokes_consent_and_removes_history(tmp_path):
    store = _conversation_store(tmp_path / "sessions.json")
    store.enable(123)
    store.append_exchange(123, 1, "محرمانه", "پاسخ")
    assert store.delete_all(123) is True
    assert store.get(123) is None
    assert handle_session_command(store, 123, "/session").startswith(
        "تاریخچهٔ مکالمه خاموش است"
    )


def test_context_window_is_bounded_and_keeps_recent_order(tmp_path):
    store = _conversation_store(tmp_path / "sessions.json")
    store.enable(123)
    for update_id in range(1, 7):
        store.append_exchange(
            123, update_id, f"پرسش {update_id}", f"پاسخ {update_id}"
        )
    context = store.recent_context(123)
    assert len(context) <= MAX_CONTEXT_MESSAGES
    assert sum(len(item["content"]) for item in context) <= MAX_CONTEXT_CHARS
    assert context[-1] == {"role": "assistant", "content": "پاسخ 6"}
    assert context[0]["content"] == "پرسش 3"


def test_context_limits_reject_unbounded_requests(tmp_path):
    store = _conversation_store(tmp_path / "sessions.json")
    store.enable(123)
    with pytest.raises(ValueError):
        store.recent_context(123, max_messages=MAX_SESSIONS_PER_USER + 100)
    with pytest.raises(ValueError):
        store.recent_context(123, max_chars=MAX_CONTEXT_CHARS + 1)


def test_old_sessions_expire_and_capture_gets_an_empty_replacement(tmp_path):
    path = tmp_path / "sessions.json"
    store = _conversation_store(path)
    store.enable(123)
    store.append_exchange(123, 1, "قدیمی", "پاسخ")
    reopened = _conversation_store(path)
    future = int(time.time()) + 31 * 24 * 60 * 60
    reopened.load(now=future)
    state = reopened._users[123]
    assert len(state.sessions) == 1
    assert state.sessions[0].turns == ()
    assert state.active_session_id == state.sessions[0].session_id


def test_ten_session_limit_is_enforced(tmp_path):
    store = _conversation_store(tmp_path / "sessions.json")
    store.enable(123)
    for index in range(MAX_SESSIONS_PER_USER + 2):
        store.new_session(123, f"موضوع {index}")
    state = store.get(123)
    assert len(state.sessions) == MAX_SESSIONS_PER_USER
    assert state.sessions[-1].title == f"موضوع {MAX_SESSIONS_PER_USER + 1}"


def test_invalid_permissions_and_malformed_schema_fail_closed(tmp_path):
    path = tmp_path / "sessions.json"
    path.write_text(json.dumps({"version": 2, "users": []}), encoding="utf-8")
    if os.name == "posix":
        path.chmod(0o644)
        with pytest.raises(ConversationError, match="permissions"):
            _conversation_store(path).load()
        path.chmod(0o600)
    with pytest.raises(ConversationError, match="envelope"):
        _conversation_store(path).load()


def test_context_is_explicit_local_data_and_store_has_no_network_client(tmp_path):
    store = _conversation_store(tmp_path / "sessions.json")
    store.enable(123)
    store.append_exchange(123, 1, "این فقط تاریخچه محلی است", "پاسخ")
    assert store.recent_context(123)[0]["content"] == "این فقط تاریخچه محلی است"
    assert not hasattr(store, "ask")


def test_session_command_consent_rejects_extra_text(tmp_path):
    store = _conversation_store(tmp_path / "sessions.json")
    rendered = handle_session_command(store, 123, "/session enable please")
    assert "بدون متن اضافی" in rendered
    assert store.get(123) is None


def test_delete_last_active_session_keeps_capture_ready(tmp_path):
    store = _conversation_store(tmp_path / "sessions.json")
    original = store.enable(123).sessions[0]
    assert store.delete_session(123) is True
    state = store.get(123)
    assert state.capture_enabled is True
    assert state.active_session_id is not None
    assert state.active_session_id != original.session_id
    assert len(state.sessions) == 1
    assert state.sessions[0].turns == ()
    assert store.append_exchange(123, 2, "پرسش جدید", "پاسخ جدید") is True


def test_malformed_nested_role_value_fails_closed(tmp_path):
    path = tmp_path / "sessions.json"
    store = _conversation_store(path)
    store.enable(123)
    store.append_exchange(123, 1, "پرسش", "پاسخ")
    payload = store._payload()
    payload["users"][0]["sessions"][0]["turns"][0]["role"] = []
    path.write_text(json.dumps(payload), encoding="utf-8")
    if os.name == "posix":
        path.chmod(0o600)
    with pytest.raises(ConversationError, match="user state"):
        _conversation_store(path).load()

def test_new_session_state_is_encrypted_at_rest_and_roundtrips(tmp_path):
    path = tmp_path / "sessions.json"
    store = _conversation_store(path)
    store.enable(123)
    store.append_exchange(123, 7, "متن کاملاً خصوصی", "پاسخ خصوصی")

    raw = path.read_text(encoding="utf-8")
    assert "متن کاملاً خصوصی" not in raw
    assert "پاسخ خصوصی" not in raw
    envelope = json.loads(raw)
    assert envelope["format"] == "el-ai-conversation-store"
    assert envelope["version"] == 2
    assert envelope["algorithm"] == "AES-256-GCM"

    reopened = _conversation_store(path)
    assert reopened.get(123).sessions[0].turns[0].content == "متن کاملاً خصوصی"


def test_legacy_plaintext_is_read_only_until_explicit_encryption_migration(tmp_path):
    path = tmp_path / "sessions.json"
    original = _conversation_store(path)
    original.enable(123)
    original.append_exchange(123, 8, "تاریخچهٔ قدیمی", "پاسخ قدیمی")
    legacy = json.dumps(original._payload(), ensure_ascii=False)
    path.write_text(legacy, encoding="utf-8")
    if os.name == "posix":
        path.chmod(0o600)

    reopened = _conversation_store(path)
    reopened.load()
    assert reopened.legacy_plaintext_pending is True
    assert reopened.recent_context(123)[0]["content"] == "تاریخچهٔ قدیمی"
    assert path.read_text(encoding="utf-8") == legacy
    with pytest.raises(ConversationError, match="encrypt-migrate"):
        reopened.append_exchange(123, 9, "تغییر جدید", "نباید ذخیره شود")

    result = handle_session_command(reopened, 123, "/session encrypt-migrate CONFIRM")
    assert "با AES-256-GCM رمزگذاری شد" in result
    assert reopened.legacy_plaintext_pending is False
    encrypted = path.read_text(encoding="utf-8")
    assert "تاریخچهٔ قدیمی" not in encrypted
    assert "پاسخ قدیمی" not in encrypted

    roundtrip = _conversation_store(path)
    assert roundtrip.get(123).sessions[0].turns[0].content == "تاریخچهٔ قدیمی"


def test_legacy_mutations_are_blocked_until_migration(tmp_path):
    path = tmp_path / "sessions.json"
    source = _conversation_store(path)
    source.enable(123)
    path.write_text(json.dumps(source._payload()), encoding="utf-8")
    if os.name == "posix":
        path.chmod(0o600)

    reopened = _conversation_store(path)
    reopened.load()
    response = handle_session_command(reopened, 123, "/session pause")
    assert "encrypt-migrate CONFIRM" in response
    assert reopened.get(123).capture_enabled is True
    status = handle_session_command(reopened, 123, "/session")
    assert "هنوز متن ساده است" in status


def test_encrypted_state_rejects_ciphertext_tampering(tmp_path):
    path = tmp_path / "sessions.json"
    _conversation_store(path).enable(123)
    envelope = json.loads(path.read_text(encoding="utf-8"))
    ciphertext = envelope["ciphertext"]
    envelope["ciphertext"] = ("A" if ciphertext[0] != "A" else "B") + ciphertext[1:]
    path.write_text(json.dumps(envelope), encoding="utf-8")
    if os.name == "posix":
        path.chmod(0o600)

    with pytest.raises(ConversationError, match="authentication"):
        _conversation_store(path).load()


def test_encrypted_state_rejects_wrong_installation_key(tmp_path):
    path = tmp_path / "sessions.json"
    _conversation_store(path).enable(123)

    with pytest.raises(ConversationError, match="authentication"):
        _conversation_store(path, key=b"x" * 32).load()


def test_keyring_failure_never_falls_back_to_plaintext(tmp_path):
    class MissingKeyProvider:
        def get_existing_key(self):
            return None

        def get_or_create_key(self):
            raise RuntimeError("keyring unavailable")

    path = tmp_path / "sessions.json"
    store = _conversation_store(path, provider=MissingKeyProvider())
    with pytest.raises(ConversationError, match="Protected conversation-key storage"):
        store.enable(123)
    assert not path.exists()



def test_missing_existing_key_does_not_create_a_replacement_key(tmp_path):
    path = tmp_path / "sessions.json"
    _conversation_store(path).enable(123)

    class MissingStoredKey:
        def get_existing_key(self):
            return None

        def get_or_create_key(self):
            raise AssertionError("Decrypting an existing file must not create a key")

    with pytest.raises(ConversationError, match="existing key is missing"):
        BaseConversationStore(path, key_provider=MissingStoredKey()).load()
