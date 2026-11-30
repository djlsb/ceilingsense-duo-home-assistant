"""LD2410C configuration frames and readback validation."""
import asyncio
import struct

START = bytes.fromhex("FD FC FB FA")
END = bytes.fromhex("04 03 02 01")

class Replies:
    def __init__(self):
        self.buffer = bytearray()
        self.queue = asyncio.Queue()

    def receive(self, _sender, chunk):
        self.buffer.extend(chunk)
        while len(self.buffer) >= 6:
            start = self.buffer.find(START)
            if start < 0:
                del self.buffer[:-3]
                return
            del self.buffer[:start]
            if len(self.buffer) < 6:
                return
            size = int.from_bytes(self.buffer[4:6], "little")
            if not 4 <= size <= 128:
                del self.buffer[:4]
                continue
            end = 6 + size
            if len(self.buffer) < end + 4:
                return
            if self.buffer[end:end+4] != END:
                del self.buffer[:4]
                continue
            self.queue.put_nowait(bytes(self.buffer[6:end]))
            del self.buffer[:end+4]

    async def command(self, client, opcode, body=b""):
        data = struct.pack("<H", opcode) + body
        await client.write_gatt_char("0000fff2-0000-1000-8000-00805f9b34fb",
                                     START + struct.pack("<H", len(data)) + data + END, response=False)
        async with asyncio.timeout(4):
            while True:
                ack = await self.queue.get()
                command, status = struct.unpack_from("<HH", ack)
                if command != (opcode | 0x100):
                    continue
                if status:
                    raise ValueError(f"Radar rejected command {opcode:02X} (status {status}).")
                return ack[4:]

def parameters(payload):
    if len(payload) != 24 or payload[:2] != b"\xaa\x08":
        raise ValueError("Unrecognized parameter report. Read the radar again.")
    return dict(moving=payload[2], stationary=payload[3], timeout=int.from_bytes(payload[22:24], "little"),
                moving_thresholds=list(payload[4:13]), stationary_thresholds=list(payload[13:22]))

def range_payload(moving, stationary, timeout):
    if any(type(x) is not int for x in (moving, stationary, timeout)) or not (
            2 <= moving <= 8 and 2 <= stationary <= 8 and 0 <= timeout <= 65535):
        raise ValueError("Choose gates 2–8 and a whole number of seconds from 0–65535.")
    return b"".join(struct.pack("<HI", key, value) for key, value in enumerate((moving, stationary, timeout)))

async def read_settings(replies, client):
    result = parameters(await replies.command(client, 0x61))
    spacing = await replies.command(client, 0xab)
    if spacing not in (b"\x00\x00",b"\x01\x00"):
        raise ValueError("Unrecognized radar gate spacing.")
    result["spacing"] = .75 if spacing[0] == 0 else .2
    version = await replies.command(client,0xa0)
    result["firmware"] = f"{version[3]:x}.{version[2]:02x}."+version[4:8][::-1].hex() if len(version)>=8 else "unknown"
    result["background_supported"] = len(version)>=8 and (version[3],version[2]) >= (2,0x44)
    try:
        light = await replies.command(client,0xae)
        if len(light)>=3:
            result.update(light_mode=light[0],light_threshold=light[1],out_level=light[2])
    except (ValueError,TimeoutError):
        pass
    return result

def integer(value, lo, hi):
    if type(value) is not int or not lo<=value<=hi:
        raise ValueError(f"Enter a whole number from {lo} to {hi}.")
    return value

async def change(replies, client, before, field, value):
    send = lambda op, data=b"": replies.command(client,op,data)
    if field=="range":
        await send(0x60,range_payload(**value))
    elif field=="gate":
        i=integer(value["gate"],0,8)
        m=integer(value["moving"],0,100)
        s=integer(value["stationary"],0,100)
        if i<2 and s!=before["stationary_thresholds"][i]:
            raise ValueError("Stationary gates 0 and 1 are fixed.")
        await send(0x64,struct.pack("<HIHIHI",0,i,1,m,2,s))
    elif field=="spacing" and value in (.2,.75):
        await send(0xaa,struct.pack("<H",int(value==.2)))
    elif field=="light" and "light_mode" in before:
        await send(0xad,bytes([integer(value["light_mode"],0,2),integer(value["light_threshold"],0,255),integer(value["out_level"],0,1),0]))
    elif field=="engineering" and type(value) is bool:
        await send(0x62 if value else 0x63)
    elif field=="background" and before["background_supported"]:
        await send(0x0b,struct.pack("<H",integer(value,10,120)))
    elif field=="background_status" and before["background_supported"]:
        reply=await send(0x1b)
        return "Background status byte: "+str(reply[0])
    elif field=="baud":
        await send(0xa1,struct.pack("<H",integer(value,1,8)))
    elif field=="password" and isinstance(value,str) and len(value)==6 and value.isascii() and value.isprintable():
        await send(0xa9,value.encode("ascii"))
    elif field=="reset":
        await send(0xa2)
    elif field!="restart":
        raise ValueError("Unsupported setting or value.")
    return None

def verify(report, field, value):
    if field in ("range","light"):
        ok = all(report.get(k)==v for k,v in value.items())
    elif field=="gate":
        i=value["gate"]
        ok=report["moving_thresholds"][i]==value["moving"] and report["stationary_thresholds"][i]==value["stationary"]
    elif field=="spacing":
        ok=report["spacing"]==value
    else:
        return
    if not ok:
        raise ValueError("Radar readback differs. Read again before retrying.")
