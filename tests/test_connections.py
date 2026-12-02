import socket
import ssl
from pathlib import Path
from typing import Any, ClassVar

import pytest

from querymind.config import load_settings
from querymind.connections import ConnectedDatabases, connection_key, info_from
from querymind.credentials import load_credentials
from querymind.databases import DatabaseLimitError
from querymind.netguard import BlockedAddressError
from querymind.store import AppStore


class FakeLive:
    """Stands in for LiveDatabase: records how it was built and what it was asked."""

    built: ClassVar[list["FakeLive"]] = []

    def __init__(self, info: Any, *, key: str, label: str, docs_path: Path, before_connect: Any):
        self.info, self.key, self.label, self.docs_path = info, key, label, docs_path
        self.before_connect = before_connect
        self.disposed = self.refreshed = False
        FakeLive.built.append(self)

    def check(self) -> dict[str, Any]:
        return {"version": "8.4.0", "tables": 3, "warnings": []}

    def dispose(self) -> None:
        self.disposed = True

    def refresh(self) -> None:
        self.refreshed = True


def make(tmp_path: Path, *, public: bool = True, **env: str) -> ConnectedDatabases:
    FakeLive.built = []
    settings = load_settings(None, environ={"QUERYMIND_DATA_DIR": str(tmp_path), **env})
    store = AppStore(f"sqlite:///{tmp_path / 'app.sqlite'}")
    address = "93.184.216.34" if public else "10.0.0.5"
    return ConnectedDatabases(
        store,
        settings,
        tmp_path / "connections",
        factory=FakeLive,
        resolve=lambda host, port: [address],
    )


INFO = info_from("mysql", " db.example.com ", None, "shop", "reader", "pw-123")


def test_connections_are_checked_saved_encrypted_and_reused(tmp_path: Path) -> None:
    connected = make(tmp_path)
    assert (INFO.host, INFO.port, INFO.schema) == ("db.example.com", 3306, "")
    record, report = connected.create("local", "", INFO)
    assert report["tables"] == 3 and FakeLive.built[0].disposed  # the probe is closed
    assert record["name"] == "shop" and record["options"] == {
        "schema": "",
        "ssl": "require",
        "tables": 3,
    }
    assert "pw-123" not in record["password"]
    assert load_credentials(connected.settings).decrypt(record["password"]) == "pw-123"

    live = connected.database("local", record["id"])
    assert live is connected.database("local", record["id"])  # one per connection
    assert live.key == connection_key(record["id"]) and live.info.password == "pw-123"
    assert live.before_connect() == {"host": "93.184.216.34"}  # pinned to the checked address
    assert connected.database("someone-else", record["id"]) is None

    assert connected.set_docs("local", record["id"], '[database]\ndescription = "Shop"\n')
    assert live.docs_path.read_text().startswith("[database]")
    assert connected.refresh("local", record["id"]) and live.refreshed
    assert connected.rename("local", record["id"], " Shop  DB ")
    assert connected.get("local", record["id"])["name"] == "Shop DB"

    removed = connected.delete("local", record["id"])
    assert removed is not None and removed.key == live.key and live.disposed
    assert not live.docs_path.exists() and connected.list("local") == []


def test_updates_can_keep_the_saved_password(tmp_path: Path) -> None:
    connected = make(tmp_path)
    record, _ = connected.create("local", "Shop", INFO)
    old = connected.database("local", record["id"])
    moved = info_from("mysql", "db2.example.com", 3307, "shop", "reader", "")
    updated, _ = connected.update("local", record["id"], moved, keep_password=True)
    assert updated["host"] == "db2.example.com" and old.disposed
    assert connected.database("local", record["id"]).info.password == "pw-123"
    assert connected.update("other", record["id"], moved, keep_password=True) is None


def test_postgres_connections_pin_the_address_and_default_to_public(tmp_path: Path) -> None:
    connected = make(tmp_path)
    info = info_from("postgres", "pg.example.com", None, "shop", "reader", "pw")
    assert (info.port, info.schema) == (5432, "public")
    record, _ = connected.create("local", "PG", info)
    assert connected.database("local", record["id"]).before_connect() == {
        "hostaddr": "93.184.216.34"
    }


def test_verified_mysql_tls_still_connects_to_the_checked_address(tmp_path: Path) -> None:
    # Handing the driver the host name would make it look the name up again, and a rebinding DNS
    # server could then answer with a private address the check never saw.
    connected = make(tmp_path)
    info = info_from("mysql", "db.example.com", None, "shop", "reader", "pw", ssl="verify")
    record, _ = connected.create("local", "TLS", info)
    assert connected.database("local", record["id"]).before_connect() == {"host": "93.184.216.34"}


def test_verified_mysql_tls_checks_the_certificate_against_the_host_name() -> None:
    info = info_from("mysql", "db.example.com", None, "shop", "reader", "pw", ssl="verify")
    context = info.connect_args(5)["ssl"]
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    # PyMySQL passes the address it connected to; the certificate is checked against the name.
    with socket.socket() as raw:
        wrapped = context.wrap_socket(
            raw, server_hostname="93.184.216.34", do_handshake_on_connect=False
        )
        assert wrapped.server_hostname == "db.example.com"


def test_private_addresses_are_refused_when_hosted(tmp_path: Path) -> None:
    hosted = make(tmp_path, public=False, QUERYMIND_ALLOW_PRIVATE_DATABASES="off")
    with pytest.raises(BlockedAddressError):
        hosted.create("local", "", INFO)
    assert hosted.list("local") == []
    self_hosted = make(tmp_path / "own", public=False)
    assert self_hosted.create("local", "", INFO)[0]["host"] == "db.example.com"


def test_connections_share_the_database_limit_with_uploads(tmp_path: Path) -> None:
    connected = make(tmp_path, QUERYMIND_MAX_DATABASES="1")
    connected.create("local", "", INFO)
    with pytest.raises(DatabaseLimitError, match="at most 1"):
        connected.create("local", "", INFO)


@pytest.mark.parametrize(
    ("engine", "port", "ssl"),
    [("oracle", None, "require"), ("mysql", 70000, "require"), ("mysql", None, "maybe")],
)
def test_impossible_details_are_refused(engine: str, port: int | None, ssl: str) -> None:
    with pytest.raises(ValueError):
        info_from(engine, "h", port, "d", "u", "p", ssl=ssl)


def test_an_unreachable_server_is_reported_as_unavailable_not_as_a_sql_error(
    tmp_path: Path,
) -> None:
    from querymind.engines import DatabaseUnavailableError
    from querymind.live import LiveDatabase
    from querymind.sandbox import SQLExecutionError

    closed = info_from("mysql", "127.0.0.1", 9, "shop", "reader", "pw", ssl="disable")
    database = LiveDatabase(closed, key="k", label="Shop", docs_path=tmp_path / "n.toml")
    try:
        with pytest.raises(
            DatabaseUnavailableError, match=r"Can't reach the MySQL database 'Shop'"
        ):
            database.load_schema()
        with pytest.raises(DatabaseUnavailableError, match=r"127\.0\.0\.1:9") as raised:
            database.execute("SELECT 1")
        assert "at 127.0.0.1:9 (connection refused)." in str(raised.value)  # no driver details
        assert "pymysql" not in str(raised.value) and "Errno" not in str(raised.value)
        assert not issubclass(DatabaseUnavailableError, SQLExecutionError)  # never retried
        with pytest.raises(SQLExecutionError):  # checking a connection reports it as before
            database.check()
    finally:
        database.dispose()
