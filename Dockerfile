ARG HA_VERSION=stable
FROM ghcr.io/home-assistant/home-assistant:${HA_VERSION}
LABEL org.opencontainers.image.source=https://github.com/OpenVoiceOS/ha-testbed
RUN apk add --no-cache mosquitto
COPY configuration.yaml /testbed/config/
COPY testbed.py /testbed/
# the user, the token and the MQTT entry are made by this version of Home Assistant
RUN python3 /testbed/testbed.py seed
EXPOSE 8123 1883 8099
HEALTHCHECK --interval=2s --timeout=3s --start-period=60s CMD wget -qO /dev/null http://127.0.0.1:8099/ready
ENTRYPOINT ["python3", "/testbed/testbed.py", "run"]
