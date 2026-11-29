from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import BaseMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel

from querymind.config import ConfigError, load_settings
from querymind.llm import LLM, SQLiteCache, build_chat_model, get_llm


class FailingChatModel(FakeListChatModel):
    """A fake model that always raises, to simulate a rate-limit or outage."""

    def _call(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> str:
        raise RuntimeError("429 quota exceeded")


def test_sqlite_cache_answers_repeat_prompts_without_calling_the_model(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "cache.sqlite")
    model = FakeListChatModel(responses=["first", "second"], cache=cache)

    assert model.invoke("same question").content == "first"
    assert model.invoke("same question").content == "first"  # served from cache
    assert model.invoke("different question").content == "second"


def test_sqlite_cache_persists_across_instances(tmp_path: Path) -> None:
    path = tmp_path / "cache.sqlite"
    FakeListChatModel(responses=["stored", "other"], cache=SQLiteCache(path)).invoke("q")

    fresh = FakeListChatModel(responses=["stored", "other"], cache=SQLiteCache(path))
    assert fresh.invoke("q").content == "stored"
    assert fresh.i == 0  # the model itself was never called


def test_sqlite_cache_clear(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "cache.sqlite")
    FakeListChatModel(responses=["a"], cache=cache).invoke("q")
    cache.clear()
    assert FakeListChatModel(responses=["b"], cache=cache).invoke("q").content == "b"


def test_llm_uses_fallback_when_primary_fails() -> None:
    llm = LLM(FailingChatModel(responses=["unused"]), FakeListChatModel(responses=["backup"]))
    assert llm.invoke("hi").content == "backup"


def test_llm_without_fallback_raises_primary_error() -> None:
    llm = LLM(FailingChatModel(responses=["unused"]))
    with pytest.raises(RuntimeError, match="429"):
        llm.invoke("hi")


def test_build_chat_model_configures_gemini() -> None:
    settings = load_settings(None, environ={"GOOGLE_API_KEY": "test-key"})
    model = build_chat_model(settings.primary_model, settings)
    assert isinstance(model, ChatGoogleGenerativeAI)
    assert model.model.endswith(settings.primary_model.name)
    assert model.temperature == 0


def test_build_chat_model_requires_key() -> None:
    settings = load_settings(None, environ={})
    with pytest.raises(ConfigError, match="GOOGLE_API_KEY"):
        build_chat_model(settings.primary_model, settings)


def test_get_llm_wires_fallback_and_cache(tmp_path: Path) -> None:
    settings = load_settings(
        None,
        environ={
            "GOOGLE_API_KEY": "g",
            "GROQ_API_KEY": "q",
            "QUERYMIND_FALLBACK_MODEL": "groq:openai/gpt-oss-120b",
            "QUERYMIND_CACHE_DIR": str(tmp_path),
        },
    )
    llm = get_llm(settings)
    assert llm.fallback is not None
    assert isinstance(llm.primary.cache, SQLiteCache)
    assert (tmp_path / "llm_cache.sqlite").exists()


class Answer(BaseModel):
    value: int


@pytest.mark.live
def test_live_primary_model_returns_structured_output() -> None:
    """Real API call; run with `pytest -m live` after adding a key to .env."""
    llm = get_llm(load_settings())
    result = llm.with_structured_output(Answer).invoke("What is 2 + 3? Reply with the number.")
    assert result.value == 5
