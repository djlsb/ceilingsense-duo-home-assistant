"""Corrected environmental readings for the linked Matter or BTHome device."""
from math import isfinite

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import LIGHT_LUX, UnitOfTemperature
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util.unit_conversion import TemperatureConverter

from . import DOMAIN


def native_source(hass, entry, kind):
    """Exclude companion entities to prevent calibration feeding back into itself."""
    cls = SensorDeviceClass.TEMPERATURE if kind == "temperature" else SensorDeviceClass.ILLUMINANCE
    eligible = []
    for item in er.async_entries_for_device(er.async_get(hass), entry.data["device"]):
        if item.disabled_by or item.config_entry_id == entry.entry_id or item.domain != "sensor":
            continue
        state = hass.states.get(item.entity_id)
        if state and state.attributes.get("device_class") == cls:
            eligible.append(item.entity_id)
    return min(eligible, default=None)


async def async_setup_entry(hass, entry, async_add_entities):
    unit = hass.data[DOMAIN][entry.entry_id]
    device = dr.async_get(hass).async_get(entry.data["device"])
    if not device:
        return
    unit.calibrated = [Calibrated(unit, k, device) for k in ("temperature", "lux")]
    async_add_entities(unit.calibrated)


class Calibrated(SensorEntity):
    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, unit, kind, device):
        self.unit = unit
        self.kind = kind
        self.device_entry = device
        self._attr_unique_id = f"{unit.entry.entry_id}-calibrated-{kind}"
        temp = kind == "temperature"
        self._attr_name = "Calibrated temperature" if temp else "Calibrated illuminance"
        self._attr_device_class = SensorDeviceClass.TEMPERATURE if temp else SensorDeviceClass.ILLUMINANCE
        self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS if temp else LIGHT_LUX
        self._raw = None

    @property
    def native_value(self):
        if self._raw is None:
            return None
        return round(self._raw + self.unit.entry.data.get("offsets", {}).get(self.kind, 0), 4)

    @property
    def available(self):
        return self._raw is not None

    @callback
    def refresh(self):
        source = native_source(self.hass, self.unit.entry, self.kind)
        state = self.hass.states.get(source) if source else None
        self._raw = None
        if state:
            try:
                value = float(state.state)
                if self.kind == "temperature":
                    value = TemperatureConverter.convert(value, state.attributes.get("unit_of_measurement"), UnitOfTemperature.CELSIUS)
                if isfinite(value):
                    self._raw = value
            except (ValueError, TypeError):
                pass

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.refresh()

        @callback
        def native_changed(event):
            entity_id = event.data.get("entity_id", "")
            if not entity_id.startswith("sensor."):
                return
            item = er.async_get(self.hass).async_get(entity_id)
            if item and item.device_id == self.unit.entry.data["device"] and item.config_entry_id != self.unit.entry.entry_id:
                self.refresh()
                self.async_write_ha_state()

        self.async_on_remove(self.hass.bus.async_listen("state_changed", native_changed))
        self.async_on_remove(self.hass.bus.async_listen("entity_registry_updated", self._registry_changed))

    @callback
    def _registry_changed(self, event):
        entity_id = event.data.get("entity_id", "")
        if entity_id.startswith("sensor."):
            self.refresh()
            self.async_write_ha_state()
