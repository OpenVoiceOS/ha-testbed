# ha-testbed

A container for end-to-end tests: Home Assistant, mosquitto and fake MQTT devices.

- `testbed.py seed` runs in the build, `testbed.py run` is the entry point.
- Add a device to `DEVICES` in `testbed.py`, to the table in `README.md` and to `tests/test_testbed.py`.
- Test: `scripts/test.sh`.
- The image has no package from outside the Home Assistant image, except `mosquitto` from Alpine.
