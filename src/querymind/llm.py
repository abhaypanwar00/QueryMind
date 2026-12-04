"""Chat model construction: provider selection, response caching, rate limiting and fallback."""

from __future__ import annotations

import hashlib
import re
import sqlite3
import threading
import time
import warnings
from collections import OrderedDict
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from langchain_core.caches import RETURN_VAL_TYPE, BaseCache
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.load import dumps, loads
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, Generation
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_core.runnables import Runnable, RunnableLambda

from querymind.config import ConfigError, ModelSpec, Settings

# Gemini 3.x models ignore `temperature` and warn on every request. Repeatable answers come
# from the response cache instead, so the warning is not actionable for users.
warnings.filterwarnings(
    "ignore", message=r"Model .* uses fixed sampling defaults", category=UserWarning
)

# Only these classes may be rebuilt from the cache file, so a tampered cache
# can't load arbitrary objects.
_CACHE_ALLOWED = [Generation, ChatGeneration, ChatGenerationChunk, AIMessage, AIMessageChunk]


class SQLiteCache(BaseCache):
    """Persistent LLM response cache keyed by (prompt, model configuration).

    Identical requests are answered from disk instead of spending free-tier quota.
    """

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path
        with self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS llm_cache ("
                " prompt_hash TEXT NOT NULL, llm_hash TEXT NOT NULL, value TEXT NOT NULL,"
                " PRIMARY KEY (prompt_hash, llm_hash))"
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """A short-lived connection per operation: thread-safe and never left open."""
        conn = sqlite3.connect(self._path, timeout=10)
        try:
            with conn:  # commits on success, rolls back on error
                yield conn
        finally:
            conn.close()

    @staticmethod
    def _keys(prompt: str, llm_string: str) -> tuple[str, str]:
        return (
            hashlib.sha256(prompt.encode()).hexdigest(),
            hashlib.sha256(llm_string.encode()).hexdigest(),
        )

    def lookup(self, prompt: str, llm_string: str) -> RETURN_VAL_TYPE | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM llm_cache WHERE prompt_hash = ? AND llm_hash = ?",
                self._keys(prompt, llm_string),
            ).fetchone()
        if row is None:
            return None
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="The function `loads` is in beta")
            return loads(row[0], allowed_objects=_CACHE_ALLOWED)

    def update(self, prompt: str, llm_string: str, return_val: RETURN_VAL_TYPE) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO llm_cache VALUES (?, ?, ?)",
                (*self._keys(prompt, llm_string), dumps(list(return_val))),
            )

    def clear(self, **kwargs: Any) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM llm_cache")


def build_chat_model(
    spec: ModelSpec,
    settings: Settings,
    cache: BaseCache | None = None,
    rate_limiter: InMemoryRateLimiter | None = None,
    retries: int = 0,
    api_key: str | None = None,
) -> BaseChatModel:
    """Create a chat model for `spec`, retrying a failed request `retries` times itself (none by
    default: `LLM` waits for a busy model and says so, where a library would wait silently).

    The key is `api_key` (a user's own key) or else the server's key from settings. Gemini and
    Groq run at temperature 0; OpenAI and Anthropic keep their default, because some of their newer
    models reject a fixed temperature. The response cache makes repeated questions repeatable.
    """
    api_key = api_key or settings.api_key_for(spec.provider)
    common: dict[str, Any] = {
        "model": spec.name,
        "api_key": api_key,
        "cache": cache,
        "rate_limiter": rate_limiter,
    }
    if spec.provider == "google_genai":
        from langchain_google_genai import ChatGoogleGenerativeAI

        # Gemini counts attempts, not retries, and reads 0 as "Google's default" (several).
        return ChatGoogleGenerativeAI(
            **common, temperature=0, retries=retries + 1, request_timeout=60
        )
    if spec.provider == "groq":
        from langchain_groq import ChatGroq

        return ChatGroq(**common, temperature=0, max_retries=retries, timeout=60)
    if spec.provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(**common, max_retries=retries, timeout=60)
    if spec.provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            **common, max_retries=retries, default_request_timeout=60, max_tokens=4096
        )
    raise ConfigError(f"Unsupported provider {spec.provider!r}.")


def rate_limiter(requests_per_minute: float) -> InMemoryRateLimiter:
    """A limiter allowing `requests_per_minute` on average. Its bucket holds a minute's worth of
    requests and starts full, so the few calls one question makes go out back to back (a bucket of
    one would space every call a full interval apart, 6 s at 10 a minute) while the per-minute limit
    still holds."""
    size = max(1.0, float(int(requests_per_minute)))
    limiter = InMemoryRateLimiter(
        requests_per_second=requests_per_minute / 60,
        check_every_n_seconds=0.1,
        max_bucket_size=size,
    )
    limiter.available_tokens = size  # LangChain starts the bucket empty
    return limiter


PRIMARY_COOLDOWN_S = 300.0  # how long to skip a primary model that ran out of quota
# Waits before asking a rate-limited or briefly unavailable model again: a per-minute limit or an
# overloaded server clears within seconds, so a question waits about 17 s at most, not failing.
BACKOFF_S = (2.0, 5.0, 10.0)
_DAILY = re.compile(r"per ?day|\bdaily\b|\bTPD\b|\bRPD\b", re.I)
# Server errors that pass: 500, 502, 503, 504 and 529 (overloaded), as providers report them.
_TEMPORARY = re.compile(
    r"\b(50[0234]|529)\b|UNAVAILABLE|INTERNAL|ServiceUnavailable|InternalServerError|overloaded"
    r"|Bad Gateway|Gateway Timeout",
    re.I,
)

# Told how long the model will be waited for, so a progress display can say why it is slow. A
# context variable reaches every model call of a run without passing the callback through each step.
_ON_WAIT: ContextVar[Callable[[float], None] | None] = ContextVar("querymind_on_wait", default=None)


@contextmanager
def waiting_notice(notify: Callable[[float], None] | None) -> Iterator[None]:
    """Within the block, `notify(seconds)` is called before each wait for a rate-limited model."""
    token = _ON_WAIT.set(notify)
    try:
        yield
    finally:
        _ON_WAIT.reset(token)


def _wait(seconds: float) -> None:
    time.sleep(seconds)


def is_rate_limit_error(exc: BaseException) -> bool:
    """True for quota and rate-limit errors (HTTP 429), as raised by any provider."""
    text = f"{type(exc).__name__} {exc}"
    return any(marker in text for marker in ("RateLimit", "429", "RESOURCE_EXHAUSTED"))


def is_daily_quota_error(exc: BaseException) -> bool:
    """True when a per-day quota is used up: waiting seconds or minutes will not help."""
    return is_rate_limit_error(exc) and bool(_DAILY.search(f"{type(exc).__name__} {exc}"))


def is_temporary_error(exc: BaseException) -> bool:
    """True for a server error that usually passes in seconds (overloaded, unavailable)."""
    return bool(_TEMPORARY.search(f"{type(exc).__name__} {exc}"))


def _worth_waiting_for(exc: BaseException) -> bool:
    if is_daily_quota_error(exc):
        return False
    return is_rate_limit_error(exc) or is_temporary_error(exc)


def _with_back_off(runnable: Runnable, value: Any) -> Any:
    """`runnable.invoke(value)`, asked again after each of `BACKOFF_S` while it is rate-limited
    or briefly unavailable."""
    for wait in (*BACKOFF_S, None):
        try:
            return runnable.invoke(value)
        except Exception as exc:
            if wait is None or not _worth_waiting_for(exc):
                raise
            if (notify := _ON_WAIT.get()) is not None:
                notify(wait)
            _wait(wait)
    raise AssertionError("unreachable")  # the last attempt returns or raises


def is_model_missing_error(exc: BaseException) -> bool:
    """True when the provider does not know the model, or no longer offers it to this key (HTTP
    404), as Google, OpenAI and Anthropic report it."""
    text = f"{type(exc).__name__} {exc}"
    return any(marker in text for marker in ("NotFound", "NOT_FOUND", "model_not_found", "404"))


# Signs that a model answered but did not fill in the structured form (no tool call, JSON that does
# not match the schema), as Groq, OpenAI-compatible APIs and LangChain's parsers report it.
FORM_FAILURES = (
    "tool_use_failed",
    "did not call a tool",
    "json_validate_failed",
    "OutputParserException",
    "ValidationError",
    "Failed to parse",
)


def is_form_failure(exc: BaseException) -> bool:
    """True when the model replied but not in the structured form asked for."""
    text = f"{type(exc).__name__} {exc}"
    return not is_rate_limit_error(exc) and any(marker in text for marker in FORM_FAILURES)


def alternate_method(model: Any) -> str:
    """The structured-output method to try second: JSON schema, or tool calling for models whose
    default already is JSON schema (Gemini)."""
    return (
        "function_calling"
        if type(model).__module__.startswith("langchain_google_genai")
        else "json_schema"
    )


def _structured(model: Any, schema: Any) -> Runnable:
    """`model` asked to reply in `schema`. A reply that skips the form (no tool call, invalid or
    missing JSON) is asked for once more with the other method; any other error is raised as is."""
    first = model.with_structured_output(schema)

    def call(value: Any) -> Any:
        try:
            reply = first.invoke(value)
            if reply is not None:
                return reply
        except Exception as exc:
            if not is_form_failure(exc):
                raise
        try:
            second = model.with_structured_output(schema, method=alternate_method(model))
        except (NotImplementedError, ValueError, TypeError):  # the model offers no other method
            return first.invoke(value)
        return second.invoke(value)

    return RunnableLambda(call)


class LLM:
    """The primary chat model plus an optional fallback used when the primary fails.

    When the primary reports an exhausted quota, it is skipped for PRIMARY_COOLDOWN_S so each
    request goes straight to the fallback instead of failing against the primary first. The last
    model in line (the fallback, else the primary) is waited for when it is rate-limited.
    """

    def __init__(self, primary: BaseChatModel, fallback: BaseChatModel | None = None) -> None:
        self.primary = primary
        self.fallback = fallback
        self._skip_primary_until = 0.0

    def _run(self, primary: Runnable, fallback: Runnable | None, value: Any) -> Any:
        if fallback is None:
            return _with_back_off(primary, value)
        if time.monotonic() < self._skip_primary_until:
            return _with_back_off(fallback, value)
        try:
            return primary.invoke(value)
        except Exception as exc:
            if is_rate_limit_error(exc):
                self._skip_primary_until = time.monotonic() + PRIMARY_COOLDOWN_S
            return _with_back_off(fallback, value)

    def invoke(self, messages: LanguageModelInput) -> AIMessage:
        return self._run(self.primary, self.fallback, messages)

    def with_structured_output(self, schema: Any) -> Runnable:
        """Return a runnable that parses responses into `schema` (a Pydantic model or dict). A
        reply that skips the form is asked for again in another format (see `_structured`)."""
        primary = _structured(self.primary, schema)
        fallback = _structured(self.fallback, schema) if self.fallback else None
        return RunnableLambda(lambda value: self._run(primary, fallback, value))


def get_llm(settings: Settings, use_fallback: bool = True, cache: bool = True) -> LLM:
    """Build the configured LLM with caching and per-provider rate limiting.

    `use_fallback=False` leaves the fallback model out, so every answer comes from the primary
    model (evaluation needs this: a mid-run switch would mix two models in one result).
    `cache=False` keeps no replies on disk (a hosted server: replies quote people's data, and a
    cache would outlive deleting it).
    """
    use_cache = cache and settings.cache_dir is not None
    replies = SQLiteCache(settings.cache_dir / "llm_cache.sqlite") if use_cache else None
    limiters: dict[str, InMemoryRateLimiter] = {}

    def limiter_for(provider: str) -> InMemoryRateLimiter:
        if provider not in limiters:
            limiters[provider] = rate_limiter(settings.requests_per_minute)
        return limiters[provider]

    fallback_spec = settings.fallback_model if use_fallback else None
    specs: Sequence[ModelSpec | None] = (settings.primary_model, fallback_spec)
    # No client retries its own requests: a failing primary hands over to the fallback at once,
    # and the last model in line is waited for by `LLM`, which says so in the progress steps.
    primary, fallback = (
        build_chat_model(spec, settings, replies, limiter_for(spec.provider)) if spec else None
        for spec in specs
    )
    assert primary is not None
    return LLM(primary, fallback)


class UserModels:
    """Models built from people's own keys, reused across their requests.

    Each key and model pair gets one client with its own rate limiter. Entries are found by a hash
    of the key, not the key itself; the key only lives inside the client, in memory, and the oldest
    entries are dropped beyond `size`. Replies are never cached: they quote people's own data.
    """

    def __init__(self, settings: Settings, size: int = 128) -> None:
        self.settings = settings
        self.size = size
        self._models: OrderedDict[str, LLM] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, spec: ModelSpec, key: str) -> LLM:
        fingerprint = hashlib.sha256(f"{spec}\0{key}".encode()).hexdigest()
        with self._lock:
            if fingerprint in self._models:
                self._models.move_to_end(fingerprint)
                return self._models[fingerprint]
        limiter = rate_limiter(self.settings.requests_per_minute)
        model = LLM(build_chat_model(spec, self.settings, None, limiter, api_key=key))
        with self._lock:
            self._models[fingerprint] = model
            while len(self._models) > self.size:
                self._models.popitem(last=False)
        return model
