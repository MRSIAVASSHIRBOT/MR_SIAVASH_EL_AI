from el_ai.telegram.access import AccessController


def test_owner_is_allowed_only_in_private_chat():
    access = AccessController(frozenset({123}), public_enabled=False, rate_limit=5)
    assert access.allow_message(user_id=123, chat_type="private")
    assert not access.allow_message(user_id=123, chat_type="group")
    assert not access.allow_message(user_id=456, chat_type="private")


def test_public_access_is_opt_in_and_private_only():
    disabled = AccessController(frozenset(), public_enabled=False, rate_limit=5)
    enabled = AccessController(frozenset(), public_enabled=True, rate_limit=5)
    assert not disabled.allow_message(user_id=456, chat_type="private")
    assert enabled.allow_message(user_id=456, chat_type="private")
    assert not enabled.allow_message(user_id=456, chat_type="supergroup")


def test_rate_limit_is_enforced():
    access = AccessController(frozenset({123}), public_enabled=False, rate_limit=2)
    assert access.allow_message(user_id=123, chat_type="private")
    assert access.allow_message(user_id=123, chat_type="private")
    assert not access.allow_message(user_id=123, chat_type="private")


def test_user_tracking_has_a_hard_memory_bound(monkeypatch):
    monkeypatch.setattr(AccessController, "MAX_TRACKED_USERS", 2)
    access = AccessController(frozenset(), public_enabled=True, rate_limit=5)
    assert access.allow_message(user_id=1, chat_type="private")
    assert access.allow_message(user_id=2, chat_type="private")
    assert access.allow_message(user_id=3, chat_type="private")
    assert len(access._events) == 2


def test_inline_access_uses_owner_and_public_policy_without_private_chat_requirement():
    owner = AccessController(frozenset({123}), public_enabled=False, rate_limit=4)
    public = AccessController(frozenset({123}), public_enabled=True, rate_limit=4)
    assert owner.allow_inline_query(123) is True
    assert owner.allow_inline_query(456) is False
    assert public.allow_inline_query(456) is True


def test_inline_access_enforces_the_existing_per_user_rate_limit():
    access = AccessController(frozenset({123}), public_enabled=True, rate_limit=2)
    assert access.allow_inline_query(456) is True
    assert access.allow_inline_query(456) is True
    assert access.allow_inline_query(456) is False
