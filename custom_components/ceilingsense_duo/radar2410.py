"""Read the stationary radar on the second XIAO UART."""
import asyncio
import struct
import time
from .radar2450 import bluetooth_enabled, guard, RATES
from .still_protocol import change, read_settings, verify

READ = {1,2,0x61,0xab,0xae,0x1b,0xa0,0xa5}
RESTARTS = {0xaa,0xad,0xa1,0xa2,0xa3,0xa4}

class Wired:
    def __init__(self, exchange):
        self.exchange = exchange
        self.revision = "?"

    async def command(self, client, op, payload=b""):
        token = "?" if op in READ else self.revision
        r = self.exchange(f"hs {token} {op:02x} {payload.hex() or '-'}")
        if "value" not in r or r["status"]!="ok":
            raise ValueError("LD2410C serial link: "+r.get("status","unavailable")+". Check TX → D0 and RX ← D2.")
        self.revision = r["rev"]
        if op in RESTARTS:
            time.sleep(2)
        return bytes.fromhex(r["value"])

    async def snapshot(self):
        report = await read_settings(self,None)
        mac = await self.command(None,0xa5)
        speed = await self.command(None,1)
        if not speed or not 1<=speed[0]<=8: raise ValueError("Unknown UART speed.")
        report.update(bluetooth=bluetooth_enabled(mac), baud=RATES[speed[0]-1])
        return report

async def run(exchange, data):
    link=Wired(exchange)
    report=await link.snapshot()
    field=data.get("field")
    if field:
        expected=dict(data.get("expected",{}))
        for key in ("sample","message"): expected.pop(key,None)
        if expected!=report: raise ValueError("Settings changed. Read the LD2410C again.")
        value=data.get("value")
        if field=="bluetooth" and type(value) is bool:
            await link.command(None,0xa4,struct.pack("<H",int(value)))
            message=None
        elif field=="restart":
            await link.command(None,0xa3)
            message=None
        else:
            message=await change(link,None,report,field,value)
        report=await link.snapshot()
        verify(report,field,value)
        if field=="bluetooth" and report["bluetooth"]!=value: raise ValueError("Bluetooth state differs from request.")
        report["message"]=message or "Command acknowledged. Configuration read back over UART."
    try:
        frame=await link.command(None,2)
        if len(frame)>=13:
            report["sample"]=dict(engineering=frame[0]==1,state=frame[2], detection_cm=int.from_bytes(frame[9:11],"little"),moving_cm=int.from_bytes(frame[3:5],"little"),
                moving_energy=frame[5], still_cm=int.from_bytes(frame[6:8],"little"),still_energy=frame[8])
            if frame[0]==1 and len(frame)>=32:
                report["sample"].update(moving_gates=list(frame[13:22]),still_gates=list(frame[22:31]))
            if frame[0]==1 and len(frame)>=35:
                report["sample"].update(ambient=frame[31],out=frame[32])
    except ValueError:
        pass
    return report

def execute(exchange,data):
    with guard:
        return asyncio.run(run(exchange,data))
