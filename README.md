# django-launch-watch

A Django app that finds launch date changes and new launches in the news, on social media and on
the web, and reports each with its source link. A person decides.

**The rule: nothing writes a NET, and nothing creates a launch.** The module reads the host's
launch list, which the host passes in, and writes only its own tables. It has no foreign key to
any other model. A test scans the code for any write to a launch.

Supported: Python 3.13 and 3.14, Django 5.2. Version 0.1.0.

## How it works

1. `plan_fetches` says what each source reads now, by distance to NET.
2. `collect` calls the sources, counts their spend, and collapses copies of one story.
3. `read_hits` asks a reader (a model) to extract the date, its precision, the zone and a quote.
   Code then decides: the quote must be in the text, the zone must be known for hour and minute
   precision, a window becomes its start, the new-launch rule runs, and a community source alone
   stays a lead. The model never decides.
4. `settle` marks a finding `known` when the host already holds the change.
5. `send_due_cards` sends one card per change, after a wait for other sources.

Every function takes `now`. There is no job runner inside: the host runs the steps from a
management command or a CronJob.

## Install

    pip install "django-launch-watch @ git+https://github.com/space-launch-now/django-launch-watch@v0.1.0"

The reader needs the extra `anthropic`: `pip install "django-launch-watch[anthropic] @ git+..."`.
Add `"launch_watch"` to `INSTALLED_APPS` and run `migrate`.

## Settings

One dict, `LAUNCH_WATCH`. Every key is optional.

| Key | Default | Meaning |
|---|---|---|
| `ENABLED` | `False` | `False` stops everything within one run. |
| `MODE` | `"shadow"` | `"shadow"` or `"live"`. It only labels rows and the export. Both modes send cards the same way. |
| `X_ACCOUNTS` | six provider accounts | X handles to read. |
| `BLUESKY_HANDLES` | `spaceflightnow.com`, `nasaspaceflight.com` | Bluesky feeds to read. |
| `X_READ_CAP` | `3000` | X post reads a month. |
| `SEARCH_CAP` | `900` | Web searches a month. |
| `MODEL_CAP_USD` | `10` | Model dollars a month. |
| `SETTLE_MIN` | `30` | Minutes a finding waits for other sources before its card. |
| `CADENCE` | 6 h, 1 d, 7 d, 30 d | Seconds between checks: `within_7d`, `within_30d`, `within_90d`, `beyond`. |
| `SOURCE_TYPES` | `{}` | Domain or handle to `first_party`, `second_party` or `community`. Unknown is `community`. |
| `PRICES` | see `conf.py` | `x_read_usd`, `model_in_per_mtok`, `model_out_per_mtok`, `search_credit`. |
| `REQUEST_TIMEOUT` | `30` | Seconds for each HTTP call. |
| `BLOCK_OFF_HOURS` | `6` | Hours a source stays off after it refuses us. |
| `PRECISION_ORDER` | year, half, quarter, month, day, hour, minute | The host's own precision values, coarsest first. |
| `PRECISION_MAP` | identity | Reader token to the host's precision value. |

Set `PRECISION_ORDER` and `PRECISION_MAP` to the host's `net_precision` values. For example, if
the host calls the day value `"DY"`, map `"day": "DY"` and put `"DY"` in the order.

## Interfaces

The host passes plain objects. The module imports nothing from the host.

- `KnownLaunch`: key, name, aliases, net (UTC), net_precision, `last_net_change_at`,
  `last_update_at`, provider, pad and vehicle.
- `Source`: `kind`, `story_key_of(hit)` and `fetch(since, plan)`. Shipped: `SnapiSource`,
  `XSource`, `BlueskySource`, `TavilySource`, `FakeSource`. A source with a metered unit (X,
  Tavily) may have `set_budget(remaining)`; `collect` calls it before `fetch` with what is left of
  the month, and the source never reads past it.
- `Reader`: `read(hit, candidates) -> Reading`. A `Reading` also has `vehicle` and `payload`
  (default empty); the key of a new launch is a hash of them and the day. Shipped: `AnthropicReader`, `RecordedReader`.
- `Notifier`: `Callable[[Card], None]`. It raises on failure. The card has `labels`
  (`alertname`, `severity=info`, `launch`, `found_net`) and `text` (at most 4096 characters; the
  quote is cut last).

Service functions are in `launch_watch.services`:

    plan_fetches(launches, now) -> dict[str, FetchPlan]
    collect(sources, plan, now, launches=None) -> Collected
    read_hits(hits, launches, reader, now, *, copies=None, story_keys=None) -> ReadResult
    settle(launches, now) -> int
    send_due_cards(notifier, now) -> int
    retry_card(finding_id, notifier, now) -> bool
    mark(finding_id, mark, by, now) -> WatchFinding
    rank_sources(source_ids=None) -> list[str]
    export_findings(since, out) -> int
    disable(key, reason, by, now, *, until=None), enable(key, now)
    charge(kind, units, now), remaining(kind, now)

## Wiring in a host

The host supplies the launch list, the clients and their tokens, and the notifier. The module
never reads a secret store.

    from django.utils import timezone
    import anthropic, requests
    from launch_watch import AnthropicReader, SnapiSource, TavilySource, XSource
    from launch_watch.services import (
        collect, plan_fetches, read_hits, remaining, send_due_cards, settle,
    )

    def run(launches, tokens, notifier):  # launches: list[KnownLaunch] built from your tables
        now = timezone.now()
        plan = plan_fetches(launches, now)
        sources = [
            SnapiSource(),
            XSource(tokens["x"], max_reads=int(remaining("x", now))),
            TavilySource(tokens["tavily"]),
        ]
        reader = AnthropicReader(anthropic.Anthropic(api_key=tokens["anthropic"]), "<model id>")
        collected = collect(sources, plan, now, launches)
        read_hits(collected.hits, launches, reader, now, **collected.read_kwargs())
        settle(launches, now)
        send_due_cards(notifier, now)

`export_findings(since, out)` writes JSON lines, one object per finding, for the file output.

## Caps and switches

- **Caps** are per calendar month (UTC): X reads, searches, model dollars. At a cap the source
  stops for the month and one card says so. The card is a row with subject `cap:<kind>:<YYYY-MM>`,
  so a second write cannot happen. With fewer than 5 X reads left, X makes no request and writes no
  cap card (the API page minimum is 5). At the search cap, `plan_fetches` drops new-launch hunts first,
  then checks beyond 90 days, then checks of 31 to 90 days. Checks inside 30 days are kept.
- **Switches:** `ENABLED=False` stops everything. `disable("x", reason, by, now)` stops one source
  and `disable("all", ...)` stops all. `enable(key, now)` turns them on again.
- **Blocks:** a source that answers HTTP 401, 403 or 429, or a captcha page, ends its step. It is
  off for `BLOCK_OFF_HOURS` and one card says so. There is no retry and no workaround.

## Source terms

- **X:** the official API only. No scraping and no browser automation. Posts are read as prompt
  input to extract a date. They are never used to train or tune a model. Only a quote and a link
  are stored.
- **Bluesky:** public author feeds, no login. **Telegram, forums, YouTube and Weibo:** not used.
- **Web search:** Tavily, within the free allowance (the cap sits below it).
- The module has no setting for a cookie, a proxy, a login, a changed user agent or any way
  around a block. A source that refuses us is switched off.
- A finding stores a quote and a link. It does not store the post or article text.

## Tables

`WatchFinding` (one row per subject and found NET), `SourceScore`, `WatchSpend`, `WatchSwitch`
(with an optional `until` for a timed switch) and `WatchRun` (the last read of each cadence
bucket). A finding's `state` is `pending`, `carded`, `known` or `dropped`.

## Develop

    make test
    make lint

No test makes a live call.

## Licence

Apache-2.0.
