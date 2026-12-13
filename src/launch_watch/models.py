from django.db import models
from django.utils import timezone

from . import conf


class WatchFindingQuerySet(models.QuerySet):
    def claim_card(self, finding_id: int, now) -> bool:
        """Claim the right to send one card.

        One conditional UPDATE: only the call that changes a row returns True.
        """
        changed = self.filter(pk=finding_id, card_claimed_at__isnull=True).update(
            card_claimed_at=now
        )
        return changed == 1

    def write_system(self, subject_key: str, found_net, source_kind: str, text: str, now) -> bool:
        """Write a cap or source-off card row once. True if this call wrote it.

        The unique (subject_key, found_net) pair makes a second call do nothing. The row goes out
        through the same claim and send path as every other card.
        """
        _, created = self.get_or_create(
            subject_key=subject_key,
            found_net=found_net,
            defaults={
                "precision": "month",
                "quote": text,
                "url": "",
                "source_kind": source_kind,
                "source_type": "system",
                "first_seen_at": now,
                "state": self.model.State.PENDING,
                "mode": conf.get("MODE"),
            },
        )
        return created


class WatchFinding(models.Model):
    class State(models.TextChoices):
        PENDING = "pending", "Pending"
        CARDED = "carded", "Carded"
        KNOWN = "known", "Known"
        DROPPED = "dropped", "Dropped"

    class Mark(models.TextChoices):
        RIGHT = "right", "Right"
        WRONG = "wrong", "Wrong"
        KNOWN = "known", "Known"

    # The launch key, or "new:" plus a hash of vehicle, payload and date.
    subject_key = models.CharField(max_length=128)
    found_net = models.DateTimeField()
    precision = models.CharField(max_length=32)
    held_net = models.DateTimeField(null=True, blank=True)
    held_precision = models.CharField(max_length=32, blank=True, default="")
    quote = models.TextField()
    url = models.URLField(max_length=2000)
    source_kind = models.CharField(max_length=16)
    source_type = models.CharField(max_length=16)
    story_key = models.CharField(max_length=2000, blank=True, default="")
    source_id = models.CharField(max_length=255, blank=True, default="")
    # Type and link of every other source found in the wait.
    extra_sources = models.JSONField(default=list, blank=True)
    first_seen_at = models.DateTimeField()
    published_at = models.DateTimeField(null=True, blank=True)
    state = models.CharField(max_length=16, choices=State.choices, default=State.PENDING)
    drop_reason = models.CharField(max_length=64, blank=True, default="")
    card_claimed_at = models.DateTimeField(null=True, blank=True)
    carded_at = models.DateTimeField(null=True, blank=True)
    card_error = models.TextField(blank=True, default="")
    mark = models.CharField(max_length=16, choices=Mark.choices, null=True, blank=True)  # noqa: DJ001
    marked_by = models.CharField(max_length=64, blank=True, default="")
    marked_at = models.DateTimeField(null=True, blank=True)
    # The launch name (or the listed near miss of a possible new launch), for the card.
    launch_name = models.CharField(max_length=255, blank=True, default="")
    # The MODE setting when the row was written. It labels the row and changes nothing.
    mode = models.CharField(max_length=16, blank=True, default="")

    objects = WatchFindingQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["subject_key", "found_net"], name="launch_watch_unique_subject_net"
            ),
        ]
        indexes = [
            models.Index(fields=["state", "first_seen_at"], name="lwatch_state_seen_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.subject_key} {self.found_net:%Y-%m-%d %H:%M} {self.state}"


class SourceScore(models.Model):
    source_id = models.CharField(max_length=255, unique=True)
    right = models.PositiveIntegerField(default=0)
    wrong = models.PositiveIntegerField(default=0)
    known = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(default=timezone.now)

    def __str__(self) -> str:
        return f"{self.source_id} {self.right}/{self.wrong}/{self.known}"


class WatchSpend(models.Model):
    source_kind = models.CharField(max_length=16)  # a source kind, or "model"
    month = models.DateField()  # the first day of the month
    units = models.FloatField(default=0)  # reads, searches or dollars
    cap = models.FloatField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source_kind", "month"], name="launch_watch_unique_spend_month"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.source_kind} {self.month:%Y-%m} {self.units}/{self.cap}"


class WatchSwitch(models.Model):
    key = models.CharField(max_length=16, unique=True)  # a source kind, or "all"
    enabled = models.BooleanField(default=True)
    reason = models.CharField(max_length=255, blank=True, default="")
    set_by = models.CharField(max_length=64, blank=True, default="")
    set_at = models.DateTimeField(default=timezone.now)
    # A timed switch: an off switch with a time here ends at that time.
    until = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"{self.key} {'on' if self.enabled else 'off'}"


class WatchRun(models.Model):
    """When a source last read a bucket of launches (a distance to NET). Drives the cadence."""

    source_kind = models.CharField(max_length=16)
    bucket = models.CharField(max_length=16)
    last_run_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source_kind", "bucket"], name="launch_watch_unique_run_bucket"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.source_kind} {self.bucket} {self.last_run_at:%Y-%m-%d %H:%M}"
