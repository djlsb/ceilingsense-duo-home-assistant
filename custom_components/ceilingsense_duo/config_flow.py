import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import device_registry as dr, selector

class CeilingSenseFlow(config_entries.ConfigFlow, domain="ceilingsense_duo"):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input:
            device = dr.async_get(self.hass).async_get(user_input["device"])
            if device and any(
                native and native.domain in ("matter","bthome")
                for ident in device.config_entries
                for native in [self.hass.config_entries.async_get_entry(ident)]
            ):
                await self.async_set_unique_id(device.id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=device.name_by_user or device.name or "CeilingSense Duo", data=user_input)
            errors["base"] = "missing_device"
        schema = {vol.Required("device"): selector.DeviceSelector(selector.DeviceSelectorConfig(filter=[{"integration":"matter"},{"integration":"bthome"}]))}
        return self.async_show_form(step_id="user", data_schema=vol.Schema(schema), errors=errors)
