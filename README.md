# Glances v5 — Home Assistant custom integration

Home Assistant custom integration for monitoring
[Glances](https://github.com/nicolargo/glances) servers, with first-class
support for **Glances v5** (the rewrite that moved the REST API to
`/api/5`), while still supporting **Glances v4** servers via automatic
version detection.

> **Why this exists:** Home Assistant's built-in `glances` integration
> depends on the `glances-api` PyPI package, which only speaks API v3/v4 and
> cannot parse Glances 5 payloads (new API root, collection-plugin envelopes,
> renamed fields). This integration vendors a small [httpx](https://www.python-httpx.org/)
> client and normalizes both v4 and v5 payloads into the same internal shape,
> so sensors work against either server version.

## Features

Sensors (parity with the core `glances` integration, mapped to v5 fields):

- **Filesystem**: disk use / size / free / use-percent per mount point
- **Memory & swap**: percent used / used / free
- **Load**: 1 / 5 / 15 minute averages
- **Processes**: running / total / threads / sleeping
- **CPU**: total usage percent
- **Sensors**: temperature / fan speed / battery per sensor label
- **Containers**: active count, total CPU/memory, plus per-container
  CPU/memory/status (Podman and Docker, via the `containers` plugin)
- **GPU**: utilization / memory / temperature / fan speed per GPU
- **Uptime**: boot time as a timestamp sensor
- **RAID**: status per device (Glances v4 servers only — the plugin was
  removed in v5)

The integration auto-detects whether the server speaks API v4 or v5 at
setup time; the config entry title shows the detected Glances version.

> **Note:** Glances servers running inside containers (the standard
> `nicolargo/glances` deployment) bind-mount individual *files* — NVIDIA
> driver libraries, `/etc/hostname`, `os-release`, etc. — which Glances
> reports as bogus "filesystems". This integration filters those
> bind-mounted files out, so disk sensors are only created for real
> mount points. When a server reports *no* real mounts at all (its
> container only sees injected files), the underlying host filesystem
> is still exposed as a small **"/host"** disk sensor set (use / size /
> free / use-percent) — one per distinct filesystem — so such servers
> keep usable disk sensors without any extra container configuration.

## Installation

### Via HACS (recommended)

1. HACS → ⋯ menu → **Custom repositories**
2. Add `https://github.com/jtoland11/ha-glances-v5`, category **Integration**
3. Find **Glances v5** in HACS and install it
4. Restart Home Assistant

### Manual

Copy `custom_components/glances_v5/` into your Home Assistant
`config/custom_components/` directory and restart Home Assistant.

## Configuration

1. Make sure the Glances web server is enabled (`glances -w` or
   `GLANCES_OPT=-w` in Docker).
2. In HA: **Settings → Devices & Services → Add Integration → "Glances v5"**.
3. Enter the Glances host, port (default `61208`), and enable SSL /
   SSL verification as appropriate for your server.
4. If your Glances server is password-protected, enter the username and
   password. Generate the password hash on the Glances host with
   `glances --set-password`.

### Notes

- This integration uses its own domain (`glances_v5`) and **coexists** with
  the built-in `glances` integration. Entity unique IDs differ from the core
  integration's, so existing dashboards/automations that reference core
  `glances` entities need to be re-pointed to the new entities.
- Glances 5 servers bind to `127.0.0.1` by default; when running Glances in
  Docker, make sure the web interface is reachable from your HA host
  (the official `nicolargo/glances` image handles this).
- Supported Glances versions: **v4.x and v5.x**. Glances v3 and older are
  not supported.

## Updating

The project lives on two remotes: a self-hosted **Forgejo** instance
(primary) and a **GitHub** mirror that HACS installs from. Push to both
with the helper script (or plain `git push` to each remote):

```bash
scripts/push_all.sh main        # push a branch to both remotes
scripts/push_all.sh --tags      # push branch + tags to both remotes
```

HACS then offers an update for "Glances v5" — install it and restart
Home Assistant.

> Optional: instead of pushing to both remotes, enable a push mirror in
> the Forgejo repo settings (Settings → Mirrors → Add Push Mirror, pointing
> at the GitHub URL). Forgejo 15 has no REST API for mirrors, so this has
> to be configured once in the web UI; afterwards `git push forgejo` alone
> keeps GitHub in sync.

## Development

```bash
python -m venv .venv && source .venv/bin/activate
pip install homeassistant pytest-homeassistant-custom-component ruff

# Unit + integration tests (parsers, API client, config flow, sensor
# platform; fixtures live in tests/fixtures/)
pytest

# Lint
ruff check custom_components tests scripts
ruff format --check custom_components tests scripts

# Validate against a live Glances server (also captures fixtures)
python scripts/live_check.py --host localhost --port 61208
```

## Release notes

- **v0.1.6** — `/host` disk fallback for Glances servers whose container
  reports only bind-mounted files (one small disk sensor set per unique
  underlying filesystem — no container-side changes needed); reverted the
  v0.1.5 disk I/O / network entity restore (the entity set stays small);
  added brand icon assets.
- **v0.1.4** — fixed "Config flow could not be loaded" on HA 2026.12+
  (config-flow schema serialization); the host field trims stray
  whitespace and reports a clear `invalid_host` error when empty.
- **v0.1.3** — bind-mounted *file* noise (container driver libraries,
  `/etc/hostname`, `os-release`, …) no longer creates duplicate
  filesystem sensors.
- **v0.1.2** — the host field trims surrounding whitespace.
- **v0.1.1** — removed the disk I/O and network entities.
- **v0.1.0** — initial release.

## License

MIT — see [LICENSE](LICENSE).