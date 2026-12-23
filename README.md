# ha-testbed
<!-- agent-hint
covers: what the container holds, how to start it, and how a test uses it
source: Dockerfile, testbed.py, configuration.yaml
generated: no
verify: scripts/test.sh
-->

One container with Home Assistant, an MQTT broker and fake devices, for the end-to-end tests of
integrations. A test sends a command through your integration, then asks the device what it
received.

## Start

```bash
docker run --rm -p 8123:8123 -p 1883:1883 -p 8099:8099 ghcr.io/openvoiceos/ha-testbed
```

`podman` works in place of `docker`. The tag is the version of Home Assistant, and `latest` is
its latest stable release.

To build the image yourself, run `docker build -t ha-testbed .`, with
`--build-arg HA_VERSION=<version>` for one version of Home Assistant. The build makes the user, the
token, the areas and the MQTT entry with that version, so a start needs no setup.

Wait for the devices, then get the token:

```bash
until curl -sf http://127.0.0.1:8099/ready; do sleep 1; done
curl -s http://127.0.0.1:8099/token
```

To test a custom integration, mount it at `/testbed/config/custom_components/<domain>`.

## Ports

| Port | What it is |
| :--- | :--- |
| 8123 | Home Assistant. The user is `tester`, the password `tester` |
| 1883 | the MQTT broker, without a password |
| 8099 | the control of the devices |

The container has no protection. Use it only on a computer that runs tests.

## Devices

| Entity | Area | First state |
| :--- | :--- | :--- |
| `light.kitchen_light` | Kitchen | off |
| `light.bed_light` | Bedroom | off |
| `switch.coffee_machine` | Kitchen | off |
| `switch.heater` | Bedroom | off |
| `cover.blinds` | Bedroom | closed |
| `sensor.outside_temperature` | Garden | 15.6 °C |
| `binary_sensor.front_door` | Hall | off |

## Control

| Request | Result |
| :--- | :--- |
| `GET /ready` | status 200 when Home Assistant runs and shows each device, and the devices listen, else 503 |
| `GET /token` | a token for the API of Home Assistant |
| `GET /devices` | the states of the devices and each command that they received while they were online |
| `POST /devices/<name>` | changes a device as a hand on its button does, for example `{"state": "ON"}`. `{"online": false}` takes it offline |
| `POST /reset` | gives each device its first state and empties the list of commands. It returns when Home Assistant shows the first states |

`GET /ready` sends a message to `testbed/flush` through Home Assistant, and the healthcheck asks it every 2 seconds.
A test that listens to all service calls or to `testbed/#` sees these messages.

The name of a device is the part of the entity after the dot.

## Use it in a test

In CI, call the shared workflow
[home-assistant-e2e.yml](https://github.com/OpenVoiceOS/gh-automations/blob/dev/docs/workflow-reference.md#home-assistant-e2eyml).
It starts the container and runs the tests of your repository.

On your computer, start the container on the network of the host, then run the same tests:

```bash
docker run --rm -d --network host ghcr.io/openvoiceos/ha-testbed
export TESTBED_HA=http://127.0.0.1:8123 TESTBED_CONTROL=http://127.0.0.1:8099
pytest tests/home_assistant
```

A test sends `POST /reset` first, because all tests share the devices.

## Test

`scripts/test.sh` builds the image, starts it on free ports and runs the tests. It needs pytest.
