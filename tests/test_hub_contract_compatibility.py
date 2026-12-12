"""Compatibility checks against the pinned canonical Hub Telegram contract."""

from __future__ import annotations

import json
from pathlib import Path

from el_ai.integrations.hub import HubClient, _STATIC_HUB_ROUTES


_MANIFEST_PATH = (
    Path(__file__).resolve().parent / "fixtures" / "hub-hybrid-manifest-v1.json"
)
_PATH_PARAMETERS = {
    "client_id": "11111111-1111-4111-8111-111111111111",
    "task_id": "22222222-2222-4222-8222-222222222222",
    "memory_id": "33333333-3333-4333-8333-333333333333",
    "generation_id": "44444444-4444-4444-8444-444444444444",
    "render_id": "55555555-5555-4555-8555-555555555555",
    "job_id": "66666666-6666-4666-8666-666666666666",
    "todo_id": "77777777-7777-4777-8777-777777777777",
    "plan_id": "88888888-8888-4888-8888-888888888888",
    "draft_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    "device_id": "99999999-9999-4999-8999-999999999999",
}


def _contract() -> dict[str, object]:
    return json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))


def _concrete_path(template: str) -> str:
    path = template
    for name, value in _PATH_PARAMETERS.items():
        path = path.replace("{" + name + "}", value)
    assert "{" not in path and "}" not in path, (
        f"Contract route has an unrecognized path parameter: {template}"
    )
    return path


def test_pinned_hub_contract_is_a_proposed_additive_v1_3_manifest() -> None:
    manifest = _contract()

    assert manifest["contract_id"] == "mr-siavash-hybrid-integration"
    assert manifest["contract_version"] == "1.3.0"
    assert manifest["status"] == "proposed"


def test_all_paired_bearer_routes_have_declared_scopes_and_safe_log_templates() -> None:
    telegram = _contract()["hub_telegram"]
    scopes = set(telegram["scopes"])
    endpoints = [
        endpoint
        for endpoint in telegram["endpoints"]
        if endpoint["auth_mode"] == "paired_bearer"
    ]

    assert endpoints, "The canonical Hub contract must define paired-bearer endpoints"

    for endpoint in endpoints:
        route = endpoint["path"]
        scope = endpoint["required_scope"]
        assert scope in scopes, f"Undeclared scope for {endpoint['method']} {route}"

        concrete = _concrete_path(route)
        assert HubClient._route_template(concrete) == route, (
            f"HubClient observability does not map {endpoint['method']} {route} "
            "to its stable, identifier-free route template"
        )


def test_static_hub_route_templates_exist_in_the_contract() -> None:
    endpoints = _contract()["hub_telegram"]["endpoints"]
    contract_paths = {endpoint["path"] for endpoint in endpoints}

    # Pairing exchange and refresh routes intentionally use their own auth modes.
    assert _STATIC_HUB_ROUTES <= contract_paths
    tools_endpoint = next(
        endpoint for endpoint in endpoints
        if endpoint["path"] == "/integrations/telegram/tools"
    )
    assert tools_endpoint["method"] == "GET"
    assert tools_endpoint["required_scope"] == "tools:read"
    models_endpoint = next(
        endpoint for endpoint in endpoints
        if endpoint["path"] == "/integrations/telegram/models"
    )
    assert models_endpoint["method"] == "GET"
    assert models_endpoint["required_scope"] == "models:read"


def test_pairing_and_refresh_routes_use_the_expected_non_bearer_auth_modes():
    endpoints = {
        (item["method"], item["path"]): item
        for item in _contract()["hub_telegram"]["endpoints"]
    }
    expected = {
        ("POST", "/integrations/telegram/pairing-challenges"): "hub_owner_session",
        ("POST", "/integrations/telegram/exchange"): "single_use_pairing_code",
        ("POST", "/integrations/telegram/refresh"): "refresh_token_and_telegram_user_id",
        ("POST", "/integrations/telegram/clients/{client_id}/revoke"): "hub_owner_session",
    }
    for route, auth_mode in expected.items():
        assert route in endpoints
        assert endpoints[route]["auth_mode"] == auth_mode
        assert endpoints[route]["required_scope"] is None


def test_canonical_request_observability_contract_includes_bounded_duration():
    request_id = _contract()["observability"]["request_id"]
    expected = ["request_id", "method", "route_template", "status_code", "duration_ms", "outcome"]
    assert request_id["log_fields"] == expected
    assert request_id["el_ai_log_fields"] == expected


def test_bridge_job_correlation_contract_is_bounded_and_diagnostic_only():
    correlation = _contract()["observability"]["bridge_job_correlation"]
    assert correlation["status"] == "standardized"
    assert correlation["header"] == "X-Correlation-ID"
    assert correlation["source"] == "el_ai_bridge_job_uuid_context"
    assert correlation["format"] == "canonical_lowercase_uuid"
    assert correlation["accepted_uuid_versions"] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert correlation["input_case"] == "lowercase_only"
    assert correlation["server_fallback"] == "request_id_when_missing_or_invalid"
    assert correlation["request_state"] == "request.state.correlation_id"
    assert correlation["response"] == "not_echoed"
    assert correlation["log_event"] == "http_request_completed"
    assert correlation["log_fields"] == [
        "request_id", "correlation_id", "method", "route_template",
        "status_code", "duration_ms", "outcome",
    ]
    assert correlation["el_ai_log_event"] == "hub_request_completed"
    assert correlation["el_ai_log_fields"] == [
        "request_id", "correlation_id", "method", "route_template",
        "status_code", "duration_ms", "outcome",
    ]
    assert correlation["authorization_effect"] is False
    assert correlation["idempotency_effect"] is False
    assert correlation["ownership_effect"] is False





def test_x8_security_contract_keeps_identity_authority_and_policy_in_hub() -> None:
    security = _contract()["security_model"]

    assert security["status"] == "standardized"
    identity = security["identity"]
    assert identity["authority"] == "hub_authenticated_pairing"
    assert identity["owner_header"] == "X-Telegram-User-Id"
    assert identity["caller_supplied_owner_identity_is_authoritative"] is False
    assert identity["default_scopes"] == ["status:read"]
    assert identity["scope_enforcement"] == "hub_require_telegram_scope"

    authorization = security["authorization"]
    assert authorization["decision_authority"] == "hub_policy_engine"
    assert authorization["prohibited_risk_decision"] == "deny"
    assert authorization["missing_required_permission_decision"] == "deny"
    assert authorization["high_risk_or_external_side_effect_without_explicit_approval"] == "require_approval"

    diagnostic = security["diagnostic_metadata"]
    assert all(value is False for value in diagnostic.values())

    public_gateway = security["public_gateway"]
    assert public_gateway["data_classification"] == "public_only"
    assert public_gateway["may_call_private_hub"] is False
    assert public_gateway["may_receive_hub_credentials"] is False
    assert public_gateway["may_receive_private_owner_context"] is False
    assert public_gateway["browser_may_hold_hub_credentials"] is False

    secret_handling = security["secret_handling"]
    assert secret_handling["plaintext_fallback"] is False
    assert secret_handling["hub_credentials_in_urls"] is False
    assert secret_handling["secrets_in_logs_or_urls"] is False
    assert secret_handling["el_ai_credential_storage"] == (
        "trusted_os_keyring_or_aes256_gcm_encrypted_file"
    )


def test_persisted_telegram_plan_contract_declares_provider_and_evidence_routes():
    endpoints = {
        (item["method"], item["path"]): item
        for item in _contract()["hub_telegram"]["endpoints"]
    }
    expected = {
        ("POST", "/integrations/telegram/agent/plans"): "tasks:create",
        ("POST", "/integrations/telegram/agent/plans/{plan_id}/bindings"): "tasks:create",
        ("GET", "/integrations/telegram/agent/plans/{plan_id}/bindings"): "tasks:result",
        ("GET", "/integrations/telegram/agent/plans/{plan_id}/evidence"): "tasks:result",
    }
    for route, scope in expected.items():
        assert route in endpoints
        assert endpoints[route]["auth_mode"] == "paired_bearer"
        assert endpoints[route]["required_scope"] == scope
        assert HubClient._route_template(_concrete_path(route[1])) == route[1]


def test_owner_web_toolregistry_and_unpublished_device_routes_are_not_telegram_capabilities():
    """The paired Telegram credential must not be used as an owner web session."""
    endpoints = _contract()["hub_telegram"]["endpoints"]
    endpoint_keys = {(item["method"], item["path"]) for item in endpoints}

    # The Telegram contract exposes a metadata-only tool catalog and a separate,
    # narrowly scoped device adapter. Generic owner-session grant/invocation routes stay private.
    tools_catalog = [
        item for item in endpoints
        if item["path"] == "/integrations/telegram/tools"
    ]
    assert len(tools_catalog) == 1
    assert tools_catalog[0]["method"] == "GET"
    assert tools_catalog[0]["auth_mode"] == "paired_bearer"
    assert tools_catalog[0]["required_scope"] == "tools:read"
    assert "does not expose schemas or invoke tools" in tools_catalog[0]["purpose"].lower()

    forbidden_owner_routes = {
        ("GET", "/tools"),
        ("GET", "/tools/grants"),
        ("POST", "/tools/grants/device.registry.read"),
        ("POST", "/tools/grants/device.app_launch"),
        ("POST", "/tools/device.registry.list/invoke"),
        ("POST", "/tools/device.app_launch.submit/invoke"),
    }
    assert endpoint_keys.isdisjoint(forbidden_owner_routes)

    device_routes = {
        (item["method"], item["path"]): item
        for item in endpoints
        if "/integrations/telegram/devices" in item["path"]
    }
    assert device_routes[("GET", "/integrations/telegram/devices")]["required_scope"] == "devices:read"
    assert device_routes[("POST", "/integrations/telegram/devices/{device_id}/app-launch")]["required_scope"] == "devices:run"
    assert device_routes[("GET", "/integrations/telegram/devices/{device_id}/tasks/{task_id}")]["required_scope"] == "devices:read"
    assert "device.app_launch" in device_routes[("POST", "/integrations/telegram/devices/{device_id}/app-launch")]["purpose"]

    # Generic owner grant/invocation routes remain absent; the three device routes
    # use stable, identifier-free templates.
    for path in (
        "/tools",
        "/tools/grants",
        "/tools/device.registry.list/invoke",
        "/tools/device.app_launch.submit/invoke",
    ):
        assert HubClient._route_template(path) == "unknown"
    assert HubClient._route_template("/integrations/telegram/devices") == "/integrations/telegram/devices"
    assert HubClient._route_template("/integrations/telegram/devices/99999999-9999-4999-8999-999999999999/app-launch") == "/integrations/telegram/devices/{device_id}/app-launch"
    assert HubClient._route_template("/integrations/telegram/devices/99999999-9999-4999-8999-999999999999/tasks/11111111-1111-4111-8111-111111111111") == "/integrations/telegram/devices/{device_id}/tasks/{task_id}"

def test_agent_registry_contract_uses_separate_read_and_run_scopes() -> None:
    telegram = _contract()["hub_telegram"]
    endpoints = {
        (item["method"], item["path"]): item
        for item in telegram["endpoints"]
    }
    catalog = endpoints[("GET", "/integrations/telegram/agents")]
    run = endpoints[("POST", "/integrations/telegram/agents/run")]

    assert catalog["required_scope"] == "agents:read"
    assert run["required_scope"] == "agents:run"
    assert "agents:read" not in telegram["default_scopes"]
    assert "agents:run" not in telegram["default_scopes"]
    assert "/integrations/telegram/agents" in _STATIC_HUB_ROUTES
    assert "/integrations/telegram/agents/run" in _STATIC_HUB_ROUTES
    assert HubClient._route_template("/integrations/telegram/agents") == "/integrations/telegram/agents"
    assert HubClient._route_template("/integrations/telegram/agents/run") == "/integrations/telegram/agents/run"


