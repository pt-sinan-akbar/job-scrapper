from __future__ import annotations

import ipaddress
import socket
from urllib.parse import ParseResult, urlparse

ALLOWED_SCHEMES = frozenset({"http", "https"})


def is_public_http_url(url: str) -> bool:
    parsed_url = _parse_url(url)
    if parsed_url is None:
        return False
    if parsed_url.scheme not in ALLOWED_SCHEMES:
        return False
    if "@" in parsed_url.netloc:
        return False
    hostname = parsed_url.hostname
    if not hostname:
        return False
    return _are_all_addresses_global(hostname)


def _parse_url(url: str) -> ParseResult | None:
    try:
        parsed_url = urlparse(url.strip())
        port = parsed_url.port
    except ValueError:
        return None
    if port is not None and port <= 0:
        return None
    return parsed_url


def _are_all_addresses_global(hostname: str) -> bool:
    address_texts = _list_address_texts(hostname)
    if not address_texts:
        return False
    return all(_is_global_address(address_text) for address_text in address_texts)


def _list_address_texts(hostname: str) -> list[str]:
    if _is_ip_literal(hostname):
        return [hostname]
    try:
        address_infos = socket.getaddrinfo(hostname, None)
    except (socket.gaierror, UnicodeError, OSError):
        return []
    address_texts: list[str] = []
    for address_info in address_infos:
        address_texts.append(str(address_info[4][0]))
    return address_texts


def _is_ip_literal(hostname: str) -> bool:
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        return False
    return True


def _is_global_address(address_text: str) -> bool:
    try:
        address = ipaddress.ip_address(address_text.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped.is_global
    return address.is_global
