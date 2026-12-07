"""Guards outbound connections to user-supplied hosts against SSRF.

A user types a host to connect to. Without checks they could point it at addresses
inside our own network: InsightBI's database, cloud metadata (169.254.169.254), other
internal services. We resolve the name ourselves, refuse private/internal addresses
(outside development), and then connect to the exact IP we checked (`hostaddr`), so a
DNS answer that changes between check and connect (DNS rebinding) can't slip through.
"""

import ipaddress
import socket

from app.core.config import get_settings


class BlockedHostError(ValueError):
    pass


def _is_internal(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
        or ip.is_multicast or ip.is_unspecified
    )


def resolve_public_host(host: str, port: int) -> str:
    """Returns the IP to connect to, or raises BlockedHostError."""
    host = host.strip()
    if not host:
        raise BlockedHostError("Host is required")
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise BlockedHostError(f"Host '{host}' could not be found") from exc
    ips = [ipaddress.ip_address(info[4][0]) for info in infos]
    if not get_settings().private_db_hosts_allowed:
        internal = [ip for ip in ips if _is_internal(ip)]
        if internal:
            raise BlockedHostError(
                f"'{host}' points to a private or internal address ({internal[0]}). "
                "Only databases reachable on the public internet can be connected."
            )
    # Prefer IPv4: simpler for most hosted databases.
    ips.sort(key=lambda ip: ip.version)
    return str(ips[0])
