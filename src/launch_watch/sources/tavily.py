"""Tavily web search source. One credit per basic search; `searches_used` counts the calls."""

from __future__ import annotations

from datetime import datetime

import requests

from ..rules import normalise_url, source_type_of
from ..types import FetchPlan, Hit
from .base import HttpSource, parse_time, title_key

URL = "https://api.tavily.com/search"


class TavilySource(HttpSource):
    kind = "search"

    def __init__(
        self,
        api_key: str,
        session: requests.Session | None = None,
        *,
        max_results: int = 5,
        timeout: float | None = None,
    ):
        super().__init__(session, timeout=timeout)
        self._auth = f"Bearer {api_key}"
        self.max_results = max_results
        self.searches_used = 0
        self._stop_at: int | None = None  # searches_used may not pass this

    def set_budget(self, remaining: float) -> None:
        """Called by `collect`: no more than `remaining` searches in this run."""
        self._stop_at = self.searches_used + int(remaining) if remaining != float("inf") else None

    def fetch(self, since: datetime, plan: FetchPlan) -> list[Hit]:
        seen: set[str] = set()
        hits: list[Hit] = []
        for query in plan.queries.get("search") or []:
            if self._stop_at is not None and self.searches_used >= self._stop_at:
                break
            self.searches_used += 1  # a refused call still counts: it may have been billed
            data = self._post(
                URL,
                json={
                    "query": query,
                    "max_results": self.max_results,
                    "search_depth": "basic",
                    "topic": "news",
                },
                auth_header=self._auth,
            )
            for result in data.get("results") or []:
                url = result.get("url")
                published = parse_time(result.get("published_date"))
                # No date means no way to tell if it is new, so it is skipped.
                if not url or published is None or published < since or url in seen:
                    continue
                seen.add(url)
                title = result.get("title") or ""
                hits.append(
                    Hit(
                        url=url,
                        source_kind=self.kind,
                        source_type=source_type_of(url),
                        published_at=published,
                        text=f"{title}\n{result.get('content') or ''}".strip(),
                        author="",
                        hints={"title": title, "query": query},
                    )
                )
        return hits

    def story_key_of(self, hit: Hit) -> str:
        title = hit.hints.get("title")
        return title_key(title) if title else normalise_url(hit.url)
