"""Shared HTTP helper for sources.

A source that refuses us ends its step. There is no retry, no proxy, no cookie, no login, no
changed address and no spoofed header. The one User-Agent is the plain one below.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

import requests

from .. import conf
from ..rules import normalise_url
from ..types import Hit

USER_AGENT = "django-launch-watch"
BLOCK_STATUSES = frozenset({401, 403, 429})
_CAPTCHA = re.compile(r"captcha|are you a robot|verify you are human|unusual traffic", re.I)


class SourceBlocked(Exception):  # noqa: N818 - the name is part of the plan
    """The source refused us (HTTP 401, 403, 429 or a captcha page). The caller switches it off."""

    def __init__(self, source: str, status: int | None, url: str):
        super().__init__(f"{source} refused the request (HTTP {status}): {url}")
        self.source = source
        self.status = status
        self.url = url


class SourceError(Exception):
    """Any other failure: a network error, a bad status or a reply that is not JSON."""


class HttpSource:
    """Base class: holds the session and the timeout, and makes one request per call."""

    kind = ""

    def __init__(self, session: requests.Session | None = None, *, timeout: float | None = None):
        self.session = session or requests.Session()
        self.timeout = conf.get("REQUEST_TIMEOUT") if timeout is None else timeout
        self._stop_at: int | None = None  # the used counter may not pass this (the month's budget)

    # The name of the counter the budget limits; a source with a budget sets it.
    counter = ""

    def set_budget(self, remaining: float) -> None:
        """Called by `collect`: no more than `remaining` units in this run."""
        used = getattr(self, self.counter, 0)
        self._stop_at = used + int(remaining) if remaining != float("inf") else None

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        auth_header: str | None = None,
    ) -> Any:
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if auth_header:
            headers["Authorization"] = auth_header
        try:
            response = self.session.request(
                method, url, params=params, json=json, headers=headers, timeout=self.timeout
            )
        except requests.RequestException as exc:
            raise SourceError(f"{self.kind}: request failed: {exc}") from exc
        if response.status_code in BLOCK_STATUSES:
            raise SourceBlocked(self.kind, response.status_code, url)
        if response.status_code != 200:
            raise SourceError(f"{self.kind}: HTTP {response.status_code}: {url}")
        try:
            return response.json()
        except ValueError as exc:
            if _CAPTCHA.search(response.text or ""):
                raise SourceBlocked(self.kind, response.status_code, url) from exc
            raise SourceError(f"{self.kind}: reply is not JSON: {url}") from exc

    def story_key_of(self, hit: Hit) -> str:
        """Key for one story: the title key, or the normalised URL when there is no title."""
        title = hit.hints.get("title")
        return title_key(title) if title else normalise_url(hit.url)

    def _get(self, url: str, **kwargs: Any) -> Any:
        return self._request("GET", url, **kwargs)

    def _post(self, url: str, **kwargs: Any) -> Any:
        return self._request("POST", url, **kwargs)


def parse_time(text: str | None) -> datetime | None:
    """An ISO 8601 time as aware UTC, or None if it cannot be read."""
    if not text:
        return None
    try:
        value = datetime.fromisoformat(text.strip())
    except ValueError:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def title_key(title: str) -> str:
    """A key for syndicated copies: the title in lower case, letters and digits only."""
    return "t:" + " ".join(re.findall(r"[a-z0-9]+", title.lower()))
