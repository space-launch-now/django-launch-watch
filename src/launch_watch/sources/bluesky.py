"""Bluesky source: the public author feed, no login."""

from __future__ import annotations

from datetime import datetime

import requests

from .. import conf
from ..rules import source_type_of
from ..types import FetchPlan, Hit
from .base import HttpSource, parse_time

FEED = "https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed"
POST_COLLECTION = "app.bsky.feed.post"


def _ref(uri: str) -> str:
    """'did/rkey' from an at:// URI."""
    parts = uri.removeprefix("at://").split("/")
    return f"{parts[0]}/{parts[-1]}" if len(parts) >= 2 else uri


class BlueskySource(HttpSource):
    kind = "bluesky"

    def __init__(
        self,
        session: requests.Session | None = None,
        *,
        limit: int = 25,
        timeout: float | None = None,
    ):
        super().__init__(session, timeout=timeout)
        self.limit = limit

    def fetch(self, since: datetime, plan: FetchPlan) -> list[Hit]:
        handles = plan.queries.get("bluesky") or conf.get("BLUESKY_HANDLES")
        seen: set[str] = set()
        hits: list[Hit] = []
        for handle in handles:
            data = self._get(FEED, params={"actor": handle, "limit": self.limit})
            for item in data.get("feed") or []:
                hit = self._hit(item)
                if hit and hit.published_at >= since and hit.url not in seen:
                    seen.add(hit.url)
                    hits.append(hit)
        return hits

    def story_key_of(self, hit: Hit) -> str:
        return "bsky:" + str(hit.hints.get("story_ref") or hit.url)

    def _hit(self, item: dict) -> Hit | None:
        post = item.get("post") or {}
        uri = post.get("uri")
        record = post.get("record") or {}
        author = (post.get("author") or {}).get("handle") or ""
        published = parse_time(record.get("createdAt") or post.get("indexedAt"))
        if not uri or not author or published is None:
            return None
        quoted = (record.get("embed") or {}).get("record") or {}
        quoted = quoted.get("record", quoted)  # recordWithMedia nests one level deeper
        quoted_uri = quoted.get("uri") if isinstance(quoted, dict) else None
        # A repost shows the original post in the feed, so its own URL is already the original.
        story = _ref(quoted_uri) if quoted_uri else _ref(uri)
        return Hit(
            url=f"https://bsky.app/profile/{author}/post/{uri.rsplit('/', 1)[-1]}",
            source_kind=self.kind,
            source_type=source_type_of(author),
            published_at=published,
            text=record.get("text") or "",
            author=author,
            hints={"story_ref": story},
        )
