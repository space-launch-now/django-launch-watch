"""Spaceflight News API source. No key. The launch link is a hint, never proof."""

from __future__ import annotations

from datetime import datetime

import requests

from ..rules import normalise_url, source_type_of
from ..types import FetchPlan, Hit
from .base import HttpSource, parse_time, title_key

BASE_URL = "https://api.spaceflightnewsapi.net/v4/articles/"


class SnapiSource(HttpSource):
    kind = "snapi"

    def __init__(
        self,
        session: requests.Session | None = None,
        *,
        max_pages: int = 4,
        limit: int = 25,
        timeout: float | None = None,
    ):
        super().__init__(session, timeout=timeout)
        self.max_pages = max_pages
        self.limit = limit

    def fetch(self, since: datetime, plan: FetchPlan) -> list[Hit]:
        hits: list[Hit] = []
        url: str | None = BASE_URL
        params: dict | None = {"published_at_gte": since.isoformat(), "limit": self.limit}
        for _ in range(self.max_pages):
            if not url:
                break
            data = self._get(url, params=params)
            for article in data.get("results") or []:
                hit = self._hit(article)
                if hit and hit.published_at >= since:
                    hits.append(hit)
            url, params = data.get("next"), None  # the next link carries its own query
        return hits

    def story_key_of(self, hit: Hit) -> str:
        title = hit.hints.get("title")
        return title_key(title) if title else normalise_url(hit.url)

    def _hit(self, article: dict) -> Hit | None:
        url = article.get("url")
        published = parse_time(article.get("published_at"))
        if not url or published is None:
            return None
        title = article.get("title") or ""
        site = article.get("news_site") or ""
        launch_ids = [
            str(item["launch_id"])
            for item in article.get("launches") or []
            if item.get("launch_id")
        ]
        return Hit(
            url=url,
            source_kind=self.kind,
            source_type=source_type_of(site or url),
            published_at=published,
            text=f"{title}\n{article.get('summary') or ''}".strip(),
            author=site,
            hints={"launch_ids": launch_ids, "title": title},
        )
