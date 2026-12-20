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


# Models transliterate ids by sound; S is written "\N{CYRILLIC CAPITAL LETTER ES}" in Cyrillic.
_CYRILLIC_ES = str.maketrans({"\N{CYRILLIC CAPITAL LETTER ES}": "S"})
_BRACKETS = "[]()\N{LEFT BLACK LENTICULAR BRACKET}\N{RIGHT BLACK LENTICULAR BRACKET}"
_PREFIX = "CITE"


def normalize_fragment_id(raw: str) -> str:
    """`" [Cite: s12] "` -> `"S12"`, also with a Cyrillic S (rule 1)."""
    result = raw.upper().translate(_CYRILLIC_ES)
    previous = None
    while result != previous:  # until nothing changes, so the function is idempotent
        previous = result
        result = result.strip().strip(_BRACKETS).strip()
        if result.startswith(_PREFIX):
            result = result.removeprefix(_PREFIX).lstrip().removeprefix(":")
    return result


def judgement_violations(judgement: Judgement, fragment_ids: Collection[str]) -> list[str]:
    """One message per broken rule (rule 2); empty when the judgement is consistent."""
    known = sorted({normalize_fragment_id(i) for i in fragment_ids})
    cited = [normalize_fragment_id(i) for i in judgement.cited_fragments]
    violations: list[str] = []
    if unknown := [i for i in dict.fromkeys(cited) if i not in known]:
        violations.append(
            f"cited_fragments has unknown ids {', '.join(unknown)}; known ids: {', '.join(known)}"
        )
    has_cited, has_claims = bool(cited), bool(judgement.unsupported_claims)
    verdict = judgement.verdict.value
    match judgement.verdict:
        case Verdict.SUPPORTED:
            needs_cited, needs_claims, allows_cited, allows_claims = True, False, True, False
        case Verdict.PARTIALLY_SUPPORTED:
            needs_cited, needs_claims, allows_cited, allows_claims = True, True, True, True
        case Verdict.UNSUPPORTED:
            needs_cited, needs_claims, allows_cited, allows_claims = False, True, True, True
        case Verdict.NO_ANSWER:
            needs_cited, needs_claims, allows_cited, allows_claims = False, False, False, False
    if needs_cited and not has_cited:
        violations.append(f"{verdict} needs at least one cited fragment")
    if needs_claims and not has_claims:
        violations.append(f"{verdict} needs at least one unsupported claim")
    if not allows_cited and has_cited:
        violations.append(f"{verdict} allows no cited fragments")
    if not allows_claims and has_claims:
        violations.append(f"{verdict} allows no unsupported claims")
    return violations
