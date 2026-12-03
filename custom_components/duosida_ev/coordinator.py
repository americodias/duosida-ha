"""Data update coordinator for the Duosida EV Charger integration.

The coordinator keeps one persistent session with the charger. The charger
pushes its status about every 10 s; each new status updates all entities.

The periodic refresh is a watchdog. While pushes arrive it never runs (each
push resets its timer). When the session is down it reconnects, and when the
session stays silent it closes it so the next refresh can reconnect.

The charger accepts a single session, keeps it busy for a while after any
close and refuses fast reconnects. ``ReconnectGate`` (one per host, shared
with the config flow) decides when the next connection may be opened.

Config entries set up by 1.x may carry a device ID typed by hand or a
placeholder. The first connection after the upgrade adopts the charger's own
ID; from then on, another charger at the address is an error.

Settings are written to the charger, which confirms or rejects each write.
The maximum current is also read back from the charger (once per session,
then every 10 minutes, sooner after a read without answer). The other
settings are not read back reliably yet, so the integration remembers the
last value written from Home Assistant. It never writes settings on its own
(for example on startup).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import math
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from duosida_ev import (
    ChargerConfiguration,
    ChargerInfo,
    ChargerStatus,
    CommandRejectedError,
    DuosidaClient,
    DuosidaError,
    DuosidaTimeoutError,
)

from .const import (
    CONF_DEVICE_ID,
    CONFIGURATION_READ_DELAY,
    CONFIGURATION_READ_TIMEOUT,
    CONFIGURATION_REFRESH_INTERVAL,
    CONFIGURATION_RETRY_BACKOFF,
    DOMAIN,
    NAME,
    RECONNECT_BACKOFF,
    RECONNECT_GATES,
    SESSION_RELEASE_DELAY,
    SILENT_REFRESHES_BEFORE_RECONNECT,
    STATUS_TIMEOUT,
    WATCHDOG_INTERVAL,
)

try:
    from homeassistant.helpers.update_coordinator import UpdateFailedUnreachable
except ImportError:  # Home Assistant 2026.11: logged at error level, not info
    UpdateFailedUnreachable = UpdateFailed  # type: ignore[assignment,misc]

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1

# Entries with a lower minor version were set up by 1.x, and their device ID
# was not always read from the charger.
VERIFIED_MINOR_VERSION = 2

type DuosidaConfigEntry = ConfigEntry[DuosidaCoordinator]


@dataclass
class ReconnectGate:
    """When the next connection to one charger may be opened."""

    failures: int = 0
    next_attempt: float = 0.0

    def wait_time(self) -> float:
        """Seconds until the next attempt is allowed."""
        return max(0.0, self.next_attempt - time.monotonic())

    def failed(self) -> int:
        """Record a failed attempt and return the delay before the next one."""
        delay = RECONNECT_BACKOFF[min(self.failures, len(RECONNECT_BACKOFF) - 1)]
        self.failures += 1
        self.next_attempt = max(self.next_attempt, time.monotonic() + delay)
        return delay

    def closed(self) -> None:
        """A session just ended; the charger keeps it busy for a while."""
        self.next_attempt = max(
            self.next_attempt, time.monotonic() + SESSION_RELEASE_DELAY
        )

    def succeeded(self) -> None:
        """A session delivered a status: reset the backoff."""
        self.failures = 0
        self.next_attempt = 0.0


def get_reconnect_gate(hass: HomeAssistant, host: str) -> ReconnectGate:
    """The gate for a charger, kept across setups, reloads and config flows."""
    gates: dict[str, ReconnectGate] = hass.data.setdefault(DOMAIN, {}).setdefault(
        RECONNECT_GATES, {}
    )
    return gates.setdefault(host, ReconnectGate())


class DuosidaCoordinator(DataUpdateCoordinator[ChargerStatus]):
    """Keep one session with the charger and share its pushed status."""

    config_entry: DuosidaConfigEntry
    info: ChargerInfo

    def __init__(
        self,
        hass: HomeAssistant,
        entry: DuosidaConfigEntry,
        client: DuosidaClient,
        switch_debounce: int,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=WATCHDOG_INTERVAL),
        )
        self.client = client
        self.switch_debounce = switch_debounce
        self._gate = get_reconnect_gate(hass, client.host)
        self._store = self._settings_store(entry.data[CONF_DEVICE_ID])
        # Unknown keys (such as the 1.0 energy integration state) are kept as
        # they are, so going back to an older version loses nothing.
        self._stored_settings: dict[str, Any] = {}
        self._configuration: ChargerConfiguration | None = None
        self._configuration_read_at: float | None = None
        # When the next read is due (None: now), and how many in a row got
        # no answer. A new session resets both.
        self._configuration_next_at: float | None = None
        self._configuration_failures = 0
        self._configuration_reading = False
        self._cancel_configuration_read: CALLBACK_TYPE | None = None
        self._last_push_at = 0.0
        self._written_at: dict[str, float] = {}
        # The client keeps its last status after a disconnect and notifies on
        # every change; only a status object not seen before is published.
        self._last_status: ChargerStatus | None = None
        self._silent_refreshes = 0
        self._remove_listener = client.add_listener(self._handle_client_update)

    def _settings_store(self, device_id: str) -> Store[dict[str, Any]]:
        return Store(self.hass, STORAGE_VERSION, f"{DOMAIN}.{device_id}")

    @staticmethod
    def _update_failed(
        error_class: type[UpdateFailed],
        translation_key: str,
        retry_after: float | None = None,
        **placeholders: Any,
    ) -> UpdateFailed:
        """An update error, translated; retry_after spaces out setup retries."""
        return error_class(
            translation_domain=DOMAIN,
            translation_key=translation_key,
            translation_placeholders={
                key: str(math.ceil(value)) for key, value in placeholders.items()
            },
            retry_after=retry_after,
        )

    # ------------------------------------------------------------ lifecycle

    async def async_load_stored_settings(self) -> None:
        """Load the settings remembered from earlier writes."""
        self._stored_settings = await self._store.async_load() or {}

    async def _async_update_data(self) -> ChargerStatus:
        """Watchdog: reconnect if needed and return a current status."""
        reconnected = False
        if not self.client.connected:
            await self._async_connect()
            reconnected = True
        try:
            if reconnected:
                # A status from before the reconnect would look current.
                status = await self.client.wait_for_status(timeout=STATUS_TIMEOUT)
            else:
                status = await self.client.get_status(
                    max_age=WATCHDOG_INTERVAL, timeout=STATUS_TIMEOUT
                )
        except DuosidaError as err:
            delay = self._gate.failed() if reconnected else None
            await self._async_handle_silence()
            if isinstance(err, DuosidaTimeoutError):
                raise self._update_failed(UpdateFailed, "no_status", delay) from err
            raise self._update_failed(
                UpdateFailedUnreachable, "connection_lost", delay
            ) from err
        self._gate.succeeded()
        self._silent_refreshes = 0
        self._last_status = status
        if reconnected:
            # The status the charger pushed after connecting.
            self._last_push_at = time.monotonic()
        self._schedule_configuration_read()
        return status

    async def _async_connect(self) -> None:
        if (wait := self._gate.wait_time()) > 0:
            raise self._update_failed(
                UpdateFailedUnreachable, "reconnect_wait", wait, seconds=wait
            )
        try:
            info = await self.client.connect()
        except DuosidaError as err:
            delay = self._gate.failed()
            raise self._update_failed(
                UpdateFailedUnreachable, "cannot_connect", delay, seconds=delay
            ) from err
        await self._async_check_device(info)
        self.info = info
        self._configuration_next_at = None
        self._configuration_failures = 0

    async def _async_check_device(self, info: ChargerInfo) -> None:
        """Make sure the configured charger answered, adopting its ID once."""
        entry = self.config_entry
        if entry.minor_version >= VERIFIED_MINOR_VERSION:
            if info.device_id == entry.data[CONF_DEVICE_ID]:
                return
        else:
            other = self.hass.config_entries.async_entry_for_domain_unique_id(
                DOMAIN, info.device_id
            )
            if other is None or other.entry_id == entry.entry_id:
                await self._async_adopt_device_id(info.device_id)
                return
        await self.client.disconnect()
        raise self._update_failed(
            UpdateFailed, "unexpected_device", self._gate.failed()
        )

    async def _async_adopt_device_id(self, device_id: str) -> None:
        """Move an entry set up by 1.x to the charger's own ID.

        The entity and device registry entries move with it, so entity IDs
        and history are kept. The device keeps its name.
        """
        entry = self.config_entry
        old_id: str = entry.data[CONF_DEVICE_ID]
        device_registry = dr.async_get(self.hass)
        device = device_registry.async_get_device_by_identifier(
            (DOMAIN, old_id), entry.entry_id
        )
        if device_id != old_id:
            entity_registry = er.async_get(self.hass)
            for entity_entry in er.async_entries_for_config_entry(
                entity_registry, entry.entry_id
            ):
                key = entity_entry.unique_id.removeprefix(f"{old_id}_")
                if key != entity_entry.unique_id:
                    entity_registry.async_update_entity(
                        entity_entry.entity_id, new_unique_id=f"{device_id}_{key}"
                    )
            if device is not None:
                device_registry.async_update_device(
                    device.id, new_identifiers={(DOMAIN, device_id)}
                )
            store = self._settings_store(device_id)
            await store.async_save(self._stored_settings)
            await self._store.async_remove()
            self._store = store
            _LOGGER.info(
                "Moved the charger at %s from device ID %s to its own ID %s",
                entry.data[CONF_HOST],
                old_id,
                device_id,
            )
        # 1.x named the device "<NAME> <host>"; it is now named after the
        # entry, so the entry takes the device's name.
        title = entry.title
        if device is not None and device.name:
            title = device.name
        elif title == f"Duosida {entry.data[CONF_HOST]}":
            title = f"{NAME} {entry.data[CONF_HOST]}"
        self.hass.config_entries.async_update_entry(
            entry,
            title=title,
            unique_id=device_id,
            data={**entry.data, CONF_DEVICE_ID: device_id},
            minor_version=VERIFIED_MINOR_VERSION,
        )

    async def _async_handle_silence(self) -> None:
        """Close a session that stays connected but sends no status.

        Keepalives can hold a session open after the charger stopped pushing
        status; closing it lets the next refresh reconnect.
        """
        if not self.client.connected:
            return
        self._silent_refreshes += 1
        if self._silent_refreshes >= SILENT_REFRESHES_BEFORE_RECONNECT:
            self._silent_refreshes = 0
            await self.client.disconnect()

    @callback
    def _handle_client_update(self) -> None:
        """Called by the client on every status push or connection change."""
        if not self.client.connected:
            self._gate.closed()
            self._cancel_scheduled_configuration_read()
            if self.data is not None and self.last_update_success:
                self.async_set_update_error(
                    self._update_failed(UpdateFailedUnreachable, "connection_lost")
                )
            return
        # The first refresh publishes the first status. After that, only the
        # configured charger's pushes are published: after a reconnect,
        # another charger may answer until the refresh refuses it.
        if self.data is None or (
            self.client.device_id != self.config_entry.data[CONF_DEVICE_ID]
        ):
            return
        status = self.client.status
        if status is None or status is self._last_status:
            return
        self._last_status = status
        self._last_push_at = time.monotonic()
        self._silent_refreshes = 0
        if not self.last_update_success:
            # Publishing ends the error before the refresh can log a recovery.
            _LOGGER.info("The charger is sending its status again")
        self.async_set_updated_data(status)
        self._schedule_configuration_read()

    async def async_disconnect(self) -> None:
        """Close the session cleanly. Safe to call more than once."""
        self._remove_listener()
        self._cancel_scheduled_configuration_read()
        was_connected = self.client.connected
        await self.client.disconnect()
        # Only a session that was open keeps the charger busy; a setup retry
        # that never connected must not push the next attempt further away.
        if was_connected:
            self._gate.closed()

    async def async_shutdown(self) -> None:
        """Stop the watchdog and close the session (unload, failed setup)."""
        await super().async_shutdown()
        await self.async_disconnect()

    # ------------------------------------------------------------ settings

    def get_setting(self, key: str) -> Any:
        """Value of a charger setting: the newer of the last read and last write.

        Only the maximum current is read back (the other configuration fields
        are not verified yet); the rest is the last value written from HA.
        The maximum current is unknown until it is read or written in this
        run: a value stored by an earlier run may be stale (the vendor app
        or the CLI can change it in the meantime).
        """
        if key == "max_current":
            configuration = self._configuration
            read = configuration.max_current if configuration is not None else None
            read_at = self._configuration_read_at or 0.0
            written_at = self._written_at.get(key)
            if read is not None and read_at > (written_at or 0.0):
                return int(read)
            if written_at is None:
                return None
            # Written in this run: _async_set stored it with _written_at.
        return self._stored_settings.get(key)

    @callback
    def _schedule_configuration_read(self) -> None:
        """Read the configuration a few seconds from now, if a read is due.

        Never straight from the status push: the charger ignores some reads,
        and a read sent between pushes is one variable fewer.
        """
        if (
            self._configuration_reading
            or self._cancel_configuration_read is not None
            or (
                self._configuration_next_at is not None
                and time.monotonic() < self._configuration_next_at
            )
        ):
            return
        self._cancel_configuration_read = async_call_later(
            self.hass, CONFIGURATION_READ_DELAY, self._start_configuration_read
        )

    @callback
    def _start_configuration_read(self, _now: datetime) -> None:
        # A drop or unload cancels the timer, so the session is still open.
        self._cancel_configuration_read = None
        if self._configuration_reading:
            return
        self.config_entry.async_create_background_task(
            self.hass,
            self._async_refresh_configuration_in_background(),
            f"{DOMAIN} configuration read",
        )

    @callback
    def _cancel_scheduled_configuration_read(self) -> None:
        if self._cancel_configuration_read is not None:
            self._cancel_configuration_read()
            self._cancel_configuration_read = None

    async def _async_refresh_configuration(self) -> bool:
        """Read the configuration; return whether the charger answered.

        A read without answer is retried sooner (CONFIGURATION_RETRY_BACKOFF),
        each time as a new request: the library's resends reuse the message
        id, and the charger has ignored those too.
        """
        attempt = self._configuration_failures + 1
        since_push = time.monotonic() - self._last_push_at
        # Overwritten below; it only stays if the library raises something
        # unexpected, which then can't turn into one read per push.
        self._configuration_next_at = time.monotonic() + CONFIGURATION_REFRESH_INTERVAL
        self._configuration_reading = True
        try:
            configuration = await self.client.get_configuration(
                timeout=CONFIGURATION_READ_TIMEOUT
            )
        except DuosidaError as err:
            self._configuration_failures += 1
            delay = (
                CONFIGURATION_RETRY_BACKOFF[self._configuration_failures - 1]
                if self._configuration_failures <= len(CONFIGURATION_RETRY_BACKOFF)
                else CONFIGURATION_REFRESH_INTERVAL
            )
            self._configuration_next_at = time.monotonic() + delay
            _LOGGER.debug(
                "No configuration from the charger (attempt %s, %.1f s after a "
                "status push): %s; next attempt in %s s",
                attempt,
                since_push,
                err,
                delay,
            )
            return False
        finally:
            self._configuration_reading = False
        self._configuration = configuration
        self._configuration_read_at = time.monotonic()
        self._configuration_failures = 0
        self._configuration_next_at = (
            self._configuration_read_at + CONFIGURATION_REFRESH_INTERVAL
        )
        _LOGGER.debug(
            "Read the charger configuration (attempt %s, %.1f s after a status push)",
            attempt,
            since_push,
        )
        return True

    async def _async_refresh_configuration_in_background(self) -> None:
        try:
            answered = await self._async_refresh_configuration()
        except Exception:  # background task: log it instead of losing it
            _LOGGER.exception("Unexpected error reading the charger configuration")
            return
        if answered:
            self.async_update_listeners()

    # ------------------------------------------------------------ commands

    async def _async_command(self, command: Callable[[], Awaitable[Any]]) -> None:
        if not self.client.connected:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="not_connected"
            )
        try:
            await command()
        except CommandRejectedError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_rejected",
                translation_placeholders={"status": err.status_name},
            ) from err
        except DuosidaError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"error": str(err)},
            ) from err

    async def _async_set(
        self,
        key: str,
        value: Any,
        command: Callable[[], Awaitable[Any]],
    ) -> None:
        await self._async_command(command)
        # The charger's answer to the command is the confirmation; no read-back
        # (load-management automations write the current every minute or so).
        self._stored_settings[key] = value
        self._written_at[key] = time.monotonic()
        await self._store.async_save(self._stored_settings)
        self.async_update_listeners()

    async def async_start_charging(self) -> None:
        """Ask the charger to start charging; the state follows in a push."""
        await self._async_command(self.client.start_charging)

    async def async_stop_charging(self) -> None:
        """Ask the charger to stop charging; the state follows in a push."""
        await self._async_command(self.client.stop_charging)

    async def async_set_max_current(self, current: int) -> None:
        """Set the maximum charging current (6-32 A)."""
        await self._async_set(
            "max_current",
            current,
            lambda: self.client.set_max_current(current),
        )

    async def async_set_led_brightness(self, level: int) -> None:
        """Set the LED brightness (0 off, 1 low, 3 high)."""
        await self._async_set(
            "led_brightness",
            level,
            lambda: self.client.set_led_brightness(level),
        )

    async def async_set_direct_mode(self, enabled: bool) -> None:
        """Turn plug-and-charge (direct work mode) on or off."""
        await self._async_set(
            "direct_mode",
            enabled,
            lambda: self.client.set_direct_work_mode(enabled),
        )

    async def async_set_stop_on_disconnect(self, enabled: bool) -> None:
        """Choose whether the session ends when the vehicle unplugs."""
        await self._async_set(
            "stop_on_disconnect",
            enabled,
            lambda: self.client.set_stop_on_disconnect(enabled),
        )

    async def async_set_max_voltage(self, voltage: int) -> None:
        """Set the over-voltage limit (265-290 V)."""
        await self._async_set(
            "max_voltage",
            voltage,
            lambda: self.client.set_max_voltage(voltage),
        )

    async def async_set_min_voltage(self, voltage: int) -> None:
        """Set the under-voltage limit (70-110 V)."""
        await self._async_set(
            "min_voltage",
            voltage,
            lambda: self.client.set_min_voltage(voltage),
        )
