"""The Duosida EV Charger integration."""

from __future__ import annotations

from homeassistant.const import (
    CONF_HOST,
    CONF_PORT,
    EVENT_HOMEASSISTANT_STOP,
    Platform,
)
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers import entity_registry as er

from duosida_ev import DuosidaClient

from .const import (
    CONF_DEVICE_ID,
    CONF_SWITCH_DEBOUNCE,
    DEFAULT_PORT,
    DEFAULT_SWITCH_DEBOUNCE,
    DOMAIN,
    RECONNECT_GATES,
)
from .coordinator import DuosidaConfigEntry, DuosidaCoordinator

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.SWITCH,
]

# Entities of earlier versions that no longer exist.
OBSOLETE_ENTITIES: tuple[tuple[Platform, str], ...] = (
    # 1.0: the charger's own energy register can't be reset.
    (Platform.BUTTON, "reset_energy"),
    # 2.0: replaced by session_start, a duration changed with the clock alone.
    (Platform.SENSOR, "session_time"),
    # 2.0: the library doesn't decode the other phases.
    (Platform.SENSOR, "voltage_l2"),
    (Platform.SENSOR, "voltage_l3"),
    (Platform.SENSOR, "current_l2"),
    (Platform.SENSOR, "current_l3"),
    # 2.0: shown on the device instead.
    (Platform.SENSOR, "model"),
    (Platform.SENSOR, "manufacturer"),
    (Platform.SENSOR, "firmware"),
)


async def async_setup_entry(hass: HomeAssistant, entry: DuosidaConfigEntry) -> bool:
    """Set up a Duosida charger from a config entry.

    The coordinator's shutdown, which Home Assistant runs on unload and when
    setup fails, closes the session; the charger accepts only one.
    """
    _async_remove_obsolete_entities(hass, entry)
    coordinator = DuosidaCoordinator(
        hass,
        entry,
        DuosidaClient(entry.data[CONF_HOST], entry.data.get(CONF_PORT, DEFAULT_PORT)),
        entry.options.get(CONF_SWITCH_DEBOUNCE, DEFAULT_SWITCH_DEBOUNCE),
    )
    await coordinator.async_load_stored_settings()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    async def _async_stop(_event: Event) -> None:
        await coordinator.async_disconnect()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_stop)
    )
    entry.async_on_unload(entry.add_update_listener(async_update_options))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


def _async_remove_obsolete_entities(
    hass: HomeAssistant, entry: DuosidaConfigEntry
) -> None:
    registry = er.async_get(hass)
    device_id = entry.data[CONF_DEVICE_ID]
    for platform, key in OBSOLETE_ENTITIES:
        if entity_id := registry.async_get_entity_id(
            platform, DOMAIN, f"{device_id}_{key}"
        ):
            registry.async_remove(entity_id)


async def async_update_options(hass: HomeAssistant, entry: DuosidaConfigEntry) -> None:
    """Reload the integration when its options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: DuosidaConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: DuosidaConfigEntry) -> None:
    """Forget the reconnect state of a removed charger, once it has expired.

    Unloading just closed the session; keeping the gate until it expires stops
    an immediate re-add from connecting while the charger still holds it.
    """
    gates = hass.data.get(DOMAIN, {}).get(RECONNECT_GATES, {})
    if (gate := gates.get(entry.data[CONF_HOST])) and gate.wait_time() == 0:
        del gates[entry.data[CONF_HOST]]
