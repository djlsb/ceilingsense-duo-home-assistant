"""Hi-Link LD2460 controls for the CeilingSense authenticated hardware channel."""
import re
import struct

RATES = (9600, 19200, 38400, 57600, 115200, 230400, 256000, 460800)
READS = {"mode": 0x0A, "geometry": 0x08, "sector": 0x12, "version": 0x0B, "sensitivity": 0x14}
MODES = ("side", "ceiling")
LEVELS = ("high", "medium", "low")


def integers(value, limits):
    if not isinstance(value, list) or len(value) != len(limits):
        raise ValueError("Enter all values in the indicated units.")
    for item, (low, high) in zip(value, limits):
        if type(item) is not int or not low <= item <= high:
            raise ValueError(f"Expected a whole number between {low} and {high}.")
    return value


def encode(action, value):
    if action in READS:
        return READS[action], b"\x01"
    if action in ("restart", "factory-reset"):
        return (0x0D if action == "restart" else 0x10), b"\x01"
    if action == "set-geometry":
        return 0x07, struct.pack("<HH", *integers(value, [(0, 65535), (0, 65535)]))
    if action == "set-sector":
        distance, start, stop = integers(value, [(0, 60), (-600, 3600), (-600, 3600)])
        return 0x11, struct.pack("<Bhh", distance, start, stop)
    if action == "set-baud" and type(value) is int and value in RATES:
        return 0x0E, bytes([RATES.index(value)])
    for key, op, options, base in (("set-mode", 9, MODES, 1), ("set-reporting", 6, ("off", "on"), 0),
                                    ("set-sensitivity", 0x13, LEVELS, 1)):
        if action == key and value in options:
            return op, bytes([options.index(value) + base])
    raise ValueError("Unknown LD2460 command or value.")


def describe(action, payload):
    if action == "geometry":
        height, tilt = struct.unpack("<HH", payload)
        return f"{height} cm, {tilt / 100:g}°"
    if action == "sector":
        radius, start, stop = struct.unpack("<Bhh", payload)
        return f"{radius / 10:g} m, {start / 10:g}° to {stop / 10:g}°"
    if action == "version":
        mode, year, month, major, minor = struct.unpack("5B", payload)
        return f"v{major}.{minor}, {2000+year}-{month:02}, installation code {mode}"
    if action in ("mode", "sensitivity"):
        options = MODES if action == "mode" else LEVELS
        if len(payload) != 1 or not 1 <= payload[0] <= len(options):
            raise ValueError("Unexpected setting in the radar reply.")
        return options[payload[0]-1]
    return "Radar acknowledged the command."


def execute(exchange, data):
    action = data.get("action", "version")
    if not isinstance(action, str):
        raise ValueError("Choose a radar action.")
    if action == "sync":
        command = "sync"
    else:
        opcode, payload = encode(action, data.get("value"))
        command = f"{opcode:02x} {payload.hex()}"
    revision = data.get("revision")
    if action in READS or action == "sync":
        revision = exchange("read")["rev"]
    if not isinstance(revision, str) or not re.fullmatch("[0-9a-f]{16}", revision):
        raise ValueError("Read a radar setting first to obtain its current revision.")
    reply = exchange(f"h6 {revision} {command}")
    status = reply.get("status", "missing_reply")
    if action == "restart" and status == "restart_sent":
        message = "Restart sent. Read the version after reboot to confirm communication."
    elif status != "ok":
        raise ValueError(f"LD2460 {action}: {status}. Read again before retrying.")
    elif action == "sync":
        message = f"Found the radar at {int(reply['value'])} baud."
    else:
        try:
            message = describe(action, bytes.fromhex(reply["value"]))
        except struct.error as exc:
            raise ValueError("Incomplete LD2460 reply.") from exc
    return {"revision": reply["rev"], "message": message}
