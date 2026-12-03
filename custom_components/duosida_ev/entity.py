"""Base entity for the Duosida EV Charger integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_DEVICE_ID, DOMAIN
from .coordinator import DuosidaCoordinator


class DuosidaEntity(CoordinatorEntity[DuosidaCoordinator]):
    """Base class for Duosida entities."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: DuosidaCoordinator, key: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        device_id: str = entry.data[CONF_DEVICE_ID]
        info = coordinator.info
        self._attr_unique_id = f"{device_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            manufacturer=info.manufacturer or "Duosida",
            model=info.model or None,
            name=entry.title,
            serial_number=device_id,
            sw_version=info.firmware or None,
        )
