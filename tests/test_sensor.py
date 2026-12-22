"""Test for the SMA EV Charger sensor platform."""

import logging
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.const import (
    ATTR_DEVICE_CLASS,
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util.dt import utcnow
from pytest_homeassistant.common import async_fire_time_changed

from custom_components.smaev import generate_smaev_entity_id
from custom_components.smaev.const import DEFAULT_SCAN_INTERVAL
from custom_components.smaev.sensor import (
    ENTITY_ID_FORMAT,
    SENSOR_DESCRIPTIONS,
    async_setup_entry,
)


def get_entity_ids_and_descriptions(hass, entry) -> tuple:
    """Return a list with (entity_id, entity_description)."""
    items = [
        (
            generate_smaev_entity_id(
                hass, entry, ENTITY_ID_FORMAT, description, suffix=False
            ),
            description,
        )
        for description in SENSOR_DESCRIPTIONS
        if description.entity_registry_enabled_default
    ]
    return items


async def test_setup_smaev_sensor(hass: HomeAssistant, entry, evcharger) -> None:
    """Test the setup of sensor."""
    for entity_id, description in get_entity_ids_and_descriptions(hass, entry):
        state = hass.states.get(entity_id)
        assert state
        assert state.state == STATE_UNKNOWN
        assert (
            state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
            == description.native_unit_of_measurement
        )
        assert state.attributes.get(ATTR_DEVICE_CLASS) == description.device_class


async def test_entity_attributes(
    hass: HomeAssistant, entity_registry: er.EntityRegistry, entry, evcharger
) -> None:
    """Test the attributes of an entity."""
    for entity_id, description in get_entity_ids_and_descriptions(hass, entry):
        entity = entity_registry.async_get(entity_id)
        assert entity
        assert entity.unique_id == f"{entry.unique_id}-{description.key}"


async def test_status_change(
    hass: HomeAssistant, entry, evcharger, channel_values
) -> None:
    """Test sensor changes its state on coordinator update."""
    # Make the coordinator refresh data.
    async_fire_time_changed(
        hass, utcnow() + timedelta(seconds=DEFAULT_SCAN_INTERVAL + 1)
    )
    await hass.async_block_till_done()

    for entity_id, description in get_entity_ids_and_descriptions(hass, entry):
        value = channel_values[description.channel]
        value = description.value_mapping.get(value, value)

        state = hass.states.get(entity_id)
        assert state.state == str(value)


async def test_unload_config_entry(hass: HomeAssistant, entry, evcharger) -> None:
    """Test the sensor is removed when the config entry is unloaded."""
    items = get_entity_ids_and_descriptions(hass, entry)
    await hass.config_entries.async_unload(entry.entry_id)

    for entity_id, _ in items:
        assert hass.states.get(entity_id).state == STATE_UNAVAILABLE


@pytest.mark.parametrize(
    ("model", "missing_channel", "missing_key", "expected_level"),
    [
        ("EVC22-3AC-10", "Measurement.GridMs.Hz", "grid_frequency", logging.DEBUG),
        (
            "EVC22-3AC-10",
            "Measurement.Metering.GridMs.TotWIn.ChaSta",
            "charging_station_power",
            logging.WARNING,
        ),
        (
            "EVC22-3AC-20",
            "Measurement.Chrg.ModSw",
            "position_of_rotary_switch",
            logging.DEBUG,
        ),
        (
            "EVC22-3AC-10",
            "Measurement.Chrg.ModSw",
            "position_of_rotary_switch",
            logging.WARNING,
        ),
        (
            "unknown",
            "Measurement.Chrg.ModSw",
            "position_of_rotary_switch",
            logging.WARNING,
        ),
        (
            "EVC22-3AC-20",
            "Measurement.Metering.GridMs.TotWIn.ChaSta",
            "charging_station_power",
            logging.WARNING,
        ),
        (
            "EVC22-3AC-20",
            "Parameter.Nameplate.MacId",
            "mac_address",
            logging.WARNING,
        ),
        ("EVC22-3AC-10", None, None, None),
        ("EVC22-3AC-20", None, None, None),
    ],
)
async def test_optional_channel_logging(
    hass: HomeAssistant,
    entry,
    evcharger,
    caplog: pytest.LogCaptureFixture,
    model,
    missing_channel,
    missing_key,
    expected_level,
) -> None:
    """Only globally or model-specifically optional channels log at DEBUG."""
    entry.runtime_data.device_info = replace(
        entry.runtime_data.device_info, model=model
    )
    if missing_channel is not None:
        description = next(
            description
            for description in SENSOR_DESCRIPTIONS
            if description.channel == missing_channel
        )
        entry.runtime_data.channels[description.type].remove(missing_channel)

    caplog.clear()
    entities = []
    with caplog.at_level(logging.DEBUG, logger="custom_components.smaev.sensor"):
        await async_setup_entry(hass, entry, entities.extend)

    assert {entity.entity_description.key for entity in entities} == {
        description.key
        for description in SENSOR_DESCRIPTIONS
        if description.key != missing_key
    }
    records = [
        record
        for record in caplog.records
        if record.name == "custom_components.smaev.sensor"
    ]
    if missing_channel is None:
        assert not records
    else:
        assert len(records) == 1
        assert records[0].levelno == expected_level
        assert missing_channel in records[0].getMessage()
        if expected_level == logging.DEBUG:
            assert "Elevated rights" not in records[0].getMessage()

    if missing_key != "grid_frequency":
        frequency = next(
            entity
            for entity in entities
            if entity.entity_description.key == "grid_frequency"
        )
        assert not frequency.entity_description.entity_registry_enabled_default


@pytest.mark.parametrize(
    ("available_channels", "expected_value", "expected_warning"),
    [
        (
            {"Parameter.Nameplate.MacId": {"value": "00:15:BB:12:34:56"}},
            "00:15:BB:12:34:56",
            False,
        ),
        (
            {"Parameter.Nameplate.MacId[]": {"values": ["00:15:BB:65:43:21"]}},
            "00:15:BB:65:43:21",
            False,
        ),
        (
            {
                "Parameter.Nameplate.MacId[]": {
                    "values": ["00:15:BB:65:43:21", "00:15:BB:65:43:22"]
                }
            },
            "00:15:BB:65:43:21",
            False,
        ),
        (
            {
                "Parameter.Nameplate.MacId": {"value": "00:15:BB:12:34:56"},
                "Parameter.Nameplate.MacId[]": {"values": ["00:15:BB:65:43:21"]},
            },
            "00:15:BB:12:34:56",
            False,
        ),
        (
            {"Parameter.Nameplate.MacId[]": {"values": []}},
            STATE_UNKNOWN,
            True,
        ),
        (
            {"Parameter.Nameplate.MacId[]": {}},
            STATE_UNKNOWN,
            True,
        ),
        (
            {"Parameter.Nameplate.MacId[]": {"values": "invalid"}},
            STATE_UNKNOWN,
            True,
        ),
        (
            {"Parameter.Nameplate.MacId[]": {"values": [None]}},
            STATE_UNKNOWN,
            True,
        ),
        (
            {"Parameter.Nameplate.MacId[]": {"values": [""]}},
            STATE_UNKNOWN,
            True,
        ),
    ],
)
async def test_mac_address_channel_alias(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    entry,
    evcharger,
    caplog: pytest.LogCaptureFixture,
    available_channels,
    expected_value,
    expected_warning,
) -> None:
    """Read the MAC address from the available channel without changing its ID."""
    parameters = deepcopy(await evcharger.request_parameters())
    values = parameters[0]["values"]
    original = next(
        parameter
        for parameter in values
        if parameter["channelId"] == "Parameter.Nameplate.MacId"
    )
    values.remove(original)
    metadata = {
        k: v
        for k, v in original.items()
        if k not in ("channelId", "value", "values")
    }
    values.extend(
        {**metadata, "channelId": channel, **payload}
        for channel, payload in available_channels.items()
    )

    description = next(
        description
        for description in SENSOR_DESCRIPTIONS
        if description.key == "mac_address"
    )
    entity_id = generate_smaev_entity_id(
        hass, entry, ENTITY_ID_FORMAT, description, suffix=False
    )
    caplog.clear()
    with patch.object(
        type(evcharger), "request_parameters", AsyncMock(return_value=parameters)
    ):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        async_fire_time_changed(
            hass, utcnow() + timedelta(seconds=DEFAULT_SCAN_INTERVAL + 1)
        )
        await hass.async_block_till_done()

    state = hass.states.get(entity_id)
    assert state
    assert state.state == expected_value
    entity = entity_registry.async_get(entity_id)
    assert entity
    assert entity.unique_id == f"{entry.unique_id}-mac_address"
    records = [
        record
        for record in caplog.records
        if record.levelno >= logging.WARNING
        and "Parameter.Nameplate.MacId" in record.getMessage()
    ]
    assert len(records) == int(expected_warning)
    if expected_warning:
        assert "Missing or invalid first array value" in records[0].getMessage()
