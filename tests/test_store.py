import os
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from querymind.store import LOCAL_USER_ID, AppStore, DemoLimitReached

# CI also runs these tests against a real Postgres (the hosted setup) through this variable.
URLS = ["sqlite"] + (["postgres"] if os.environ.get("QUERYMIND_TEST_PG_URL") else [])


@pytest.fixture(params=URLS)
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[AppStore]:
    if request.param == "sqlite":
        store = AppStore(f"sqlite:///{tmp_path / 'app.sqlite'}")
    else:
        store = AppStore(os.environ["QUERYMIND_TEST_PG_URL"])
        store.reset_for_tests()
    yield store
    store.close()


def sign_in(
    store: AppStore, provider: str, subject: str, email: str, verified: bool = True
) -> dict:
    return store.sign_in(provider, subject, email=email, email_verified=verified, name=subject)


def test_local_user_exists(store: AppStore) -> None:
    user = store.get_user(LOCAL_USER_ID)
    assert user is not None and user["name"] == "Local user"


def test_sign_in_creates_then_finds_the_same_user(store: AppStore) -> None:
    first = sign_in(store, "google", "g-1", "ada@example.com")
    again = sign_in(store, "google", "g-1", "ada@example.com")
    assert first["id"] == again["id"] and first["email"] == "ada@example.com"


def test_same_verified_email_links_google_and_github(store: AppStore) -> None:
    google = sign_in(store, "google", "g-1", "ada@example.com")
    github = sign_in(store, "github", "gh-9", "ADA@example.com")
    assert github["id"] == google["id"]


def test_unverified_email_never_links_accounts(store: AppStore) -> None:
    google = sign_in(store, "google", "g-1", "ada@example.com")
    github = sign_in(store, "github", "gh-9", "ada@example.com", verified=False)
    assert github["id"] != google["id"]


def test_chats_belong_to_their_owner(store: AppStore) -> None:
    ada = sign_in(store, "google", "g-1", "ada@example.com")["id"]
    alan = sign_in(store, "google", "g-2", "alan@example.com")["id"]
    chat = {
        "id": "c1",
        "database": "retail",
        "title": "Revenue?",
        "turns": [{"question": "Revenue?"}],
    }
    store.save_chat(ada, chat)
    store.save_chat(ada, {**chat, "title": "Revenue in 2025?"})  # update, not duplicate

    assert [c["title"] for c in store.list_chats(ada)] == ["Revenue in 2025?"]
    assert store.get_chat(ada, "c1")["turns"] == [{"question": "Revenue?"}]
    assert store.list_chats(alan) == [] and store.get_chat(alan, "c1") is None
    with pytest.raises(PermissionError):
        store.save_chat(alan, chat)  # someone else's chat id
    assert not store.delete_chat(alan, "c1")
    assert store.delete_chat(ada, "c1") and store.list_chats(ada) == []


def test_chats_can_be_renamed_and_pinned_without_moving(store: AppStore) -> None:
    ada = sign_in(store, "google", "g-1", "ada@example.com")["id"]
    alan = sign_in(store, "google", "g-2", "alan@example.com")["id"]
    store.save_chat(ada, {"id": "c1", "database": "retail", "title": "Revenue?", "turns": []})
    [before] = store.list_chats(ada)
    assert before["pinned"] is False

    assert store.update_chat(ada, "c1", title="Revenue by channel", pinned=True)
    [after] = store.list_chats(ada)
    assert (after["title"], after["pinned"]) == ("Revenue by channel", True)
    assert after["updated_at"] == before["updated_at"]  # still where it was in the list
    assert store.update_chat(ada, "c1", pinned=False) and not store.list_chats(ada)[0]["pinned"]
    assert store.list_chats(ada)[0]["title"] == "Revenue by channel"  # left alone

    store.save_chat(ada, {"id": "c1", "database": "retail", "title": "Revenue by channel"})
    assert store.update_chat(ada, "c1", pinned=True)
    store.save_chat(ada, {"id": "c1", "database": "retail", "title": "Revenue by channel"})
    assert store.list_chats(ada)[0]["pinned"]  # saving new turns keeps the pin
    assert not store.update_chat(alan, "c1", title="Mine now")  # someone else's chat
    assert not store.update_chat(ada, "missing", pinned=True)


def test_an_older_app_database_gains_the_new_chat_columns(tmp_path: Path) -> None:
    from sqlalchemy import text

    url = f"sqlite:///{tmp_path / 'app.sqlite'}"
    old = AppStore(url)
    old.save_chat(LOCAL_USER_ID, {"id": "c1", "database": "retail", "title": "Kept?"})
    with old.engine.begin() as conn:  # as created before pins and shared links
        conn.execute(text("DROP INDEX ix_chats_share_token"))
        conn.execute(text("ALTER TABLE chats DROP COLUMN share_token"))
        conn.execute(text("ALTER TABLE chats DROP COLUMN pinned"))
    old.close()

    store = AppStore(url)
    assert [(c["title"], c["pinned"], c["shared"]) for c in store.list_chats(LOCAL_USER_ID)] == [
        ("Kept?", False, False)
    ]
    assert store.update_chat(LOCAL_USER_ID, "c1", pinned=True)
    assert store.share_chat(LOCAL_USER_ID, "c1")
    store.close()


def test_a_shared_chat_is_found_by_its_link_until_sharing_stops(store: AppStore) -> None:
    ada = sign_in(store, "google", "g-1", "ada@example.com")["id"]
    alan = sign_in(store, "google", "g-2", "alan@example.com")["id"]
    store.save_chat(ada, {"id": "c1", "database": "retail", "title": "Revenue", "turns": [1]})
    assert store.share_chat(alan, "c1") is None  # only the owner shares
    token = store.share_chat(ada, "c1")
    assert token and len(token) >= 32
    assert store.share_chat(ada, "c1") == token  # the same link again
    shared = store.shared_chat(token)
    assert shared is not None
    assert (shared["title"], shared["database"], shared["turns"]) == ("Revenue", "retail", [1])
    assert shared["owner_id"] == ada  # for the server to name the database; never sent out
    assert store.list_chats(ada)[0]["shared"] is True

    assert not store.unshare_chat(alan, "c1")
    assert store.unshare_chat(ada, "c1")
    assert store.shared_chat(token) is None
    assert store.list_chats(ada)[0]["shared"] is False
    again = store.share_chat(ada, "c1")
    assert again and again != token  # a new link
    assert store.delete_chat(ada, "c1")
    assert store.shared_chat(again) is None


def test_demo_allowance_per_user_and_overall(store: AppStore) -> None:
    ada = sign_in(store, "google", "g-1", "ada@example.com")["id"]
    alan = sign_in(store, "google", "g-2", "alan@example.com")["id"]
    today = date(2026, 11, 30)
    assert store.use_demo(ada, today, user_limit=2, global_limit=3) == 1
    assert store.use_demo(ada, today, user_limit=2, global_limit=3) == 0
    with pytest.raises(DemoLimitReached, match="your"):
        store.use_demo(ada, today, user_limit=2, global_limit=3)
    assert store.use_demo(alan, today, user_limit=2, global_limit=3) == 1
    with pytest.raises(DemoLimitReached, match="everyone"):
        store.use_demo(alan, today, user_limit=2, global_limit=3)
    assert store.demo_remaining(ada, date(2026, 12, 1), user_limit=2) == 2  # a new day


def test_delete_user_removes_everything(store: AppStore) -> None:
    ada = sign_in(store, "google", "g-1", "ada@example.com")["id"]
    store.save_chat(ada, {"id": "c1", "database": "retail", "title": "t", "turns": []})
    store.use_demo(ada, date(2026, 11, 30), user_limit=5, global_limit=50)
    store.delete_user(ada)
    assert store.get_user(ada) is None and store.list_chats(ada) == []
    fresh = sign_in(store, "google", "g-1", "ada@example.com")
    assert fresh["id"] != ada  # signing in again starts a new, empty account
    assert store.get_user(LOCAL_USER_ID) is not None
    with pytest.raises(ValueError):
        store.delete_user(LOCAL_USER_ID)


def test_feedback_is_kept_per_user(store: AppStore) -> None:
    ada = sign_in(store, "google", "g-1", "ada@example.com")["id"]
    store.add_feedback(
        ada, database="retail", question="q", clarifications=["x"], sql="SELECT 1", rating="down"
    )
    assert store.count_feedback(ada) == 1 and store.count_feedback(LOCAL_USER_ID) == 0


def test_files_from_before_the_app_database_are_imported_once(tmp_path: Path) -> None:
    import sqlite3
    from contextlib import closing

    legacy = tmp_path / "verified_queries.sqlite"
    with closing(sqlite3.connect(legacy)) as conn, conn:
        conn.execute(
            "CREATE TABLE verified_queries (id INTEGER PRIMARY KEY, db TEXT, question TEXT, "
            "sql TEXT, schema_fingerprint TEXT, embedding BLOB, created_at TEXT)"
        )
        conn.execute(
            "INSERT INTO verified_queries VALUES (1, '/data/retail.sqlite', 'Revenue?', "
            "'SELECT 1', 'fp', x'00000000', '2026-11-29T21:00:00+00:00')"
        )
    store = AppStore(f"sqlite:///{tmp_path / 'app.sqlite'}")
    try:
        assert store.import_legacy(tmp_path) == 1
        assert not legacy.exists() and (tmp_path / "verified_queries.sqlite.imported").exists()
        assert store.import_legacy(tmp_path) == 0  # nothing left to import

        from querymind.verified import VerifiedStore

        [query] = VerifiedStore(store).list()
        assert (query.question, query.sql, query.db) == (
            "Revenue?",
            "SELECT 1",
            "/data/retail.sqlite",
        )
    finally:
        store.close()


def uploaded(store: AppStore, user: str, db_id: str, size: int = 100) -> dict:
    return store.add_database(
        user,
        id=db_id,
        name="Sales",
        storage_key=f"{user}/{db_id}.sqlite",
        size_bytes=size,
        source="csv",
        tables=[{"table": "sales", "rows": 2, "columns": 3}],
    )


def test_uploaded_databases_belong_to_their_owner(store: AppStore) -> None:
    ada = sign_in(store, "google", "g-1", "ada@example.com")["id"]
    alan = sign_in(store, "google", "g-2", "alan@example.com")["id"]
    record = uploaded(store, ada, "db-1", size=300)
    assert record["name"] == "Sales" and record["docs"] is None
    assert record["tables"] == [{"table": "sales", "rows": 2, "columns": 3}]
    uploaded(store, ada, "db-2", size=200)
    assert [d["id"] for d in store.list_databases(ada)] == ["db-2", "db-1"]  # newest first
    assert store.database_usage(ada) == (2, 500)
    assert store.list_databases(alan) == [] and store.get_database(alan, "db-1") is None
    assert not store.update_database(alan, "db-1", name="Mine now")
    assert store.update_database(ada, "db-1", name="Sales 2025", docs='[database]\nx = "y"\n')
    changed = store.get_database(ada, "db-1")
    assert changed is not None and (changed["name"], changed["docs"]) == (
        "Sales 2025",
        '[database]\nx = "y"\n',
    )
    assert store.delete_database(alan, "db-1") is None
    removed = store.delete_database(ada, "db-1")
    assert removed is not None and removed["storage_key"] == f"{ada}/db-1.sqlite"
    assert store.database_usage(ada) == (1, 200)
    store.delete_user(ada)
    assert store.list_databases(ada) == []


def test_connections_belong_to_their_owner_and_count_as_databases(store: AppStore) -> None:
    ada = sign_in(store, "google", "g-1", "ada@example.com")["id"]
    alan = sign_in(store, "google", "g-2", "alan@example.com")["id"]
    details = {
        "dialect": "mysql",
        "host": "db.example.com",
        "port": 3306,
        "database": "shop",
        "username": "reader",
        "password": "encrypted-token",
        "options": {"schema": "", "ssl": "require", "tables": 4},
    }
    record = store.add_connection(ada, id="cn-1", name="Shop", **details)
    assert record["host"] == "db.example.com" and record["options"]["tables"] == 4
    assert store.list_connections(ada)[0]["id"] == "cn-1" and store.list_connections(alan) == []
    assert store.get_connection(alan, "cn-1") is None
    assert store.count_connections(ada) == 1
    assert not store.update_connection(alan, "cn-1", name="Mine")
    assert store.update_connection(ada, "cn-1", name="Shop DB", port=3307, docs="x = 1\n")
    changed = store.get_connection(ada, "cn-1")
    assert changed is not None and (changed["name"], changed["port"], changed["docs"]) == (
        "Shop DB",
        3307,
        "x = 1\n",
    )
    assert store.delete_connection(alan, "cn-1") is None
    assert store.delete_connection(ada, "cn-1")["id"] == "cn-1"
    store.add_connection(ada, id="cn-2", name="Again", **details)
    store.delete_user(ada)
    assert store.list_connections(ada) == []


def test_all_of_a_users_chats_can_be_deleted_at_once(store: AppStore) -> None:
    ada = sign_in(store, "google", "g-1", "ada@example.com")["id"]
    alan = sign_in(store, "google", "g-2", "alan@example.com")["id"]
    chat = {"database": "retail", "title": "Revenue?", "turns": []}
    store.save_chat(ada, {**chat, "id": "a1"})
    store.save_chat(ada, {**chat, "id": "a2"})
    store.save_chat(alan, {**chat, "id": "b1"})
    assert store.delete_all_chats(ada) == 2
    assert store.list_chats(ada) == [] and [c["id"] for c in store.list_chats(alan)] == ["b1"]


def test_an_account_says_how_it_signs_in_and_since_when(store: AppStore) -> None:
    ada = sign_in(store, "google", "g-1", "ada@example.com")["id"]
    sign_in(store, "github", "gh-9", "ada@example.com")  # the same verified email: linked
    details = store.account_details(ada)
    assert details["sign_in_with"] == ["github", "google"]
    assert details["created_at"].tzinfo is not None


def test_an_account_keeps_a_bounded_number_of_chats(
    store: AppStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    import querymind.store

    monkeypatch.setattr(querymind.store, "MAX_CHATS", 2)
    for chat_id in ("a", "b"):
        store.save_chat(LOCAL_USER_ID, {"id": chat_id, "database": "shop", "turns": []})
    with pytest.raises(ValueError, match="at most 2 chats"):
        store.save_chat(LOCAL_USER_ID, {"id": "c", "database": "shop", "turns": []})
    store.save_chat(LOCAL_USER_ID, {"id": "a", "database": "shop", "title": "Kept"})  # updates
    assert {c["id"]: c["title"] for c in store.list_chats(LOCAL_USER_ID)}["a"] == "Kept"


def test_saved_choices_belong_to_their_owner_and_database(store: AppStore) -> None:
    ada = sign_in(store, "google", "g-1", "ada@example.com")["id"]
    bob = sign_in(store, "github", "h-2", "bob@example.com")["id"]
    first = store.save_choice(ada, "retail", "revenue", "net revenue", limit=10)
    assert first is not None
    store.save_choice(ada, "db-2", "revenue", "gross revenue", limit=10)
    store.save_choice(bob, "retail", "revenue", "gross revenue", limit=10)
    assert [(c["term"], c["choice"]) for c in store.list_choices(ada, "retail")] == [
        ("revenue", "net revenue")
    ]
    assert len(store.list_choices(ada)) == 2
    # Saving the same term again replaces the choice and keeps its id.
    assert store.save_choice(ada, "retail", "Revenue", "gross revenue", limit=10) == first
    assert store.list_choices(ada, "retail")[0]["choice"] == "gross revenue"
    assert not store.forget_choice(bob, first)  # someone else's
    assert store.forget_choice(ada, first) and store.list_choices(ada, "retail") == []
    assert store.forget_choices_about(ada, "db-2") == 1 and store.list_choices(ada) == []
    assert len(store.list_choices(bob)) == 1


def test_saved_choices_are_capped_and_go_with_the_account(store: AppStore) -> None:
    ada = sign_in(store, "google", "g-1", "ada@example.com")["id"]
    assert store.save_choice(ada, "retail", "revenue", "net revenue", limit=1) is not None
    assert store.save_choice(ada, "retail", "new customers", "sign-ups", limit=1) is None
    assert store.save_choice(ada, "retail", "revenue", "gross revenue", limit=1) is not None
    store.delete_user(ada)
    assert store.list_choices(ada) == []
