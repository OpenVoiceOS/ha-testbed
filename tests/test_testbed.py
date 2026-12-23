"""The container, seen from Home Assistant (port 8123) and from the devices (port 8099)."""
import json
import os
import time
import urllib.error
import urllib.request

import pytest

HA = os.environ.get("TESTBED_HA", "http://127.0.0.1:8123")
CONTROL = os.environ.get("TESTBED_CONTROL", "http://127.0.0.1:8099")


def http(url, body=None, token=None):
    headers = {"Content-Type": "application/json"} | ({"Authorization": f"Bearer {token}"} if token else {})
    data = None if body is None else json.dumps(body).encode()
    with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=10) as reply:
        return reply.read().decode()


def control(path, body=None):
    return json.loads(http(CONTROL + path, body))


def state(entity_id, token):
    return json.loads(http(f"{HA}/api/states/{entity_id}", token=token))["state"]


def eventually(read, expected, seconds=5):
    end = time.monotonic() + seconds
    while (value := read()) != expected and time.monotonic() < end:
        time.sleep(0.05)
    assert value == expected


@pytest.fixture
def token():
    control("/reset", {})
    token = control("/token")["token"]
    eventually(lambda: state("binary_sensor.front_door", token), "off")
    return token


@pytest.mark.parametrize("entity_id, area, value", [
    ("light.kitchen_light", "Kitchen", "off"),
    ("light.bed_light", "Bedroom", "off"),
    ("switch.coffee_machine", "Kitchen", "off"),
    ("switch.heater", "Bedroom", "off"),
    ("cover.blinds", "Bedroom", "closed"),
    ("sensor.outside_temperature", "Garden", "15.6"),
    ("binary_sensor.front_door", "Hall", "off"),
])
def test_home_assistant_has_each_device_in_its_area(token, entity_id, area, value):
    eventually(lambda: state(entity_id, token), value)
    template = {"template": "{{ area_name('" + entity_id + "') }}"}
    assert http(f"{HA}/api/template", template, token) == area


@pytest.mark.parametrize("service, device, payload, after", [
    ("light/turn_on", "kitchen_light", '{"state":"ON"}', "ON"),
    ("switch/turn_on", "heater", "ON", "ON"),
    ("cover/open_cover", "blinds", "OPEN", "open"),
])
def test_a_command_reaches_the_device(token, service, device, payload, after):
    http(f"{HA}/api/services/{service}", {"entity_id": f"{service.split('/')[0]}.{device}"}, token)
    eventually(lambda: [(c["device"], c["payload"]) for c in control("/devices")["commands"]], [(device, payload)])
    assert control("/devices")["states"][device]["state"] == after


def test_a_change_on_the_device_shows_in_home_assistant(token):
    control("/devices/front_door", {"state": "ON"})
    eventually(lambda: state("binary_sensor.front_door", token), "on")


def test_a_device_that_is_offline(token):
    control("/devices/heater", {"online": False})
    eventually(lambda: state("switch.heater", token), "unavailable")
    control("/devices/heater", {"online": True})
    eventually(lambda: state("switch.heater", token), "off")


def test_a_wrong_token_is_refused():
    with pytest.raises(urllib.error.HTTPError, match="401"):
        state("light.bed_light", "wrong")


def test_an_unknown_device_is_an_error():
    with pytest.raises(urllib.error.HTTPError, match="404"):
        control("/devices/toaster", {"state": "ON"})
