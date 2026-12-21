# Test fixtures

Captured from a **live Glances 5.0.0 server** (`nicolargo/glances:ubuntu-latest-full`,
host network, Debian 13) via `scripts/live_check.py`:

- `v5_all.json` — raw `GET /api/5/all` payload.
  Trimmed for size/privacy: `processlist.data` and `programlist.data` are
  reduced to their first 3 items; everything else is verbatim.
- `v5_pluginslist.json` — raw `GET /api/5/pluginslist` response.

v4 fixtures (`v4_all.json`, ...) are planned for the parser milestone and
will be captured from Glances v4 documentation/test data or a v4 instance.