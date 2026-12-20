"""Answer judge: structured model output with a validation retry (docs/specs/answer-judge.md)."""

from collections.abc import Mapping, Sequence
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from docassist.domain.chat import (
    ChatMessage,
    ChatModelPort,
    ContentDelta,
    Finished,
    FinishReason,
    Refused,
    Role,
)
from docassist.domain.judge import (
    JudgeCase,
    JudgeError,
    JudgeErrorReason,
    Judgement,
    Verdict,
    judgement_violations,
    normalize_fragment_id,
)

type FragmentId = Annotated[str, StringConstraints(min_length=1, max_length=16)]
type Claim = Annotated[str, StringConstraints(min_length=1, max_length=300)]


class JudgementOutput(BaseModel):
    """What the model must return; its JSON Schema constrains decoding."""

    model_config = ConfigDict(extra="forbid")

    verdict: Literal["supported", "partially_supported", "unsupported", "no_answer"]
    cited_fragments: Annotated[list[FragmentId], Field(max_length=10)]
    unsupported_claims: Annotated[list[Claim], Field(max_length=5)]
    general_knowledge_marked: bool
    reasoning: Annotated[str, StringConstraints(min_length=1, max_length=1000)]


SYSTEM_PROMPT = """\
You judge whether an answer is backed by the given fragments. Use only the fragments, not your \
own knowledge. Reply with JSON for the given schema only.

Verdicts:
- supported: every claim of the answer is backed by a fragment.
- partially_supported: some claims are backed by fragments, some are not.
- unsupported: no claim of the answer is backed by a fragment.
- no_answer: the answer says that the fragments do not answer the question.

cited_fragments: the ids of the fragments that back the answer, for example "S1".
unsupported_claims: the claims of the answer that no fragment backs, quoted briefly.
general_knowledge_marked: true if the answer marks what does not come from the fragments.
reasoning: why you chose the verdict, briefly."""

MAX_ERROR_CHARS = 1000


async def judge_answer(
    model: ChatModelPort,
    case: JudgeCase,
    *,
    max_tokens: int = 8192,
    max_retries: int = 2,
) -> Judgement:
    schema = JudgementOutput.model_json_schema()
    fragment_ids = [fragment.id for fragment in case.fragments]
    messages = [ChatMessage(Role.SYSTEM, SYSTEM_PROMPT), ChatMessage(Role.USER, _render(case))]
    attempts = 1 + max_retries
    for attempt in range(1, attempts + 1):
        text, reason, refused = await _reply(model, messages, max_tokens, schema)
        if refused:
            raise JudgeError(JudgeErrorReason.REFUSED, attempts=attempt)
        if reason is FinishReason.LENGTH:
            raise JudgeError(JudgeErrorReason.TOO_LONG, attempts=attempt)
        result = _parse(text, fragment_ids)
        if isinstance(result, Judgement):
            return result
        messages += [
            ChatMessage(Role.ASSISTANT, text),
            ChatMessage(
                Role.USER,
                f"Your reply is invalid: {result}\nReply again with JSON for the schema only.",
            ),
        ]
    raise JudgeError(JudgeErrorReason.INVALID_OUTPUT, attempts=attempts)


def _render(case: JudgeCase) -> str:
    fragments = "\n".join(f"[{fragment.id}] {fragment.text}" for fragment in case.fragments)
    return (
        f"Question:\n{case.question}\n\nFragments:\n{fragments}\n\nAnswer to judge:\n{case.answer}"
    )


async def _reply(
    model: ChatModelPort,
    messages: Sequence[ChatMessage],
    max_tokens: int,
    schema: Mapping[str, object],
) -> tuple[str, FinishReason | None, bool]:
    """The answer text, the finish reason and whether the model refused; reasoning is ignored."""
    parts: list[str] = []
    reason: FinishReason | None = None
    refused = False
    async for event in model.stream(messages, max_tokens=max_tokens, response_schema=schema):
        match event:
            case ContentDelta(text=text):
                parts.append(text)
            case Refused():
                refused = True
            case Finished(reason=finish):
                reason = finish
            case _:
                pass
    return "".join(parts), reason, refused


def _parse(text: str, fragment_ids: Sequence[str]) -> Judgement | str:
    """The judgement, or the errors to send back to the model."""
    try:
        output = JudgementOutput.model_validate_json(text)
    except ValidationError as error:
        problems = [
            f"{'.'.join(str(part) for part in item['loc']) or 'reply'}: {item['msg']}"
            for item in error.errors(include_input=False, include_url=False)
        ]
        return "; ".join(problems)[:MAX_ERROR_CHARS]
    judgement = Judgement(
        verdict=Verdict(output.verdict),
        cited_fragments=tuple(
            dict.fromkeys(normalize_fragment_id(i) for i in output.cited_fragments)
        ),
        unsupported_claims=tuple(output.unsupported_claims),
        general_knowledge_marked=output.general_knowledge_marked,
        reasoning=output.reasoning,
    )
    if violations := judgement_violations(judgement, fragment_ids):
        return "; ".join(violations)[:MAX_ERROR_CHARS]
    return judgement
