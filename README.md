# CeilingSense Duo for Home Assistant

Link a DJLsb CeilingSense Duo that you have already paired through Matter or BTHome. The companion adds a local setup panel and a separate editable dashboard for each sensor. It can also provide corrected temperature and illuminance readings from the linked device.

## Set up a sensor

1. [Install and configure the sensor over USB](https://djlsbusa.com/smart-home/ceilingsense-duo/install/). Save the device’s private setup file.
2. Pair Matter over Thread or Wi-Fi using Home Assistant’s Matter integration. For a Bluetooth-only build, accept its discovered BTHome device.
3. [Open this integration in the Home Assistant Marketplace](https://my.home-assistant.io/redirect/marketplace_repository/?owner=djlsb&repository=ceilingsense-duo-home-assistant&category=integration) and confirm installation on your own instance. If it offers a restart prompt, complete that step. For a manual installation, download the ZIP from [Releases](https://github.com/djlsb/ceilingsense-duo-home-assistant/releases), extract its `custom_components/ceilingsense_duo/` folder into your Home Assistant configuration directory, and restart Core.
4. [Add DJLsb CeilingSense Duo](https://my.home-assistant.io/redirect/config_flow_start/?domain=ceilingsense_duo) and choose the existing Matter or BTHome device. Repeat for each sensor.
5. Open **CeilingSense** in the sidebar as an administrator. Select the sensor, import its private setup file and supply its local address when requested for IP controls. Choose **Create or open dashboard**. Future visits preserve your Home Assistant dashboard edits.

Radar mapping and tuning depend on the fitted boards and an IP connection. Bluetooth-only devices use readings discovered through BTHome. Keep setup files and pairing details private.

[Hardware, CAD and wiring](https://github.com/djlsb/ceilingsense-duo) · [Project and build guide](https://djlsbusa.com/smart-home/ceilingsense-duo/)

## Dashboard access and calibration

Administrators use **CeilingSense** in the sidebar to choose a device, link its private setup, configure lighting and scenes, calibrate temperature or light, and manage IP-connected radar features. The dashboard readings card uses the signed-in user’s normal Home Assistant entity access. Administrator controls and radar coordinates are available only to administrators. The companion retains the local control key in the Home Assistant configuration for IP-connected sensors. Protect Home Assistant backups as you would other integration credentials.

The corrected temperature and illuminance sensors attach to the selected native device. The original readings remain available. Enter a temperature correction in degrees Celsius or a light correction in lux. If the native reading is unavailable, the corrected reading also becomes unavailable.

## Floor plan overlay

Open the linked tracking radar’s detection map and expand **Floor plan overlay**. Upload a JPEG, PNG or WebP image of the room or floor.

- With a saved detection zone, choose **Match a detection zone** and tap the three corresponding corners on the floor plan in the order shown. This keeps the plan aligned to the zone edges. Use a recognizable zone for this method.
- To align before drawing zones, choose **Match three radar landmarks**. Choose three recognizable positions on the floor that form a triangle and are at least 0.5 m apart. Select each numbered landmark, mark its location on the plan and capture a steady radar track while standing there, or enter its radar X and Y coordinates in metres. Select **Preview on map** once all three points are paired.

Preview the alignment and save it. Check a live target at a recognizable point before relying on the floor plan for placement. Repeat the alignment if the sensor moves or rotates.

The saved plan is stored locally in Home Assistant for that sensor and is available to administrators. Detection zones, exclusions and live tracks use the same radar coordinates with the plan visible or hidden.

New dashboards created after an IP-connected tracking radar is linked include the detection map. For an existing dashboard, keep using the setup panel or add this manual card with the same `entry` value as its CeilingSense readings card.

```yaml
type: custom:ceilingsense-detection-map
entry: YOUR_CEILINGSENSE_CONFIG_ENTRY_ID
```

## Validation

The companion was exercised with synthetic devices in an isolated Home Assistant Core 2026.11.3 instance. Checks covered config-flow selection, duplicate prevention, access controls, temperature unit conversion, corrections on the original device, lighting actions against fixtures, and dashboard edits across repeated setup and entry reload. Frontend fixtures exercised device selection and radar-setting forms. Physical radar tuning, installed sensing coverage and real-device pairing still require a hardware test.

## Single LD2460 build

Follow the [illustrated wiring and setup guide](https://djlsbusa.com/smart-home/ceilingsense-duo/ld2460-60mm/). Pair the device, install this companion, then select the paired device in the CeilingSense setup panel. For a detection map, link the private Matter setup file and the sensor’s local address before creating the dashboard.
