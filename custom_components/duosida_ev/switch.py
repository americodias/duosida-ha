"""Switch platform for the Duosida EV Charger integration."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import time
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from duosida_ev import ChargerState

from .coordinator import DuosidaConfigEntry, DuosidaCoordinator
from .entity import DuosidaEntity

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class DuosidaSettingSwitchEntityDescription(SwitchEntityDescription):
    """Describes a switch for a charger setting."""

    set_fn: Callable[[DuosidaCoordinator, bool], Awaitable[None]]


SETTING_SWITCHES: tuple[DuosidaSettingSwitchEntityDescription, ...] = (
    DuosidaSettingSwitchEntityDescription(
        key="direct_mode",
        translation_key="direct_mode",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        set_fn=lambda coordinator, on: coordinator.async_set_direct_mode(on),
    ),
    DuosidaSettingSwitchEntityDescription(
        key="stop_on_disconnect",
        translation_key="stop_on_disconnect",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        set_fn=lambda coordinator, on: coordinator.async_set_stop_on_disconnect(on),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DuosidaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Duosida switches."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            DuosidaChargingSwitch(coordinator),
            *(
                DuosidaSettingSwitch(coordinator, description)
                for description in SETTING_SWITCHES
            ),
        ]
    )


class DuosidaChargingSwitch(DuosidaEntity, SwitchEntity):
    """Start and stop charging.

    The charger takes a while to change state after a command (for example
    Preparing before Charging). For the debounce time set in the options, the
    switch shows the requested state instead of the charger's.
    """

    _attr_translation_key = "charging"

    def __init__(self, coordinator: DuosidaCoordinator) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, "charging")
        self._last_command_time: float | None = None
        self._optimistic_state: bool | None = None

    @property
    def is_on(self) -> bool:
        """Return true if charging, or if charging was just requested."""
        if self._last_command_time is not None and self._optimistic_state is not None:
            elapsed = time.monotonic() - self._last_command_time
            if elapsed < self.coordinator.switch_debounce:
                return self._optimistic_state
            self._last_command_time = None
            self._optimistic_state = None
        return self.coordinator.data.state is ChargerState.CHARGING

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start charging."""
        self._optimistic_state = True
        self._last_command_time = time.monotonic()
        self.async_write_ha_state()
        await self.coordinator.async_start_charging()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop charging."""
        self._optimistic_state = False
        self._last_command_time = time.monotonic()
        self.async_write_ha_state()
        await self.coordinator.async_stop_charging()


class DuosidaSettingSwitch(DuosidaEntity, SwitchEntity):
    """A charger setting that is on or off.

    The charger doesn't report these settings back reliably yet, so the state
    is the last value set from Home Assistant, and unknown before that.
    """

    entity_description: DuosidaSettingSwitchEntityDescription

    def __init__(
        self,
        coordinator: DuosidaCoordinator,
        description: DuosidaSettingSwitchEntityDescription,
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return the last value set from Home Assistant."""
        value: bool | None = self.coordinator.get_setting(self.entity_description.key)
        return value

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the setting on."""
        await self.entity_description.set_fn(self.coordinator, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the setting off."""
        await self.entity_description.set_fn(self.coordinator, False)
