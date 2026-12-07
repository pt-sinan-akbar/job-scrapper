from __future__ import annotations

from urllib.parse import urlparse

from ..config_loader import ALLOWED_URL_HOSTS

SITE_DOMAINS: dict[str, str] = {
    "jobstreet": "jobstreet.com",
    "glints": "glints.com",
    "linkedin": "linkedin.com",
    "indeed": "indeed.com",
}


def find_site_for_url(url: str) -> str | None:
    hostname = _read_hostname(url)
    if hostname is None:
        return None
    if hostname not in ALLOWED_URL_HOSTS:
        return None
    for site_name, site_domain in SITE_DOMAINS.items():
        if hostname == site_domain or hostname.endswith(f".{site_domain}"):
            return site_name
    return None


def _read_hostname(url: str) -> str | None:
    try:
        hostname = urlparse(url.strip()).hostname
    except ValueError:
        return None
    if not hostname:
        return None
    return hostname.lower()
