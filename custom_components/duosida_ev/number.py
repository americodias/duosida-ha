"""Number platform for the Duosida EV Charger integration."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import (
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import DuosidaConfigEntry, DuosidaCoordinator
from .entity import DuosidaEntity

PARALLEL_UPDATES = 1


def _led_level(value: float) -> int:
    """The charger accepts levels 0, 1 and 3; 2 on the slider means 1."""
    level = int(value)
    return 1 if level == 2 else level


@dataclass(frozen=True, kw_only=True)
class DuosidaNumberEntityDescription(NumberEntityDescription):
    """Describes a number for a charger setting."""

    setting: str
    set_fn: Callable[[DuosidaCoordinator, float], Awaitable[None]]


NUMBERS: tuple[DuosidaNumberEntityDescription, ...] = (
    DuosidaNumberEntityDescription(
        key="max_current_control",
        translation_key="max_current",
        setting="max_current",
        native_min_value=6,
        native_max_value=32,
        native_step=1,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        mode=NumberMode.SLIDER,
        set_fn=lambda coordinator, value: coordinator.async_set_max_current(int(value)),
    ),
    DuosidaNumberEntityDescription(
        key="led_brightness",
        translation_key="led_brightness",
        setting="led_brightness",
        native_min_value=0,
        native_max_value=3,
        native_step=1,
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        set_fn=lambda coordinator, value: coordinator.async_set_led_brightness(
            _led_level(value)
        ),
    ),
    DuosidaNumberEntityDescription(
        key="max_voltage",
        translation_key="max_voltage",
        setting="max_voltage",
        native_min_value=265,
        native_max_value=290,
        native_step=1,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        set_fn=lambda coordinator, value: coordinator.async_set_max_voltage(int(value)),
    ),
    DuosidaNumberEntityDescription(
        key="min_voltage",
        translation_key="min_voltage",
        setting="min_voltage",
        native_min_value=70,
        native_max_value=110,
        native_step=1,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        set_fn=lambda coordinator, value: coordinator.async_set_min_voltage(int(value)),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DuosidaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Duosida numbers."""
    coordinator = entry.runtime_data
    async_add_entities(
        DuosidaNumber(coordinator, description) for description in NUMBERS
    )


class DuosidaNumber(DuosidaEntity, NumberEntity):
    """A numeric charger setting.

    The maximum current is read back from the charger. The other settings
    aren't reported back reliably yet: they show the last value set from Home
    Assistant, and are unknown before that.
    """

    entity_description: DuosidaNumberEntityDescription

    def __init__(
        self,
        coordinator: DuosidaCoordinator,
        description: DuosidaNumberEntityDescription,
    ) -> None:
        """Initialize the number."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | None:
        """Return the setting's value, or None while unknown."""
        value: float | None = self.coordinator.get_setting(
            self.entity_description.setting
        )
        return value

    async def async_set_native_value(self, value: float) -> None:
        """Write the setting to the charger."""
        await self.entity_description.set_fn(self.coordinator, value)
