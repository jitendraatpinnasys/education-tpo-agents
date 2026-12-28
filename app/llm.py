"""The one place that talks to a language model: Claude, or Qwen on our own server (LLM_PROVIDER in .env).
`python -m app.llm` shows which one is used and asks it one short question.

How the agent thinks and writes is set in app/agent/prompts/*.md, not here. system.md goes in front of
every task. A task file has two parts, split by a line with only ---: the instructions, then the input.
{field} is replaced by a value; other braces, such as JSON examples, are left alone. Files are read on
every call, so an edit works at once.

Text written by other people (mails, resumes, replies) is always put inside tags, and system.md says that
what is inside tags is data.
"""

import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from app.config import settings

log = logging.getLogger(__name__)
PROMPTS = Path(__file__).parent / "agent" / "prompts"
THINKING_ROOM = 2000  # the model's own thinking counts toward max_tokens
BUSY_WAITS = (2, 4, 8, 10)  # seconds between tries while the server is busy
GRADING = ("interview",)  # tasks that LLM_GRADING_MODEL answers
_THOUGHTS = re.compile(r"^\s*(<think>)?.*?</think>", re.S)
_FIELD = re.compile(r"\{([a-z_]+)\}")
_TAGS = re.compile(r"</?(mail|jd|resume|answer|thread|student_message)\s*>", re.I)


class ModelUnavailable(Exception):
    """No model configured, or the model call failed. Callers use their plain fallback."""


def _read(name: str) -> str:
    try:
        return (PROMPTS / f"{name}.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    except OSError as e:
        log.error("prompt %s cannot be read: %s", name, e)
        raise ModelUnavailable(f"prompt {name} cannot be read") from e


def _fill(name: str, text: str, fields: dict) -> str:
    """Put the values in, in one pass, so a value can never bring in a field or close its own tag."""
    if unknown := set(_FIELD.findall(text)) - fields.keys():
        log.error("prompt %s uses unknown fields: %s", name, ", ".join(sorted(unknown)))
        raise ModelUnavailable(f"prompt {name} uses unknown fields")
    return _FIELD.sub(lambda m: _TAGS.sub("", str(fields[m[1]])), text)


def prompt(name: str, **fields) -> tuple[str, str]:
    """The finished (system, user) texts of a task."""
    s = settings()
    known = {
        "college": s.college_name,
        "reminder_max": s.reminder_max,
        "reminder_every_days": s.reminder_every_days,
        "prep_every_days": s.prep_every_days,
        "mock_days_before": s.mock_days_before,
        **fields,
    }
    task, split, user = _read(name).partition("\n---\n")
    if not split:
        log.error("prompt %s has no --- line between instructions and input", name)
        raise ModelUnavailable(f"prompt {name} has no input part")
    system = f"{_read('system').strip()}\n\n{task.strip()}"
    return _fill(name, system, known), _fill(name, user.strip(), known)


def section(name: str, key: str) -> str:
    """One "## key" section of a prompt file, such as a message purpose."""
    m = re.search(rf"^## {re.escape(key)}[ \t]*\n(.*?)(?=^## |\Z)", _read(name), re.S | re.M)
    if not m or not m[1].strip():
        log.error("prompt %s has no section %s", name, key)
        raise ModelUnavailable(f"prompt {name} has no section {key}")
    return m[1].strip()


@dataclass(frozen=True)
class Target:
    """Where a call goes. problem says what is missing in .env."""

    url: str
    key: str
    models: tuple[str, ...]  # tried in this order
    problem: str = ""


def target(task: str = "") -> Target:
    s = settings()
    if s.llm_provider == "anthropic":
        key = s.anthropic_api_key or s.llm_api_key
        model = s.anthropic_model or s.llm_model
        return Target(
            "https://api.anthropic.com/v1/messages", key, (model,), "" if key else "ANTHROPIC_API_KEY is empty"
        )
    if s.llm_provider == "openai_compat":
        problem = "" if s.llm_base_url and s.llm_api_key else "LLM_BASE_URL or LLM_API_KEY is empty"
        return Target(f"{s.llm_base_url.rstrip('/')}/chat/completions", s.llm_api_key, (s.llm_model,), problem)
    first = s.llm_grading_model if task in GRADING and s.llm_grading_model else s.llm_primary_model
    models = tuple(dict.fromkeys(m for m in (first, s.llm_fallback_model) if m))
    if s.llm_provider == "ollama":
        url, key, problem = (
            f"{s.ollama_base_url.rstrip('/')}/v1",
            "",
            "" if s.ollama_base_url else "OLLAMA_BASE_URL is empty",
        )
    else:
        url, key = s.open_webui_base_url.rstrip("/"), s.open_webui_api_key
        problem = "" if url and key else "OPEN_WEBUI_BASE_URL or OPEN_WEBUI_API_KEY is empty"
    return Target(f"{url}/chat/completions", key, models, problem or ("" if models else "LLM_PRIMARY_MODEL is empty"))


def describe() -> str:
    """One line for the log: which model is used. Never the key."""
    t = target()
    return f"{settings().llm_provider}: {t.problem or ', then '.join(t.models)}"


def _call(system: str, user: str, max_tokens: int, task: str = "") -> str:
    """The answer of the first model that gives one. It never moves to another provider on its own: that would
    send students' data somewhere staff did not choose."""
    t = target(task)
    if t.problem:
        raise ModelUnavailable(t.problem)
    ask = _ask_claude if settings().llm_provider == "anthropic" else _ask_openai_style
    error = ""
    for model in t.models:
        try:
            return ask(t, model, system, user, max_tokens + THINKING_ROOM)
        except httpx.HTTPStatusError as e:  # the body says what was wrong, unless it is a web server's error page
            body = "" if "html" in e.response.headers.get("content-type", "") else e.response.text[:300]
            error = f"{e.response.status_code} from {e.request.url.host} {body}".strip()
        except (httpx.HTTPError, httpx.InvalidURL, KeyError, IndexError, TypeError, ValueError) as e:
            error = f"{type(e).__name__}: {e}"
        log.warning("model call failed (%s): %s", model, error)
    raise ModelUnavailable(error)


def _post(t: Target, headers: dict, body: dict) -> dict:
    for wait in (*BUSY_WAITS, None):
        r = httpx.post(t.url, headers=headers, json=body, timeout=settings().llm_timeout_seconds)
        if r.status_code != 429 or wait is None:
            break
        time.sleep(wait)  # our Qwen server answers one request at a time: the panel or the worker is using it
    r.raise_for_status()
    return r.json()


def _ask_claude(t: Target, model: str, system: str, user: str, max_tokens: int) -> str:
    out = _post(
        t,
        {"x-api-key": t.key, "anthropic-version": "2023-06-01"},
        {
            "model": model,
            "max_tokens": max_tokens,
            "output_config": {"effort": "low"},  # current Claude models reject temperature
            "system": system,
            "messages": [{"role": "user", "content": user}],
        },
    )
    text = "".join(b["text"] for b in out["content"] if b["type"] == "text").strip()
    return _whole(text, out.get("stop_reason"), ("max_tokens", "refusal"))


def _ask_openai_style(t: Target, model: str, system: str, user: str, max_tokens: int) -> str:
    out = _post(
        t,
        {"Authorization": f"Bearer {t.key}"} if t.key else {},
        {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": 0.2,
            "stream": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        },
    )
    choice = out["choices"][0]
    text = _THOUGHTS.sub("", choice["message"].get("content") or "")  # Qwen may think aloud before it answers
    if "<think>" in text:
        raise ValueError("the answer stopped while the model was still thinking")
    return _whole(text.strip(), choice.get("finish_reason"), ("length", "content_filter"))


def _whole(text: str, reason: str | None, cut: tuple[str, ...]) -> str:
    if not text or reason in cut:
        raise ValueError(f"no complete answer (stop reason: {reason})")
    return text


def write(name: str, max_tokens: int = 400, **fields) -> str:
    """Fill a prompt and return the model's text."""
    return _call(*prompt(name, **fields), max_tokens, name)


def write_json(name: str, check: Callable[[dict], object] | None = None, max_tokens: int = 1500, **fields) -> dict:
    """Same as write, but the answer must be one JSON object. check raises ValueError when the answer breaks
    the task's rules. A bad answer is asked for once more; after that the caller uses its fallback."""
    texts = prompt(name, **fields)
    for _ in range(2):
        text = _call(*texts, max_tokens, name)
        try:
            out = json.loads(text[text.index("{") : text.rindex("}") + 1])
            if check:
                check(out)
            return out
        except (ValueError, TypeError, KeyError, AttributeError) as e:
            log.warning("prompt %s: the answer cannot be used: %s", name, e)
    raise ModelUnavailable(f"{name}: no usable answer")


if __name__ == "__main__":
    print(describe())
    try:
        print("Answer:", _call("Reply with one word.", "Say OK", 50))
    except ModelUnavailable as e:
        raise SystemExit(f"Not working: {e}") from None
