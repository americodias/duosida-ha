"""Tests for setting up and unloading the integration."""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import patch

from duosida_ev import ChargerInfo, DuosidaConnectionError, DuosidaTimeoutError
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.const import CONF_HOST, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.update_coordinator import UpdateFailed
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.duosida_ev import OBSOLETE_ENTITIES
from custom_components.duosida_ev.const import (
    CONF_DEVICE_ID,
    CONF_SWITCH_DEBOUNCE,
    DEFAULT_PORT,
    DOMAIN,
    NAME,
    RECONNECT_BACKOFF,
    RECONNECT_GATES,
    SESSION_RELEASE_DELAY,
)
from custom_components.duosida_ev.coordinator import (
    VERIFIED_MINOR_VERSION,
    UpdateFailedUnreachable,
)

from .conftest import (
    DEVICE_ID,
    ENTITY_PREFIX,
    HOST,
    MOCK_INFO,
    FakeClock,
    FakeDuosidaClient,
    entity,
)

# Before Home Assistant 2026.12, an unreachable charger is logged as an error.
UNREACHABLE_LEVEL = (
    logging.ERROR if UpdateFailedUnreachable is UpdateFailed else logging.INFO
)


async def test_setup_connects_once_and_creates_entities(
    hass: HomeAssistant, init_integration: MockConfigEntry, client: FakeDuosidaClient
) -> None:
    """One session is opened and the entities get its data."""
    assert init_integration.state is ConfigEntryState.LOADED
    assert client.connect_calls == 1
    assert client.connected
    assert hass.states.get(entity("sensor", "status")).state == "charging"


async def test_unload_closes_the_session(
    hass: HomeAssistant, init_integration: MockConfigEntry, client: FakeDuosidaClient
) -> None:
    """Unloading disconnects from the charger (coordinator shutdown)."""
    assert await hass.config_entries.async_unload(init_integration.entry_id)
    await hass.async_block_till_done()
    assert init_integration.state is ConfigEntryState.NOT_LOADED
    assert not client.connected
    assert client.disconnect_calls == 1


async def test_home_assistant_stop_closes_the_session(
    hass: HomeAssistant, init_integration: MockConfigEntry, client: FakeDuosidaClient
) -> None:
    """Stopping Home Assistant closes the session cleanly."""
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert not client.connected
    assert client.disconnect_calls >= 1


async def test_reload_waits_for_the_charger_to_release_the_session(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    client: FakeDuosidaClient,
    clock: FakeClock,
) -> None:
    """A reload waits for the old session, and HA's retries don't extend that."""
    await hass.config_entries.async_reload(init_integration.entry_id)
    await hass.async_block_till_done()
    assert client.connect_calls == 1
    assert init_integration.state is ConfigEntryState.SETUP_RETRY

    # Home Assistant retries after 5 and 10 more seconds; neither connects
    # nor pushes the gate further away.
    for seconds in (5, 10):
        clock.advance(seconds)
        await hass.config_entries.async_reload(init_integration.entry_id)
        await hass.async_block_till_done()
        assert client.connect_calls == 1

    clock.advance(SESSION_RELEASE_DELAY - 15 + 1)
    await hass.config_entries.async_reload(init_integration.entry_id)
    await hass.async_block_till_done()
    assert client.connect_calls == 2
    assert init_integration.state is ConfigEntryState.LOADED


async def test_setup_retries_when_the_charger_is_unreachable(
    hass: HomeAssistant, config_entry: MockConfigEntry, client: FakeDuosidaClient
) -> None:
    """A failed connection puts the entry in retry and arms the reconnect gate."""
    client.connect_error = DuosidaConnectionError("refused")
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert client.connect_calls == 1
    gate = hass.data[DOMAIN][RECONNECT_GATES][HOST]
    assert gate.failures == 1
    assert gate.wait_time() > 0


async def test_quick_setup_retry_does_not_reconnect(
    hass: HomeAssistant, config_entry: MockConfigEntry, client: FakeDuosidaClient
) -> None:
    """A setup retry inside the backoff window doesn't touch the charger."""
    client.connect_error = DuosidaConnectionError("refused")
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    client.connect_error = None
    await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()

    assert client.connect_calls == 1
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_failed_first_refresh_closes_the_session(
    hass: HomeAssistant, config_entry: MockConfigEntry, client: FakeDuosidaClient
) -> None:
    """Connected but no status: the session is closed and counts as a failure."""
    client.pushes = False
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert not client.connected
    assert client.disconnect_calls == 1
    assert hass.data[DOMAIN][RECONNECT_GATES][HOST].failures == 1


async def test_backoff_grows_while_connections_bring_no_status(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    client: FakeDuosidaClient,
    clock: FakeClock,
) -> None:
    """Connected-but-silent attempts count as failures, so the delay grows."""
    client.pushes = False
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    gate = hass.data[DOMAIN][RECONNECT_GATES][HOST]
    assert gate.failures == 1

    clock.advance(RECONNECT_BACKOFF[0] + 1)
    await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert client.connect_calls == 2
    assert gate.failures == 2
    assert gate.wait_time() > RECONNECT_BACKOFF[0]


@pytest.mark.parametrize(("platform", "key"), OBSOLETE_ENTITIES)
async def test_obsolete_entities_are_removed(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    client: FakeDuosidaClient,
    entity_registry: er.EntityRegistry,
    platform: Platform,
    key: str,
) -> None:
    """Entities of earlier versions leave the entity registry."""
    config_entry.add_to_hass(hass)
    entity_registry.async_get_or_create(
        platform, DOMAIN, f"{DEVICE_ID}_{key}", config_entry=config_entry
    )
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert (
        entity_registry.async_get_entity_id(platform, DOMAIN, f"{DEVICE_ID}_{key}")
        is None
    )


async def test_removing_the_entry_keeps_an_armed_gate(
    hass: HomeAssistant, init_integration: MockConfigEntry, clock: FakeClock
) -> None:
    """Right after removal the gate stays, so a re-add can't connect at once."""
    await hass.config_entries.async_remove(init_integration.entry_id)
    await hass.async_block_till_done()
    assert hass.data[DOMAIN][RECONNECT_GATES][HOST].wait_time() > 0


async def test_removing_the_entry_forgets_an_expired_gate(
    hass: HomeAssistant, init_integration: MockConfigEntry, clock: FakeClock
) -> None:
    """Once expired, the gate of a removed charger is forgotten."""
    await hass.config_entries.async_unload(init_integration.entry_id)
    clock.advance(SESSION_RELEASE_DELAY + 1)
    await hass.config_entries.async_remove(init_integration.entry_id)
    await hass.async_block_till_done()
    assert HOST not in hass.data[DOMAIN][RECONNECT_GATES]


def _entry_from_1_x(device_id: str, title: str = f"Duosida {HOST}") -> MockConfigEntry:
    """An entry set up by 1.x: minor version 1, maybe a placeholder ID."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=title,
        unique_id=device_id,
        minor_version=1,
        data={CONF_HOST: HOST, CONF_DEVICE_ID: device_id},
    )


async def test_1_x_entry_adopts_the_charger_id(
    hass: HomeAssistant,
    hass_storage: dict,
    client: FakeDuosidaClient,
    entity_registry: er.EntityRegistry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """A placeholder ID moves to the charger's own, keeping entity IDs."""
    entry = _entry_from_1_x("test")
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, options={CONF_SWITCH_DEBOUNCE: 15})
    session_time = entity_registry.async_get_or_create(
        Platform.SENSOR, DOMAIN, "test_session_time", config_entry=entry
    )
    old_status = entity_registry.async_get_or_create(
        Platform.SENSOR,
        DOMAIN,
        "test_state",
        config_entry=entry,
        suggested_object_id=f"{ENTITY_PREFIX}_status",
    )
    device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, "test")},
        name=f"Duosida EV Charger {HOST}",
    )
    hass_storage[f"{DOMAIN}.test"] = {"version": 1, "data": {"led_brightness": 1}}

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert entry.unique_id == DEVICE_ID
    assert entry.data[CONF_DEVICE_ID] == DEVICE_ID
    assert entry.minor_version == VERIFIED_MINOR_VERSION
    status = entity_registry.async_get(old_status.entity_id)
    assert status.unique_id == f"{DEVICE_ID}_state"
    assert hass.states.get(old_status.entity_id).state == "charging"
    device = device_registry.async_get(device.id)
    assert device.identifiers == {(DOMAIN, DEVICE_ID)}
    assert device.name == f"Duosida EV Charger {HOST}"
    assert device.serial_number == DEVICE_ID
    assert entry.runtime_data.get_setting("led_brightness") == 1
    assert entry.runtime_data.switch_debounce == 15
    assert entity_registry.async_get(session_time.entity_id) is None
    assert f"{DOMAIN}.test" not in hass_storage
    assert hass_storage[f"{DOMAIN}.{DEVICE_ID}"]["data"] == {"led_brightness": 1}


async def test_1_x_entry_with_the_charger_id_keeps_it(
    hass: HomeAssistant, client: FakeDuosidaClient
) -> None:
    """An entry that already has the charger's ID only gets verified."""
    entry = _entry_from_1_x(DEVICE_ID, title="Garage charger")
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert entry.unique_id == DEVICE_ID
    assert entry.minor_version == VERIFIED_MINOR_VERSION
    assert entry.title == "Garage charger"


async def test_1_x_entry_doesnt_take_the_id_of_another_entry(
    hass: HomeAssistant, client: FakeDuosidaClient
) -> None:
    """A charger that already has its own entry is not adopted twice."""
    MockConfigEntry(
        domain=DOMAIN,
        unique_id=DEVICE_ID,
        minor_version=VERIFIED_MINOR_VERSION,
        data={CONF_HOST: "192.168.1.101", CONF_DEVICE_ID: DEVICE_ID},
        # Not set up: the tests have a single fake client.
        disabled_by=ConfigEntryDisabler.USER,
    ).add_to_hass(hass)
    entry = _entry_from_1_x("test")
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert entry.unique_id == "test"
    assert entry.minor_version == 1
    assert not client.connected


async def test_another_charger_at_the_address(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    client: FakeDuosidaClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A verified entry refuses another charger, and closes its session."""
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, minor_version=VERIFIED_MINOR_VERSION
    )
    other = ChargerInfo(
        device_id="0300000000000000001",
        model=MOCK_INFO.model,
        manufacturer=MOCK_INFO.manufacturer,
        firmware=MOCK_INFO.firmware,
    )

    async def connect() -> ChargerInfo:
        client.connect_calls += 1
        client.connected = True
        client.info = other
        return other

    client.connect = connect  # type: ignore[method-assign]
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert config_entry.unique_id == DEVICE_ID
    assert not client.connected
    assert "Another charger answered at this address" in caplog.text


@pytest.mark.parametrize(
    ("error", "message", "level"),
    [
        pytest.param(
            DuosidaConnectionError("reset by peer"),
            "The connection to the charger was lost",
            UNREACHABLE_LEVEL,
            id="unreachable",
        ),
        pytest.param(
            DuosidaTimeoutError("no status"),
            "The charger did not send its status",
            logging.ERROR,
            id="no_status",
        ),
    ],
)
async def test_watchdog_failure_logging(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    client: FakeDuosidaClient,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    message: str,
    level: int,
) -> None:
    """A charger that can't be reached is expected; a silent one is an error."""

    async def get_status(**_: Any) -> None:
        raise error

    client.get_status = get_status  # type: ignore[method-assign,assignment]
    await init_integration.runtime_data.async_refresh()

    assert not init_integration.runtime_data.last_update_success
    records = [r for r in caplog.records if message in r.getMessage()]
    assert [r.levelno for r in records] == [level]


async def test_setup_retry_waits_for_the_reconnect_gate(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    client: FakeDuosidaClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Home Assistant retries the setup when the charger may be connected to."""
    client.pushes = False
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert f"Retrying in {RECONNECT_BACKOFF[0]} seconds" in caplog.text


async def test_renamed_1_x_entry_keeps_the_device_name(
    hass: HomeAssistant,
    client: FakeDuosidaClient,
    device_registry: dr.DeviceRegistry,
) -> None:
    """1.x named the device after the host; the entry takes that name."""
    entry = _entry_from_1_x("test", title="Garage charger")
    entry.add_to_hass(hass)
    device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, "test")},
        name=f"Duosida EV Charger {HOST}",
    )
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert entry.title == f"Duosida EV Charger {HOST}"
    assert device_registry.async_get(device.id).name == f"Duosida EV Charger {HOST}"


async def test_entry_from_the_2_0_flow(
    hass: HomeAssistant,
    client: FakeDuosidaClient,
    device_registry: dr.DeviceRegistry,
) -> None:
    """A new entry: default port, device and entity IDs named after the entry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=NAME,
        unique_id=DEVICE_ID,
        minor_version=VERIFIED_MINOR_VERSION,
        data={CONF_HOST: HOST, CONF_DEVICE_ID: DEVICE_ID},
    )
    entry.add_to_hass(hass)
    with patch(
        "custom_components.duosida_ev.DuosidaClient", return_value=client
    ) as client_class:
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    client_class.assert_called_once_with(HOST, DEFAULT_PORT)
    assert hass.states.get("sensor.duosida_ev_charger_status").state == "charging"
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, DEVICE_ID), entry.entry_id
    )
    assert device.name == NAME
    assert device.serial_number == DEVICE_ID
