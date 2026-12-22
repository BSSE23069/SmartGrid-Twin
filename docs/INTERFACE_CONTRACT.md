# SE461T SP-02 Interface Contract (SmartGrid-Twin) — FROZEN v1.0

> All 4 roles (`firmware`, `gateway`, `cloud/tinyml/webui`, `security/ota/ci`) MUST use these exact endpoints, topics, QoS levels, and JSON/CBOR field names.

---

## 1. CoAP Endpoints (`edge-gateway`, UDP `5683`)
- `POST coap://<gateway>:5683/telemetry` — accepts `application/json` or `application/cbor`
- `GET  coap://<gateway>:5683/shadow` — returns latest `desired` breaker state and `version`

---

## 2. MQTT Topics (mTLS Mosquitto TCP `8883`)

| Topic | Direction | QoS | Retained | Notes |
| :--- | :--- | :---: | :---: | :--- |
| `microgrid/{zone}/telemetry` | Node/GW → Cloud | 1 | No | `{zone}` ∈ `{zone1, zone2, zone3}` |
| `microgrid/{zone}/status` | Node/GW → Cloud | 1 | **Yes** | `"online"`, `"offline_graceful"`, or LWT `"offline_unexpected"` |
| `microgrid/{zone}/shadow/reported` | Node/GW → Cloud | 1 | **Yes** | Actual physical/simulated breaker state |
| `microgrid/{zone}/shadow/desired` | Cloud/UI → GW/Node | 2 | **Yes** | Commanded breaker state |
| `microgrid/{zone}/ota/notify` | OTA → GW/Node | 2 | No | Signed A/B firmware manifest notification |

---

## 3. Canonical Payload Schemas

### Telemetry (`POST /telemetry` & `microgrid/{zone}/telemetry`)
```json
{
  "device_id": "esp32-node01",
  "zone": "zone1",
  "seq": 1042,
  "ts": 1766450000,
  "solar_kw": 4.25,
  "load_kw": 5.10,
  "grid_import_kw": 0.85,
  "battery_soc": 62.4,
  "voltage_v": 229.8,
  "current_a": 22.19,
  "temp_c": 34.2,
  "fsm_state": "WARNING",
  "breakers": { "critical": true, "hvac": true, "ev_charger": false },
  "tinyml_risk": 0.71,
  "payload_fmt": "json"
}
```
Allowed `fsm_state` values: `"NORMAL"`, `"WARNING"`, `"SHEDDING"`, `"CRITICAL_ISOLATION"`, `"RECOVERY"`.
Allowed `payload_fmt` values: `"json"`, `"cbor"`.

### Shadow Desired (`microgrid/{zone}/shadow/desired`)
```json
{
  "version": 12,
  "ts": 1766450010,
  "source": "webui",
  "breakers": { "critical": true, "hvac": false, "ev_charger": false },
  "mode": "AUTO_SHED"
}
```
Allowed `mode` values: `"AUTO_SHED"`, `"MANUAL"`. Allowed `source` values: `"webui"`, `"nodered"`, `"gateway"`.

### Shadow Reported (`microgrid/{zone}/shadow/reported`)
```json
{
  "version": 12,
  "ts": 1766450011,
  "fsm_state": "SHEDDING",
  "breakers": { "critical": true, "hvac": false, "ev_charger": false },
  "delta": false,
  "fw_version": "1.0.0"
}
```

### OTA Notify (`microgrid/{zone}/ota/notify`)
```json
{
  "version": "1.1.0",
  "slot": "B",
  "url": "http://ota-server:8090/firmware_v1.1.0.bin",
  "sha256": "<64-hex-chars>",
  "signature": "<base64-rsa-or-ecdsa-sig>",
  "min_battery_soc": 30
}
```

---

## 4. X.509 Client Identity & Least-Privilege ACL Matrix

Broker enforces `require_certificate true`, `use_identity_as_username true`, `allow_anonymous false`.

| Client Cert CN | Read Allowed | Write Allowed |
| :--- | :--- | :--- |
| `edge-gateway` | `microgrid/#` | `microgrid/#` |
| `esp32-node01` | `microgrid/zone1/shadow/desired`, `microgrid/zone1/ota/notify` | `microgrid/zone1/telemetry`, `microgrid/zone1/status`, `microgrid/zone1/shadow/reported` |
| `nodered` | `microgrid/+/telemetry`, `microgrid/+/status`, `microgrid/+/shadow/reported` | `microgrid/+/shadow/desired` |
| `webui` | `microgrid/+/telemetry`, `microgrid/+/status`, `microgrid/+/shadow/reported` | `microgrid/+/shadow/desired` |
| `ota-publisher` | *(none)* | `microgrid/+/ota/notify` |

---

## 5. Service Ports (Local Docker Stack)

| Service | Container | Host Port |
| :--- | :--- | :--- |
| Mosquitto (mTLS) | `mg-mosquitto` | `8883/tcp` |
| Edge Gateway (CoAP) | `mg-edge-gateway` | `5683/udp` |
| InfluxDB 2.7 | `mg-influxdb` | `8086/tcp` |
| Node-RED 3.1 | `mg-nodered` | `1880/tcp` |
| Grafana 11.1 | `mg-grafana` | `3000/tcp` |
| WebUI (FastAPI/WS) | `mg-webui` | `8000/tcp` |
