"""The one place that talks to a language model.

Prompts live in app/agent/prompts/*.md and are filled with {placeholders}. Text written by students
is never put into a prompt as instructions: it goes inside <student_message> tags, and every prompt
says that what is inside those tags is data.
"""

import json
import logging
import re
from functools import cache
from pathlib import Path

import httpx

from app.config import settings

log = logging.getLogger(__name__)
PROMPTS = Path(__file__).parent / "agent" / "prompts"


class ModelUnavailable(Exception):
    """No model configured, or the model call failed. Callers use their plain fallback."""


@cache
def prompt(name: str) -> str:
    return (PROMPTS / f"{name}.md").read_text(encoding="utf-8")


def enabled() -> bool:
    return bool(settings().llm_api_key)


def _call(system: str, user: str, max_tokens: int) -> str:
    s = settings()
    if not s.llm_api_key:
        raise ModelUnavailable("no model configured")
    try:
        if s.llm_provider == "openai_compat":
            r = httpx.post(
                f"{s.llm_base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {s.llm_api_key}"},
                json={
                    "model": s.llm_model,
                    "max_tokens": max_tokens,
                    "temperature": 0.2,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                },
                timeout=40,
            )
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"].strip()
        r = httpx.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": s.llm_api_key, "anthropic-version": "2023-06-01"},
            json={
                "model": s.llm_model,
                "max_tokens": max_tokens,
                "temperature": 0.2,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            },
            timeout=40,
        )
        r.raise_for_status()
        return "".join(b.get("text", "") for b in r.json()["content"]).strip()
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
        log.warning("model call failed: %s", e)
        raise ModelUnavailable(str(e)) from e


def write(name: str, max_tokens: int = 300, **fields) -> str:
    """Fill a prompt and return the model's text."""
    system, _, user = prompt(name).partition("\n---\n")
    return _call(system.strip(), user.strip().format(**fields), max_tokens)


def write_json(name: str, max_tokens: int = 1200, **fields):
    """Same as write, but the model must answer with JSON; the first JSON value in the answer is used."""
    text = write(name, max_tokens, **fields)
    m = re.search(r"[\[{].*[\]}]", text, re.S)
    if not m:
        raise ModelUnavailable("model did not return JSON")
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise ModelUnavailable("model returned broken JSON") from e
