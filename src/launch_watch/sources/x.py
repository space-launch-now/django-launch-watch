"""X source. Official API v2 only. No scraping, no browser automation, no model training.

Posts are read through the API and kept only as far as the run needs. The instance counts every
post read in `reads_used` for the spend cap.
"""

from __future__ import annotations

from datetime import UTC, datetime

import requests

from .. import conf
from ..rules import source_type_of
from ..types import FetchPlan, Hit
from .base import HttpSource, parse_time

API = "https://api.x.com/2"
MIN_PAGE = 5  # the API refuses fewer than 5 results
MAX_PAGE = 100


class XSource(HttpSource):
    kind = "x"

    def __init__(
        self,
        bearer_token: str,
        session: requests.Session | None = None,
        *,
        max_reads: int | None = None,
        timeout: float | None = None,
    ):
        super().__init__(session, timeout=timeout)
        self._bearer = f"Bearer {bearer_token}"
        self.max_reads = conf.get("X_READ_CAP") if max_reads is None else max_reads
        self.reads_used = 0
        self._stop_at: int | None = None  # reads_used may not pass this (the month's budget)

    def set_budget(self, remaining: float) -> None:
        """Called by `collect`: no more than `remaining` reads in this run."""
        self._stop_at = self.reads_used + int(remaining) if remaining != float("inf") else None

    def fetch(self, since: datetime, plan: FetchPlan) -> list[Hit]:
        handles = plan.queries.get("x") or conf.get("X_ACCOUNTS")
        hits: list[Hit] = []
        for handle in handles:
            limit = self.max_reads if self._stop_at is None else min(self.max_reads, self._stop_at)
            room = limit - self.reads_used
            if room < MIN_PAGE:
                break
            hits.extend(self._read_account(handle.lstrip("@"), since, min(MAX_PAGE, room)))
        return hits

    def story_key_of(self, hit: Hit) -> str:
        return "x:" + str(hit.hints.get("story_id") or hit.url.rsplit("/", 1)[-1])

    def _read_account(self, handle: str, since: datetime, size: int) -> list[Hit]:
        user = self._get(f"{API}/users/by/username/{handle}", auth_header=self._bearer)
        user_id = (user.get("data") or {}).get("id")
        if not user_id:
            return []
        data = self._get(
            f"{API}/users/{user_id}/tweets",
            params={
                "start_time": since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "max_results": size,
                "tweet.fields": "created_at,referenced_tweets",
            },
            auth_header=self._bearer,
        )
        posts = data.get("data") or []
        self.reads_used += len(posts)
        hits = []
        for post in posts:
            published = parse_time(post.get("created_at"))
            if published is None or published < since:
                continue
            referenced = (post.get("referenced_tweets") or [{}])[0].get("id")
            hits.append(
                Hit(
                    url=f"https://x.com/{handle}/status/{post['id']}",
                    source_kind=self.kind,
                    source_type=source_type_of(handle),
                    published_at=published,
                    text=post.get("text") or "",
                    author=handle,
                    hints={"story_id": referenced or post["id"]},
                )
            )
        return hits
