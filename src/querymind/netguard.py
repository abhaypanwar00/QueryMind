"""Keep live database connections away from places a hosted server must not reach.

When QueryMind is hosted for other people, a "database host" typed into a form could point at the
server's own private network: its cloud metadata service (169.254.169.254), an internal admin
panel, or another tenant's database. So the host is resolved first and every address it resolves
to must be public. The connection is then made to an address that was checked, so a DNS answer
that changes between the check and the connection cannot redirect it.

Self-hosting is different: the owner's own databases are usually on localhost or the local
network, so private addresses are allowed unless QUERYMIND_ALLOW_PRIVATE_DATABASES says otherwise.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Callable

Resolver = Callable[[str, int], list[str]]

_HOST = re.compile(r"[A-Za-z0-9.\-:\[\]_]+")


class BlockedAddressError(ValueError):
    """A host that may not be connected to; the message is safe to show."""


def _resolve(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def _public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def check_host(host: str, port: int, *, allow_private: bool, resolve: Resolver = _resolve) -> str:
    """Resolve `host` and return the address to connect to. Raises BlockedAddressError."""
    host = host.strip().strip("[]")
    if not host or len(host) > 253 or not _HOST.fullmatch(host):
        raise BlockedAddressError("Enter a host name or an IP address, such as db.example.com.")
    try:
        addresses = resolve(host, port)
    except (socket.gaierror, UnicodeError):
        addresses = []
    if not addresses:
        raise BlockedAddressError(f"The host {host} could not be found.")
    if not allow_private:
        for address in addresses:
            if not _public(address):
                raise BlockedAddressError(
                    f"{host} points to a private or reserved address ({address}). This server "
                    "only connects to databases on the public internet."
                )
    return addresses[0]
