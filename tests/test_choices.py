from querymind.choices import SavedChoice, applicable, check_choice, choice_lines
from querymind.docs import parse_docs

DOCS = parse_docs(
    {
        "glossary": [
            {"term": "gross revenue", "definition": "Before discounts."},
            {"term": "net revenue", "definition": "After discounts."},
            {
                "term": "revenue",
                "definition": "Either.",
                "options": ["gross revenue", "net revenue"],
            },
            {"term": "sign-ups", "definition": "New accounts."},
            {"term": "first-time buyers", "definition": "First orders."},
            {
                "term": "new customers",
                "definition": "Either.",
                "options": ["sign-ups", "first-time buyers"],
            },
        ]
    }
)
NET = SavedChoice("revenue", "net revenue", id=7)


def test_a_choice_is_checked_against_the_glossary() -> None:
    assert check_choice(DOCS, "Revenue", "NET revenue") == SavedChoice("revenue", "net revenue")
    assert check_choice(DOCS, "revenue", "profit") is None  # not one of its options
    assert check_choice(DOCS, "net revenue", "gross revenue") is None  # not ambiguous
    assert check_choice(DOCS, "turnover", "net revenue") is None  # not in the glossary


def test_a_saved_choice_answers_an_open_ambiguity() -> None:
    assert applicable(DOCS, "What was revenue in 2025?", [NET]) == [NET]
    assert choice_lines([NET]) == ['"revenue" means net revenue (a choice the user saved earlier)']


def test_the_question_and_the_chat_win_over_a_saved_choice() -> None:
    assert applicable(DOCS, "What was gross revenue in 2025?", [NET]) == []
    chosen = "What was revenue?\nClarifications from the user:\n- gross revenue"
    assert applicable(DOCS, chosen, [NET]) == []


def test_only_the_terms_the_question_uses_apply() -> None:
    signups = SavedChoice("new customers", "sign-ups")
    assert applicable(DOCS, "How many new customers and how much revenue?", [NET, signups]) == [
        NET,
        signups,
    ]
    assert applicable(DOCS, "How many orders?", [NET, signups]) == []


def test_stale_choices_are_ignored() -> None:
    gone = SavedChoice("revenue", "adjusted revenue")
    renamed = SavedChoice("turnover", "net revenue")
    assert applicable(DOCS, "What was revenue?", [gone, renamed]) == []
