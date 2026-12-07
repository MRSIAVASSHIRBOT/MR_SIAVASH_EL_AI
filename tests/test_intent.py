import pytest

from el_ai.telegram.intent import IntentPreviewError, render_intent_preview


def _response():
    contract = {
        "contract_version": "telegram_agent_plan.v1",
        "planning_status": "ready_for_review",
        "evaluation_scope": "planning_only",
        "goal_satisfaction": "not_evaluated",
        "goal": "ساخت یک سامانهٔ مدیریت یادداشت",
        "intent": "طراحی و پیاده‌سازی یک سامانهٔ ساده و قابل‌آزمایش",
        "scope": "نسخهٔ محلی با ذخیره‌سازی محدود",
        "assumptions": ["کاربر مالک داده‌ها است"],
        "constraints": ["بدون سرویس پولی"],
        "dependencies": ["Python"],
        "required_capabilities": ["file.read", "file.write"],
        "capability_availability": "not_assessed",
        "authorization_checked": False,
        "estimated_complexity": "moderate",
        "missing_information": [],
        "clarification_questions": [],
        "research_required": False,
        "research_questions": [],
        "risk_class": "low",
        "risk_class_is_authoritative": False,
        "acceptance_criteria": [
            {"criterion_id": "ac_001", "statement": "یادداشت‌ها ذخیره شوند"},
            {"criterion_id": "ac_002", "statement": "آزمون بازیابی موفق باشد"},
        ],
        "verification_steps": ["ذخیره و بازیابی یک یادداشت"],
        "steps": [
            {
                "step_id": "prepare",
                "description": "ساخت ساختار ذخیره‌سازی",
                "depends_on": [],
                "required_capabilities": ["file.write"],
                "verifies_criteria": ["ac_001"],
                "verification": "بررسی فایل ذخیره‌شده",
            },
            {
                "step_id": "verify",
                "description": "آزمون بازیابی یادداشت",
                "depends_on": ["prepare"],
                "required_capabilities": ["file.read"],
                "verifies_criteria": ["ac_002"],
                "verification": "مقایسهٔ متن بازیابی‌شده",
            },
        ],
        "execution_ready": False,
        "execution_started": False,
        "tools_executed": False,
        "tasks_created": 0,
    }
    return {
        "provider_mode": "local",
        "provider": "ollama",
        "model": "local-model",
        "steps": [
            {"description": "ساخت ساختار ذخیره‌سازی"},
            {"description": "آزمون بازیابی یادداشت"},
        ],
        "plan_contract": contract,
        "execution_started": False,
        "tasks_created": 0,
    }


def test_intent_preview_renders_structured_goal_and_constraints():
    rendered = render_intent_preview(_response(), provider_mode="local")
    assert "هدف: ساخت یک سامانهٔ مدیریت یادداشت" in rendered
    assert "قصد درک‌شده:" in rendered
    assert "فرض‌ها:" in rendered
    assert "محدودیت‌ها:" in rendered
    assert "معیارهای پذیرش، هنوز ارزیابی‌نشده:" in rendered
    assert "مراحل پیشنهادی:" in rendered
    assert "هیچ Task یا ابزاری اجرا نشده است" in rendered
    assert "فیلد مستقل «تحویل‌دادنی‌ها» ندارد" in rendered


def test_intent_preview_requires_matching_provider_mode_and_no_execution():
    response = _response()
    response["provider_mode"] = "remote"
    with pytest.raises(IntentPreviewError, match="execution boundary"):
        render_intent_preview(response, provider_mode="local")

    response = _response()
    response["tasks_created"] = 1
    with pytest.raises(IntentPreviewError, match="execution boundary"):
        render_intent_preview(response, provider_mode="local")


def test_intent_preview_rejects_malformed_contract():
    response = _response()
    response["plan_contract"]["steps"][1]["depends_on"] = ["not-a-step"]
    with pytest.raises(IntentPreviewError, match="plan contract"):
        render_intent_preview(response, provider_mode="local")


def test_intent_preview_rejects_oversized_and_invalid_provider_metadata():
    response = _response()
    response["provider"] = "p" * 65
    with pytest.raises(IntentPreviewError, match="provider metadata"):
        render_intent_preview(response, provider_mode="local")

    response = _response()
    response["plan_contract"]["goal"] = "x" * 1001
    with pytest.raises(IntentPreviewError, match="plan contract"):
        render_intent_preview(response, provider_mode="local")


def test_intent_preview_is_bounded_even_for_large_valid_contract_lists():
    response = _response()
    response["plan_contract"]["constraints"] = [
        f"constraint {i} " + ("x" * 430) for i in range(8)
    ]
    rendered = render_intent_preview(response, provider_mode="local")
    assert len(rendered) <= 3800
    assert "ادامهٔ جزئیات" in rendered



def _goal_preflight_response():
    return {
        "contract_version": "telegram_goal_analysis.v1",
        "analysis": {
            "complexity": "low",
            "complexity_score": 18,
            "research_required": False,
            "tool_use_required": True,
            "clarification_recommended": False,
            "information_gaps": [],
            "reason_codes": ["action_or_capability_signal"],
            "model_requirements": {
                "modalities": ["text"],
                "tool_catalog_needed": True,
                "provider_selection_needed": True,
            },
            "analysis_source": "deterministic_heuristic",
            "authorization_checked": False,
            "execution_started": False,
        },
        "planning_only": True,
        "execution_started": False,
        "tools_executed": False,
        "permissions_changed": False,
    }


def test_goal_preflight_renderer_shows_advisory_analysis_and_non_execution():
    from el_ai.telegram.intent import render_goal_preflight

    rendered = render_goal_preflight(_goal_preflight_response())
    assert "پیش‌بررسی قطعی هدف" in rendered
    assert "امتیاز: 18/100" in rendered
    assert "نشانهٔ اقدام/ابزار: وجود دارد" in rendered
    assert "مجوز، سیاست یا تأیید اجرا محسوب نمی‌شود" in rendered


def test_goal_preflight_renderer_fails_closed_on_authority_or_shape_mismatch():
    from el_ai.telegram.intent import render_goal_preflight

    result = _goal_preflight_response()
    result["permissions_changed"] = True
    with pytest.raises(IntentPreviewError, match="execution boundary"):
        render_goal_preflight(result)

    result = _goal_preflight_response()
    result["analysis"]["authorization_checked"] = True
    with pytest.raises(IntentPreviewError, match="analysis metadata"):
        render_goal_preflight(result)

    result = _goal_preflight_response()
    result["analysis"]["model_requirements"]["modalities"] = ["text", "text"]
    with pytest.raises(IntentPreviewError, match="model requirements"):
        render_goal_preflight(result)


def test_combined_intent_review_preserves_both_stages_and_total_bound():
    from el_ai.telegram.intent import render_intent_review

    rendered = render_intent_review(_goal_preflight_response(), _response(), provider_mode="local")
    assert "پیش‌بررسی قطعی هدف" in rendered
    assert "تحلیل ساختاریافتهٔ هدف" in rendered
    assert "هیچ Task یا ابزاری اجرا نشده است" in rendered
    assert len(rendered) <= 3_800
