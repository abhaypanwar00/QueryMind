"""Short chat titles, made from the first question of a chat.

The model is asked for a title of 2 to 6 words naming the subject ("Revenue by sales channel,
2025"). Its reply is tidied (quotes, markdown, a "Title:" prefix, a full stop) and cut to
`MAX_CHARS`. When the model fails or replies with nothing usable, the question itself is shortened
instead.
"""

from __future__ import annotations

import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

MAX_CHARS = 60
FALLBACK_WORDS = 6

TITLE_PROMPT = """\
Write a short title, 2 to 6 words, for a chat that starts with the question below. Name its \
subject, for example "Revenue by sales channel, 2025" or "Top products by profit". Sentence case, \
no quotes, no full stop. Reply with the title only."""

_PREFIX = re.compile(r"^\s*(title\s*:\s*)", re.I)
_DECORATION = re.compile('[*_`#"\u201c\u201d\u2018\u2019]')  # markdown and quotes
_LEADING = re.compile(
    r"^(please\s+)?((can|could)\s+you\s+)?"
    r"(show\s+me|show|list|give\s+me|tell\s+me|find|what\s+(is|was|were|are)|which|how\s+many|"
    r"how\s+much|what)\s+(the\s+)?",
    re.I,
)


def _shorten(text: str) -> str:
    if len(text) <= MAX_CHARS:
        return text
    cut = text[: MAX_CHARS + 1].rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:-")


def _capitalised(text: str) -> str:
    return text[:1].upper() + text[1:]


def clean_title(raw: str | None) -> str | None:
    """The model's reply as a title, or None when it holds nothing usable."""
    if not raw or not raw.strip():
        return None
    line = raw.strip().splitlines()[0]
    line = _DECORATION.sub("", _PREFIX.sub("", line))
    line = " ".join(line.split()).strip(" '").rstrip(".!?;:,")
    return _capitalised(_shorten(line)) if line else None


def fallback_title(question: str) -> str:
    """The question, shortened: no "What was / Show me", at most FALLBACK_WORDS words."""
    text = " ".join(question.split()).rstrip("?.! ")
    text = _LEADING.sub("", text)
    words = text.split()[:FALLBACK_WORDS]
    title = _shorten(" ".join(words).rstrip(",;:"))
    return _capitalised(title) if title else "New chat"


def _text(content: Any) -> str:
    if isinstance(content, list):  # some models reply in parts
        return " ".join(
            part.get("text", "") if isinstance(part, dict) else str(part) for part in content
        )
    return str(content or "")


def generate_title(model: Any, question: str) -> str:
    """A short title for a chat starting with `question`; never fails."""
    messages = [SystemMessage(TITLE_PROMPT), HumanMessage(question)]
    try:
        reply = model.invoke(messages)
    except Exception:  # a title is a nicety: any failure falls back to the question
        reply = None
    return clean_title(_text(getattr(reply, "content", reply))) or fallback_title(question)
