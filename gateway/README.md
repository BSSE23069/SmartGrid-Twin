# CoAP / MQTT Edge Gateway + Device Shadow (Role 2)

Implements the constrained-network layer of **SmartGrid-Twin** according to the
frozen [`docs/INTERFACE_CONTRACT.md`](../docs/INTERFACE_CONTRACT.md):

| File | Responsibility |
| :--- | :--- |
| `coap_mqtt_bridge.py` | `aiocoap` UDP 5683 server (`POST /telemetry`, `GET /shadow`), mTLS Paho MQTT client, LWT, control-topic subscriptions, simulator orchestration |
| `schema.py` | Auto-detecting CBOR (Content-Format 60) / JSON (50 / text/plain) decoder and canonical schema validator |
| `device_shadow.py` | Desired / reported / delta engine with monotonic `version`, stale-write rejection and equal-version conflict resolution |
| `offline_buffer.py` | SQLite WAL FIFO store-and-forward queue (0% message loss across broker outages) |
| `zone_simulator.py` | Deterministic 3-zone physics simulator (solar curve, load surges, battery SoC, FSM, TinyML risk) with configurable packet-loss injection |
| `tests/` | 20 pytest cases incl. in-process CoAP endpoint + full run-loop integration tests |

## One-command startup (Docker)

```bash
cp .env.example .env
docker compose up -d --build mg-cert-gen mg-mosquitto mg-edge-gateway
docker compose logs -f mg-edge-gateway
```

The `mg-edge-gateway` container waits for `mg-cert-gen` certs, installs
`requirements.txt`, starts the CoAP server on UDP `5683`, opens an mTLS MQTT
connection to `mosquitto:8883` as CN `edge-gateway`, and starts the built-in
3-zone simulator so live telemetry flows immediately.

## Manual CoAP demo

```bash
# Get the current desired breaker state (defaults to zone1)
aiocoap-client coap://localhost:5683/shadow
aiocoap-client 'coap://localhost:5683/shadow?zone=zone2'

# Post canonical telemetry as JSON or CBOR (Content-Format 60)
aiocoap-client -m POST -c 50 --payload '{"device_id":"esp32-node01","zone":"zone1","seq":1,"ts":1766450000,"solar_kw":4.25,"load_kw":5.1,"grid_import_kw":0.85,"battery_soc":62.4,"voltage_v":229.8,"current_a":22.19,"temp_c":34.2,"fsm_state":"WARNING","breakers":{"critical":true,"hvac":true,"ev_charger":false},"tinyml_risk":0.71}' coap://localhost:5683/telemetry
```

Malformed schema payloads receive CoAP `4.00 Bad Request`.

## Local development (no Docker)

Generate mTLS credentials first (`docker compose up -d mg-cert-gen` or
`security/gen_certs.sh`), then:

```powershell
python -m pip install -r gateway/requirements.txt
python gateway/coap_mqtt_bridge.py
python -m pytest -v gateway/tests/
python benchmarks/network_protocol_bench.py
```

Environment overrides (all optional):

| Variable | Default (Docker / local) | Meaning |
| :--- | :--- | :--- |
| `MQTT_HOST` | `mosquitto` / `localhost` | mTLS broker host |
| `MQTT_PORT` | `8883` | mTLS broker port |
| `MQTT_CERTS_DIR` | `/certs` / `security/certs` | `ca.crt`, `edge-gateway.crt`, `edge-gateway.key` |
| `COAP_HOST` / `COAP_PORT` | `0.0.0.0` / `5683` | CoAP bind address |
| `SIM_ENABLED` | `1` | `0` disables the built-in simulator (external ESP32/Wokwi only) |
| `SIM_INTERVAL` | `1.0` | Seconds between 3-zone telemetry sweeps |
| `SIM_FMT` | `json` | `json` or `cbor` wire format |
| `SIM_PACKET_LOSS` | `0.0` | Simulated CoAP packet drop fraction |
| `SIM_SEED` | `42` | Deterministic RNG seed |
| `OFFLINE_BUFFER_DB` | `/tmp/smartgrid_gateway_buffer.sqlite3` / `gateway/data/offline_buffer.sqlite3` | SQLite queue path |

## LWT & offline recovery demo

1. Watch live telemetry in Grafana (`localhost:3000`) or WebUI (`localhost:8000`).
2. `docker stop mg-mosquitto` -> gateway logs `MQTT disconnected; telemetry will be buffered in SQLite`; telemetry continues arriving over CoAP and is persisted in FIFO order.
3. `docker start mg-mosquitto` -> on reconnect the gateway publishes retained `online` status, replays every buffered message in order (QoS 1 PUBACK confirmed before deletion), and the LWT `offline_unexpected` is cleared.

> **LWT note:** MQTT LWT is per connection, so the gateway's LWT is registered on `microgrid/zone1/status` (CN `edge-gateway` has `readwrite microgrid/#`); retained `online` / `offline_graceful` status is published for all three zones.

## Shadow conflict policy

* Incoming `shadow/desired` writes are version-checked; lower versions are dropped as stale.
* Equal-version writes with different breakers are resolved by latest `ts`, with source priority `nodered` > `webui` > `gateway`, and the winning command bumps the version monotonically.
* Reported `version` advances only when the reported breaker state matches desired, so a pending `delta` can never be cleared falsely.
* The simulator reads the active desired shadow so WebUI / Node-RED breaker toggles visibly converge in telemetry and clear the delta.

## Protocol benchmark

`benchmarks/network_protocol_bench.py` measures CoAP-NON / CoAP-CON and MQTT
QoS 0 / 1 / 2 PDR, p50/p95/p99 latency, throughput and wire-byte overhead under
0%, 5%, 15% and 25% simulated packet loss, producing CSV, JSON and 4 plots in
`benchmarks/plots/`.
