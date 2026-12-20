"""Answer judge: strictly structured model output with a validation retry (docs/specs/answer-judge.md)."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from docassist.domain.chat import ChatModelPort
from docassist.domain.judge import JudgeCase, Judgement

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


async def judge_answer(
    model: ChatModelPort,
    case: JudgeCase,
    *,
    max_tokens: int = 8192,
    max_retries: int = 2,
) -> Judgement:
    raise NotImplementedError
