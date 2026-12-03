"""Tests for the sensors."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from homeassistant.const import STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant.common import MockConfigEntry

from .conftest import FakeDuosidaClient, entity


@pytest.mark.usefixtures("init_integration")
@pytest.mark.parametrize(
    ("key", "expected"),
    [
        pytest.param("status", "charging", id="status"),
        pytest.param("voltage", "230.0", id="voltage"),
        pytest.param("current", "16.0", id="current"),
        pytest.param("power", "3680.0", id="power"),
        pytest.param("temperature", "35.0", id="temperature"),
        pytest.param("session_energy", "5.5", id="session_energy"),
        pytest.param("total_energy", "527.4", id="total_energy_register"),
    ],
)
async def test_sensor_values(hass: HomeAssistant, key: str, expected: str) -> None:
    """Each sensor shows the value from the charger's status."""
    assert hass.states.get(entity("sensor", key)).state == expected


@pytest.mark.parametrize(
    ("raw_state", "expected"),
    [
        pytest.param(0, "available", id="available"),
        pytest.param(1, "preparing", id="preparing"),
        pytest.param(2, "charging", id="charging"),
        pytest.param(3, "suspended_evse", id="suspended_evse"),
        pytest.param(4, "suspended_ev", id="suspended_ev"),
        pytest.param(5, "finishing", id="finishing"),
        pytest.param(6, "reserved", id="reserved"),
        pytest.param(7, "inoperative", id="unavailable_is_reserved_in_ha"),
        pytest.param(8, "faulted", id="faulted"),
        pytest.param(9, STATE_UNKNOWN, id="unknown_code"),
    ],
)
async def test_status(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    client: FakeDuosidaClient,
    raw_state: int,
    expected: str,
) -> None:
    """The status follows the OCPP connector state."""
    client.push(raw_state=raw_state)
    await hass.async_block_till_done()
    assert hass.states.get(entity("sensor", "status")).state == expected


async def test_session_start(
    hass: HomeAssistant, init_integration: MockConfigEntry, client: FakeDuosidaClient
) -> None:
    """The session start follows the charger, not the time of the push."""
    start = datetime(2026, 11, 7, 0, 22, tzinfo=UTC)
    client.push(session_start=start, received_at=start + timedelta(minutes=30))
    await hass.async_block_till_done()
    assert (
        hass.states.get(entity("sensor", "session_start")).state
        == "2026-11-07T00:22:00+00:00"
    )

    client.push(raw_state=0, session_start=None)
    await hass.async_block_till_done()
    assert hass.states.get(entity("sensor", "session_start")).state == STATE_UNKNOWN


@pytest.mark.usefixtures("init_integration")
async def test_control_pilot_voltage_is_a_disabled_diagnostic(
    hass: HomeAssistant, entity_registry: er.EntityRegistry
) -> None:
    """New installs get the control pilot voltage disabled."""
    entry = entity_registry.async_get(entity("sensor", "control_pilot_voltage"))
    assert entry is not None
    assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert entry.entity_category == "diagnostic"
