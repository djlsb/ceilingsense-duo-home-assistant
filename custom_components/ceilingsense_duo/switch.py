"""Expose each room's presence-lighting preference to dashboards and HomeKit."""
from homeassistant.components.switch import SwitchEntity
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from . import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get("automation_helper"):
        return
    device = dr.async_get(hass).async_get(entry.data["device"])
    if device is not None:
        async_add_entities([PresenceLighting(hass.data[DOMAIN][entry.entry_id], device)])


class PresenceLighting(SwitchEntity):
    _attr_has_entity_name = True
    _attr_name = "Presence lighting automation"
    _attr_should_poll = False
    _attr_icon = "mdi:lightbulb-auto-outline"

    def __init__(self, unit, device):
        self.unit = unit
        self._attr_unique_id = unit.entry.entry_id + "-lighting-automation"
        self._attr_device_info = {"identifiers": device.identifiers, "connections": device.connections}
        self._attr_extra_state_attributes = {"ceilingsense_control": "presence_lighting"}

    @property
    def is_on(self):
        return self.unit.prefs["enabled"]

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(
            self.hass, f"{DOMAIN}_enabled_{self.unit.entry.entry_id}", self.async_write_ha_state
        ))

    async def async_turn_on(self, **kwargs):
        await self.unit.set_enabled(True)

    async def async_turn_off(self, **kwargs):
        await self.unit.set_enabled(False)
