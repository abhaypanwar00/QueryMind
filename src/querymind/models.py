"""How much conversation each model can comfortably remember.

Every remembered question (its wording, SQL and a few result rows) adds roughly TOKENS_PER_TURN
tokens to each request. Free tiers often limit tokens per minute, so the recommendation depends on
the model and on whether the key is on a free or paid plan. People can still choose any size from
0 (each question stands alone) to MAX_MEMORY.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from querymind.config import ModelSpec

Plan = Literal["free", "paid"]

DEFAULT_MEMORY = 5
MAX_MEMORY = 20
TOKENS_PER_TURN = 300


@dataclass(frozen=True)
class Recommendation:
    turns: int
    reason: str


@dataclass(frozen=True)
class _Profile:
    provider: str
    name_contains: str
    free: Recommendation
    paid: Recommendation


_PAID = "A paid plan has room for a longer memory; more context costs a little more per question."

_PROFILES = (
    _Profile(
        "google_genai",
        "gemini",
        Recommendation(
            6, "Gemini's free tier allows large prompts, so a longer memory costs little."
        ),
        Recommendation(12, _PAID),
    ),
    _Profile(
        "groq",
        "",
        Recommendation(
            2,
            "Groq's free tier allows about 8,000 tokens per minute, and each remembered question "
            f"adds about {TOKENS_PER_TURN} tokens to every request.",
        ),
        Recommendation(10, _PAID),
    ),
)


_NO_FREE_TIER = Recommendation(
    12, "This provider has no free tier; a paid key has room for a longer memory."
)
_PAID_ONLY = {"openai", "anthropic"}


def recommend_for_provider(provider: str, plan: Plan | str) -> Recommendation:
    """The recommendation for any model of `provider` (used before a model is chosen)."""
    if provider in _PAID_ONLY:
        return _NO_FREE_TIER
    for profile in _PROFILES:
        if profile.provider == provider:
            return profile.paid if plan == "paid" else profile.free
    return Recommendation(
        DEFAULT_MEMORY, "A moderate memory suits most models while keeping requests small."
    )


def recommend_memory(model: ModelSpec | None, plan: Plan | str) -> Recommendation:
    """The suggested number of previous questions to remember for `model` on `plan`."""
    if model is not None and model.provider in _PAID_ONLY:
        return _NO_FREE_TIER
    for profile in _PROFILES:
        if (
            model is not None
            and model.provider == profile.provider
            and profile.name_contains in model.name.lower()
        ):
            return profile.paid if plan == "paid" else profile.free
    return Recommendation(
        DEFAULT_MEMORY, "A moderate memory suits most models while keeping requests small."
    )
