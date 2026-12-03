"""Button platform for the Duosida EV Charger integration."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import DuosidaConfigEntry, DuosidaCoordinator
from .entity import DuosidaEntity

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class DuosidaButtonEntityDescription(ButtonEntityDescription):
    """Describes a Duosida button entity."""

    press_fn: Callable[[DuosidaCoordinator], Awaitable[None]]


BUTTONS: tuple[DuosidaButtonEntityDescription, ...] = (
    DuosidaButtonEntityDescription(
        key="start",
        translation_key="start_charging",
        press_fn=lambda coordinator: coordinator.async_start_charging(),
    ),
    DuosidaButtonEntityDescription(
        key="stop",
        translation_key="stop_charging",
        press_fn=lambda coordinator: coordinator.async_stop_charging(),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DuosidaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Duosida buttons."""
    coordinator = entry.runtime_data
    async_add_entities(
        DuosidaButton(coordinator, description) for description in BUTTONS
    )


class DuosidaButton(DuosidaEntity, ButtonEntity):
    """A button that sends a command to the charger."""

    entity_description: DuosidaButtonEntityDescription

    def __init__(
        self,
        coordinator: DuosidaCoordinator,
        description: DuosidaButtonEntityDescription,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        """Send the command."""
        await self.entity_description.press_fn(self.coordinator)
