from services.image_failure import (
    classify_message_facts,
    extract_message_facts,
    image_failure,
    public_image_error_message,
)


def test_tool_system_error_with_quota_text_maps_to_quota():
    failure = classify_message_facts(
        role="tool",
        content_type="system_error",
        raw_detail=(
            "你已达到 Free 套餐的图像生成请求上限。上限将在 14小时 后重置，"
            "届时可创建更多图像。"
        ),
    )
    assert failure is not None
    assert failure.code == "image_quota_exhausted"
    assert failure.switch_account is True


def test_upstream_error_text_is_captured_and_passed_through():
    facts = extract_message_facts({
        "message": {
            "metadata": {
                "is_error": True,
                "error": {"message": "Image generation failed upstream: content blocked"},
            }
        }
    })
    assert facts["error_text"] == "Image generation failed upstream: content blocked"
    failure = classify_message_facts(
        role="assistant",
        is_error=True,
        error_text=facts["error_text"],
    )
    assert failure is not None
    assert failure.code == "no_image_generated"
    assert public_image_error_message(failure) == facts["error_text"]


def test_no_image_generated_is_failure_not_text_review():
    failure = image_failure("no_image_generated")
    assert failure.status_code == 400
    assert failure.outcome == "failure"
    assert failure.switch_account is True
    assert "没有返回图片" in public_image_error_message(failure)


def test_upstream_text_is_returned_as_is():
    raw = "抱歉，这张图片违反了内容政策，请修改提示词后重试。"
    failure = image_failure("no_image_generated", raw_detail=raw)
    assert failure.switch_account is False
    assert public_image_error_message(failure) == raw


def test_upstream_text_reply_stays_text_review():
    failure = image_failure("upstream_text_reply")
    assert failure.outcome == "text"
    assert failure.switch_account is False


def test_other_400_policies_remain_request_errors():
    failure = image_failure("content_policy_violation")
    assert failure.outcome == "text"
    assert failure.switch_account is False


def _terminal_assistant_reply(text: str):
    return classify_message_facts(
        role="assistant",
        content_type="text",
        status="finished_successfully",
        end_turn=True,
        has_text=True,
        raw_detail=text,
    )


def test_chinese_daily_image_quota_reply_switches_account():
    failure = _terminal_assistant_reply(
        "抱歉，目前已达到每日图片生成上限，暂时无法生成图片。"
        "预计 4 小时后额度重置。"
    )
    assert failure is not None
    assert failure.code == "image_quota_exhausted"
    assert failure.outcome == "failure"
    assert failure.switch_account is True
    assert failure.verify_account is True


def test_english_daily_image_quota_reply_switches_account():
    failure = _terminal_assistant_reply(
        "You've reached your daily image generation limit. "
        "Please try again after 4 hours."
    )
    assert failure is not None
    assert failure.code == "image_quota_exhausted"
    assert failure.switch_account is True


def test_quota_reply_without_the_word_image_is_still_detected():
    failure = _terminal_assistant_reply(
        "你的图片生成额度预计将在 4 小时 17 分钟后恢复。"
    )
    assert failure is not None
    assert failure.code == "image_quota_exhausted"


def test_quota_reply_with_tuxiang_wording_is_detected():
    failure = _terminal_assistant_reply(
        "你已达到 Free 套餐的图像生成请求上限。上限将在 14小时 后重置，"
        "届时可创建更多图像。"
    )
    assert failure is not None
    assert failure.code == "image_quota_exhausted"
    assert failure.switch_account is True


def test_content_policy_reply_is_not_treated_as_quota():
    failure = _terminal_assistant_reply(
        "抱歉，这张图片违反了内容政策，请修改提示词后重试。"
    )
    assert failure is not None
    assert failure.code == "upstream_text_reply"
    assert failure.switch_account is False


def test_generic_generation_error_is_not_treated_as_quota():
    failure = _terminal_assistant_reply(
        "由于我这边发生了错误，我未能生成图片。"
    )
    assert failure is not None
    assert failure.code == "upstream_text_reply"
