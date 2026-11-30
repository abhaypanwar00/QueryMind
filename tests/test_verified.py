from pathlib import Path

from fakes import HashEmbedding
from querymind.verified import VerifiedStore, anchors, render_examples


def store(tmp_path: Path) -> VerifiedStore:
    embed = HashEmbedding()
    return VerifiedStore(tmp_path / "verified.sqlite", embed=lambda texts: embed(texts))


def test_add_list_and_remove(tmp_path: Path, shop_db: Path) -> None:
    s = store(tmp_path)
    first = s.add(shop_db, "How many customers?", "SELECT COUNT(*) FROM customers", "fp")
    s.add(tmp_path / "other.sqlite", "Other?", "SELECT 1", "fp")
    assert [q.question for q in s.list(shop_db)] == ["How many customers?"]
    assert len(s.list()) == 2
    assert s.remove(first) and not s.remove(first)
    assert s.list(shop_db) == []


def test_same_question_is_reusable_after_normalisation(tmp_path: Path, shop_db: Path) -> None:
    s = store(tmp_path)
    s.add(shop_db, "How many customers live in Leeds?", "SELECT 1", "fp")
    [match] = s.find(shop_db, "how many customers live in leeds")
    assert match.reusable and match.similarity == 1.0


def test_different_numbers_or_names_are_never_reused(tmp_path: Path, shop_db: Path) -> None:
    s = store(tmp_path)
    s.add(shop_db, "Total sales in 2025 for Leeds", "SELECT 2025", "fp")
    for question in ("Total sales in 2024 for Leeds", "Total sales in 2025 for Bath"):
        matches = s.find(shop_db, question)
        assert matches and not matches[0].reusable  # similar: offered as an example only


def test_unrelated_questions_do_not_match(tmp_path: Path, shop_db: Path) -> None:
    s = store(tmp_path)
    s.add(shop_db, "Total sales in 2025", "SELECT 1", "fp")
    assert s.find(shop_db, "List customer email addresses") == []
    assert s.find(tmp_path / "other.sqlite", "Total sales in 2025") == []


def test_anchors_and_examples() -> None:
    assert anchors("How many orders in 2025 from 'Gift Card' buyers in Leeds?") == {
        "2025",
        "gift card",
        "gift",
        "card",
        "leeds",
    }
    s_text = render_examples([])
    assert s_text == ""


def test_remove_database_drops_only_that_databases_pairs(tmp_path: Path, shop_db: Path) -> None:
    s = store(tmp_path)
    someone = s.store.sign_in("google", "g-1", email=None, email_verified=False, name="Someone")
    s.add(shop_db, "How many customers?", "SELECT COUNT(*) FROM customers", "fp")
    s.add(shop_db, "Mine", "SELECT 1", "fp", user_id=someone["id"])
    s.add(tmp_path / "other.sqlite", "Other?", "SELECT 1", "fp")
    assert s.remove_database(shop_db) == 1
    assert [q.question for q in s.list()] == ["Other?"]
    assert len(s.list(user_id=someone["id"])) == 1  # other people's pairs are untouched
