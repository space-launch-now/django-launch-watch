# Changelog

## 0.1.0

First release.

- Interfaces and value types: `KnownLaunch`, `Hit`, `Reading`, `FetchPlan`, `Card`, `Source`,
  `Reader`, `Notifier`.
- Sources: SNAPI, X (official API only), Bluesky author feeds, Tavily web search, and a fake
  source for tests.
- Readers: `AnthropicReader` (the host passes the client) and `RecordedReader` for tests.
- Pure rules: matching, the new-launch rule, precision, `compare`, zones, windows, the quote check.
- Tables: `WatchFinding`, `SourceScore`, `WatchSpend`, `WatchSwitch`, `WatchRun`. No foreign key
  to any other model.
- Services: `plan_fetches`, `collect`, `read_hits`, `settle`, `send_due_cards`, `retry_card`,
  `mark`, `rank_sources`, `export_findings`, `disable`, `enable`, `charge`, `remaining`.
- Monthly caps for X reads, searches and model dollars, each with one card when it is reached.
- Off switches: `ENABLED`, one `WatchSwitch` row per source, `all`, and a timed 6-hour switch when a
  source refuses us.
- The monthly cap is hard: `collect` gives X and Tavily the month's remaining budget through
  `set_budget`, so neither can read past it.
- `Reading` has `vehicle` and `payload`; two new launches on one day get two findings.
- With fewer than 5 X reads left, X makes no request and writes no cap card (the API page
  minimum is 5).
- The module never writes a NET and never creates a launch.
