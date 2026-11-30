"""LD2450 hardware controls transported by the XIAO's authenticated Thread link."""
import struct
import threading
import time

guard = threading.Lock()
RATES = [9600,19200,38400,57600,115200,230400,256000,460800]

def bluetooth_enabled(mac):
    if len(mac) != 6:
        raise ValueError("Incomplete radar Bluetooth address.")
    off_addresses = (bytes.fromhex("08 05 04 03 02 01"), bytes(6), b"\x08" * 6, b"\xff" * 6)
    return mac not in off_addresses

def command(exchange, op, payload=b"", revision="?"):
    reply = exchange(f"hw {revision} {op:02x} {payload.hex() or '-'}")
    if "value" not in reply:
        raise ValueError("The XIAO needs the USB firmware update for wired LD2450 settings.")
    if reply["status"] != "ok":
        raise ValueError("LD2450 " + reply["status"] + ". Read the radar again.")
    return bytes.fromhex(reply["value"]), reply["rev"]

def snapshot(exchange):
    mode,_ = command(exchange,0x91)
    zones,_ = command(exchange,0xc1)
    version,_ = command(exchange,0xa0)
    mac,_ = command(exchange,0xa5)
    baud,rev = command(exchange,0x01)
    if len(mode)<1 or mode[0] not in (1,2) or len(zones)!=26 or len(mac)<6 or len(version)<8 or len(baud)!=1 or not 1<=baud[0]<=8:
        raise ValueError("Unexpected LD2450 configuration report.")
    mask,*corners=struct.unpack("<H12h",zones)
    return dict(mode=mode[0], mask=mask, corners=corners, baud=RATES[baud[0]-1],
                bluetooth=bluetooth_enabled(mac), mac=mac[:6].hex(":"),
                firmware=f"{version[3]:x}.{version[2]:02x}."+version[4:8][::-1].hex(), revision=rev)

def target_snapshot(exchange):
    frame, _ = command(exchange, 2)
    if len(frame) != 24:
        raise ValueError("Incomplete LD2450 target report.")
    targets = []
    for slot, (raw_x, raw_y, raw_speed, resolution) in enumerate(struct.iter_unpack("<4H", frame), 1):
        if not (raw_x or raw_y or raw_speed or resolution):
            continue
        def signed(raw):
            return (raw & 0x7fff) if raw & 0x8000 else -raw
        targets.append(dict(slot=slot, x_mm=signed(raw_x), y_mm=signed(raw_y),
                            speed_cms=signed(raw_speed), resolution_mm=resolution))
    return {"targets": targets}

def execute(exchange, data):
    with guard:
        if data == {"read": "targets"}:
            return target_snapshot(exchange)
        before = snapshot(exchange)
        field = data.get("field")
        if not field:
            return before
        if before != data.get("expected"):
            raise ValueError("Radar settings changed. Read the radar again.")
        value = data.get("value")
        payload = b""
        if field=="mode" and type(value) is int and value in (1,2):
            op = 0x80 if value==1 else 0x90
        elif field=="zones" and isinstance(value,dict):
            mask,coords = value.get("mask"),value.get("corners")
            if type(mask) is not int or mask not in (0,1,2) or not isinstance(coords,list) or len(coords)!=12 or any(type(v) is not int or abs(v)>6000 for v in coords):
                raise ValueError("Enter three rectangles in millimeters.")
            for x1,y1,x2,y2 in zip(*[iter(coords)]*4):
                if (x1,y1,x2,y2)!=(0,0,0,0) and (x1==x2 or y1==y2 or min(y1,y2)<0):
                    raise ValueError("Use two separate corners or four zeros for an unused zone.")
            op,payload = 0xc2,struct.pack("<H12h",mask,*coords)
        elif field=="bluetooth" and type(value) is bool:
            op,payload = 0xa4,struct.pack("<H",value)
        elif field=="baud" and value in RATES:
            op,payload = 0xa1,struct.pack("<H",RATES.index(value)+1)
        elif field in ("restart","reset"):
            op = 0xa3 if field=="restart" else 0xa2
        else:
            raise ValueError("Unsupported setting.")
        command(exchange, op, payload, before["revision"])
        if field in ("bluetooth","baud","reset","restart"):
            time.sleep(2)
        after = snapshot(exchange)
        if ((field=="zones" and any(after[k]!=value[k] for k in ("mask","corners")))
                or (field in ("bluetooth","baud","mode") and after[field]!=value)):
            raise ValueError("Radar readback differs. Reload the settings.")
        return after
