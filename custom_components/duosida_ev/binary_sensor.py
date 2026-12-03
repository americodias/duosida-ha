"""Binary sensor platform for the Duosida EV Charger integration."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from duosida_ev import ChargerState

from .coordinator import DuosidaConfigEntry, DuosidaCoordinator
from .entity import DuosidaEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DuosidaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Duosida binary sensors."""
    async_add_entities([DuosidaChargingBinarySensor(entry.runtime_data)])


class DuosidaChargingBinarySensor(DuosidaEntity, BinarySensorEntity):
    """Whether the charger is charging the vehicle."""

    _attr_device_class = BinarySensorDeviceClass.BATTERY_CHARGING

    def __init__(self, coordinator: DuosidaCoordinator) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, "charging")

    @property
    def is_on(self) -> bool:
        """Return true while the charger is charging."""
        return self.coordinator.data.state is ChargerState.CHARGING
