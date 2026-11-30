import socket

import pytest

from querymind.netguard import BlockedAddressError, check_host


def resolver(*addresses: str):
    def resolve(host: str, port: int) -> list[str]:
        if not addresses:
            raise socket.gaierror("not found")
        return list(addresses)

    return resolve


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.1.2.3",
        "172.16.0.9",
        "192.168.1.20",
        "169.254.169.254",  # cloud metadata
        "100.64.0.1",  # carrier-grade NAT
        "0.0.0.0",
        "224.0.0.1",
        "::1",
        "fd00::1",
        "fe80::1",
        "::ffff:127.0.0.1",  # IPv4 loopback written as IPv6
    ],
)
def test_private_and_reserved_addresses_are_refused_when_hosted(address: str) -> None:
    with pytest.raises(BlockedAddressError, match="private or reserved"):
        check_host("db.example.com", 5432, allow_private=False, resolve=resolver(address))
    assert check_host("db.example.com", 5432, allow_private=True, resolve=resolver(address))


def test_public_addresses_are_allowed_and_the_checked_one_is_returned() -> None:
    found = check_host(
        "db.example.com", 3306, allow_private=False, resolve=resolver("1.1.1.1", "8.8.8.8")
    )
    assert found == "1.1.1.1"  # the first checked address


def test_one_private_answer_among_public_ones_is_refused() -> None:
    with pytest.raises(BlockedAddressError):
        check_host(
            "db.example.com", 3306, allow_private=False, resolve=resolver("8.8.8.8", "10.0.0.5")
        )


@pytest.mark.parametrize("host", ["", "a b", "user@host", "host/path", "x" * 300])
def test_malformed_hosts_are_refused(host: str) -> None:
    with pytest.raises(BlockedAddressError):
        check_host(host, 3306, allow_private=True, resolve=resolver("8.8.8.8"))


def test_unknown_hosts_are_reported() -> None:
    with pytest.raises(BlockedAddressError, match="could not be found"):
        check_host("nowhere.invalid", 3306, allow_private=True, resolve=resolver())
