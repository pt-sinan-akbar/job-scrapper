from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import urljoin

from ..config import ACCEPT_LANGUAGE, USER_AGENT
from ..log import get_scraper_logger, hide_proxy_password
from .base import HtmlDownloadAttempt, detect_challenge

CHROME_IMPERSONATE = "chrome131"
MAX_GUARDED_REDIRECTS = 5
REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
_LOG = get_scraper_logger()


class BlockedUrlError(Exception):
    pass


class CurlCffiHtmlDownloader:
    name = "curl_cffi"

    def __init__(
        self,
        proxy: str | None = None,
        url_guard: Callable[[str], bool] | None = None,
    ) -> None:
        self._proxy = proxy
        self._url_guard = url_guard

    def download_html(self, url: str) -> tuple[str | None, HtmlDownloadAttempt]:
        try:
            from curl_cffi import requests as cffi_requests  # type: ignore[attr-defined]
        except Exception as exc:
            _LOG.warning("[curl_cffi] not installed: %s", exc)
            return None, HtmlDownloadAttempt(
                downloader=self.name,
                code="not_installed",
                detail=f"{type(exc).__name__}: {exc}",
            )

        if self._proxy:
            _LOG.info("[curl_cffi] using proxy: %s", hide_proxy_password(self._proxy))

        try:
            proxies = {"http": self._proxy, "https": self._proxy} if self._proxy else None
            response = self._fetch_response(cffi_requests, url, proxies)
        except BlockedUrlError as exc:
            _LOG.warning("[curl_cffi] blocked url on %s: %s", url, exc)
            return None, HtmlDownloadAttempt(
                downloader=self.name,
                code="blocked_url",
                detail=str(exc),
            )
        except Exception as exc:
            _LOG.error("[curl_cffi] error on %s: %s", url, exc)
            return None, HtmlDownloadAttempt(
                downloader=self.name,
                code="runtime_error",
                detail=f"{type(exc).__name__}: {exc}",
            )

        status = response.status_code
        if status != 200:
            _LOG.warning("[curl_cffi] %s status=%d", url, status)
            return None, HtmlDownloadAttempt(
                downloader=self.name,
                code=f"http_{status}",
                detail=f"status={status}",
            )

        text = response.text
        challenge = detect_challenge(text)
        if challenge:
            _LOG.warning("[curl_cffi] %s blocked by challenge page", url)
            return None, HtmlDownloadAttempt(
                downloader=self.name,
                code="challenge",
                detail=challenge,
            )
        return text, HtmlDownloadAttempt(downloader=self.name, code="ok")

    def _fetch_response(self, cffi_requests: Any, url: str, proxies: dict[str, str] | None) -> Any:
        if self._url_guard is None:
            return self._send_get(cffi_requests, url, proxies)
        return self._fetch_response_with_guarded_redirects(cffi_requests, url, proxies)

    def _fetch_response_with_guarded_redirects(
        self, cffi_requests: Any, url: str, proxies: dict[str, str] | None
    ) -> Any:
        current_url = url
        for _ in range(MAX_GUARDED_REDIRECTS + 1):
            self._ensure_url_is_allowed(current_url)
            response = self._send_get(cffi_requests, current_url, proxies, allow_redirects=False)
            redirect_target = self._read_redirect_target(response)
            if redirect_target is None:
                return response
            current_url = urljoin(current_url, redirect_target)
        raise BlockedUrlError("too many redirects")

    def _ensure_url_is_allowed(self, url: str) -> None:
        if self._url_guard is None:
            return
        if not self._url_guard(url):
            raise BlockedUrlError(url)

    def _read_redirect_target(self, response: Any) -> str | None:
        if response.status_code not in REDIRECT_STATUS_CODES:
            return None
        return response.headers.get("location") or None

    def _send_get(
        self,
        cffi_requests: Any,
        url: str,
        proxies: dict[str, str] | None,
        **extra_options: Any,
    ) -> Any:
        return cffi_requests.get(
            url,
            impersonate=CHROME_IMPERSONATE,
            headers={
                "User-Agent": USER_AGENT,
                "Accept-Language": ACCEPT_LANGUAGE,
            },
            timeout=30,
            proxies=proxies,
            **extra_options,
        )
