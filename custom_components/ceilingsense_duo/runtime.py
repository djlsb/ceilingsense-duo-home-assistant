"""Local communication with a single installed sensor."""
import ipaddress
import json
import secrets
import socket
from threading import Lock
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from . import radar2410, radar2450
from .zones import ZoneMap

class Radar:
    def __init__(self, path):
        self.zones = ZoneMap(path)
        self.lock = Lock()

    def unlinked_copy(self):
        radar = Radar.__new__(Radar)
        radar.lock = Lock()
        radar.zones = self.zones
        return radar

    def configure(self, host, key):
        self.host = ipaddress.ip_address(host)
        self.cipher = AESGCM(bytes.fromhex(key))

    def exchange(self, command):
        with self.lock:
            family = socket.AF_INET6 if self.host.version == 6 else socket.AF_INET
            with socket.socket(family, socket.SOCK_DGRAM) as sock:
                sock.connect((str(self.host), 49371))
                sock.settimeout(4.5 if command.startswith("h6 ") else 2.2 if command.startswith(("hw ", "hs ")) else .8)
                nonce = secrets.token_bytes(12)
                sock.send(nonce + self.cipher.encrypt(nonce,command.encode(),b"hallway-request-v1"))
                data = sock.recv(512)
                result = json.loads(self.cipher.decrypt(data[:12],data[12:],b"hallway-reply-v1"))
                if result.get("id") != nonce.hex():
                    raise ValueError("Unexpected radar response")
                return result

    def settings(self, stationary, data):
        return (radar2410 if stationary else radar2450).execute(self.exchange,data)
