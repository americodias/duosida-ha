# Duosida EV Charger: Home Assistant custom integration

Custom integration, domain `duosida_ev`, for local control of Duosida EV wall
chargers over TCP 9988, published through the Home Assistant Marketplace
(HACS). It is built on the `duosida-ev` library (PyPI, async since 0.2.0), with
sensor, binary_sensor, switch, number and button platforms. Version 2.0 brings
the design reviewed for Home Assistant core (sensor only; core stopped taking
new integrations on 2026-12-01, so that submission is closed).

## Architecture

- **One persistent session per config entry** (`DuosidaClient`). The charger
  pushes its status about every 10 s. A client listener feeds
  `coordinator.async_set_updated_data`, so entities update without polling.
- **The coordinator refresh (30 s) is only a watchdog.** Pushes reset its timer.
  When the session drops, the refresh reconnects through `ReconnectGate`
  (backoff 60/120/300 s). The gate lives in `hass.data[DOMAIN]` so it survives
  config entry setup retries.
- **The charger accepts ONE TCP session**, stays busy ~30 s after a close, and
  refuses fast reconnects or abrupt (RST) closes, sometimes for minutes.
  Never open a second session:
  - the config flow skips configured hosts before any TCP identify;
  - a failed first refresh closes the session;
  - unload and `homeassistant_stop` disconnect cleanly.
- `coordinator.data` is the library's `ChargerStatus`, `coordinator.info` its
  `ChargerInfo`, and the coordinator is `entry.runtime_data`.
- Errors are translated (`translations/en.json` → `exceptions`). A charger
  that can't be reached raises `UpdateFailedUnreachable` (info level from HA
  2026.12; on 2026.11 the import falls back to `UpdateFailed`). Failed
  connections pass the gate's delay as `retry_after`, so setup retries wait
  for the gate too.
- **Settings:**
  - `max_current` is read back with `get_configuration`, the newer of the
    last read and the last write is shown. Before either happens in this
    run it is unknown: the stored value from an earlier run may be stale.
    It is still saved on writes, because 1.0 reads it from the store.
    The read runs from a timer 3 s after a status push, never inside the
    listener, and waits up to 7 s (`get_configuration(timeout=7)`: 4 sends;
    commands keep the library's 5 s). Reads happen once per session, then every 10 min. A read with
    no answer is retried as a new request (new message id) after
    60/120/300 s, then every 10 min.
  - The charger silently ignores some reads, cause unknown. It TCP-ACKs the
    request and never answers. A capture of the vendor app shows its read
    ignored too, and same-id resends don't always help (the app's or the library's);
  - the rest is the last value written from HA, kept in `Store`
    `duosida_ev.<device_id>`. Unknown keys in that store, such as the 1.0
    energy integration, are preserved, so downgrading loses nothing;
  - settings are **never** written on startup;
  - there is no read-back after a write: load-management automations write
    `max_current` every minute or so, and the command's answer is the
    confirmation.
- Commands raise `HomeAssistantError` when the charger rejects them or the
  session is down.
- Total energy is the charger's own register (`ChargerStatus.total_energy`).

## Compatibility with existing installs

- **Never change** entity `unique_id`s (`{device_id}_{key}`, where `key` is
  the description key, for example `state` for the status sensor and
  `max_current_control` for the current slider) or the status option values,
  without a migration and a "Before you update" entry in the changelog.
  User automations depend on them.
- Entries with `minor_version` 1 were set up by 1.x, and 1.0 manual setups
  stored a placeholder `device_id` (`"test"`). On the first connection the
  coordinator adopts the charger's ID (`_async_adopt_device_id`): entity and
  device registry entries and the settings store move, the entity IDs and
  the device name stay, and the entry goes to `VERIFIED_MINOR_VERSION`. A
  verified entry refuses another charger at its address
  (`unexpected_device`).
- Entities of earlier versions are removed at setup: `OBSOLETE_ENTITIES` in
  `__init__.py`.
- 1.x entries may still have `port` and `scan_interval` in data/options:
  `port` is honoured, `scan_interval` ignored.

## Development

```bash
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python 'pytest-homeassistant==2026.12.0' \
  'duosida-ev==0.2.3' pytest-cov mypy
# unreleased library changes: uv pip install --python .venv/bin/python -e ../duosida-ev

.venv/bin/python -m pytest -q -p no:cacheprovider --cov=custom_components.duosida_ev
uvx ruff@0.14.5 check custom_components tests
uvx black@25.11.0 --check custom_components tests
.venv/bin/python -m mypy custom_components/duosida_ev
```

- The oldest supported Home Assistant is 2026.11 (`hacs.json`). Its venv is
  `.venv-ha2026.11` (`pytest-homeassistant==2026.11.0`); run pytest there with
  `-p no:respx`, or that release fails importing `httpx` before
  `homeassistant`. mypy runs against 2026.12; on 2026.11 it flags the
  `UpdateFailedUnreachable` fallback, as expected.
- `pytest-homeassistant-custom-component` stopped at HA 2026.10; Home
  Assistant now publishes `pytest-homeassistant`, which loads as a pytest
  plugin by itself.
- The tests use a fake client (`tests/conftest.py`) that returns the real
  `duosida_ev` model objects, so library model changes break the tests.
- Translations: `translations/en.json` is the source (custom integrations
  have no `strings.json`); the other 19 languages carry the same keys.
- One test: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_coordinator.py::test_push_updates_entities`.

## Releasing

1. The required `duosida-ev` version must be on PyPI first. HA and HACS
   install it from there.
2. Bump `manifest.json` `requirements` and `version`, `pyproject.toml`, and
   `CHANGELOG.md`.
3. Set `homeassistant` in `hacs.json` to the oldest Home Assistant tested.
4. Tag `vX.Y.Z` and create a GitHub release: the Marketplace and HACS take
   the version from it. The release notes are what users see in **Settings**
   > **Updates**: start with what they must do before updating.

## Notes

- LED brightness accepts only 0, 1 and 3. A V2.5 unit accepted level 3 in
  testing, while another project reports rejections on V2.5. A rejection is
  shown to the user as an error.
- The direct mode / plug-and-charge field in the configuration is not
  verified yet. When the library exposes it, read it back instead of storing it.
- **No private data in this repository**: no real IPs, serials/device IDs or
  MACs. Use `192.168.1.100` and `0300000000000000000` in examples and tests.
