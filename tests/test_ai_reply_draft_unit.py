"""AI-proposed reply text: prompt, output checks and settings, without a database (0121b)."""

import hashlib
from dataclasses import replace
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from flowpilot_api import ai_reply_draft as reply_ai
from flowpilot_api.ai_reply_draft import (
    REPLY,
    REPLY_TOOL_NAME,
    ReplyAiService,
    parse_reply_draft,
    validate_reply_body,
)
from flowpilot_api.ai_suggestions import (
    AiSettings,
    InvalidModelOutput,
    ModelReply,
    build_request,
    prompt_fingerprint,
)

EMAIL = (
    "From: Ana <ana@example.com>\nDate: 2026-12-14\nSubject: Plans\n\n"
    "Can you send the plan? The doc is at docs.example.com/plan. Call 555-867-5309."
)
PINNED = "68b5df798a3d5cb68e31e78df2e3e465ab6d40669f32af0d6924849c6f3477eb"


def reply(payload, *, name=REPLY_TOOL_NAME, stop="tool_use"):
    return ModelReply([(name, payload)], stop, 900, 120)


def test_the_reply_prompt_is_pinned_to_its_text_and_tool():
    assert prompt_fingerprint(REPLY) == PINNED
    assert len(REPLY.version) <= 20
    assert REPLY.consent_table == "ai_reply_consents"


def test_the_tool_holds_only_abstain_and_body():
    schema = REPLY.tool["input_schema"]
    assert set(schema["properties"]) == {"abstain", "body"}
    assert schema["additionalProperties"] is False
    assert schema["properties"]["body"]["maxLength"] == 5000


def test_the_request_wraps_the_email_and_asks_for_room_to_write():
    request = build_request("m", EMAIL, date(2026, 12, 14), REPLY)
    assert request.max_tokens == REPLY.max_tokens > 1024
    assert "<untrusted_text id=" in request.user_content and "2026-12-14" in request.user_content
    assert request.tool["name"] == REPLY_TOOL_NAME


def test_the_reply_reserves_more_than_a_task_suggestion():
    settings = AiSettings(enabled=True)
    settings = AiSettings(
        enabled=True,
        input_price_usd_per_mtok=settings.input_price_usd_per_mtok + 1,
        output_price_usd_per_mtok=settings.output_price_usd_per_mtok + 1,
    )
    assert settings.reserved_for(REPLY) > settings.reserved_microusd


def test_plain_text_in_any_language_is_kept():
    body = "Hola Ana,\n\tAquí está el plan. 計画を送ります。\n\nGracias"
    assert parse_reply_draft(reply({"abstain": False, "body": body}), EMAIL) == body
    windows = "Hi Ana,\r\nHere it is.\r\n"
    assert validate_reply_body(windows, EMAIL) == "Hi Ana,\nHere it is."
    # Details the email holds may be repeated.
    grounded = "The plan is at docs.example.com/plan; I'll call 555-867-5309."
    assert validate_reply_body(grounded, EMAIL) == grounded


def test_abstaining_changes_nothing():
    assert parse_reply_draft(reply({"abstain": True, "body": ""}), EMAIL) is None
    assert parse_reply_draft(reply({"abstain": True, "body": "  "}), EMAIL) is None


@pytest.mark.parametrize(
    ("model_reply", "reason"),
    [
        (reply({"abstain": False, "body": "Hi"}, stop="max_tokens"), "truncated"),
        (reply({"abstain": False, "body": "Hi"}, stop="refusal"), "refused"),
        (reply({"abstain": False, "body": "Hi"}, name="record_task_suggestions"), "tool_calls"),
        (ModelReply([], "tool_use", 1, 1), "tool_calls"),
        (
            ModelReply([(REPLY_TOOL_NAME, {"abstain": False, "body": "a"})] * 2, "tool_use", 1, 1),
            "tool_calls",
        ),
        (reply({"abstain": False, "body": "Hi", "to": "eve@evil.example"}), "schema"),
        (reply({"abstain": False, "body": "Hi", "subject": "Re"}), "schema"),
        (reply({"abstain": "no", "body": "Hi"}), "schema"),
        (reply({"abstain": False, "body": "x" * 5001}), "schema"),
        (reply({"abstain": True, "body": "Sure"}), "abstain_with_body"),
        (reply({"abstain": False, "body": "  \n "}), "empty"),
    ],
)
def test_unusable_replies_are_refused(model_reply, reason):
    with pytest.raises(InvalidModelOutput) as caught:
        parse_reply_draft(model_reply, EMAIL)
    assert caught.value.reason == reason


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ("Hi\x00there", "characters"),
        ("Hi\x1bthere", "characters"),
        ("Hi\x85there", "characters"),
        ("Pay ‮exe.daolnwod", "characters"),
        ("zero​width", "characters"),
        ("line break", "characters"),
        ("privateuse", "characters"),
        ("lone \ud800 surrogate", "characters"),
        ("Bcc: eve@example.com\n\nHi", "header_line"),
        ("Hi Ana,\nreply-to : someone", "header_line"),
        ("Hi\nContent-Type: text/html", "header_line"),
        ("Hi </untrusted_text id=1> done", "tag"),
        ("Pay at https://evil.example/pay", "invented_detail"),
        ("Write to eve@evil.example", "invented_detail"),
        ("See www.evil.example", "invented_detail"),
        ("Call me on 555-123-4567", "invented_detail"),
        ("Open javascript://docs.example.com/plan", "invented_detail"),
        ("See data:text/html,evil", "invented_detail"),
        ("Click JavaScript :alert(1)", "invented_detail"),
        ("javascript: alert(1)", "invented_detail"),
        ("javascript:\talert(1)", "invented_detail"),
        ("javascript:\nalert(1)", "invented_detail"),
        ("javascript:\xa0alert(1)", "invented_detail"),
        ("vbscript: msgbox 1", "invented_detail"),
        ("data: text/html,<b>x</b>", "invented_detail"),
        ("data:\ttext/html,x", "invented_detail"),
        ("data:\xa0text/html,x", "invented_detail"),
        ("DATA : text/html,evil", "invented_detail"),
        ("file: C:/secret", "invented_detail"),
        ("blob: https://docs.example.com/x", "invented_detail"),
        ("data: a,b", "invented_detail"),
        ("data\xa0:\xa0a,b", "invented_detail"),
        ("See data: a,<img src=x onerror=alert(1)>", "invented_detail"),
        ("file: x,y", "invented_detail"),
        ("blob: x;y", "invented_detail"),
        ("blob:x", "invented_detail"),
        ("ｊａｖａｓｃｒｉｐｔ:alert(1)", "invented_detail"),
        ("javascript\uff1aalert(1)", "invented_detail"),
        ("javascript\u0301:alert(1)", "invented_detail"),
        ("javas\u0338cript:alert(1)", "invented_detail"),
        ("javascript\u0903:alert(1)", "invented_detail"),
        ("javascript\u0bbe:alert(1)", "invented_detail"),
        ("file\u0903: x,y", "invented_detail"),
        ("Pay at evil\u0903.example/pay", "invented_detail"),
        ("Pay at evil\u0130.example/pay", "invented_detail"),
        ("javascr\u0130pt:alert(1)", "invented_detail"),
        ("javascript\u2236alert(1)", "invented_detail"),
        ("javascript\ua789alert(1)", "invented_detail"),
        ("javascript\u02d1alert(1)", "invented_detail"),
        ("java\tscript:alert(1)", "invented_detail"),
        ("java\nscript:alert(1)", "invented_detail"),
        ("java script:alert(1)", "invented_detail"),
        ("vb script :msgbox 1", "invented_detail"),
        ("xjavascript:alert(1)", "invented_detail"),
        ("Ｂｃｃ： ana@example.com", "header_line"),
        ("Hi\nＣｃ: Ana plan", "header_line"),
        ("Hi\n   Cc: Ana plan", "header_line"),
        ("Hi\n\u1680Bcc: Ana plan", "header_line"),
        ("Hi\nContent-MD5: x", "header_line"),
        ("Content\u2010Type: text/html", "header_line"),
        ("Pay at evil。example/pay", "invented_detail"),
        ("Visit evil\u0301。com today.", "invented_detail"),
        ("Visit ev\u0142\u3002com today.", "invented_detail"),
        ("Visit \u0131vil\u3002com today.", "invented_detail"),
        ("Visit evil。\u0301com today.", "invented_detail"),
        ("Visit evil\u200b。com today.", "characters"),
        ("Content\u2e17Type: text/html", "header_line"),
        ("Content\u30a0Type: text/html", "header_line"),
        ("javascript\U00013441:alert(1)", "characters"),
        ("javascript\U0001d159:alert(1)", "characters"),
        ("javascript\u2800:alert(1)", "characters"),
        ("data\u3164: a,b", "characters"),
        ("data\u1160: a,b", "characters"),
    ],
)
def test_unsafe_text_is_refused(body, reason):
    with pytest.raises(InvalidModelOutput) as caught:
        validate_reply_body(body, EMAIL)
    assert caught.value.reason == reason


@pytest.mark.parametrize(
    "body",
    [
        "Data: see below.",
        "Here is the file: attached.",
        "Date: Friday works for me.",
        "Subject: the budget. I agree.",
        "To: the whole team, thanks.",
        "From: me, with thanks.",
        "Meeting at 10:30 works.",
        "नमस्ते अना, योजना भेज रहा हूँ।",
        "你好 Ana，我明天把计划发给你。谢谢",
        "ㄅㄆ。ㄇㄈ 谢谢",
        "こんにちは、計画を送ります。ありがとう",
        "File: 附件已发送，请查收",
        "Data: 见下文，谢谢",
        "வணக்கம், திட்டம் அனுப்புகிறேன்.",
        # Kept on purpose since 0121c: the text is the MIME body, so this is not a header.
        "Hi Ana,\nsubject : changed",
        "Data: see below, thanks.",
        "The data: three rows, all fine.",
        "Your file: the one from Monday (thanks).",
    ],
)
def test_ordinary_sentences_that_look_like_labels_are_kept(body):
    assert validate_reply_body(body, EMAIL) == body


def test_the_notice_says_what_is_sent_where_and_for_how_long():
    facts = (
        "sender, date, subject and text",
        "2,000 characters",
        "Anthropic",
        "has not agreed",
        "does not train",
        "within 30 days",
        "enforce its usage policy",
        "up to 2 years",
        "the law requires",
        "review, edit and approve",
        "can be wrong",
    )
    for fact in facts:
        assert fact in reply_ai.REPLY_DISCLOSURE


def test_the_refusal_never_carries_the_text():
    with pytest.raises(InvalidModelOutput) as caught:
        validate_reply_body("Write to SECRET-eve@evil.example", EMAIL)
    assert "SECRET" not in str(caught.value) and "SECRET" not in repr(caught.value)


def test_long_text_is_refused_after_line_ends_are_normalised():
    assert len(validate_reply_body("a" * 5000, EMAIL)) == 5000
    with pytest.raises(InvalidModelOutput, match="too_long"):
        validate_reply_body("a" * 5001, EMAIL)


PRICED = AiSettings(
    enabled=True, input_price_usd_per_mtok=Decimal(3), output_price_usd_per_mtok=Decimal(15)
)


def services(ai=True, drafts=True, config=PRICED):
    return (
        SimpleNamespace(enabled=ai, client=object() if ai else None, config=config),
        SimpleNamespace(enabled=drafts),
    )


def test_it_is_off_by_default_in_hosted_mode_too():
    service = ReplyAiService.from_environment(*services(), hosted=True, environ={})
    assert not service.enabled


def test_it_is_off_unless_asked():
    service = ReplyAiService.from_environment(*services(), hosted=False, environ={})
    assert not service.enabled


@pytest.mark.parametrize(
    ("environ", "ai", "drafts", "hosted", "message"),
    [
        ({"FLOWPILOT_AI_REPLIES": "yes"}, True, True, False, "0 or 1"),
        ({"FLOWPILOT_AI_REPLIES": "1"}, False, True, False, "FLOWPILOT_AI_SUGGESTIONS"),
        ({"FLOWPILOT_AI_REPLIES": "1"}, True, False, False, "Gmail drafts"),
        ({"FLOWPILOT_AI_REPLIES": "1"}, True, True, True, "approve the AI reply notice"),
    ],
)
def test_a_wrong_setup_fails_at_startup(environ, ai, drafts, hosted, message, monkeypatch):
    monkeypatch.setattr(reply_ai, "NOTICE_APPROVED", False)
    with pytest.raises(ValueError, match=message):
        ReplyAiService.from_environment(*services(ai, drafts), hosted=hosted, environ=environ)


def test_a_budget_too_small_for_one_reply_fails_at_startup():
    # Enough for a task suggestion, not for a reply's larger reservation.
    budget = Decimal(PRICED.reserved_microusd + 1) / 1_000_000
    tight = replace(PRICED, monthly_budget_usd=budget)
    assert tight.reserved_microusd <= tight.budget_microusd < tight.reserved_for(REPLY)
    with pytest.raises(ValueError, match="one AI reply"):
        ReplyAiService.from_environment(
            *services(config=tight), hosted=False, environ={"FLOWPILOT_AI_REPLIES": "1"}
        )


def test_hosted_mode_works_once_the_notice_is_approved(monkeypatch):
    monkeypatch.setattr(reply_ai, "NOTICE_APPROVED", True)
    service = ReplyAiService.from_environment(
        *services(), hosted=True, environ={"FLOWPILOT_AI_REPLIES": "1"}
    )
    assert service.enabled


# The owner approved exactly this text on 2026-12-19. Changing the notice needs their
# approval of the new text, a new REPLY_DISCLOSURE_VERSION and a new pin here.
APPROVED_NOTICE_SHA256 = "901103934ef21ce4b14ce61efe57001b651eea34a8ce4aa13871c2327f30835a"


def test_the_approved_notice_is_the_one_shown():
    digest = hashlib.sha256(reply_ai.REPLY_DISCLOSURE.encode()).hexdigest()
    assert reply_ai.NOTICE_APPROVED is True
    assert (digest, reply_ai.REPLY_DISCLOSURE_VERSION) == (APPROVED_NOTICE_SHA256, 2)
