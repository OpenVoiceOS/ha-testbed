#!/usr/bin/env bash
# Build the image, start it on free ports, run the tests, and check that it stops when it is told to.
set -euo pipefail
cd "$(dirname "$0")/.."
engine=$(command -v ${ENGINE:-podman} || command -v docker) || { echo "install podman or docker" >&2; exit 1; }
"$engine" build -t ha-testbed ${HA_VERSION:+--build-arg HA_VERSION="$HA_VERSION"} .
name=ha-testbed-test-$$
trap '"$engine" rm -f "$name" >/dev/null 2>&1 || true' EXIT
image=ha-testbed
[ "$(basename "$engine")" = docker ] || image=localhost/ha-testbed
"$engine" run -d --name "$name" -p 127.0.0.1::8123 -p 127.0.0.1::8099 "$image" >/dev/null
export TESTBED_HA="http://$("$engine" port "$name" 8123)" TESTBED_CONTROL="http://$("$engine" port "$name" 8099)"
for _ in $(seq 120); do curl -sf "$TESTBED_CONTROL/ready" >/dev/null && break; sleep 0.5; done
curl -sf "$TESTBED_CONTROL/ready" >/dev/null || { "$engine" logs "$name" | tail -40; exit 1; }
python3 -m pytest -q -p no:cacheprovider tests
"$engine" stop -t 30 "$name" >/dev/null
code=$("$engine" inspect -f '{{.State.ExitCode}}' "$name")
[ "$code" != 137 ] || { echo "the container did not stop by itself in 30 seconds" >&2; exit 1; }
