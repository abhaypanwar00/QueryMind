import pytest

from querymind.config import ConfigError, ModelSpec, load_settings
from querymind.models import DEFAULT_MEMORY, MAX_MEMORY, recommend_memory


@pytest.mark.parametrize(
    ("model", "plan", "turns", "reason"),
    [
        ("google_genai:gemini-3.5-flash-lite", "free", 6, "Gemini"),
        ("google_genai:gemini-3.5-flash-lite", "paid", 12, "paid"),
        ("groq:openai/gpt-oss-120b", "free", 2, "8,000 tokens per minute"),
        ("groq:openai/gpt-oss-120b", "paid", 10, "paid"),
    ],
)
def test_recommendation_depends_on_model_and_plan(
    model: str, plan: str, turns: int, reason: str
) -> None:
    recommendation = recommend_memory(ModelSpec.parse(model), plan)
    assert recommendation.turns == turns
    assert reason in recommendation.reason
    assert 0 < recommendation.turns <= MAX_MEMORY


def test_unknown_models_get_a_moderate_default() -> None:
    assert recommend_memory(None, "free").turns == DEFAULT_MEMORY


def test_plan_setting_is_read_and_checked() -> None:
    assert load_settings(None, environ={}).plan == "free"
    assert load_settings(None, environ={"QUERYMIND_API_PLAN": "Paid"}).plan == "paid"
    with pytest.raises(ConfigError, match="QUERYMIND_API_PLAN"):
        load_settings(None, environ={"QUERYMIND_API_PLAN": "gold"})


def test_paid_only_providers_have_advice_too() -> None:
    from querymind.models import recommend_for_provider

    assert recommend_for_provider("openai", "paid").turns == 12
    assert recommend_for_provider("anthropic", "free").turns == 12  # no free tier to plan for
    assert recommend_for_provider("groq", "free").turns == 2
    assert recommend_for_provider("mistral", "free").turns == DEFAULT_MEMORY
