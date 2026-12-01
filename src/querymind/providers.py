"""The model providers people can bring their own key for, and the models a key can use.

Model names change often, so none are hard-coded: a key is checked by asking its provider which
models it can use, and the answer fills the model menu. The key travels only in request headers
(never in a URL, which could end up in logs) and is not stored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import httpx

TIMEOUT_S = 15.0


class KeyCheckError(RuntimeError):
    """The key was refused or the provider could not be reached. The message says which."""


@dataclass(frozen=True)
class ProviderInfo:
    id: str  # as used in `provider:model`
    label: str
    key_url: str  # where to create a key
    free_tier: bool
    prefer: tuple[str, ...]  # name parts of a good default model, best first
    exclude: tuple[str, ...]  # name parts of models that cannot answer questions in text


PROVIDERS: dict[str, ProviderInfo] = {
    "google_genai": ProviderInfo(
        "google_genai",
        "Google Gemini",
        "https://aistudio.google.com/apikey",
        True,
        ("flash-lite", "flash"),
        ("embedding", "aqa", "imagen", "veo", "tts", "image", "audio", "live", "gemma"),
    ),
    "groq": ProviderInfo(
        "groq",
        "Groq",
        "https://console.groq.com/keys",
        True,
        ("gpt-oss-120b", "gpt-oss", "llama"),
        ("whisper", "tts", "guard", "playai", "orpheus", "compound", "distil"),
    ),
    "openai": ProviderInfo(
        "openai",
        "OpenAI",
        "https://platform.openai.com/api-keys",
        False,
        ("luna", "mini", "nano"),
        (
            "embedding",
            "whisper",
            "tts",
            "dall-e",
            "image",
            "audio",
            "realtime",
            "transcribe",
            "moderation",
            "search",
            "computer",
            "sora",
            "babbage",
            "davinci",
            "instruct",
        ),
    ),
    "anthropic": ProviderInfo(
        "anthropic",
        "Anthropic",
        "https://console.anthropic.com/settings/keys",
        False,
        ("haiku", "sonnet"),
        (),
    ),
}


@dataclass(frozen=True)
class ModelList:
    models: list[str]
    suggested: str | None


def _request(provider: str, key: str) -> tuple[str, dict[str, str], dict[str, str]]:
    if provider == "google_genai":
        url = "https://generativelanguage.googleapis.com/v1beta/models"
        return url, {"x-goog-api-key": key}, {"pageSize": "1000"}
    if provider == "groq":
        return "https://api.groq.com/openai/v1/models", {"authorization": f"Bearer {key}"}, {}
    if provider == "openai":
        return "https://api.openai.com/v1/models", {"authorization": f"Bearer {key}"}, {}
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    return "https://api.anthropic.com/v1/models", headers, {"limit": "1000"}


def _ids(provider: str, body: dict) -> list[str]:
    if provider == "google_genai":
        return [
            m["name"].removeprefix("models/")
            for m in body.get("models", [])
            if "generateContent" in m.get("supportedGenerationMethods", [])
        ]
    return [m["id"] for m in body.get("data", []) if "id" in m]


def list_models(provider: str, key: str, client: httpx.Client | None = None) -> ModelList:
    """The text models `key` can use, sorted, with a suggested default."""
    info = PROVIDERS.get(provider)
    if info is None:
        raise KeyCheckError(f"Unknown provider {provider!r}.")
    url, headers, params = _request(provider, key)
    http = client or httpx.Client(timeout=TIMEOUT_S)
    try:
        response = http.get(url, headers=headers, params=params)
    except httpx.HTTPError:
        raise KeyCheckError(
            f"Could not reach {info.label}. Check the connection and try again."
        ) from None
    finally:
        if client is None:
            http.close()
    # Google answers an invalid key with 400 INVALID_ARGUMENT rather than 401.
    invalid_key = response.status_code == 400 and "API_KEY_INVALID" in response.text
    if response.status_code in (401, 403) or invalid_key:
        raise KeyCheckError(f"The key was not accepted by {info.label}. Check that it is correct.")
    if response.status_code == 429:
        raise KeyCheckError(
            f"{info.label} accepted the key but it has hit a rate limit or quota. Try again later."
        )
    if response.status_code >= 400:
        raise KeyCheckError(f"{info.label} could not list models ({response.status_code}).")
    models = sorted(
        {
            m
            for m in _ids(provider, response.json())
            if not any(x in m.lower() for x in info.exclude)
        }
    )
    if provider == "openai":  # the list also holds tools and legacy models
        models = [m for m in models if m.startswith(("gpt", "o"))]
    return ModelList(models, _suggest(models, info.prefer))


_VERSION = re.compile(r"\d+(?:[.-]\d+)*")
_UNSTABLE = ("preview", "exp", "beta")


def _rank(model: str) -> tuple[tuple[int, ...], bool, int]:
    """Newest version first ("gemini-3.5-…" over "gemini-2.5-…"), then a stable release over a
    preview of it, then the plainest (shortest) name."""
    found = _VERSION.search(model)
    version = tuple(int(n) for n in re.split(r"[.-]", found.group())) if found else ()
    stable = not any(word in model.lower() for word in _UNSTABLE)
    return version, stable, -len(model)


def _suggest(models: list[str], prefer: tuple[str, ...]) -> str | None:
    """The newest model of the most preferred kind. Providers keep listing models they have
    retired, and those sort first by name, so the first match by name can be one that no longer
    answers."""
    for part in prefer:
        matching = [m for m in models if part in m.lower()]
        if matching:
            return max(matching, key=_rank)
    return models[0] if models else None
