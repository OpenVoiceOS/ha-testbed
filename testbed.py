"""Home Assistant, an MQTT broker and fake devices in one container.

`seed` runs while the image is built: it makes the user, the token and the MQTT entry.
`run` starts everything. Port 8099 shows what the devices received, apart from Home Assistant.
"""
import asyncio
import copy
import json
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import aiohttp
import paho.mqtt.client as mqtt

HA = "http://127.0.0.1:8123"
CONFIG = Path("/testbed/config")
TOKEN = Path("/testbed/token")

# id: (component, name, area, first state, extra discovery fields)
DEVICES = {
    "kitchen_light": ("light", "Kitchen Light", "Kitchen", {"state": "OFF", "brightness": 255}, {}),
    "bed_light": ("light", "Bed Light", "Bedroom", {"state": "OFF", "brightness": 255}, {}),
    "coffee_machine": ("switch", "Coffee Machine", "Kitchen", {"state": "OFF"}, {}),
    "heater": ("switch", "Heater", "Bedroom", {"state": "OFF"}, {}),
    "blinds": ("cover", "Blinds", "Bedroom", {"state": "closed"}, {}),
    "outside_temperature": ("sensor", "Outside Temperature", "Garden", {"state": 15.6},
                            {"device_class": "temperature", "unit_of_measurement": "°C"}),
    "front_door": ("binary_sensor", "Front Door", "Hall", {"state": "OFF"}, {"device_class": "door"}),
}


class Devices:
    """Fake devices on the broker. A command changes the state, and the device reports it."""

    def __init__(self):
        self.lock = threading.Lock()
        self.reset_state()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, "fake-devices")
        self.client.on_connect = self.on_connect
        self.client.on_message = self.on_message
        self.client.connect("127.0.0.1")
        self.client.loop_start()

    def reset_state(self):
        self.states = {key: copy.deepcopy(device[3]) for key, device in DEVICES.items()}
        self.online = dict.fromkeys(DEVICES, True)
        self.commands = []

    def on_connect(self, client, *_):
        client.subscribe([("testbed/+/set", 1), ("homeassistant/status", 1)])
        self.announce()

    def announce(self):
        for key, (component, name, area, _, extra) in DEVICES.items():
            base = f"testbed/{key}"
            config = {"name": None, "unique_id": f"testbed_{key}", "default_entity_id": f"{component}.{key}",
                      "availability_topic": f"{base}/online", "state_topic": f"{base}/state",
                      "device": {"identifiers": [f"testbed_{key}"], "name": name, "suggested_area": area},
                      **extra}
            if component == "light":
                config |= {"schema": "json", "brightness": True, "command_topic": f"{base}/set"}
            else:
                config["value_template"] = "{{ value_json.state }}"
                if component in ("switch", "cover"):
                    config["command_topic"] = f"{base}/set"
            self.client.publish(f"homeassistant/{component}/testbed/{key}/config", json.dumps(config), 1, True)
            self.report(key)

    def report(self, key):
        self.client.publish(f"testbed/{key}/online", "online" if self.online[key] else "offline", 1, True)
        self.client.publish(f"testbed/{key}/state", json.dumps(self.states[key]), 1, True)

    def on_message(self, client, _, message):
        if message.topic == "homeassistant/status":
            if message.payload == b"online":
                self.announce()
            return
        key, payload = message.topic.split("/")[1], message.payload.decode()
        with self.lock:
            self.commands.append({"device": key, "payload": payload, "time": time.time()})
            if not self.online[key]:
                return
            if DEVICES[key][0] == "light":
                self.states[key] |= json.loads(payload)
            else:
                self.states[key]["state"] = {"OPEN": "open", "CLOSE": "closed"}.get(payload, payload)
        self.report(key)

    def change(self, key, new):
        """Change a device as a hand on its button does. ``online`` sets whether it answers."""
        with self.lock:
            self.online[key] = new.pop("online", self.online[key])
            self.states[key] |= new
        self.report(key)

    def reset(self):
        with self.lock:
            self.reset_state()
        self.announce()


def call(path, body=None, token=None):
    headers = {"Content-Type": "application/json"} | ({"Authorization": f"Bearer {token}"} if token else {})
    data = None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(HA + path, data, headers), timeout=30) as reply:
            return json.loads(reply.read() or b"null")
    except urllib.error.HTTPError as error:
        error.msg = f"{path}: {error.read().decode()}"
        raise


def ready():
    """True when Home Assistant runs and shows each device."""
    try:
        token = TOKEN.read_text()
        if call("/api/config", token=token)["state"] != "RUNNING":
            return False
        states = {s["entity_id"]: s["state"] for s in call("/api/states", token=token)}
    except (OSError, urllib.error.URLError):
        return False
    return all(states.get(f"{device[0]}.{key}", "unavailable") not in ("unavailable", "unknown")
               for key, device in DEVICES.items())


class Control(BaseHTTPRequestHandler):
    def do_GET(self):
        devices = self.server.devices
        if self.path == "/ready":
            ok = ready()
            self.answer({"ready": ok}, 200 if ok else 503)
        elif self.path == "/token":
            self.answer({"token": TOKEN.read_text()})
        elif self.path == "/devices":
            with devices.lock:
                self.answer({"states": devices.states, "online": devices.online, "commands": devices.commands})
        else:
            self.answer({"error": "not found"}, 404)

    def do_POST(self):
        devices = self.server.devices
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or "{}")
        key = self.path.removeprefix("/devices/")
        if self.path == "/reset":
            devices.reset()
        elif key in DEVICES:
            devices.change(key, body)
        else:
            return self.answer({"error": "not found"}, 404)
        self.answer({"ok": True})

    def answer(self, body, status=200):
        body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def start():
    Path("/testbed/mosquitto.conf").write_text("listener 1883 0.0.0.0\nallow_anonymous true\n")
    broker = subprocess.Popen(["mosquitto", "-c", "/testbed/mosquitto.conf"])
    for _ in range(50):
        try:
            devices = Devices()
            break
        except ConnectionRefusedError:
            time.sleep(0.1)
    server = subprocess.Popen([sys.executable, "-m", "homeassistant", "--config", str(CONFIG)])
    return broker, devices, server


async def onboard():
    """Make the user, a token that does not expire soon, and the MQTT entry."""
    client_id = HA + "/"
    code = call("/api/onboarding/users", {"client_id": client_id, "name": "Tester", "username": "tester",
                                          "password": "tester", "language": "en"})["auth_code"]
    async with aiohttp.ClientSession() as session:
        form = {"grant_type": "authorization_code", "code": code, "client_id": client_id}
        async with session.post(HA + "/auth/token", data=form) as reply:
            access = (await reply.json())["access_token"]
        async with session.ws_connect(HA + "/api/websocket") as ws:
            await ws.receive_json()
            await ws.send_json({"type": "auth", "access_token": access})
            await ws.receive_json()
            await ws.send_json({"id": 1, "type": "auth/long_lived_access_token", "client_name": "testbed",
                                "lifespan": 3650})
            token = (await ws.receive_json())["result"]
    for step in ("core_config", "analytics"):
        call(f"/api/onboarding/{step}", {}, access)
    call("/api/onboarding/integration", {"client_id": client_id, "redirect_uri": client_id}, access)
    flow = call("/api/config/config_entries/flow", {"handler": "mqtt"}, token)
    done = call(f"/api/config/config_entries/flow/{flow['flow_id']}", {
        "broker": "127.0.0.1", "port": 1883,
        "other_settings": {"set_client_cert": False, "set_ca_cert": "off", "transport": "tcp"}}, token)
    assert done["type"] == "create_entry", done
    TOKEN.write_text(token)


def seed():
    broker, devices, server = start()
    wait(lambda: call("/api/onboarding"), "Home Assistant")
    asyncio.run(onboard())
    wait(ready, "the devices")
    time.sleep(12)  # Home Assistant writes its registries 10 seconds after a change
    server.terminate()
    server.wait(60)
    broker.terminate()


def wait(check, what, seconds=120):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if check():
                return
        except (OSError, urllib.error.URLError):
            pass
        time.sleep(0.5)
    sys.exit(f"{what} did not start in {seconds} seconds")


def run():
    broker, devices, server = start()
    control = ThreadingHTTPServer(("0.0.0.0", 8099), Control)
    control.devices = devices
    threading.Thread(target=control.serve_forever, daemon=True).start()
    signal.signal(signal.SIGTERM, lambda *_: server.terminate())  # process 1 has no default action
    sys.exit(server.wait())


if __name__ == "__main__":
    {"seed": seed, "run": run}[sys.argv[1]]()
