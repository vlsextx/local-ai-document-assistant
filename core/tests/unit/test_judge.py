"""The answer judge use case against the fake model (docs/specs/answer-judge.md, rules 3-6)."""

import json

import pytest
from fakes import FakeChatModel

from docassist.app.judge import JudgementOutput, judge_answer
from docassist.domain.chat import (
    ChatEvent,
    ContentDelta,
    Finished,
    FinishReason,
    ModelError,
    ModelErrorReason,
    ReasoningDelta,
    Refused,
    Role,
)
from docassist.domain.judge import (
    JudgeCase,
    JudgedFragment,
    JudgeError,
    JudgeErrorReason,
    Judgement,
    Verdict,
)

CYR_ES_SMALL = "\N{CYRILLIC SMALL LETTER ES}"
CASE = JudgeCase(
    question="How long is the warranty of the X200 pump?",
    fragments=(
        JudgedFragment("S1", "The X200 pump has a 24-month warranty."),
        JudgedFragment("S2", "Claims need the original receipt."),
    ),
    answer="The warranty is 24 months [S1].",
)


def output(**fields: object) -> str:
    valid: dict[str, object] = {
        "verdict": "supported",
        "cited_fragments": ["S1"],
        "unsupported_claims": [],
        "general_knowledge_marked": False,
        "reasoning": "The answer repeats S1.",
    }
    return json.dumps(valid | fields)


def reply(text: str, reason: FinishReason = FinishReason.STOP) -> tuple[ChatEvent, ...]:
    return (ReasoningDelta("thinking {not json"), ContentDelta(text), Finished(reason))


VALID = reply(output())
NOT_JSON = reply("The answer is supported.")


# Valid output


async def test_returns_the_judgement_of_a_valid_reply() -> None:
    model = FakeChatModel(VALID)

    judgement = await judge_answer(model, CASE)

    assert judgement == Judgement(
        Verdict.SUPPORTED,
        ("S1",),
        (),
        general_knowledge_marked=False,
        reasoning="The answer repeats S1.",
    )


async def test_sends_the_schema_the_case_and_the_token_limit() -> None:
    model = FakeChatModel(VALID)

    await judge_answer(model, CASE, max_tokens=4096)

    [request] = model.requests
    assert request.response_schema == JudgementOutput.model_json_schema()
    assert request.max_tokens == 4096
    assert request.tools == ()
    system, user = request.messages
    assert system.role is Role.SYSTEM
    assert "partially_supported" in system.content  # the verdicts are defined for the model
    assert user.role is Role.USER
    for part in (CASE.question, "[S1] The X200 pump has a 24-month warranty.", CASE.answer):
        assert part in user.content


async def test_normalizes_and_deduplicates_the_cited_ids() -> None:
    model = FakeChatModel(reply(output(cited_fragments=["[S1]", CYR_ES_SMALL + "1", "cite: S2"])))

    judgement = await judge_answer(model, CASE)

    assert judgement.cited_fragments == ("S1", "S2")


async def test_ignores_the_reasoning() -> None:
    model = FakeChatModel(VALID)  # the reasoning delta is not JSON

    assert (await judge_answer(model, CASE)).verdict is Verdict.SUPPORTED


# Validation retry


async def test_retries_text_that_is_not_json() -> None:
    model = FakeChatModel(NOT_JSON, VALID)

    judgement = await judge_answer(model, CASE)

    assert judgement.verdict is Verdict.SUPPORTED
    assert len(model.requests) == 2
    *_, assistant, correction = model.requests[1].messages
    assert assistant.role is Role.ASSISTANT
    assert assistant.content == "The answer is supported."
    assert correction.role is Role.USER
    assert "invalid" in correction.content.lower()


async def test_retries_a_schema_violation() -> None:
    model = FakeChatModel(reply(output(verdict="maybe")), VALID)

    await judge_answer(model, CASE)

    correction = model.requests[1].messages[-1]
    assert "verdict" in correction.content


async def test_retries_a_broken_invariant_and_names_the_rule() -> None:
    model = FakeChatModel(reply(output(cited_fragments=["S9"])), VALID)

    await judge_answer(model, CASE)

    correction = model.requests[1].messages[-1]
    assert "unknown ids S9" in correction.content
    assert "S1, S2" in correction.content


async def test_retries_a_verdict_that_contradicts_the_lists() -> None:
    model = FakeChatModel(reply(output(unsupported_claims=["register online"])), VALID)

    await judge_answer(model, CASE)

    assert "supported allows no unsupported claims" in model.requests[1].messages[-1].content


async def test_the_correction_does_not_repeat_the_invalid_values() -> None:
    model = FakeChatModel(reply(output(verdict="maybe-XYZZY", reasoning="")), VALID)

    await judge_answer(model, CASE)

    correction = model.requests[1].messages[-1].content
    assert "XYZZY" not in correction
    assert len(correction) <= 1200


async def test_gives_up_after_the_retries() -> None:
    model = FakeChatModel(NOT_JSON, NOT_JSON, NOT_JSON)

    with pytest.raises(JudgeError) as excinfo:
        await judge_answer(model, CASE)

    assert excinfo.value.reason is JudgeErrorReason.INVALID_OUTPUT
    assert excinfo.value.attempts == 3
    assert len(model.requests) == 3


async def test_without_retries_makes_one_request() -> None:
    model = FakeChatModel(NOT_JSON)

    with pytest.raises(JudgeError) as excinfo:
        await judge_answer(model, CASE, max_retries=0)

    assert excinfo.value.attempts == 1
    assert len(model.requests) == 1


# No retry


async def test_a_truncated_reply_is_too_long_without_retry() -> None:
    model = FakeChatModel(reply('{"verdict": "supp', FinishReason.LENGTH))

    with pytest.raises(JudgeError) as excinfo:
        await judge_answer(model, CASE)

    assert excinfo.value.reason is JudgeErrorReason.TOO_LONG
    assert len(model.requests) == 1


async def test_a_refusal_is_not_retried() -> None:
    model = FakeChatModel((Refused("I cannot judge this"), Finished(FinishReason.STOP)))

    with pytest.raises(JudgeError) as excinfo:
        await judge_answer(model, CASE)

    assert excinfo.value.reason is JudgeErrorReason.REFUSED
    assert len(model.requests) == 1


async def test_a_model_error_propagates() -> None:
    model = FakeChatModel((ModelError(ModelErrorReason.UNAVAILABLE),))

    with pytest.raises(ModelError):
        await judge_answer(model, CASE)
