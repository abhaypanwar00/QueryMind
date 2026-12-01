import httpx
import pytest

from querymind.providers import PROVIDERS, KeyCheckError, list_models


def transport(status: int, body: object, seen: list[httpx.Request] | None = None) -> httpx.Client:
    def handle(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=body)

    return httpx.Client(transport=httpx.MockTransport(handle))


def test_gemini_lists_text_models_and_suggests_flash_lite() -> None:
    seen: list[httpx.Request] = []
    body = {
        "models": [
            {"name": "models/gemini-3.5-pro", "supportedGenerationMethods": ["generateContent"]},
            {
                "name": "models/gemini-3.5-flash-lite",
                "supportedGenerationMethods": ["generateContent"],
            },
            {"name": "models/text-embedding-9", "supportedGenerationMethods": ["embedContent"]},
            {
                "name": "models/gemini-3.5-flash-image",
                "supportedGenerationMethods": ["generateContent"],
            },
        ]
    }
    result = list_models("google_genai", "g-key", client=transport(200, body, seen))
    assert result.models == ["gemini-3.5-flash-lite", "gemini-3.5-pro"]
    assert result.suggested == "gemini-3.5-flash-lite"
    assert seen[0].headers["x-goog-api-key"] == "g-key"
    assert "g-key" not in str(seen[0].url)  # the key never goes into a URL


@pytest.mark.parametrize(
    ("provider", "ids", "models", "suggested", "auth"),
    [
        (
            "groq",
            ["whisper-large-v3", "openai/gpt-oss-120b", "llama-4-scout"],
            ["llama-4-scout", "openai/gpt-oss-120b"],
            "openai/gpt-oss-120b",
            ("authorization", "Bearer k"),
        ),
        (
            "openai",
            ["gpt-6-luna", "text-embedding-4", "gpt-6.1-sol", "dall-e-4", "whisper-2"],
            ["gpt-6-luna", "gpt-6.1-sol"],
            "gpt-6-luna",
            ("authorization", "Bearer k"),
        ),
        (
            "anthropic",
            ["claude-opus-5-5", "claude-haiku-5-5"],
            ["claude-haiku-5-5", "claude-opus-5-5"],
            "claude-haiku-5-5",
            ("x-api-key", "k"),
        ),
    ],
)
def test_other_providers_list_chat_models(
    provider: str, ids: list[str], models: list[str], suggested: str, auth: tuple[str, str]
) -> None:
    seen: list[httpx.Request] = []
    result = list_models(
        provider, "k", client=transport(200, {"data": [{"id": i} for i in ids]}, seen)
    )
    assert (result.models, result.suggested) == (models, suggested)
    assert seen[0].headers[auth[0]] == auth[1]


@pytest.mark.parametrize(
    ("status", "message"),
    [(401, "was not accepted"), (403, "was not accepted"), (429, "rate limit"), (500, "(500)")],
)
def test_problems_are_explained(status: int, message: str) -> None:
    with pytest.raises(KeyCheckError, match=message):
        list_models("openai", "bad-key", client=transport(status, {"error": "nope bad-key"}))


def test_network_failures_and_unknown_providers() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    client = httpx.Client(transport=httpx.MockTransport(fail))
    with pytest.raises(KeyCheckError, match="Could not reach OpenAI"):
        list_models("openai", "k", client=client)
    with pytest.raises(KeyCheckError, match="Unknown provider"):
        list_models("mistral", "k")


def test_catalog_says_where_to_get_keys() -> None:
    assert set(PROVIDERS) == {"google_genai", "groq", "openai", "anthropic"}
    assert all(p.key_url.startswith("https://") for p in PROVIDERS.values())
    assert PROVIDERS["google_genai"].free_tier and not PROVIDERS["openai"].free_tier


def test_google_reports_a_bad_key_as_400() -> None:
    body = {
        "error": {
            "code": 400,
            "message": "API key not valid. Please pass a valid API key.",
            "status": "INVALID_ARGUMENT",
            "details": [{"reason": "API_KEY_INVALID"}],
        }
    }
    with pytest.raises(KeyCheckError, match="was not accepted by Google Gemini"):
        list_models("google_genai", "made-up", client=transport(400, body))


def test_suggests_the_newest_model_when_older_ones_are_still_listed() -> None:
    # Google keeps listing models it no longer serves to new keys; alphabetically those come first.
    names = [
        "gemini-2.0-flash-lite",
        "gemini-2.5-flash-lite",
        "gemini-3.5-flash-lite-preview-09-2026",
        "gemini-3.5-flash-lite",
        "gemini-3.5-pro",
    ]
    body = {
        "models": [
            {"name": f"models/{n}", "supportedGenerationMethods": ["generateContent"]}
            for n in names
        ]
    }
    result = list_models("google_genai", "g-key", client=transport(200, body))
    assert result.suggested == "gemini-3.5-flash-lite"  # the newest, and stable before preview
    assert result.models[0] == "gemini-2.0-flash-lite"  # the menu still lists every model
