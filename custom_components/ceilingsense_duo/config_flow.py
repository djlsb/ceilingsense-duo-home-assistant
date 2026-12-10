import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import device_registry as dr, selector

class CeilingSenseFlow(config_entries.ConfigFlow, domain="ceilingsense_duo"):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        helper_picker = selector.EntitySelector(selector.EntitySelectorConfig(domain="input_boolean"))
        if user_input:
            device = dr.async_get(self.hass).async_get(user_input["device"])
            helper = user_input.get("automation_helper")
            if helper and (not helper.startswith("input_boolean.") or self.hass.states.get(helper) is None):
                errors["base"] = "missing_helper"
            elif helper and any(e.data.get("automation_helper") == helper for e in self._async_current_entries()):
                errors["base"] = "used_helper"
            elif device and any(
                native and native.domain in ("matter","bthome")
                for ident in device.config_entries
                for native in [self.hass.config_entries.async_get_entry(ident)]
            ):
                await self.async_set_unique_id(device.id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=device.name_by_user or device.name or "CeilingSense Duo", data=user_input)
            errors.setdefault("base", "missing_device")
        schema = {vol.Required("device"): selector.DeviceSelector(selector.DeviceSelectorConfig(filter=[{"integration":"matter"},{"integration":"bthome"}]))}
        schema[vol.Optional("automation_helper")] = helper_picker
        return self.async_show_form(step_id="user", data_schema=vol.Schema(schema), errors=errors)

    async def async_step_reconfigure(self, user_input=None):
        entry = self._get_reconfigure_entry()
        errors = {}
        if user_input is not None:
            helper = user_input.get("automation_helper")
            if helper and self.hass.states.get(helper) is None:
                errors["base"] = "missing_helper"
            elif helper and any(e != entry and e.data.get("automation_helper") == helper
                                for e in self._async_current_entries()):
                errors["base"] = "used_helper"
            else:
                return self.async_update_reload_and_abort(entry, data_updates={"automation_helper": helper})
        field = vol.Optional("automation_helper", description={"suggested_value": entry.data.get("automation_helper")})
        picker = selector.EntitySelector(selector.EntitySelectorConfig(domain="input_boolean"))
        return self.async_show_form(step_id="reconfigure", data_schema=vol.Schema({field: picker}), errors=errors)
