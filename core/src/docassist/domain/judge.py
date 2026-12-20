"""Answer judge for the eval set: types and rules (docs/specs/answer-judge.md)."""

from collections.abc import Collection
from dataclasses import dataclass
from enum import StrEnum


class Verdict(StrEnum):
    SUPPORTED = "supported"  # every claim is backed by a fragment
    PARTIALLY_SUPPORTED = "partially_supported"  # some claims are backed, some are not
    UNSUPPORTED = "unsupported"  # no claim is backed by a fragment
    NO_ANSWER = "no_answer"  # the answer says the fragments do not answer the question


@dataclass(frozen=True)
class JudgedFragment:
    id: str  # citation id, for example "S1"
    text: str


@dataclass(frozen=True)
class JudgeCase:
    question: str
    fragments: tuple[JudgedFragment, ...]
    answer: str


@dataclass(frozen=True)
class Judgement:
    verdict: Verdict
    cited_fragments: tuple[str, ...]
    unsupported_claims: tuple[str, ...]
    general_knowledge_marked: bool  # the answer marks what is not from the fragments
    reasoning: str


class JudgeErrorReason(StrEnum):
    INVALID_OUTPUT = "invalid_output"  # still invalid after the retries
    TOO_LONG = "too_long"  # the model reached max_tokens
    REFUSED = "refused"


class JudgeError(Exception):
    def __init__(self, reason: JudgeErrorReason, *, attempts: int) -> None:
        super().__init__(f"{reason.value} after {attempts} attempt(s)")
        self.reason = reason
        self.attempts = attempts


def normalize_fragment_id(raw: str) -> str:
    raise NotImplementedError


def judgement_violations(judgement: Judgement, fragment_ids: Collection[str]) -> list[str]:
    raise NotImplementedError
