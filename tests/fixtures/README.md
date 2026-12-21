# Test fixtures

Captured from a **live Glances 5.0.0 server** (`nicolargo/glances:ubuntu-latest-full`,
host network, Debian 13) via `scripts/live_check.py`:

- `v5_all.json` — raw `GET /api/5/all` payload.
  Trimmed for size/privacy: `processlist.data` and `programlist.data` are
  reduced to their first 3 items; everything else is verbatim.
- `v5_pluginslist.json` — raw `GET /api/5/pluginslist` response.

v4 fixtures are **crafted** (not captured — no v4 server is available on
this host): `v4_all.json` follows the payload shapes documented by
Glances v4 and exercised by python-glances-api's own test suite
(`tests/test_responses.py`), including its edge cases (diskio first
sample, containers without memory stats, v4 `uptime` duration string).