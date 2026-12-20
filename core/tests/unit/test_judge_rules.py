"""Rules of the answer judge (docs/specs/answer-judge.md, Rules 1 and 2)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from docassist.domain.judge import (
    JudgeError,
    JudgeErrorReason,
    Judgement,
    Verdict,
    judgement_violations,
    normalize_fragment_id,
)

CYR_ES = "\N{CYRILLIC CAPITAL LETTER ES}"  # looks like Latin C
CYR_ES_SMALL = "\N{CYRILLIC SMALL LETTER ES}"
CYR_A = "\N{CYRILLIC CAPITAL LETTER A}"
CYRILLIC_LOOKALIKES = "\N{CYRILLIC CAPITAL LETTER A}\N{CYRILLIC CAPITAL LETTER VE}" + (
    "\N{CYRILLIC CAPITAL LETTER ES}\N{CYRILLIC CAPITAL LETTER IE}\N{CYRILLIC CAPITAL LETTER EN}"
    "\N{CYRILLIC CAPITAL LETTER KA}\N{CYRILLIC CAPITAL LETTER EM}\N{CYRILLIC CAPITAL LETTER O}"
    "\N{CYRILLIC CAPITAL LETTER ER}\N{CYRILLIC CAPITAL LETTER TE}\N{CYRILLIC CAPITAL LETTER HA}"
)
BRACKETS = "[]()\N{LEFT BLACK LENTICULAR BRACKET}\N{RIGHT BLACK LENTICULAR BRACKET}"
IDS = ("S1", "S2", "S3")


def judgement(
    verdict: Verdict,
    cited: tuple[str, ...] = (),
    claims: tuple[str, ...] = (),
) -> Judgement:
    return Judgement(verdict, cited, claims, general_knowledge_marked=False, reasoning="why")


# Normalization (rule 1)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("S1", "S1"),
        ("[S1]", "S1"),
        ("  [S12]  ", "S12"),
        ("cite: S1", "S1"),
        ("Cite S1", "S1"),
        ("[Cite: S1]", "S1"),
        ("s1", "S1"),
        (CYR_ES + "1", "S1"),
        ("[cite: " + CYR_ES_SMALL + "12]", "S12"),
        ("(S3)", "S3"),
        ("\N{LEFT BLACK LENTICULAR BRACKET}S2\N{RIGHT BLACK LENTICULAR BRACKET}", "S2"),
        (CYR_A + "7", "A7"),
    ],
)
def test_normalizes_a_fragment_id(raw: str, expected: str) -> None:
    assert normalize_fragment_id(raw) == expected


decorated_id = st.tuples(
    st.text(alphabet=" " + BRACKETS, max_size=3),
    st.sampled_from(["", "cite", "Cite:", "CITE: ", "cite "]),
    st.text(alphabet="Ss" + CYR_ES + CYR_ES_SMALL, min_size=1, max_size=1),
    st.integers(min_value=1, max_value=999),
    st.text(alphabet=" " + BRACKETS, max_size=3),
).map(lambda p: f"{p[0]}{p[1]}{p[2]}{p[3]}{p[4]}")


@given(st.one_of(decorated_id, st.text(max_size=20)))
def test_normalization_is_idempotent(raw: str) -> None:
    once = normalize_fragment_id(raw)

    assert normalize_fragment_id(once) == once


@given(st.one_of(decorated_id, st.text(max_size=20)))
def test_normalized_id_has_no_lookalikes_brackets_or_outer_spaces(raw: str) -> None:
    result = normalize_fragment_id(raw)

    assert not set(result) & set(CYRILLIC_LOOKALIKES)
    assert result == result.strip()
    assert not result or (result[0] not in BRACKETS and result[-1] not in BRACKETS)


@given(decorated_id)
def test_a_decorated_citation_becomes_its_plain_id(raw: str) -> None:
    number = "".join(c for c in raw if c.isdigit())

    assert normalize_fragment_id(raw) == f"S{number}"


# Invariants (rule 2)


@pytest.mark.parametrize(
    "valid",
    [
        judgement(Verdict.SUPPORTED, cited=("S1",)),
        judgement(Verdict.PARTIALLY_SUPPORTED, cited=("S1", "S2"), claims=("register online",)),
        judgement(Verdict.UNSUPPORTED, claims=("made up",)),
        judgement(Verdict.UNSUPPORTED, cited=("S3",), claims=("contradicts S3",)),
        judgement(Verdict.NO_ANSWER),
    ],
)
def test_accepts_a_consistent_judgement(valid: Judgement) -> None:
    assert judgement_violations(valid, IDS) == []


def test_accepts_an_id_that_is_valid_after_normalization() -> None:
    valid = judgement(Verdict.SUPPORTED, cited=("[cite: " + CYR_ES + "2]",))

    assert judgement_violations(valid, IDS) == []


def test_rejects_an_unknown_fragment_id() -> None:
    [violation] = judgement_violations(judgement(Verdict.SUPPORTED, cited=("S1", "S9")), IDS)

    assert "S9" in violation
    assert "S1, S2, S3" in violation  # the known ids, so the model can correct itself


@pytest.mark.parametrize(
    ("broken", "rule"),
    [
        (judgement(Verdict.SUPPORTED), "supported needs at least one cited fragment"),
        (
            judgement(Verdict.SUPPORTED, cited=("S1",), claims=("extra",)),
            "supported allows no unsupported claims",
        ),
        (
            judgement(Verdict.PARTIALLY_SUPPORTED, claims=("extra",)),
            "partially_supported needs at least one cited fragment",
        ),
        (
            judgement(Verdict.PARTIALLY_SUPPORTED, cited=("S1",)),
            "partially_supported needs at least one unsupported claim",
        ),
        (judgement(Verdict.UNSUPPORTED), "unsupported needs at least one unsupported claim"),
        (judgement(Verdict.NO_ANSWER, cited=("S1",)), "no_answer allows no cited fragments"),
        (judgement(Verdict.NO_ANSWER, claims=("x",)), "no_answer allows no unsupported claims"),
    ],
)
def test_rejects_a_verdict_that_contradicts_the_lists(broken: Judgement, rule: str) -> None:
    assert judgement_violations(broken, IDS) == [rule]


def test_reports_every_broken_rule() -> None:
    broken = judgement(Verdict.NO_ANSWER, cited=("S9",), claims=("x",))

    assert len(judgement_violations(broken, IDS)) == 3


# Error


def test_judge_error_names_the_reason_and_the_attempts() -> None:
    error = JudgeError(JudgeErrorReason.INVALID_OUTPUT, attempts=3)

    assert str(error) == "invalid_output after 3 attempt(s)"
    assert error.reason is JudgeErrorReason.INVALID_OUTPUT
    assert error.attempts == 3
