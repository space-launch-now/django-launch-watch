"""Marking a finding, and ranking sources by what people marked (plan section 11.3)."""

from __future__ import annotations

from datetime import datetime

from django.db import transaction

from .models import SourceScore, WatchFinding

MIN_MARKED = 10
MIN_RIGHT_SHARE = 0.5
MARKS = tuple(m.value for m in WatchFinding.Mark)


def _bump(source_id: str, mark: str, delta: int, now: datetime) -> None:
    score, _ = SourceScore.objects.get_or_create(source_id=source_id)
    setattr(score, mark, max(0, getattr(score, mark) + delta))
    score.updated_at = now
    score.save()


def mark(finding_id: int, mark: str | None, by: str, now: datetime) -> WatchFinding:
    """A person marks a card right, wrong or known (None clears the mark).

    The same mark twice changes nothing. A changed mark takes the old count off the source and
    puts the new one on, so the counts always equal the marks held.
    """
    if mark is not None and mark not in MARKS:
        raise ValueError(f"mark must be one of {MARKS} or None, not {mark!r}")
    with transaction.atomic():
        finding = WatchFinding.objects.select_for_update().get(pk=finding_id)
        if finding.mark == mark:
            return finding
        if finding.source_id:
            if finding.mark:
                _bump(finding.source_id, finding.mark, -1, now)
            if mark:
                _bump(finding.source_id, mark, +1, now)
        finding.mark = mark
        finding.marked_by = by if mark else ""
        finding.marked_at = now if mark else None
        finding.save(update_fields=["mark", "marked_by", "marked_at"])
    return finding


def _share(score: SourceScore) -> tuple[int, float]:
    total = score.right + score.wrong + score.known
    return total, (score.right / total if total else 0.0)


def _is_poor(score: SourceScore) -> bool:
    total, share = _share(score)
    return total >= MIN_MARKED and share < MIN_RIGHT_SHARE


def source_is_poor(source_id: str) -> bool:
    """True if the source is under 50% right after 10 marked cards."""
    score = SourceScore.objects.filter(source_id=source_id).first()
    if score is None:
        return False
    return _is_poor(score)


def rank_sources(source_ids: list[str] | None = None) -> list[str]:
    """Best first. A poor source goes last. A source with no marks sits in the middle."""
    scores = {s.source_id: s for s in SourceScore.objects.all()}
    ids = list(source_ids) if source_ids is not None else list(scores)

    def key(source_id: str):
        score = scores.get(source_id)
        if score is None:
            return (0, -0.5, source_id)
        total, share = _share(score)
        return (1 if _is_poor(score) else 0, -share if total else -0.5, source_id)

    return sorted(ids, key=key)
