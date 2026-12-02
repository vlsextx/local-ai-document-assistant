"""S2: agent loop with mock tools against llama-server (docs/spike-plan.md).

Usage: uv run python s2_agent.py [--url URL] [--model NAME] [--repeat N] [--only ID,ID]
Writes transcripts to tmp/s2/ and prints a summary.
"""

import argparse
import json
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx

from s2_corpus import DOCS, FRAGMENTS, TASKS, Fragment, Task

OUT = Path(__file__).resolve().parent.parent / "tmp" / "s2"
MAX_STEPS = 8

SYSTEM = """You are an assistant that answers questions about the user's own documents.
Always use the tools to find information before answering; do not answer from general knowledge.
Fragments may be cut off; if a fragment looks incomplete, read its neighbours.
Answer in the language of the question. Cite every fragment you rely on by its id in square brackets, for example [D1-2]."""

TOOLS: list[dict[str, Any]] = [
    {"type": "function", "function": {
        "name": "search",
        "description": "Hybrid search over the user's documents in any language. Returns the best fragments with their ids, document path and page or heading.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string"},
            "top_k": {"type": "integer", "description": "Number of fragments, default 5"},
            "location": {"type": "string", "description": "Only documents in this folder"},
            "date_from": {"type": "string", "description": "ISO date, only documents changed on or after it"},
            "date_to": {"type": "string", "description": "ISO date, only documents changed on or before it"},
        }, "required": ["query"]},
    }},
    {"type": "function", "function": {
        "name": "read_fragment",
        "description": "Read the full text of one fragment by its id.",
        "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
    }},
    {"type": "function", "function": {
        "name": "read_neighbours",
        "description": "Read the fragments before and after a fragment in the same document, also across page boundaries.",
        "parameters": {"type": "object", "properties": {
            "id": {"type": "string"},
            "before": {"type": "integer", "description": "Default 1"},
            "after": {"type": "integer", "description": "Default 1"},
        }, "required": ["id"]},
    }},
    {"type": "function", "function": {
        "name": "list_documents",
        "description": "List documents with their path, folder and date of the last change.",
        "parameters": {"type": "object", "properties": {"location": {"type": "string"}}, "required": []},
    }},
]
SCHEMAS = {t["function"]["name"]: t["function"]["parameters"] for t in TOOLS}
TYPES = {"string": str, "integer": int}

DOC_BY_ID = {d.id: d for d in DOCS}
FRAG_BY_ID = {f.id: f for f in FRAGMENTS}


# ---- mock tools ----------------------------------------------------------

def _stems(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r"\w+", text.lower()) if len(w) > 2}


def _frag_view(f: Fragment) -> dict[str, str]:
    d = DOC_BY_ID[f.doc]
    return {"id": f.id, "document": d.path, "where": f.where, "text": f.text}


def tool_search(query: str, top_k: int = 5, location: str | None = None,
                date_from: str | None = None, date_to: str | None = None) -> Any:
    q = _stems(query)
    scored: list[tuple[int, Fragment]] = []
    for f in FRAGMENTS:
        d = DOC_BY_ID[f.doc]
        if location and location.strip("/") not in d.path:
            continue
        if date_from and d.date < date_from:
            continue
        if date_to and d.date > date_to:
            continue
        score = len(q & _stems(f.text + " " + " ".join(f.keywords)))
        if score:
            scored.append((score, f))
    scored.sort(key=lambda s: -s[0])
    return [_frag_view(f) for _, f in scored[: max(1, min(top_k, 10))]]


def tool_read_fragment(id: str) -> Any:
    f = FRAG_BY_ID.get(id)
    return _frag_view(f) if f else {"error": f"no fragment {id}"}


def tool_read_neighbours(id: str, before: int = 1, after: int = 1) -> Any:
    f = FRAG_BY_ID.get(id)
    if not f:
        return {"error": f"no fragment {id}"}
    same = [g for g in FRAGMENTS if g.doc == f.doc]
    i = same.index(f)
    return [_frag_view(g) for g in same[max(0, i - before): i + after + 1] if g is not f]


def tool_list_documents(location: str | None = None) -> Any:
    return [{"id": d.id, "path": d.path, "folder": d.location, "changed": d.date}
            for d in DOCS if not location or location.strip("/") in d.path]


FILLER_SENTENCES = [
    "The committee reviewed the minutes of the previous meeting and approved them without changes.",
    "Warehouse inventory is counted twice a year, in January and in July.",
    "The garden needs watering every second day during the summer months.",
    "Комитет рассмотрел протокол прошлого заседания и утвердил его без изменений.",
    "Инвентаризацию склада проводят дважды в год, в январе и в июле.",
    "Сад нужно поливать через день в летние месяцы.",
    "Train tickets for the conference are booked by each participant individually.",
    "Отпуск согласуют с руководителем не позднее чем за две недели.",
]


def distractors(tokens: int) -> list[dict[str, str]]:
    """Unrelated fragments of about `tokens` tokens in total (about 4 characters per token)."""
    out: list[dict[str, str]] = []
    chars, i = 0, 0
    while chars < tokens * 4:
        text = " ".join(FILLER_SENTENCES[(i + k) % len(FILLER_SENTENCES)] for k in range(12))
        out.append({"id": f"Z{i}-1", "document": f"archive/notes-{i}.md", "where": "## Notes", "text": text})
        chars += len(text) + 80
        i += 1
    return out


PAD_TOKENS = 0  # set by --pad-tokens: the first search result also returns this much unrelated text


def padded_search(**kwargs: Any) -> Any:
    global PAD_TOKENS
    result = tool_search(**kwargs)
    if PAD_TOKENS:
        result = distractors(PAD_TOKENS) + result
        PAD_TOKENS = -PAD_TOKENS  # only once per task; restored in run_task
    return result


IMPLS = {"search": padded_search, "read_fragment": tool_read_fragment,
         "read_neighbours": tool_read_neighbours, "list_documents": tool_list_documents}


def validate(name: str, raw_args: str) -> tuple[dict[str, Any] | None, str | None]:
    """Return (args, None) if the call matches the schema, else (None, reason)."""
    if name not in SCHEMAS:
        return None, f"unknown tool {name}"
    try:
        args = json.loads(raw_args or "{}")
    except json.JSONDecodeError as e:
        return None, f"invalid JSON: {e}"
    if not isinstance(args, dict):
        return None, "arguments are not an object"
    schema = SCHEMAS[name]
    for req in schema["required"]:
        if req not in args:
            return None, f"missing {req}"
    for k, v in args.items():
        prop = schema["properties"].get(k)
        if prop is None:
            return None, f"unknown argument {k}"
        if not isinstance(v, TYPES[prop["type"]]) or isinstance(v, bool):
            return None, f"{k} has wrong type"
    return args, None


# ---- agent loop ----------------------------------------------------------

@dataclass
class Result:
    task: str
    lang: str
    steps: int = 0
    tool_calls: int = 0
    invalid_calls: list[str] = field(default_factory=list)
    seen_needed: bool = False
    answer_lang_ok: bool = False
    expect_ok: bool = False
    cited_needed: bool = False
    first_prompt_ms: float = 0.0
    gen_tokens_per_s: list[float] = field(default_factory=list)
    wall_s: float = 0.0
    max_prompt_tokens: int = 0
    max_prompt_ms: float = 0.0
    answer: str = ""
    error: str = ""


def is_russian(text: str) -> bool:
    letters = re.findall(r"[A-Za-zА-Яа-яЁё]", text)
    cyr = sum(1 for c in letters if re.match(r"[А-Яа-яЁё]", c))
    return bool(letters) and cyr / len(letters) > 0.5


LANG_NAMES = {"en": "English", "ru": "Russian"}
# Cyrillic letters that look like Latin ones, as the model may write them in ids.
LOOKALIKES = str.maketrans("ДАВСЕНКМОРТХ", "DABCEHKMOPTX")
FINAL_NUDGE = "Stop calling tools now. Answer the question with what you have found so far, and cite the fragments."


def run_task(client: httpx.Client, url: str, model: str, task: Task,
             v2: bool = False) -> tuple[Result, list[dict[str, Any]]]:
    global PAD_TOKENS
    PAD_TOKENS = abs(PAD_TOKENS)
    res = Result(task=task.id, lang=task.lang)
    system = SYSTEM
    if v2:
        # The core detects the question's language and states it explicitly.
        lang = LANG_NAMES["ru" if is_russian(task.question) else "en"]
        system += f"\nThe question is in {lang}. Write the whole answer in {lang}, even if the documents are in another language."
    messages: list[dict[str, Any]] = [{"role": "system", "content": system},
                                      {"role": "user", "content": task.question}]
    seen_text = ""
    start = time.perf_counter()
    try:
        for step in range(MAX_STEPS):
            payload: dict[str, Any] = {"model": model, "messages": messages, "tools": TOOLS, "stream": False}
            if v2 and step == MAX_STEPS - 1:
                # Last step: no more tools, answer with what was found.
                payload["tool_choice"] = "none"
                messages.append({"role": "user", "content": FINAL_NUDGE})
            r = client.post(f"{url}/v1/chat/completions", json=payload)
            r.raise_for_status()
            body = r.json()
            res.steps = step + 1
            t = body.get("timings", {})
            if step == 0:
                res.first_prompt_ms = t.get("prompt_ms", 0.0)
            if t.get("predicted_per_second"):
                res.gen_tokens_per_s.append(round(t["predicted_per_second"], 1))
            res.max_prompt_tokens = max(res.max_prompt_tokens, body.get("usage", {}).get("prompt_tokens", 0))
            res.max_prompt_ms = max(res.max_prompt_ms, t.get("prompt_ms", 0.0))
            msg = body["choices"][0]["message"]
            calls = msg.get("tool_calls") or []
            messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls", "reasoning_content")})
            if not calls:
                res.answer = msg.get("content") or ""
                break
            for c in calls:
                res.tool_calls += 1
                name = c["function"]["name"]
                args, err = validate(name, c["function"].get("arguments", ""))
                if err:
                    res.invalid_calls.append(f"{name}: {err}")
                    output: Any = {"error": err}
                else:
                    output = IMPLS[name](**(args or {}))
                text = json.dumps(output, ensure_ascii=False)
                seen_text += text
                messages.append({"role": "tool", "tool_call_id": c.get("id", ""), "content": text})
        else:
            res.error = f"no answer after {MAX_STEPS} steps"
    except Exception as e:  # keep going with the other tasks
        res.error = f"{type(e).__name__}: {e}"
    res.wall_s = round(time.perf_counter() - start, 1)
    a = res.answer.lower()
    res.seen_needed = all(n in seen_text for n in task.needs)
    res.answer_lang_ok = bool(res.answer) and is_russian(res.answer) == (task.lang == "ru")
    res.expect_ok = bool(res.answer) and all(any(x.lower() in a for x in group) for group in task.expect)
    cited = res.answer.translate(LOOKALIKES) if v2 else res.answer
    res.cited_needed = any(f"[{n}" in cited for n in task.needs)
    return res, messages


def check_streaming(client: httpx.Client, url: str, model: str) -> dict[str, Any]:
    """One streamed simple question: time to first token, separate reasoning and answer deltas."""
    start = time.perf_counter()
    first_any = first_answer = None
    reasoning_chunks = answer_chunks = 0
    body = {"model": model, "stream": True, "messages": [
        {"role": "user", "content": "In one sentence: what is a changelog?"}]}
    with client.stream("POST", f"{url}/v1/chat/completions", json=body) as r:
        for line in r.iter_lines():
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            delta = json.loads(line[6:])["choices"][0].get("delta", {})
            now = time.perf_counter() - start
            if delta.get("reasoning_content"):
                reasoning_chunks += 1
                first_any = first_any or now
            if delta.get("content"):
                answer_chunks += 1
                first_any = first_any or now
                first_answer = first_answer or now
    return {"first_token_s": round(first_any or -1, 2), "first_answer_token_s": round(first_answer or -1, 2),
            "reasoning_chunks": reasoning_chunks, "answer_chunks": answer_chunks}


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:9931")
    p.add_argument("--model", default="Qwen3.5-9B-DeepSeek-V4-Flash-MTP")
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--only", default="")
    p.add_argument("--label", default="run")
    p.add_argument("--v2", action="store_true",
                   help="explicit answer language, forced final answer on the last step, tolerant citation parsing")
    p.add_argument("--pad-tokens", type=int, default=0,
                   help="add about this many tokens of unrelated fragments to the first search result")
    p.add_argument("--no-stream-check", action="store_true")
    a = p.parse_args()
    global PAD_TOKENS
    PAD_TOKENS = a.pad_tokens

    out = OUT / a.label
    out.mkdir(parents=True, exist_ok=True)
    tasks = [t for t in TASKS if not a.only or t.id in a.only.split(",")]
    results: list[Result] = []
    with httpx.Client(timeout=600) as client:
        stream = {} if a.no_stream_check else check_streaming(client, a.url, a.model)
        print("streaming:", stream, flush=True)
        for rep in range(a.repeat):
            for t in tasks:
                res, transcript = run_task(client, a.url, a.model, t, v2=a.v2)
                results.append(res)
                (out / f"{t.id}.r{rep}.json").write_text(
                    json.dumps({"result": asdict(res), "messages": transcript}, ensure_ascii=False, indent=1),
                    encoding="utf-8")
                flags = "".join(c if ok else "." for c, ok in (
                    ("S", res.seen_needed), ("L", res.answer_lang_ok), ("E", res.expect_ok), ("C", res.cited_needed)))
                print(f"{t.id} r{rep}: {flags} steps={res.steps} calls={res.tool_calls} "
                      f"invalid={len(res.invalid_calls)} {res.wall_s}s "
                      f"prompt={res.max_prompt_tokens}tok/{res.max_prompt_ms / 1000:.1f}s {res.error}", flush=True)

    n = len(results)
    calls = sum(r.tool_calls for r in results)
    invalid = sum(len(r.invalid_calls) for r in results)
    rates = [x for r in results for x in r.gen_tokens_per_s]
    summary = {
        "label": a.label, "runs": n, "streaming": stream,
        "valid_tool_calls": f"{calls - invalid}/{calls}",
        "seen_needed": sum(r.seen_needed for r in results),
        "answer_language_ok": sum(r.answer_lang_ok for r in results),
        "expected_content": sum(r.expect_ok for r in results),
        "cited_needed": sum(r.cited_needed for r in results),
        "all_auto_checks": sum(r.seen_needed and r.answer_lang_ok and r.expect_ok and r.cited_needed for r in results),
        "errors": sum(bool(r.error) for r in results),
        "median_first_prompt_ms": sorted(r.first_prompt_ms for r in results)[n // 2],
        "median_gen_tokens_per_s": sorted(rates)[len(rates) // 2] if rates else 0,
        "median_wall_s": sorted(r.wall_s for r in results)[n // 2],
        "max_prompt_tokens": max(r.max_prompt_tokens for r in results),
        "max_prompt_s": round(max(r.max_prompt_ms for r in results) / 1000, 1),
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
