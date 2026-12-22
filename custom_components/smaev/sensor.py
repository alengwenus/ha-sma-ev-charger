"""Sensor platform for SMA EV Charger integration."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from homeassistant.components.sensor import (
    ENTITY_ID_FORMAT,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfFrequency,
    UnitOfPower,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
)
from pysmaev.const import SmaEvChargerMeasurements
from pysmaev.helpers import get_measurements_channel, get_parameters_channel

from . import SmaEvChargerConfigEntry, generate_smaev_entity_id
from .const import (
    SMAEV_MEASUREMENT,
    SMAEV_PARAMETER,
    SMAEV_VALUE,
)
from .coordinator import SmaEvChargerCoordinator

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class SmaEvChargerSensorEntityDescription(SensorEntityDescription):
    """Describes SMA EV Charger sensor entities."""

    type: str = ""
    channel: str = ""
    channel_aliases: tuple[str, ...] = ()
    channel_optional: bool = False
    channel_optional_models: tuple[str, ...] = ()
    value_mapping: dict[int | str, str] = field(default_factory=dict)


SENSOR_DESCRIPTIONS: tuple[SmaEvChargerSensorEntityDescription, ...] = (
    SmaEvChargerSensorEntityDescription(
        key="charging_session_energy",
        translation_key="charging_session_energy",
        type=SMAEV_MEASUREMENT,
        channel="Measurement.ChaSess.WhIn",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        device_class=SensorDeviceClass.ENERGY,
        entity_registry_enabled_default=True,
    ),
    SmaEvChargerSensorEntityDescription(
        key="position_of_rotary_switch",
        translation_key="position_of_rotary_switch",
        type=SMAEV_MEASUREMENT,
        channel="Measurement.Chrg.ModSw",
        channel_optional_models=("EVC22-3AC-20",),
        value_mapping={
            SmaEvChargerMeasurements.SMART_CHARGING: "smart_charging",
            SmaEvChargerMeasurements.BOOST_CHARGING: "boost_charging",
        },
        device_class=SensorDeviceClass.ENUM,
        options=["smart_charging", "boost_charging"],
        entity_registry_enabled_default=True,
    ),
    *(
        SmaEvChargerSensorEntityDescription(
            key=f"grid_current_phase_l{load}",
            translation_key=f"grid_current_phase_l{load}",
            type=SMAEV_MEASUREMENT,
            channel=f"Measurement.GridMs.A.phs{phase}",
            native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
            state_class=SensorStateClass.MEASUREMENT,
            device_class=SensorDeviceClass.CURRENT,
            entity_registry_enabled_default=False,
        )
        for phase, load in (("A", 1), ("B", 2), ("C", 3))
    ),
    *(
        SmaEvChargerSensorEntityDescription(
            key=f"grid_voltage_phase_l{load}",
            translation_key=f"grid_voltage_phase_l{load}",
            type=SMAEV_MEASUREMENT,
            channel=f"Measurement.GridMs.PhV.phs{phase}",
            native_unit_of_measurement=UnitOfElectricPotential.VOLT,
            state_class=SensorStateClass.MEASUREMENT,
            device_class=SensorDeviceClass.VOLTAGE,
            entity_registry_enabled_default=False,
        )
        for phase, load in (("A", 1), ("B", 2), ("C", 3))
    ),
    SmaEvChargerSensorEntityDescription(
        key="grid_frequency",
        translation_key="grid_frequency",
        type=SMAEV_MEASUREMENT,
        channel="Measurement.GridMs.Hz",
        channel_optional=True,
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.FREQUENCY,
        entity_registry_enabled_default=False,
    ),
    SmaEvChargerSensorEntityDescription(
        key="charging_station_power",
        translation_key="charging_station_power",
        type=SMAEV_MEASUREMENT,
        channel="Measurement.Metering.GridMs.TotWIn.ChaSta",
        native_unit_of_measurement=UnitOfPower.WATT,
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.POWER,
        entity_registry_enabled_default=True,
    ),
    SmaEvChargerSensorEntityDescription(
        key="charging_station_meter_reading",
        translation_key="charging_station_meter_reading",
        type=SMAEV_MEASUREMENT,
        channel="Measurement.Metering.GridMs.TotWhIn.ChaSta",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        device_class=SensorDeviceClass.ENERGY,
        entity_registry_enabled_default=True,
    ),
    SmaEvChargerSensorEntityDescription(
        key="charging_session_status",
        translation_key="charging_session_status",
        type=SMAEV_MEASUREMENT,
        channel="Measurement.Operation.EVeh.ChaStt",
        value_mapping={
            SmaEvChargerMeasurements.NOT_CONNECTED: "not_connected",
            SmaEvChargerMeasurements.SLEEP_MODE: "sleep_mode",
            SmaEvChargerMeasurements.ACTIVE_MODE: "active_mode",
            SmaEvChargerMeasurements.STATION_LOCKED: "station_locked",
            SmaEvChargerMeasurements.STATION_FAULT: "station_fault",
        },
        device_class=SensorDeviceClass.ENUM,
        options=[
            "not_connected",
            "sleep_mode",
            "active_mode",
            "station_locked",
            "station_fault",
        ],
        entity_registry_enabled_default=True,
    ),
    SmaEvChargerSensorEntityDescription(
        key="connected_vehicle_status",
        translation_key="connected_vehicle_status",
        type=SMAEV_MEASUREMENT,
        channel="Measurement.Operation.EVeh.Health",
        value_mapping={
            SmaEvChargerMeasurements.OK: "ok",
            SmaEvChargerMeasurements.WARNING: "warning",
            SmaEvChargerMeasurements.ALARM: "alarm",
            SmaEvChargerMeasurements.OFF: "off",
        },
        device_class=SensorDeviceClass.ENUM,
        options=["ok", "warning", "alarm", "off"],
        entity_registry_enabled_default=True,
    ),
    SmaEvChargerSensorEntityDescription(
        key="charging_station_status",
        translation_key="charging_station_status",
        type=SMAEV_MEASUREMENT,
        channel="Measurement.Operation.Health",
        value_mapping={
            SmaEvChargerMeasurements.OK: "ok",
            SmaEvChargerMeasurements.WARNING: "warning",
            SmaEvChargerMeasurements.ALARM: "alarm",
            SmaEvChargerMeasurements.OFF: "off",
        },
        device_class=SensorDeviceClass.ENUM,
        options=["ok", "warning", "alarm", "off"],
        entity_registry_enabled_default=True,
    ),
    SmaEvChargerSensorEntityDescription(
        key="mac_address",
        translation_key="mac_address",
        type=SMAEV_PARAMETER,
        channel="Parameter.Nameplate.MacId",
        channel_aliases=("Parameter.Nameplate.MacId[]",),
        entity_registry_enabled_default=True,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SmaEvChargerSensorEntityDescription(
        key="wifi_mac_address",
        translation_key="wifi_mac_address",
        type=SMAEV_PARAMETER,
        channel="Parameter.Nameplate.WlMacId",
        entity_registry_enabled_default=True,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: SmaEvChargerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up SMA EV Charger sensors."""
    device_info = config_entry.runtime_data.device_info
    channels = config_entry.runtime_data.channels

    if TYPE_CHECKING:
        assert config_entry.unique_id

    entities: list[SmaEvChargerSensor] = []

    for entity_description in SENSOR_DESCRIPTIONS:
        available_channels = channels[entity_description.type]
        channel = next(
            (
                candidate
                for candidate in (
                    entity_description.channel,
                    *entity_description.channel_aliases,
                )
                if candidate in available_channels
            ),
            None,
        )
        if channel is not None:
            description = (
                replace(entity_description, channel=channel)
                if channel != entity_description.channel
                else entity_description
            )
            entities.append(
                SmaEvChargerSensor(hass, config_entry, device_info, description)
            )
        elif (
            entity_description.channel_optional
            or device_info.model in entity_description.channel_optional_models
        ):
            _LOGGER.debug(
                "Optional channel '%s' is not available for this device/account; skipping sensor.",
                entity_description.channel,
            )
        else:
            _LOGGER.warning(
                "Channel '%s' is not accessible. Elevated rights might be required.",
                entity_description.channel,
            )

    async_add_entities(entities)


class SmaEvChargerSensor(CoordinatorEntity, SensorEntity):
    """Representation of a SMA EV Charger sensor."""

    coordinator: SmaEvChargerCoordinator
    entity_description: SmaEvChargerSensorEntityDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: SmaEvChargerConfigEntry,
        device_info: DeviceInfo,
        entity_description: SmaEvChargerSensorEntityDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(config_entry.runtime_data.coordinator)
        self.hass = hass
        self.entity_description = entity_description
        self.entity_id = generate_smaev_entity_id(
            hass, config_entry, ENTITY_ID_FORMAT, entity_description
        )

        self._attr_device_info = device_info
        self._attr_unique_id = f"{config_entry.unique_id}-{self.entity_description.key}"
        self._unknown_value_reported: int | str | None = None
        self._invalid_array_value_reported = False

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        value: int | str | None = None
        if self.entity_description.type == SMAEV_MEASUREMENT:
            measurements_channel = get_measurements_channel(
                self.coordinator.data[SMAEV_MEASUREMENT],
                self.entity_description.channel,
            )
            value = int(measurements_channel[0][SMAEV_VALUE])
        else:  # SMAEV_PARAMETER
            parameters_channel = get_parameters_channel(
                self.coordinator.data[SMAEV_PARAMETER],
                self.entity_description.channel,
            )
            if self.entity_description.channel.endswith("[]"):
                # Array channels expose a list in "values", not a scalar "value".
                # The first element is the primary LAN MAC address.
                values = parameters_channel.get("values")
                if (
                    isinstance(values, list)
                    and values
                    and isinstance(values[0], str)
                    and values[0]
                ):
                    value = values[0]
                    self._invalid_array_value_reported = False
                elif not self._invalid_array_value_reported:
                    _LOGGER.warning(
                        "Missing or invalid first array value for channel '%s'.",
                        self.entity_description.channel,
                    )
                    self._invalid_array_value_reported = True
            else:
                value = str(parameters_channel[SMAEV_VALUE])

        if value is not None:
            value = self.entity_description.value_mapping.get(value) or value

        if (
            self.entity_description.device_class == SensorDeviceClass.ENUM
            and self.entity_description.options is not None
            and value not in self.entity_description.options
        ):
            # An unmapped enum value would raise a ValueError in every
            # coordinator update, spamming the log and freezing all entities
            # of this device. Report it once and mark the sensor unknown.
            if value != self._unknown_value_reported:
                _LOGGER.warning(
                    "Unknown value %s for %s. Please report this at "
                    "https://github.com/alengwenus/ha-sma-ev-charger/issues",
                    value,
                    self.entity_id,
                )
                self._unknown_value_reported = value
            value = None

        self._attr_native_value = value
        super()._handle_coordinator_update()
