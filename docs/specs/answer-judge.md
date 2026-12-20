# Spec: Answer judge

Rates one answer of the agent against the fragments it was given, for the eval set (QA-7, experiments 3 and 4 of [ADR-0008](../adr/0008-model-layer-and-agent-loop.md)). The model's output is strictly structured: a JSON Schema constrains decoding, a Pydantic model validates the shape, domain rules check what the schema cannot, and invalid output is sent back to the model with the error ([ADR-0010](../adr/0010-llama-client-judge-and-tools.md)).

## Scope

In scope: the domain types and rules, the use case `judge_answer`, the command `docassist judge`.

Out of scope: the eval set, its runner and the metrics; the agent's answer itself.

## Contract

### Domain (`docassist.domain.judge`)

```python
class Verdict(StrEnum):
    SUPPORTED = "supported"                     # every claim is backed by a fragment
    PARTIALLY_SUPPORTED = "partially_supported" # some claims are backed, some are not
    UNSUPPORTED = "unsupported"                 # no claim is backed by a fragment
    NO_ANSWER = "no_answer"                     # the answer says the fragments do not answer the question


@dataclass(frozen=True)
class JudgedFragment:
    id: str          # citation id, for example "S1"
    text: str


@dataclass(frozen=True)
class JudgeCase:
    question: str
    fragments: tuple[JudgedFragment, ...]
    answer: str


@dataclass(frozen=True)
class Judgement:
    verdict: Verdict
    cited_fragments: tuple[str, ...]        # normalized ids, in the order the model gave, no duplicates
    unsupported_claims: tuple[str, ...]
    general_knowledge_marked: bool          # the answer marks what is not from the fragments
    reasoning: str


class JudgeErrorReason(StrEnum):
    INVALID_OUTPUT = "invalid_output"   # still invalid after the retries
    TOO_LONG = "too_long"               # the model reached max_tokens
    REFUSED = "refused"


class JudgeError(Exception):
    reason: JudgeErrorReason
    attempts: int


def normalize_fragment_id(raw: str) -> str: ...
def judgement_violations(judgement: Judgement, fragment_ids: Collection[str]) -> list[str]: ...
```

### Use case (`docassist.app.judge`)

```python
class JudgementOutput(BaseModel):          # the JSON Schema sent to the model
    verdict: Literal["supported", "partially_supported", "unsupported", "no_answer"]
    cited_fragments: list[str]             # at most 10 items, each 1..16 characters
    unsupported_claims: list[str]          # at most 5 items, each 1..300 characters
    general_knowledge_marked: bool
    reasoning: str                         # 1..1000 characters
    # extra fields are forbidden


async def judge_answer(
    model: ChatModelPort,
    case: JudgeCase,
    *,
    max_tokens: int = 8192,
    max_retries: int = 2,
) -> Judgement: ...
```

### Rules

1. **Normalization** (`normalize_fragment_id`): fragment ids have the form `S<number>`, as the agent gives them ([agent loop spec](agent-loop.md)) and the eval set uses them. Strip whitespace and the brackets `[]()【】`, drop a `cite` prefix with an optional `:` (case-insensitive), upper-case, and replace the Cyrillic `С` with `S`: models transliterate ids by sound (the spike saw `[Д3-2]` for `D3-2`), and `S` is written `С` in Cyrillic. `" [Cite: с12] "` → `"S12"` when `с` is Cyrillic. Other letters stay as they are: an id in another form is not a known id, and the retry tells the model the known ones. The function is idempotent.
2. **Invariants** (`judgement_violations` returns one readable message per broken rule, empty when valid):
   - every cited id, normalized, is one of the case's fragment ids;
   - `supported` has at least one cited fragment and no unsupported claims;
   - `partially_supported` has at least one cited fragment and at least one unsupported claim;
   - `unsupported` has at least one unsupported claim;
   - `no_answer` has no cited fragments and no unsupported claims.
3. **Request:** a system message that defines the verdicts as above and asks for JSON only; a user message with the question, each fragment as `[<id>] <text>`, and the answer. `response_schema` is `JudgementOutput.model_json_schema()`; no tools.
4. **Validation:** the collected answer text is parsed with `JudgementOutput.model_validate_json`; then ids are normalized and de-duplicated and the invariants are checked. Reasoning events are ignored.
5. **Retry:** if the text is not valid JSON, breaks the schema or an invariant, and retries are left, the use case adds the model's text as an assistant message and a user message with the errors (location and message of each, without the input values, at most 1,000 characters) and asks again. After `1 + max_retries` failed attempts: `JudgeError(INVALID_OUTPUT, attempts)`.
6. **No retry:** `Finished(length)` → `JudgeError(TOO_LONG)`; a `Refused` event → `JudgeError(REFUSED)`. A `ModelError` from the port propagates.

### Command

`docassist judge CASE.json` reads `{"question": str, "fragments": [{"id": str, "text": str}], "answer": str}` (validated at the edge; fragment ids must be unique), prints the judgement as JSON to stdout and exits with `0`; on `JudgeError` prints the reason to stderr and exits with `1`.

## Constraints

- `domain.judge` is standard library only; `app.judge` imports the domain and pydantic, not the adapters.
- No logging of the case or the model's text; the adapter already logs the request metrics.

## Implementation steps

1. Domain: tests for normalization and invariants (unit and property-based) (red), then the functions (green).
2. Use case: tests against `FakeChatModel` (red), then `judge_answer` (green).
3. Command `docassist judge` (with the command `ask`, [agent-loop spec](agent-loop.md)).

## Tests

- Normalization. Normal: `S1`, `[S1]`, `cite: S1`, `Cite S1`, Cyrillic `С1` and `с1`, lower case `s1`. Other letters unchanged: Latin `C1`, Cyrillic `Д3`. Property: idempotent; the result has no Cyrillic `С`, brackets or surrounding whitespace; a decorated `S<number>` becomes the plain id.
- Invariants. One valid case per verdict; each rule broken alone; an unknown id; an id that is valid only after normalization.
- Use case, with the fake:
  - valid output on the first attempt → one request, `response_schema` equals the model's JSON Schema, `max_tokens` passed, `cited_fragments` normalized;
  - text that is not JSON, then valid → two requests; the second has the assistant text and an error message;
  - an invariant broken (unknown id), then valid → two requests; the error names the rule;
  - invalid three times → `JudgeError(INVALID_OUTPUT, attempts=3)`; `max_retries=0` → one request;
  - `Finished(length)` → `TOO_LONG`, one request; `Refused` → `REFUSED`, one request;
  - the error message sent back does not contain the invalid input values.
