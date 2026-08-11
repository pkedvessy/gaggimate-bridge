# GaggiMate Bridge

A small, continuously running bridge that connects to the GaggiMate Pro WebSocket endpoint and forwards the received telemetry messages to MQTT without modifying the payload.

The bridge is intentionally kept simple: it is responsible for connectivity and transport only. Telemetry parsing, field mapping and shot aggregation are handled downstream by Telegraf.

## Architecture

```text
GaggiMate Pro
     │
     │ WebSocket
     ▼
gaggimate-bridge
     │
     │ raw MQTT message
     ▼
 MQTT broker
     │
     ▼
 Telegraf
     │
     ├── gaggimate
     └── gaggimate_shots
          │
          ▼
      InfluxDB 3
          │
          ▼
        Grafana
```

## Responsibilities

The bridge:

- connects to the GaggiMate WebSocket endpoint
- continuously reconnects when the machine is unavailable
- receives WebSocket messages
- forwards the raw message payload to MQTT
- keeps running while the GaggiMate is powered off
- immediately starts processing again when the GaggiMate becomes available

The bridge deliberately does **not**:

- parse GaggiMate telemetry
- rename fields
- convert units
- aggregate shots
- calculate derived values
- maintain an application-level telemetry model

This keeps the bridge independent from the GaggiMate telemetry schema.

## WebSocket

The bridge connects to:

```text
ws://<GAGGIMATE_HOST>:80/ws
```

Example:

```text
ws://10.0.1.27:80/ws
```

The WebSocket endpoint is provided by the GaggiMate firmware.

When the machine is powered off or unavailable, the connection attempt fails. The bridge continuously retries instead of using exponential backoff.

This is intentional: GaggiMate can become available at any time, and the bridge should begin forwarding telemetry essentially immediately after the machine comes back online.

## MQTT

Raw WebSocket messages are published to:

```text
gaggimate/gaggia/ws
```

The MQTT payload is the original WebSocket message.

For example, a status message such as:

```json
{
  "tp": "evt:status",
  "ct": 92.961,
  "tt": 93,
  "pr": 2.625,
  "fl": 0,
  "pt": 0,
  "m": 1,
  "p": "Default",
  "puid": "CPc2tFdjDk",
  "cp": true,
  "cd": true,
  "tw": 35,
  "bta": 1,
  "bt": 1,
  "btd": 28,
  "led": true,
  "gtd": 24000,
  "gtv": 18,
  "gt": 0,
  "gact": 0,
  "wl": 65,
  "tof": 62,
  "rssi": -79,
  "bw": 0,
  "cw": 0,
  "bc": true
}
```

is forwarded without transforming the JSON payload.

## Configuration

Configuration is provided through environment variables.

Example:

```dotenv
GAGGIMATE_HOST=10.0.1.27
GAGGIMATE_WS_PORT=80
GAGGIMATE_WS_PATH=/ws

MQTT_HOST=10.0.1.102
MQTT_PORT=1883
MQTT_USER=<MQTT_USER>
MQTT_PASSWORD=<MQTT_PASSWORD>
MQTT_TOPIC=gaggimate/gaggia/ws
```

Credentials and environment-specific configuration must not be committed to Git.

## Runtime

The bridge is designed to run as a long-lived system service.

The current deployment runs it on the Telegraf VM. This avoids creating a separate VM just for the bridge while keeping the bridge independent from Home Assistant.

Recommended deployment layout:

```text
/opt/gaggimate-bridge/
├── bridge.py
├── ...
└── ...
```

## systemd

Example service:

```ini
[Unit]
Description=GaggiMate WebSocket to MQTT Bridge
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=root
WorkingDirectory=/opt/gaggimate-bridge
EnvironmentFile=/etc/gaggimate-bridge.env
ExecStart=/usr/bin/python3 /opt/gaggimate-bridge/bridge.py
Restart=always
RestartSec=1

[Install]
WantedBy=multi-user.target
```

The important behavior is the short restart/reconnect interval. The bridge should not remain offline for an extended period simply because the GaggiMate was powered off during startup.

After changing the systemd unit:

```bash
sudo systemctl daemon-reload
sudo systemctl restart gaggimate-bridge
```

Check status:

```bash
systemctl status gaggimate-bridge
```

Follow logs:

```bash
journalctl -u gaggimate-bridge -f
```

## Connection behavior

### WebSocket

The WebSocket connection is intentionally retry-based without exponential backoff.

Typical behavior:

```text
connect
   │
   ├── success ──► receive messages ──► publish MQTT
   │
   └── failure
         │
         ▼
      retry
         │
         └──────────────► connect
```

When the GaggiMate is powered off, the bridge therefore produces connection errors in the log while continuing to retry.

When the machine becomes available again, the next successful connection resumes telemetry forwarding.

### MQTT

MQTT is a required downstream transport for the bridge.

The bridge maintains the MQTT connection and reconnects when the broker becomes temporarily unavailable.

MQTT connection failures must not cause the process to terminate permanently.

## Data flow

A received WebSocket message follows this path:

```text
WebSocket frame
      │
      ▼
bridge
      │
      ├── no transformation
      │
      ▼
MQTT publish
      │
      ▼
gaggimate/gaggia/ws
      │
      ▼
Telegraf mqtt_consumer
      │
      ▼
json_v2
      │
      ├── gaggimate
      │
      └── Starlark
             │
             └── gaggimate_shots
```

The bridge therefore remains independent of the downstream InfluxDB schema.

## Logging

The bridge logs connection state and errors using standard service logging.

Typical messages include:

```text
Connecting to GaggiMate WebSocket ws://10.0.1.27:80/ws
```

and:

```text
WebSocket connection lost: ...
Retrying WebSocket connection in 1 second
```

MQTT connection state is also logged.

Logs are normally accessed through systemd:

```bash
journalctl -u gaggimate-bridge -f
```

## Installation

Clone the repository:

```bash
cd /opt
sudo git clone git@github.com:pkedvessy/gaggimate-bridge.git gaggimate-bridge
```

Create the local environment configuration:

```text
/etc/gaggimate-bridge.env
```

Set the required GaggiMate and MQTT connection parameters.

Install/enable the systemd service:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now gaggimate-bridge
```

Verify:

```bash
systemctl status gaggimate-bridge
```

## Testing MQTT output

The MQTT topic can be monitored directly:

```bash
mosquitto_sub   -h "$MQTT_HOST"   -p "$MQTT_PORT"   -u "$MQTT_USER"   -P "$MQTT_PASSWORD"   -t 'gaggimate/gaggia/ws'   -v
```

When the GaggiMate is online, raw WebSocket messages should appear on the topic.

## Design principles

### Keep the bridge dumb

The bridge is a transport adapter, not a telemetry processing service.

Keeping the payload untouched means downstream processing can evolve without requiring changes to the WebSocket collector.

### MQTT is the integration boundary

MQTT provides a clean boundary between the GaggiMate-specific WebSocket implementation and the telemetry processing stack.

The bridge can therefore be replaced or modified independently from Telegraf and Grafana.

### No dependency on Home Assistant

The bridge does not run inside Home Assistant.

Home Assistant can consume the resulting telemetry independently, but the telemetry collection pipeline does not depend on Home Assistant being available.

### No exponential backoff for WebSocket

The machine may be powered on at any time. Fast continuous reconnect attempts ensure that telemetry processing resumes quickly after the GaggiMate becomes reachable.

## Repository and deployment

The Git repository is the source of truth for the bridge application.

Current repository:

```text
git@github.com:pkedvessy/gaggimate-bridge.git
```

The deployed application is kept separately from the system configuration and credentials.

Environment-specific values and secrets must remain outside Git.

## Recovery

Restore the bridge:

```bash
cd /opt
git clone git@github.com:pkedvessy/gaggimate-bridge.git gaggimate-bridge
```

Restore the local environment file:

```text
/etc/gaggimate-bridge.env
```

Then:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now gaggimate-bridge
```

Verify:

```bash
systemctl status gaggimate-bridge
journalctl -u gaggimate-bridge -f
```
