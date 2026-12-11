"""The public service functions. Every function takes `now`; none runs a job.

Pipeline for a host job: `plan_fetches` -> `collect` -> `read_hits` -> `settle` ->
`send_due_cards`. The functions live in small modules and are re-exported here.
"""

from .cards import build_card, retry_card, send_due_cards
from .collecting import Collected, collect
from .compare import compare
from .export import export_findings
from .planning import plan_fetches
from .reading import Drop, ReadResult, read_hits
from .scoring import mark, rank_sources, source_is_poor
from .settling import settle
from .spend import charge, remaining
from .switches import disable, enable, is_running, source_enabled

__all__ = [
    "Collected",
    "Drop",
    "ReadResult",
    "build_card",
    "charge",
    "collect",
    "compare",
    "disable",
    "enable",
    "export_findings",
    "is_running",
    "mark",
    "plan_fetches",
    "rank_sources",
    "read_hits",
    "remaining",
    "retry_card",
    "send_due_cards",
    "settle",
    "source_enabled",
    "source_is_poor",
]
