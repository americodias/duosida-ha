# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.0.0] - Unreleased

Requires `duosida-ev` 0.2.3 and Home Assistant 2026.11 or newer. Brings the
design the integration got in its review for Home Assistant core. Entity IDs
and history are kept.

### Before you update

- **Status values are new**, in lowercase: `available`, `preparing`,
  `charging`, `suspended_ev` (was `SuspendedEV`), `suspended_evse` (was
  `Cooling`), `finishing` (was `Finished`), `reserved` (was `Holiday`), and
  the new `inoperative` and `faulted`. An unknown state has no value instead
  of `Unknown`. Update automations and templates that compare the status.
  The UI shows the names translated.
- **Session Time is replaced by Session start**, a timestamp. Automations
  and dashboards that use Session Time need to change.
- **Removed:** the Model, Manufacturer and Firmware sensors (the device page
  shows them) and the L2/L3 voltage and current sensors, which never had
  values. They are removed from the entity registry.

### Changed

- Entries set up by 1.x move to the charger's own device ID on their first
  connection. 1.0 manual setups stored a placeholder ID. The entities, the
  device and the stored settings move with it. The device is now named after
  the entry, so the entry takes the device's name: an entry you renamed gets
  its device's name back (the device keeps a name you gave it).
- If another Duosida charger answers at the configured address, the
  entities become unavailable with "Another charger answered at this
  address", instead of showing that charger's data.
- Entity names are translated into the language of Home Assistant, in
  sentence case. Names you changed stay.
- Setup is a menu: search the network, on each of Home Assistant's network
  adapters, or enter an IP address. Host names and the port field are gone.
- Errors are translated. A charger that can't be reached is logged at info
  level from Home Assistant 2026.12 on. Setup retries wait for the charger
  to accept connections again.
- Temperature and Control pilot voltage are diagnostic entities, and
  Control pilot voltage is disabled by default for new setups. The
  settings (direct mode, stop on disconnect, LED brightness, voltages) are
  configuration entities.
- Translations for all 20 languages are updated.

### Removed

- The `INTEGRATION_CHECKLIST.md` and the copy of the core documentation
  page. The README is the documentation.

## [1.1.0] - 2026-12-03

Requires `duosida-ev` 0.2.3 and Home Assistant 2024.12 or newer.

### Added

- **Install from the Marketplace.** The README links to this repository in
  the Marketplace of Home Assistant 2026.11 and newer, and in HACS on older
  versions.
- Brand images in `brand/`, which Home Assistant 2026.3 and newer shows for
  the integration (#2).
- The `energy.ev_charging` category in the manifest.
- hassfest and HACS validation run on every push.

### Changed

- **One persistent connection.** Built on the async `duosida-ev` 0.2.3. The
  charger pushes its status about every 10 seconds, instead of Home Assistant
  opening a new connection on every poll. The charger accepts only one
  connection and refuses fast reconnects, which caused bursts of
  "unavailable". After a connection loss, reconnect attempts are now spaced
  1 to 5 minutes apart, also across setup retries.
- **Session Time is correct.** Version 0.1 of the library set the charger's
  clock to a fixed date on every connection, so the session time was wrong by
  about a year. A session that started before the upgrade can still show a
  wrong value until it ends.
- **Total Energy comes from the charger's own energy register** instead of
  integrating power in Home Assistant. Its history has a one-time jump at the
  upgrade.
- **Max Charging Current is read from the charger**, so changes made outside
  Home Assistant show up. The charger sometimes ignores this read; then the
  last value set from Home Assistant since Home Assistant started or the
  integration was reloaded, if any, is shown. Each read waits up to 7 s for
  an answer, and an unanswered read is retried after
  1, 2 and 5 minutes, then every 10 minutes. Until the first answered read or
  the first change from Home Assistant, the value is unknown: one remembered
  from before a restart or reload may be out of date.
- **Commands report failures.** If the charger rejects a command, or it can't
  be sent, the action fails with an error instead of failing silently.
  Automations that change settings often may want `continue_on_error`.
- **The charger's single local connection stays taken.** In 1.0 it was free
  between polls; now the mobile app may not connect locally while the
  integration is running. Disable the integration when you need the app.
- **Reload and options changes take about half a minute** before the entities
  are back: the charger keeps a closed connection busy for about 30 seconds,
  and the integration waits for it.
- **Energy Dashboard:** if you use Total Energy as a consumption source, the
  switch to the charger's register counts the difference as consumption in
  the hour of the upgrade. Fix it in Developer tools → Statistics → adjust
  sum.
- The L2/L3 voltage and current sensors (disabled by default) show unknown
  instead of a fixed 0.0; the library doesn't decode them yet.
- Settings are no longer sent to the charger when Home Assistant starts.
- Manual setup reads the device ID from the charger. Manual setups used to get
  a placeholder ID. Existing entries keep their ID, so entity IDs don't change.
- Discovery and manual setup never connect to a charger that is already
  configured (compared by host name and resolved address), so they don't take
  the connection from the running integration.
- The connection is closed cleanly on unload and when Home Assistant stops.
  A connection that stays open but stops sending status is closed and
  reopened.
- `iot_class` is now `local_push`.

### Removed

- The invalid `icon` key in the manifest, and the unused icon files next to
  it.
- The scan interval option, because the status is pushed. The switch debounce
  option stays.
- The Reset Total Energy button: the charger's register can't be reset. The
  entity is removed from the registry on upgrade.
- The device ID and scan interval fields of the manual setup form. The device
  ID is read from the charger.

### Fixed

- The options dialog (Configure) works again on current Home Assistant
  versions.
- The coordinator passes its config entry explicitly, as current Home
  Assistant requires.
- Discovery that finds nothing ends the flow with a message instead of an
  empty form that failed on submit.

## [1.0.0] - 2025-01-21

### Added

- **Local Control**: Direct TCP communication with Duosida EV wall chargers (port 9988), no cloud dependency
- **28 Entities**:
  - 17 sensors (status, voltage, current, power, temperature, energy, etc.)
  - 1 binary sensor (charging status)
  - 3 switches (charging, direct mode, stop on disconnect)
  - 4 number controls (max current, LED brightness, voltage thresholds)
  - 3 buttons (start charging, stop charging, reset total energy)
- **Settings Persistence**: Unknown-first approach - settings persist across restarts without assuming defaults
- **Total Energy Integration**: Calculates lifetime energy consumption using trapezoidal integration
- **Auto-Recovery**: Exponential backoff for connection failures
- **Charging Switch Debounce**: Configurable debounce (5-120s) prevents UI bounce during state transitions
- **Options Flow**: Reconfigure scan interval and switch debounce without removing the integration
- **Config Flow**: Setup wizard with automatic device discovery
- **20 Language Translations**: Full localization support
- **Home Assistant Energy Dashboard**: Compatible total energy sensor

### Technical

- 68 tests with 96% code coverage
- Strict typing with mypy
- Code quality with ruff and black
- Uses `duosida-ev` library (v0.1.3) for charger communication

[1.0.0]: https://github.com/americodias/duosida-ha/releases/tag/v1.0.0
