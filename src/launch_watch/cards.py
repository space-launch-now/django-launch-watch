"""Cards: the text, the claim, the send, and the retry (plan section 11)."""

from __future__ import annotations

from datetime import datetime, timedelta

from . import conf, rules
from .models import WatchFinding
from .scoring import source_is_poor
from .switches import is_running
from .types import Card, Notifier

DISCORD_LIMIT = 4096
SYSTEM_PREFIXES = ("cap:", "off:")
ALERTNAMES = {
    "net_change": "SLNLaunchWatchNetChange",
    "new_launch": "SLNLaunchWatchNewLaunch",
    "cap": "SLNLaunchWatchCap",
    "source_off": "SLNLaunchWatchSource",
}
NOTHING_CHANGED = "Nothing was changed."
_TYPE_ORDER = {"first_party": 0, "second_party": 1, "community": 2}


def is_system(finding: WatchFinding) -> bool:
    return finding.subject_key.startswith(SYSTEM_PREFIXES)


def card_kind(finding: WatchFinding) -> str:
    key = finding.subject_key
    if key.startswith("cap:"):
        return "cap"
    if key.startswith("off:"):
        return "source_off"
    if key.startswith("new:"):
        return "new_launch"
    return "net_change"


def write_system_finding(
    subject_key: str, found_net: datetime, source_kind: str, text: str, now: datetime
) -> bool:
    """Write a cap or source-off card row once. True if this call wrote it.

    The unique (subject_key, found_net) pair makes a second call do nothing. The row goes out
    through the same claim and send path as every other card.
    """
    _, created = WatchFinding.objects.get_or_create(
        subject_key=subject_key,
        found_net=found_net,
        defaults={
            "precision": "month",
            "quote": text,
            "url": "",
            "source_kind": source_kind,
            "source_type": "system",
            "first_seen_at": now,
            "state": WatchFinding.State.PENDING,
            "mode": conf.get("MODE"),
        },
    )
    return created


# ---- text --------------------------------------------------------------------------------


def _fmt(net: datetime | None, precision: str) -> str:
    if net is None:
        return "none"
    try:
        token = rules.token_of(precision)
    except ValueError:
        token = "minute"
    shown = {
        "year": "%Y",
        "half": "%Y-%m",
        "quarter": "%Y-%m",
        "month": "%Y-%m",
        "day": "%Y-%m-%d",
    }.get(token, "%Y-%m-%d %H:%M UTC")
    return f"{net:{shown}} ({precision})"


def _extras(finding: WatchFinding) -> list[dict[str, str]]:
    items = [
        {"type": str(e.get("type", "")), "url": str(e.get("url", ""))}
        for e in (finding.extra_sources or [])
        if e.get("url")
    ]
    return sorted(items, key=lambda e: _TYPE_ORDER.get(e["type"], 3))  # community last


def _cut(text: str, room: int) -> str:
    if len(text) <= room:
        return text
    return text[: max(0, room - 3)].rstrip() + "..." if room > 3 else ""


def build_card(finding: WatchFinding) -> Card:
    kind = card_kind(finding)
    labels = {
        "alertname": ALERTNAMES[kind],
        "severity": "info",
        "launch": finding.subject_key,
        "found_net": finding.found_net.isoformat(),
    }
    if kind in ("cap", "source_off"):
        title = "Launch watch: source stopped" if kind == "cap" else "Launch watch: source off"
        text = _cut(f"{finding.quote}\n{NOTHING_CHANGED}", DISCORD_LIMIT)
        return Card(
            title=title,
            launch_label=finding.source_kind,
            held_net=None,
            found_net=None,
            precision="",
            quote=finding.quote,
            url="",
            source_type="system",
            kind=kind,
            text=text,
            labels=labels,
        )

    name = finding.launch_name
    if kind == "new_launch":
        label = "Possible new launch"
        if name:
            label += f" (may be listed as {name})"
        title = "Possible new launch" if name else "New launch"
    else:
        label = name or finding.subject_key
        title = f"NET change: {label}"
    extras = _extras(finding)
    head = [
        label,
        f"NET we hold: {_fmt(finding.held_net, finding.held_precision)}"
        if finding.held_net
        else "NET we hold: none",
        f"NET found: {_fmt(finding.found_net, finding.precision)}",
        f"Source: {finding.source_type} {finding.url}",
    ]
    tail: list[str] = []
    if extras:
        tail.append("Other sources:")
        tail.extend(f"- {e['type']} {e['url']}" for e in extras)
    tail.append(NOTHING_CHANGED)
    fixed = "\n".join(head + tail)
    quote_line = 'Quote: ""'
    room = DISCORD_LIMIT - len(fixed) - len(quote_line) - 1  # the quote is cut last
    quote = _cut(finding.quote, max(room, 0))
    text = "\n".join([*head, f'Quote: "{quote}"', *tail])
    return Card(
        title=title,
        launch_label=label,
        held_net=finding.held_net,
        found_net=finding.found_net,
        precision=finding.precision,
        quote=finding.quote,
        url=finding.url,
        source_type=finding.source_type,
        kind=kind,
        text=text[:DISCORD_LIMIT],
        extra_sources=tuple(extras),
        labels=labels,
    )


# ---- settle rule and send ----------------------------------------------------------------


def counting_sources(finding: WatchFinding) -> int:
    """How many sources count for the wait: a source that is poor by marks does not."""
    ids = [finding.source_id, *[e.get("source_id", "") for e in finding.extra_sources or []]]
    return sum(1 for sid in ids if not (sid and source_is_poor(sid)))


def is_settled(finding: WatchFinding, now: datetime) -> bool:
    """A system card is ready at once. Any other waits SETTLE_MIN from first sight, and needs
    at least one source that counts."""
    if is_system(finding):
        return True
    wait = timedelta(minutes=conf.get("SETTLE_MIN"))
    return finding.first_seen_at + wait <= now and counting_sources(finding) > 0


def _send(finding: WatchFinding, notifier: Notifier, now: datetime) -> bool:
    """The caller holds the claim. Returns True if the notifier did not raise."""
    try:
        notifier(build_card(finding))
    except Exception as exc:  # noqa: BLE001 - the host's notifier may raise anything
        WatchFinding.objects.filter(pk=finding.pk).update(card_error=f"{type(exc).__name__}: {exc}")
        return False
    WatchFinding.objects.filter(pk=finding.pk).update(
        state=WatchFinding.State.CARDED, carded_at=now, card_error=""
    )
    return True


def send_due_cards(notifier: Notifier, now: datetime) -> int:
    """Send every pending, settled, unclaimed card. Returns the number sent.

    Only the call that wins `claim_card` calls the notifier. A failure keeps the claim, sets
    `card_error` and leaves the state pending; a person runs `retry_card`.
    """
    if not is_running(now):
        return 0
    sent = 0
    due = WatchFinding.objects.filter(
        state=WatchFinding.State.PENDING, card_claimed_at__isnull=True
    ).order_by("id")
    for finding in due:
        if not is_settled(finding, now):
            continue
        if not WatchFinding.objects.claim_card(finding.pk, now):
            continue
        if _send(finding, notifier, now):
            sent += 1
    return sent


def retry_card(finding_id: int, notifier: Notifier, now: datetime) -> bool:
    """A person resends a card that failed. Clears the error and the claim, then sends once."""
    finding = WatchFinding.objects.get(pk=finding_id)
    if finding.state == WatchFinding.State.CARDED:
        raise ValueError("The card was already sent.")
    WatchFinding.objects.filter(pk=finding_id).update(card_error="", card_claimed_at=None)
    if not WatchFinding.objects.claim_card(finding_id, now):
        return False
    return _send(WatchFinding.objects.get(pk=finding_id), notifier, now)
