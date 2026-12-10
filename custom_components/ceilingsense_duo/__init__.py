"""CeilingSense Duo local dashboard and authenticated radar controls."""
import asyncio
import contextlib
import ipaddress
import math
import secrets
from pathlib import Path
from time import monotonic
import voluptuous as vol
from cryptography.exceptions import InvalidTag
from homeassistant.exceptions import HomeAssistantError
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.dispatcher import async_dispatcher_send
from .floor_plan import FloorPlan
from .runtime import Radar
from . import radar2460

DOMAIN = "ceilingsense_duo"
ASSETS = "/ceilingsense-assets"
DEFAULT = dict(mode="lights", enabled=False, lights=[], on_scene="", off_scene="", on_delay=0, off_delay=1,
               on_fade=0, off_fade=0, brightness=100, hold=0, revision="")
MODELS = {"single2460","pair2450","pair2460","closetPir","closetStill","closet2450","closet2460","closetPair2450","closetPair2460"}

def entities(hass, entry):
    return [x.entity_id for x in er.async_entries_for_device(er.async_get(hass), entry.data["device"]) if not x.disabled_by]

class Unit:
    def __init__(self,hass,entry,radar):
        self.hass,self.entry,self.radar = hass,entry,radar
        self.pending=None
        self.last=None
        self.zone_states = {}
        self.worker=None
        self.raw_presence=None
        self.lock=asyncio.Lock()
        self.dashboard_lock=asyncio.Lock()
        self.floor_plan=FloorPlan(hass.config.path(".storage", "ceilingsense-floor-plan-"+entry.entry_id))
        if entry.data.get("host"):
            radar.configure(entry.data["host"],entry.data["key"])

    def persist(self,**values):
        self.hass.config_entries.async_update_entry(self.entry,data={**self.entry.data,**values})

    @property
    def prefs(self):
        prefs = {**DEFAULT, **self.entry.data.get("prefs", {})}
        helper = self.entry.data.get("automation_helper")
        if helper:
            prefs["enabled"] = self.hass.states.is_state(helper, "on")
        return prefs

    @property
    def automation_entity(self):
        if helper := self.entry.data.get("automation_helper"):
            return helper
        return er.async_get(self.hass).async_get_entity_id("switch", DOMAIN, self.entry.entry_id + "-lighting-automation")

    @callback
    def enabled_changed(self, event=None):
        self.cancel()
        self.last = None
        async_dispatcher_send(self.hass, f"{DOMAIN}_enabled_{self.entry.entry_id}")

    async def set_enabled(self, enabled):
        if helper := self.entry.data.get("automation_helper"):
            await self.hass.services.async_call("input_boolean", "turn_on" if enabled else "turn_off",
                                                {"entity_id": helper}, blocking=True)
        elif self.prefs["enabled"] != enabled:
            self.persist(prefs={**self.prefs, "enabled": enabled})
            self.enabled_changed()

    @property
    def mapped(self):
        return hasattr(self.radar,"cipher") and self.entry.data.get("model") not in ("closetPir","closetStill")

    def cancel(self):
        if self.pending:
            self.pending.cancel()
            self.pending=None

    def lighting(self, active):
        if active is self.last: return
        self.last=active
        self.cancel()
        if active is None or not self.prefs["enabled"]: return
        self.pending=self.hass.async_create_task(self.change_light(active))

    async def change_light(self,active):
        p=self.prefs
        side="on" if active else "off"
        await asyncio.sleep(p[side+"_delay"])
        if self.last is not active or not self.prefs["enabled"]: return
        fade=p[side+"_fade"]
        if p["mode"]=="scenes":
            if p[side+"_scene"]:
                args={"entity_id":p[side+"_scene"]}
                if fade: args["transition"]=fade
                await self.hass.services.async_call("scene","turn_on",args,blocking=True)
        elif p["lights"]:
            args={"entity_id":p["lights"]}
            if fade: args["transition"]=fade
            if active: args["brightness_pct"]=p["brightness"]
            await self.hass.services.async_call("light","turn_"+side,args,blocking=True)
            if not active:
                await asyncio.sleep(fade+.75)
                left=[e for e in p["lights"] if self.hass.states.is_state(e,"on")]
                if left and self.last is False and self.prefs["enabled"]:
                    await self.hass.services.async_call("light","turn_off",{"entity_id":left,"transition":0},blocking=True)

    def native_presence(self):
        ids=entities(self.hass,self.entry)
        chosen=self.entry.data.get("presence")
        if chosen not in ids:
            chosen=next((i for i in ids if i.startswith("binary_sensor.") and self.hass.states.get(i) and self.hass.states.get(i).attributes.get("device_class") in ("occupancy","presence","motion")),None)
        s=self.hass.states.get(chosen) if chosen else None
        return (s.state=="on") if s and s.state in ("off","on") else None

    async def monitor(self):
        while True:
            if self.mapped:
                try:
                    frame=await self.hass.async_add_executor_job(self.radar.exchange,"read")
                except Exception:
                    frame=None
                self.radar.zones.hold_seconds=self.prefs["hold"]
                await self.hass.async_add_executor_job(self.radar.zones.observe,frame,monotonic())
                state=self.radar.zones.snapshot()
                active_ids = set(state["active"])
                zone_states = {
                    zone["id"]: (zone["name"], zone["id"] in active_ids if state["online"] else None)
                    for zone in state["zones"]
                }
                if zone_states != self.zone_states:
                    self.zone_states = zone_states
                    async_dispatcher_send(self.hass, f"{DOMAIN}_zones_{self.entry.entry_id}")
                active=any(z["lights"] and z["id"] in state["active"] for z in state["zones"]) if frame and state["online"] else None
            else:
                active=self.native_presence()
            self.lighting(active)
            await asyncio.sleep(.25 if self.mapped else .5)

async def async_setup(hass,config):
    hass.data[DOMAIN]={}
    await hass.http.async_register_static_paths([StaticPathConfig(ASSETS,str(Path(__file__).parent/"www"),False)])
    await panel_custom.async_register_panel(hass,webcomponent_name="csd-panel",frontend_url_path="ceilingsense-setup",
        sidebar_title="CeilingSense",sidebar_icon="mdi:radar",module_url=ASSETS+"/panel.js?v=0.2.0",require_admin=True)
    from homeassistant.components.frontend import add_extra_js_url
    add_extra_js_url(hass,ASSETS+"/cards.js?v=0.2.0")
    websocket_api.async_register_command(hass,command)
    return True

async def async_setup_entry(hass,entry):
    path=Path(hass.config.path(".storage","ceilingsense-zones-"+entry.entry_id))
    radar=await hass.async_add_executor_job(Radar,path)
    unit=Unit(hass,entry,radar)
    hass.data[DOMAIN][entry.entry_id]=unit
    if helper := entry.data.get("automation_helper"):
        entry.async_on_unload(async_track_state_change_event(hass, [helper], unit.enabled_changed))
    unit.worker=entry.async_create_background_task(hass,unit.monitor(),"CeilingSense occupancy")
    await hass.config_entries.async_forward_entry_setups(entry,["sensor","switch","binary_sensor"])
    return True

async def async_unload_entry(hass,entry):
    if not await hass.config_entries.async_unload_platforms(entry,["sensor","switch","binary_sensor"]):return False
    unit=hass.data[DOMAIN].pop(entry.entry_id)
    unit.cancel()
    unit.worker.cancel()
    with contextlib.suppress(asyncio.CancelledError): await unit.worker
    return True

async def async_remove_entry(hass, entry):
    path = Path(hass.config.path(".storage", "ceilingsense-floor-plan-"+entry.entry_id))
    await hass.async_add_executor_job(path.unlink, True)


def dashboard_path(unit):
    return "ceilingsense-" + unit.entry.entry_id.lower()


async def seed_dashboard(unit):
    """Initialize a new storage dashboard once, preserving any existing config."""
    from homeassistant.components.lovelace.const import LOVELACE_DATA, ConfigNotFound
    path = dashboard_path(unit)
    async with unit.dashboard_lock:
        dashboard = unit.hass.data[LOVELACE_DATA].dashboards.get(path)
        if dashboard is None or dashboard.mode != "storage":
            raise ValueError("Create the device dashboard in the panel first.")
        try:
            await dashboard.async_load(False)
        except ConfigNotFound:
            if unit.hass.config.recovery_mode:
                raise ValueError("Dashboard setup is unavailable in recovery mode.")
            title = unit.entry.title
            cards = [{"type": "custom:ceilingsense-readings", "entry": unit.entry.entry_id,
                      "device": unit.entry.data["device"], "title": title,
                      "entities": entities(unit.hass, unit.entry)}]
            if unit.mapped:
                cards.append({"type": "custom:ceilingsense-detection-map", "entry": unit.entry.entry_id})
            if unit.automation_entity:
                cards.insert(0, {"type": "tile", "entity": unit.automation_entity, "name": "Presence lighting",
                                 "tap_action": {"action": "toggle"}})
            await dashboard.async_save({"views": [{"title": title, "path": "overview", "cards": cards}]})
        return {"path": "/" + path + "/overview"}


def info(unit):
    from .sensor import native_source
    readings={sensor.kind:{"raw":native_source(unit.hass,unit.entry,sensor.kind),"corrected":sensor.entity_id}
              for sensor in getattr(unit,"calibrated",[])}
    d=unit.entry.data
    return dict(automation_entity=unit.automation_entity,readings=readings,dashboard=dashboard_path(unit),id=unit.entry.entry_id,name=unit.entry.title,device=d["device"],model=d.get("model"),
                mode=d.get("mode"),linked=hasattr(unit.radar,"cipher"),mapped=unit.mapped,entities=entities(unit.hass,unit.entry),
                presence=d.get("presence"),offsets=d.get("offsets",{}),enabled=unit.prefs["enabled"])

def valid_prefs(data):
    from homeassistant.helpers import config_validation as cv
    spec={"mode":vol.In(["lights","scenes"]),"lights":[vol.All(cv.entity_id,vol.Match(r"^light\."))],
          "on_scene":vol.Any("",vol.All(cv.entity_id,vol.Match(r"^scene\."))),"off_scene":vol.Any("",vol.All(cv.entity_id,vol.Match(r"^scene\.")))}
    for k,top in [("brightness",100),("hold",90),("on_delay",600),("off_delay",600),("on_fade",120),("off_fade",120)]:
        spec[k]=vol.All(int,vol.Range(min=1 if k=="brightness" else 0,max=top))
    return vol.Schema(spec,required=True)(data)

@websocket_api.websocket_command({vol.Required("type"):"ceilingsense_duo/control",vol.Required("op"):str,
                                  vol.Optional("entry",default=""):str,vol.Optional("data",default=dict):dict})
@websocket_api.async_response
async def command(hass,connection,msg):
    units=hass.data[DOMAIN]
    op,data=msg["op"],msg["data"]
    try:
        if not connection.user.is_admin:
            raise ValueError("Administrator access required.")
        if op=="list": result=[info(u) for u in units.values()]
        else:
            unit=units[msg["entry"]]
            if op=="info":result=info(unit)
            elif op=="dashboard/seed":result=await seed_dashboard(unit)
            elif op=="link":
                profile=data["profile"]
                if (not isinstance(profile,dict) or profile.get("format")!="ceilingsense-1"
                    or not isinstance(profile.get("model"),str) or profile["model"] not in MODELS
                    or type(profile.get("mode")) is not int or profile["mode"] not in (1,2,3)):
                    raise ValueError("Invalid setup file")
                fields={"model":profile["model"],"mode":profile["mode"],"host":None,"key":None}
                async with unit.lock:
                    candidate=unit.radar.unlinked_copy()
                    if profile["mode"] in (1,2):
                        host=ipaddress.ip_address(str(data.get("host","")).strip())
                        if not host.is_private or host.is_multicast or host.is_loopback or host.is_unspecified:raise ValueError("Enter the sensor’s local unicast IP address")
                        if (host.version==4)!=(profile["mode"]==2):raise ValueError("Use IPv4 for Wi-Fi or IPv6 for Thread")
                        key=profile.get("key")
                        if not isinstance(key,str) or len(key)!=64 or any(c not in "abcdefABCDEF0123456789" for c in key):raise ValueError("Invalid setup key")
                        candidate.configure(str(host),key)
                        await hass.async_add_executor_job(candidate.exchange,"read")
                        fields.update(host=str(host),key=key)
                    unit.radar=candidate
                    unit.cancel();unit.last=None;unit.persist(**fields)
                result=info(unit)
            elif op=="preferences":result=unit.prefs
            elif op=="enable":
                if type(data["enabled"])!=bool:raise ValueError("Invalid enabled state")
                await unit.set_enabled(data["enabled"])
                result=unit.prefs
            elif op=="source":
                if data["entity"] not in entities(hass,unit.entry) or not data["entity"].startswith("binary_sensor."):raise ValueError("Select a binary sensor from this device")
                unit.persist(presence=data["entity"]);result=info(unit)
            elif op=="save":
                if data["revision"]!=unit.prefs["revision"]:raise ValueError("Settings changed. Reload before saving.")
                p={**unit.prefs,**valid_prefs(data["settings"]),"revision":secrets.token_hex(8)}
                unit.cancel();unit.persist(prefs=p);unit.last=None;result=p
            elif op=="calibrate":
                k=data["kind"];offsets=dict(unit.entry.data.get("offsets",{}))
                if offsets.get(k,0)!=data["expected"] or k not in ("temperature","lux"):raise ValueError("Refresh the current offset")
                v=float(data["offset"])
                if not math.isfinite(v) or abs(v)>(100 if k=="temperature" else 200000):raise ValueError("Offset out of range")
                offsets[k]=round(v,6);unit.persist(offsets=offsets)
                for sensor in getattr(unit,"calibrated",[]):sensor.async_write_ha_state()
                result=offsets
            elif op=="zones":result=unit.radar.zones.snapshot()
            elif op=="floor-plan" and unit.mapped:
                result=await hass.async_add_executor_job(unit.floor_plan.read)
            elif op=="floor-plan/change" and unit.mapped:
                min_y = -6000 if "2460" in unit.entry.data["model"] else 0
                result=await hass.async_add_executor_job(unit.floor_plan.change, data, min_y)
            elif op=="zones/change" and unit.mapped:
                if unit.entry.data.get("model","").lower().find("2460")<0 and data.get("rect") and data["rect"][1]<0:raise ValueError("LD2450 forward range starts at zero")
                await hass.async_add_executor_job(unit.radar.zones.change,data)
                result=unit.radar.zones.snapshot()
            elif op=="ld2460" and hasattr(unit.radar,"cipher"):
                if unit.entry.data.get("model") not in {"single2460","pair2460","closet2460","closetPair2460"}:
                    raise ValueError("This sensor profile has no LD2460.")
                async with unit.lock:
                    result=await hass.async_add_executor_job(radar2460.execute,unit.radar.exchange,data)
            elif op in ("stationary","hardware") and hasattr(unit.radar,"cipher"):
                model=unit.entry.data.get("model")
                allowed=({"pair2450","pair2460","closetStill","closetPair2450","closetPair2460"}
                         if op=="stationary" else {"pair2450","closet2450","closetPair2450"})
                if model not in allowed:raise ValueError("This radar control is unavailable on the selected hardware.")
                async with unit.lock:result=await hass.async_add_executor_job(unit.radar.settings,op=="stationary",data)
            else:raise ValueError("Control unavailable in this configuration")
        connection.send_result(msg["id"],result)
    except InvalidTag:
        connection.send_error(msg["id"],"sensor_error","Could not authenticate the sensor response.")
    except (OSError,KeyError,TypeError,ValueError,vol.Invalid,RuntimeError,HomeAssistantError) as exc:
        connection.send_error(msg["id"],"sensor_error",str(exc) or "The sensor did not respond.")
