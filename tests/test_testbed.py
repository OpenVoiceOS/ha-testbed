"""The container, seen from Home Assistant (port 8123) and from the devices (port 8099)."""
import json
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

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
    return control("/token")["token"]


def call(service, token, **data):
    http(f"{HA}/api/services/{service}", data, token)


def payloads():
    return [(c["device"], c["payload"]) for c in control("/devices")["commands"]]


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
    assert state(entity_id, token) == value
    template = {"template": "{{ area_name('" + entity_id + "') }}"}
    assert http(f"{HA}/api/template", template, token) == area


@pytest.mark.parametrize("service, device, payload, after", [
    ("light/turn_on", "kitchen_light", '{"state":"ON"}', "ON"),
    ("switch/turn_on", "heater", "ON", "ON"),
    ("cover/open_cover", "blinds", "OPEN", "open"),
])
def test_a_command_reaches_the_device(token, service, device, payload, after):
    call(service, token, entity_id=f"{service.split('/')[0]}.{device}")
    eventually(payloads, [(device, payload)])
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


def test_no_speech_or_radio_service_of_the_internet_is_set_up(token):
    entries = json.loads(http(f"{HA}/api/config/config_entries/entry", token=token))
    assert "mqtt" in [entry["domain"] for entry in entries]
    assert not {"google_translate", "radio_browser", "met"} & {entry["domain"] for entry in entries}


def test_nothing_of_one_test_reaches_the_next(token):
    for _ in range(30):
        call("light/turn_on", token, entity_id="light.kitchen_light")
        control("/reset", {})
        for _ in range(5):  # a late report would change the state after the reset
            assert (state("light.kitchen_light", token), payloads()) == ("off", [])


def test_resets_at_the_same_moment(token):
    with ThreadPoolExecutor(4) as pool:
        for _ in range(5):
            call("light/turn_on", token, entity_id="light.kitchen_light")
            list(pool.map(lambda _: control("/reset", {}), range(4)))
            assert (state("light.kitchen_light", token), payloads()) == ("off", [])


def test_a_message_that_no_device_knows_changes_nothing(token):
    before = control("/devices")["states"]
    for topic in ("testbed/toaster/set", "testbed/bed_light/set", "testbed/heater/set"):
        call("mqtt/publish", token, topic=topic, payload="nonsense")
    call("cover/stop_cover", token, entity_id="cover.blinds")
    eventually(payloads, [("bed_light", "nonsense"), ("heater", "nonsense"), ("blinds", "STOP")])
    assert control("/devices")["states"] == before


def test_an_offline_device_receives_nothing(token):
    control("/devices/heater", {"online": False})
    call("mqtt/publish", token, topic="testbed/heater/set", payload="ON")
    call("light/turn_on", token, entity_id="light.bed_light")
    eventually(payloads, [("bed_light", '{"state":"ON"}')])
