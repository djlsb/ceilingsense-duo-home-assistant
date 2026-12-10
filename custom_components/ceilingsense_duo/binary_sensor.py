"""Occupancy of each saved radar detection zone, after exclusions."""
from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from . import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    unit = hass.data[DOMAIN][entry.entry_id]
    device = dr.async_get(hass).async_get(entry.data["device"])
    if device is None:
        return
    entities = {}

    @callback
    def update():
        additions = []
        for ident, (name, _) in unit.zone_states.items():
            if ident not in entities:
                entities[ident] = ZoneOccupancy(unit, device, ident, name)
                additions.append(entities[ident])
        if additions:
            async_add_entities(additions)
        for entity in entities.values():
            if entity.hass and entity.entity_id:
                entity.async_write_ha_state()

    entry.async_on_unload(async_dispatcher_connect(hass, f"{DOMAIN}_zones_{entry.entry_id}", update))
    update()


class ZoneOccupancy(BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_device_class = BinarySensorDeviceClass.OCCUPANCY

    def __init__(self, unit, device, ident, name):
        self.unit = unit
        self.ident = ident
        self.initial_name = name
        self._attr_unique_id = f"{unit.entry.entry_id}-zone-{ident}"
        self._attr_device_info = {"identifiers": device.identifiers, "connections": device.connections}

    @property
    def name(self):
        name, _ = self.unit.zone_states.get(self.ident, (self.initial_name, None))
        return f"{name} zone occupancy"

    @property
    def available(self):
        return self.is_on is not None

    @property
    def is_on(self):
        return self.unit.zone_states.get(self.ident, (None, None))[1]
