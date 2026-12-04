import sqlite3
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import BaseMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel

from querymind.config import ConfigError, ModelSpec, load_settings
from querymind.llm import (
    BACKOFF_S,
    LLM,
    SQLiteCache,
    UserModels,
    build_chat_model,
    get_llm,
    is_daily_quota_error,
    rate_limiter,
    waiting_notice,
)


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


def test_llm_without_fallback_raises_primary_error(no_model_back_off: list[float]) -> None:
    llm = LLM(FailingChatModel(responses=["unused"]))
    with pytest.raises(RuntimeError, match="429"):
        llm.invoke("hi")
    assert no_model_back_off == list(BACKOFF_S)  # waited and retried before giving up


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
            "QUERYMIND_FALLBACK_MODEL": "google_genai:gemini-3.1-flash-lite",
            "QUERYMIND_CACHE_DIR": str(tmp_path),
        },
    )
    llm = get_llm(settings)
    assert isinstance(llm.fallback, ChatGoogleGenerativeAI)
    assert llm.fallback.model.endswith("gemini-3.1-flash-lite")
    assert isinstance(llm.primary.cache, SQLiteCache)
    assert llm.fallback.cache is llm.primary.cache
    assert (tmp_path / "llm_cache.sqlite").exists()
    assert get_llm(settings, use_fallback=False).fallback is None


def test_replies_on_a_persons_own_key_are_never_cached(tmp_path: Path) -> None:
    # Replies quote results from people's databases; a cache on disk would outlive deleting them.
    settings = load_settings(None, environ={"QUERYMIND_CACHE_DIR": str(tmp_path)})
    own = UserModels(settings).get(ModelSpec("openai", "gpt-test"), "sk-test-own-key")
    assert own.primary.cache is None
    assert not (tmp_path / "llm_cache.sqlite").exists()


def test_a_hosted_server_keeps_no_replies(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import querymind.llm
    from querymind.api import build_service

    asked: list[bool] = []
    real_get_llm = querymind.llm.get_llm

    def recording(settings: Any, use_fallback: bool = True, cache: bool = True) -> Any:
        asked.append(cache)
        return real_get_llm(settings, use_fallback, cache)

    monkeypatch.setattr(querymind.llm, "get_llm", recording)
    db = tmp_path / "shop.sqlite"
    sqlite3.connect(db).close()
    base = {
        "GOOGLE_API_KEY": "g",
        "QUERYMIND_DATA_DIR": str(tmp_path),
        "QUERYMIND_CACHE_DIR": "off",
    }
    build_service(load_settings(None, environ=base), [db]).store.close()
    hosted = base | {
        "QUERYMIND_AUTH": "on",
        "QUERYMIND_SESSION_SECRET": "s" * 40,
        "GOOGLE_CLIENT_ID": "id",
        "GOOGLE_CLIENT_SECRET": "secret",
    }
    build_service(load_settings(None, environ=hosted), [db]).store.close()
    assert asked == [True, False]  # self-hosting keeps its cache; a hosted server keeps none
    assert (
        get_llm(
            load_settings(None, environ=base | {"QUERYMIND_CACHE_DIR": str(tmp_path)}), cache=False
        ).primary.cache
        is None
    )


def test_the_client_libraries_never_retry_on_their_own(tmp_path: Path) -> None:
    """QueryMind waits for a busy model itself (and says so); a library's own retries would wait
    silently first. Gemini counts attempts, and 0 means its own default: one attempt is none."""
    from langchain_groq import ChatGroq

    environ = {"GOOGLE_API_KEY": "g", "GROQ_API_KEY": "q", "QUERYMIND_CACHE_DIR": str(tmp_path)}
    alone = get_llm(load_settings(None, environ=environ))
    assert alone.primary.max_retries == 1  # one attempt
    environ["QUERYMIND_FALLBACK_MODEL"] = "groq:some-model"
    paired = get_llm(load_settings(None, environ=environ))
    assert paired.primary.max_retries == 1
    assert isinstance(paired.fallback, ChatGroq) and paired.fallback.max_retries == 0
    settings = load_settings(None, environ={})
    user_gemini = UserModels(settings).get(ModelSpec("google_genai", "gemini-x"), "g-user")
    user_openai = UserModels(settings).get(ModelSpec("openai", "some-model"), "sk-user")
    assert user_gemini.primary.max_retries == 1 and user_openai.primary.max_retries == 0


class Answer(BaseModel):
    value: int


@pytest.mark.live
def test_live_primary_model_returns_structured_output() -> None:
    """Real API call; run with `pytest -m live` after adding a key to .env."""
    llm = get_llm(load_settings())
    result = llm.with_structured_output(Answer).invoke("What is 2 + 3? Reply with the number.")
    assert result.value == 5


class QuotaExhaustedModel(FakeListChatModel):
    """Counts calls and fails like an exhausted daily quota."""

    calls: int = 0

    def _call(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> str:
        self.calls += 1
        raise RuntimeError("429 RESOURCE_EXHAUSTED: quota exceeded")


def test_exhausted_primary_is_skipped_during_its_cooldown(monkeypatch: pytest.MonkeyPatch) -> None:
    import querymind.llm as llm_module

    now = [1000.0]
    monkeypatch.setattr(llm_module.time, "monotonic", lambda: now[0])
    primary = QuotaExhaustedModel(responses=["unused"])
    llm = LLM(primary, FakeListChatModel(responses=["backup"]))
    assert llm.invoke("a").content == "backup"
    assert llm.invoke("b").content == "backup"
    assert primary.calls == 1  # the second request went straight to the fallback

    now[0] += llm_module.PRIMARY_COOLDOWN_S + 1
    llm.invoke("c")
    assert primary.calls == 2  # tried again after the cooldown


def test_transient_errors_fall_back_without_cooldown() -> None:
    class Broken(FakeListChatModel):
        def _call(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> str:
            raise RuntimeError("connection reset by peer")

    llm = LLM(Broken(responses=["unused"]), FakeListChatModel(responses=["backup"]))
    assert llm.invoke("a").content == "backup"
    assert llm._skip_primary_until == 0.0


def test_without_fallback_quota_errors_are_raised() -> None:
    llm = LLM(QuotaExhaustedModel(responses=["unused"]))
    with pytest.raises(RuntimeError, match="RESOURCE_EXHAUSTED"):
        llm.invoke("a")  # without a fallback the error is raised as before


class BusyThenFine(FakeListChatModel):
    """Rate-limited for the first `busy` calls, then answers."""

    busy: int = 2
    calls: int = 0

    def _call(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> str:
        self.calls += 1
        if self.calls <= self.busy:
            raise RuntimeError("429 Too Many Requests: rate limit, retry in 4s")
        return "fine"


def test_a_rate_limited_model_is_waited_for_and_asked_again(no_model_back_off: list[float]) -> None:
    notices: list[float] = []
    model = BusyThenFine(responses=["unused"])
    with waiting_notice(notices.append):
        assert LLM(model).invoke("a").content == "fine"
    assert model.calls == 3
    assert no_model_back_off == notices == [2.0, 5.0]


def test_the_fallback_is_waited_for_too(no_model_back_off: list[float]) -> None:
    fallback = BusyThenFine(responses=["unused"], busy=1)
    llm = LLM(FailingChatModel(responses=["unused"]), fallback)
    assert llm.invoke("a").content == "fine"
    assert no_model_back_off == [2.0]  # the primary hands over at once; the fallback is waited for


def test_a_used_up_daily_quota_is_not_waited_for(no_model_back_off: list[float]) -> None:
    class DailyQuota(FakeListChatModel):
        def _call(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> str:
            raise RuntimeError(
                "429 RESOURCE_EXHAUSTED. Quota exceeded for metric: generate_content_free_tier_"
                "requests, quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier"
            )

    with pytest.raises(RuntimeError, match="PerDay"):
        LLM(DailyQuota(responses=["unused"])).invoke("a")
    assert no_model_back_off == []


@pytest.mark.parametrize(
    ("message", "daily"),
    [
        ("429 RESOURCE_EXHAUSTED quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier", True),
        ("429 Rate limit reached for model on tokens per day (TPD): Limit 100000", True),
        ("429 You exceeded your daily quota", True),
        ("429 Rate limit reached on requests per minute (RPM): Limit 30", False),
        ("429 RESOURCE_EXHAUSTED: GenerateRequestsPerMinutePerProjectPerModel", False),
    ],
)
def test_is_daily_quota_error(message: str, daily: bool) -> None:
    assert is_daily_quota_error(RuntimeError(message)) is daily


def test_user_keys_and_new_providers_build_the_right_clients() -> None:
    from langchain_anthropic import ChatAnthropic
    from langchain_openai import ChatOpenAI

    settings = load_settings(None, environ={})  # no server keys at all
    openai = build_chat_model(ModelSpec("openai", "some-model"), settings, api_key="sk-user")
    claude = build_chat_model(ModelSpec("anthropic", "some-claude"), settings, api_key="ak-user")
    gemini = build_chat_model(ModelSpec("google_genai", "gemini-x"), settings, api_key="g-user")
    assert isinstance(openai, ChatOpenAI) and openai.model_name == "some-model"
    assert isinstance(claude, ChatAnthropic) and claude.model == "some-claude"
    assert openai.openai_api_key.get_secret_value() == "sk-user"
    assert gemini.temperature == 0
    with pytest.raises(ConfigError, match="OPENAI_API_KEY"):
        build_chat_model(ModelSpec("openai", "some-model"), settings)  # no key anywhere


class FormModel:
    """A chat model stand-in whose structured calls give `replies[method]`: a value, or an error."""

    def __init__(self, replies: dict[str | None, Any]) -> None:
        self.replies = replies
        self.methods: list[str | None] = []

    def with_structured_output(self, schema: Any, method: str | None = None, **kwargs: Any) -> Any:
        from langchain_core.runnables import RunnableLambda

        self.methods.append(method)
        reply = self.replies[method]

        def call(value: Any) -> Any:
            if isinstance(reply, Exception):
                raise reply
            return reply

        return RunnableLambda(call)


SKIPPED_FORM = RuntimeError(
    "Error code: 400 - {'error': {'message': 'Tool choice is required, but model did not call a "
    "tool', 'type': 'invalid_request_error', 'code': 'tool_use_failed'}}"
)


def test_a_skipped_form_is_asked_again_as_json() -> None:
    for first in (SKIPPED_FORM, None):  # an error, or no structured reply at all
        model = FormModel({None: first, "json_schema": Answer(value=5)})
        assert LLM(model).with_structured_output(Answer).invoke("2 + 3?") == Answer(value=5)  # type: ignore[arg-type]
        assert model.methods == [None, "json_schema"]


def test_other_failures_are_not_asked_again() -> None:
    model = FormModel({None: RuntimeError("401 invalid api key")})
    with pytest.raises(RuntimeError, match="invalid api key"):
        LLM(model).with_structured_output(Answer).invoke("2 + 3?")  # type: ignore[arg-type]
    assert model.methods == [None]

    # An exhausted quota goes to the fallback model, as before.
    primary = FormModel({None: RuntimeError("429 RESOURCE_EXHAUSTED quota")})
    fallback = FormModel({None: Answer(value=5)})
    llm = LLM(primary, fallback)  # type: ignore[arg-type]
    assert llm.with_structured_output(Answer).invoke("2 + 3?") == Answer(value=5)
    assert primary.methods == [None]


def test_the_second_try_uses_the_other_structured_output_method() -> None:
    from querymind.llm import alternate_method

    gemini = ChatGoogleGenerativeAI(model="gemini-3.5-flash-lite", google_api_key="test")
    assert alternate_method(gemini) == "function_calling"  # Gemini's default is json_schema
    assert alternate_method(FormModel({})) == "json_schema"


def test_one_questions_calls_go_through_at_once_within_the_minute_limit() -> None:
    import time

    limiter = rate_limiter(10)  # 10 requests a minute
    start = time.monotonic()
    for _ in range(5):  # the calls one question makes
        assert limiter.acquire(blocking=False)
    assert time.monotonic() - start < 0.5  # no waiting, not even right after start-up
    for _ in range(5):
        assert limiter.acquire(blocking=False)
    assert not limiter.acquire(blocking=False)  # the 11th request in a minute has to wait
    assert rate_limiter(0.5).acquire(blocking=False)  # under one a minute: still one at a time


@pytest.mark.parametrize(
    "message",
    [
        "503 UNAVAILABLE. The model is overloaded. Please try again later.",
        "500 INTERNAL: An internal error has occurred",
        "Error code: 529 - overloaded_error",
        "ServiceUnavailableError: Service Unavailable",
    ],
)
def test_a_model_that_is_briefly_down_is_waited_for_too(
    message: str, no_model_back_off: list[float]
) -> None:
    class DownOnce(FakeListChatModel):
        calls: int = 0

        def _call(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> str:
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError(message)
            return "fine"

    assert LLM(DownOnce(responses=["unused"])).invoke("a").content == "fine"
    assert no_model_back_off == [2.0]


def test_other_failures_are_not_waited_for(no_model_back_off: list[float]) -> None:
    class Refused(FakeListChatModel):
        def _call(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> str:
            raise RuntimeError("400 INVALID_ARGUMENT: API key not valid")

    with pytest.raises(RuntimeError, match="INVALID_ARGUMENT"):
        LLM(Refused(responses=["unused"])).invoke("a")
    assert no_model_back_off == []
