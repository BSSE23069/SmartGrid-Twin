# SmartGrid-Twin (SP-02) — Completed Work Summary & Step-by-Step Team Handoff Prompts

**Repository:** `https://github.com/BSSE23069/SmartGrid-Twin`  
**Course:** SE461T – Internet of Things (Fall 2026) | **Deadline:** **December 31, 2026** (Google Classroom)  
**Purpose of this file:** Shows **exactly what Numan (Role 4) already finished**, and gives **Ahmed Umer, Zubair, and Jamshaid** ready-to-paste **Antigravity prompts** + step-by-step checklists so each member can finish their 25% share cleanly without breaking anything.

---

## PART 1 — What Is ALREADY DONE (Do NOT Redo or Overwrite!)

**Completed by Numan (`@BSSE23069`) — Role 4: Security (mTLS), DevOps CI/CD, Signed A/B OTA & QA (~90% of Role 4 code done)**

### 1.1 Files Completed & Verified
| File | Status | What It Does |
| :--- | :---: | :--- |
| `docker-compose.yml` | ✅ Verified | Runs 7 containers: `mg-cert-gen`, `mg-mosquitto` (`:8883`), `mg-influxdb` (`:8086`), `mg-nodered` (`:1880`), `mg-grafana` (`:3000`), `mg-edge-gateway` (`:5683/udp`), `mg-webui` (`:8000`) |
| `.env.example` | ✅ Verified | Clean dev defaults matching `docker-compose.yml` (`.env` is gitignored) |
| `.gitignore` & `.gitattributes` | ✅ Verified | Ignores `.env`, `*.key`, `security/certs/`, `ota/artifacts/`, `.pytest_cache/`, `leactures/`, `grafana_data/`, `nodered/.npm/`, `nodered/lib/`; enforces LF line endings for Linux/Docker |
| `grafana/provisioning/datasources/influxdb.yml` | ✅ Verified | Auto-provisions `MicrogridInfluxDB` (Flux, org `se461t-microgrid`, bucket `energy_telemetry`) |
| `security/gen_certs.sh` | ✅ Verified | Idempotently generates `MicrogridRootCA`, Mosquitto `server.crt/key` (SANs: `mosquitto, localhost, 127.0.0.1`), and 5 client certs: `edge-gateway`, `esp32-node01`, `nodered`, `webui`, `ota-publisher` |
| `security/mosquitto.conf` | ✅ Verified | Port `8883` only (plaintext `1883` disabled), `require_certificate true`, `use_identity_as_username true`, `allow_anonymous false`, `acl_file` |
| `security/aclfile` | ✅ Verified | Least-privilege topic permissions per certificate CN |
| `security/test_mtls.py` | ✅ **11/11 PASS** | Live verification: rejects no-cert & rogue self-signed cert; allows valid clients; blocks `esp32-node01` from writing `shadow/desired`; blocks `ota-publisher` from reading `telemetry` |
| `security/THREAT_MODEL.md` | ✅ Done | STRIDE matrix, OWASP IoT Top 10 mapping, cert rotation/CRL plan, GDPR & ethical reflection |
| `ota/sign_ota.py` | ✅ Verified | Generates firmware binary (or signs real `.bin`), SHA-256 + RSA-2048 signature, emits `manifest.json` (`ota/ota_signing.key` gitignored; `ota/ota_signing_pub.pem` committed) |
| `ota/ota_verify.py` | ✅ Verified | Simulated ESP32 dual-slot (**Slot A / Slot B**) updater: battery guard (`>=30%`), SHA-256 check, RSA verify, post-boot health check, automatic rollback |
| `ota/ota_publish.py` | ✅ Verified | Publishes signed `manifest.json` over mTLS (`ota-publisher.crt/key`) to `microgrid/{zone}/ota/notify` (QoS 2) |
| `ota/tests/test_ota.py` | ✅ **5/5 PASS** | Tests valid commit (`A→B`), 1-byte tampered binary reject, forged signature reject, low battery defer, and post-boot crash rollback (`B→A`) |
| `.github/workflows/ci.yml` | ✅ Valid | GitHub Actions: secret-leak check, `docker compose config`, Python `pytest` (`ota/`, `gateway/`, `tinyml/`), PlatformIO build & Unity tests (auto-runs once `firmware/platformio.ini` exists) |
| `benchmarks/security_ota_bench.py` | ✅ Verified | Live benchmark → `benchmarks/security_ota_results.csv` & `benchmarks/security_ota_benchmark.png` |
| `docs/INTERFACE_CONTRACT.md` | ✅ **FROZEN v1.0** | Exact CoAP endpoints, MQTT topics, QoS/LWT/Retained rules, canonical JSON/CBOR schemas, ACL matrix |
| `docs/TEAM_WORK_DIVISION.md` | ✅ Done | Equal 25% role breakdown, 8-day sprint, 18-page IEEE report outline, signed Contribution Matrix, 3-minute video script |
| `README.md` | ✅ Done | One-command startup, credentials, architecture summary, verification commands, troubleshooting |

### 1.2 Real Benchmark Numbers Already Recorded (For IEEE Report Sec. VIII-D)
- TCP connect baseline: **`3.812 ms`** mean (`14.587 ms` p95)
- Full mTLS TLS 1.3 handshake (`TLS_AES_256_GCM_SHA384`): **`14.319 ms`** mean (`19.414 ms` p95) → **`~10.5 ms` overhead**
- OTA tampered reject (SHA-256): **`0.011 ms`** mean
- OTA forged signature reject (RSA-2048): **`0.119 ms`** mean
- OTA valid commit (`A→B`) / auto-rollback (`B→A`): **`0.114–0.115 ms`** mean

### 1.3 Remaining Work ONLY for Numan (Wait / Final Week)
- [ ] Push `feat/security-cicd-ota` → open PR → merge into `main` (verify green GitHub Actions ✅)
- [ ] Invite Ahmed Umer, Zubair, and Jamshaid as GitHub collaborators
- [ ] After **Ahmed Umer** pushes `firmware/include/hal_sensors.h`: write **`firmware/test/test_fsm.cpp`** (PlatformIO Unity mocked-sensor tests)
- [ ] Dec 29–31: Fresh-clone smoke test + compile 18-page IEEE PDF + signed Contribution Matrix + stitch 3-minute video + submit on Google Classroom

---

## PART 2 — Common Setup Rules for ALL 3 Teammates (Do Before Starting!)

1. **Set YOUR OWN GitHub identity** (individual grading checks Git commit history & authorship!):
   ```bash
   git config --global user.name "Your Full Name"
   git config --global user.email "your-github-email@example.com"
   ```
2. **Clone on a WSL2-friendly drive** *(on Windows, use `C:\Users\<you>\SmartGrid-Twin`, NOT an unmounted secondary drive like `N:\`)*:
   ```bash
   git clone https://github.com/BSSE23069/SmartGrid-Twin.git
   cd SmartGrid-Twin
   cp .env.example .env
   docker compose up -d
   ```
3. **Create YOUR assigned branch** (never push directly to `main`):
   - **Ahmed Umer:** `git checkout -b feat/firmware-wokwi`
   - **Zubair:** `git checkout -b feat/gateway-protocols`
   - **Jamshaid:** `git checkout -b feat/cloud-tinyml-webui`
4. **Commit small, frequent Conventional Commits** (aim for **8–12 commits each**, not 1 giant commit at the end).
5. **Do NOT modify Numan's files** (`docker-compose.yml`, `security/`, `ota/`, `.github/workflows/ci.yml`, `docs/INTERFACE_CONTRACT.md`) without messaging the group first.
6. **Before running your Antigravity prompt:** Open `SmartGrid-Twin` in Antigravity and **copy-paste your exact prompt box below**.

---

## PART 3 — Ahmed Umer (Role 1: Embedded Firmware, HAL, FSM & Wokwi)

### Quick Status for Ahmed Umer
- **Branch:** `feat/firmware-wokwi`
- **Owned Folders:** `firmware/platformio.ini`, `firmware/include/`, `firmware/src/`, `wokwi/`, `benchmarks/payload_size_bench.py`
- **IMPORTANT Early Handoff:** Commit & push `firmware/include/hal_sensors.h` early (Day 1) so Numan can write `firmware/test/test_fsm.cpp` in parallel!

### Copy-Paste This Prompt Into Antigravity (Ahmed Umer)
```text
I am Ahmed Umer working on Role 1 (Embedded Firmware, HAL, Non-Blocking FSM & Wokwi Simulation) of the SE461T project SmartGrid-Twin (SP-02: Smart Microgrid Energy Management, Load-Shedding & Digital Twin System).

ALREADY DONE (do NOT modify or overwrite):
- docker-compose.yml (7 containers running: cert-gen, mosquitto:8883 mTLS, influxdb:8086, nodered:1880, grafana:3000, edge-gateway:5683/udp, webui:8000)
- security/ (X.509 PKI, mTLS, ACLs, test_mtls.py 11/11 PASS, THREAT_MODEL.md)
- ota/ (signed A/B OTA + rollback, 5/5 pytest PASS)
- .github/workflows/ci.yml (automatically runs `pio test -e native` and `pio run` once firmware/platformio.ini exists)
- docs/INTERFACE_CONTRACT.md (FROZEN v1.0 schemas — follow EXACTLY!)
- docs/TEAM_WORK_DIVISION.md (full project plan)
- benchmarks/security_ota_bench.py + results

FIRST: Read docs/INTERFACE_CONTRACT.md and docs/TEAM_WORK_DIVISION.md, verify I am on branch `feat/firmware-wokwi`, and do NOT edit security/, ota/, docker-compose.yml, .github/, gateway/, nodered/, webui/, tinyml/, or firmware/test/.

MY TASKS (build step-by-step and make clean separate Conventional Commits for each):
1. Create `firmware/platformio.ini` with TWO environments:
   - `[env:esp32dev]` (ESP32 Arduino framework, deps: ArduinoJson, TinyCBOR/CBOR encoder or clean compact CBOR helper, PubSubClient/WiFiClientSecure or CoAP helper, DHT sensor library, SSD1306 OLED library)
   - `[env:native]` (host-side Unity test environment with mockable HAL so Numan's `firmware/test/test_fsm.cpp` and GitHub Actions CI run without hardware)
2. Create modular Hardware Abstraction Layer (HAL) in `firmware/include/`:
   - `hal_sensors.h`: clean pure-virtual / struct-based sensor interface returning `solar_kw`, `load_kw`, `battery_soc`, `voltage_v`, `current_a`, `temp_c`, and sensor validity flag (handles NaN / out-of-range faults)
   - `hal_actuators.h`: clean interface for 3 relay breakers (`critical`, `hvac`, `ev_charger`) and status display
   - `firmware/src/hal_wokwi.cpp`: Wokwi ESP32 pin implementation (3 potentiometers for solar/load/SoC, DHT22, 3 LEDs/relays, push-button manual override, SSD1306 I2C OLED)
3. Implement deterministic Load-Shedding FSM (`firmware/include/fsm.h`, `firmware/src/fsm.cpp`):
   - Exact 5 states matching INTERFACE_CONTRACT.md: `NORMAL`, `WARNING`, `SHEDDING`, `CRITICAL_ISOLATION`, `RECOVERY`
   - Hysteresis thresholds so relays do not chatter
   - Sensor-fault fail-safe (NaN or invalid readings keep `critical` ON and shed non-essential loads safely)
   - Keep pure C++ logic free of Arduino headers so `[env:native]` compiles cleanly
   - Use non-blocking `millis()` / FreeRTOS timing — ZERO blocking `delay()` calls
4. Implement offline circular ring buffer (`firmware/include/ring_buffer.h`, `firmware/src/ring_buffer.cpp`) storing telemetry snapshots during Wi-Fi/gateway outage and draining in FIFO order on reconnect.
5. Implement dual serialization (`firmware/include/codec.h`, `firmware/src/codec.cpp`) producing exact JSON schema from INTERFACE_CONTRACT.md and compact CBOR equivalent, logging exact byte sizes.
6. Write `firmware/src/main.cpp` tying together HAL + FSM + ring buffer + JSON/CBOR serializer + CoAP/MQTT publishing stub + desired shadow handler + TinyML hook header (`firmware/include/tinyml_hook.h`).
7. Create complete Wokwi simulation in `wokwi/`:
   - `diagram.json` (ESP32 + 3 potentiometers + DHT22 + 3 LEDs/resistors for breakers + push button + SSD1306 OLED)
   - `wokwi.toml` pointing to `.pio/build/esp32dev/firmware.bin` and `.elf`
   - `wokwi/README.md` explaining how to run & trigger NORMAL -> WARNING -> SHEDDING -> CRITICAL_ISOLATION -> RECOVERY
8. Create `benchmarks/payload_size_bench.py` comparing JSON vs CBOR payload bytes, bandwidth reduction %, estimated airtime/energy savings, and FSM reaction latency; save CSV + PNG chart to `benchmarks/`.

VERIFY BEFORE FINISHING:
- `pio run -e esp32dev` compiles cleanly (if PlatformIO is installed)
- Zero `delay()` calls inside main loop
- All FSM states and JSON keys match `docs/INTERFACE_CONTRACT.md` exactly
- Run `python benchmarks/payload_size_bench.py` and verify CSV + PNG outputs
- Commit each milestone cleanly (aim for 8-10 commits) and remind me to push `feat/firmware-wokwi` and open a PR, and tell Numan `hal_sensors.h` is ready!
```

---

## PART 4 — Zubair (Role 2: Constrained Networking, CoAP/MQTT Gateway & Device Shadow)

### Quick Status for Zubair
- **Branch:** `feat/gateway-protocols`
- **Owned Folders:** `gateway/`, `benchmarks/network_protocol_bench.py`, `benchmarks/plots/` (or `benchmarks/network_*.{csv,png}`)
- **PRIORITY:** Push `gateway/requirements.txt`, `gateway/coap_mqtt_bridge.py`, and `gateway/zone_simulator.py` **first** so Jamshaid's Node-RED, InfluxDB, Grafana, and WebUI immediately get live streaming data!

### Copy-Paste This Prompt Into Antigravity (Zubair)
```text
I am Zubair working on Role 2 (Constrained Networking, CoAP-to-MQTT Edge Gateway, Device Shadow & Protocol Benchmarks) of the SE461T project SmartGrid-Twin (SP-02: Smart Microgrid Energy Management, Load-Shedding & Digital Twin System).

ALREADY DONE (do NOT modify or overwrite):
- docker-compose.yml ALREADY defines `mg-edge-gateway` (python:3.11-slim, port 5683:5683/udp, mounts ./gateway:/app and ./security/certs:/certs:ro) and runs:
  `if [ -f requirements.txt ]; then pip install --no-cache-dir -r requirements.txt && python coap_mqtt_bridge.py; ...`
- security/ (mTLS Mosquitto on `mosquitto:8883` inside Docker / `localhost:8883` on host, `edge-gateway.crt/key` + `ca.crt`, ACL `readwrite microgrid/#`, test_mtls.py 11/11 PASS)
- ota/ (signed A/B OTA + rollback, 5/5 pytest PASS)
- .github/workflows/ci.yml (automatically installs `gateway/requirements.txt` and runs `pytest -v gateway/tests/`!)
- docs/INTERFACE_CONTRACT.md (FROZEN v1.0 schemas — follow EXACTLY!)
- docs/TEAM_WORK_DIVISION.md (full project plan)

FIRST: Read docs/INTERFACE_CONTRACT.md and docs/TEAM_WORK_DIVISION.md, verify I am on branch `feat/gateway-protocols`, and do NOT edit security/, ota/, docker-compose.yml, .github/, firmware/, wokwi/, nodered/, webui/, or tinyml/.

MY TASKS (build step-by-step and make clean separate Conventional Commits for each):
1. Create `gateway/requirements.txt` with `aiocoap`, `cbor2`, `paho-mqtt`, `python-dotenv`, `pytest`.
2. Create `gateway/device_shadow.py`:
   - Manages per-zone (`zone1`, `zone2`, `zone3`) `desired`, `reported`, `delta`, monotonic `version`, `mode`, `fsm_state`, and `ts`
   - Clean conflict resolution (ignore stale `version` updates) and `compute_delta()` method
3. Create `gateway/offline_buffer.py`:
   - SQLite store-and-forward queue (`buffer.db`) storing MQTT messages when Mosquitto is disconnected
   - Preserves FIFO order, survives restarts, and drains cleanly with 0% message loss when broker reconnects
4. Create `gateway/coap_mqtt_bridge.py`:
   - `aiocoap` UDP server on `0.0.0.0:5683`:
     - `POST /telemetry` — accepts BOTH `application/json` and `application/cbor` (auto-detect via content-format or payload inspection), validates canonical schema fields from INTERFACE_CONTRACT.md, publishes to `microgrid/{zone}/telemetry` (QoS 1) and updates `shadow/reported` (QoS 1, Retained)
     - `GET /shadow?zone=zone1` — returns current `desired` breaker state, `mode`, and `version`
   - mTLS `paho-mqtt` client (v1/v2 compatible) connecting to `MQTT_HOST:8883` (`mosquitto` inside Docker, `localhost` locally) using `/certs/ca.crt`, `/certs/edge-gateway.crt`, `/certs/edge-gateway.key`
   - Sets LWT on `microgrid/zone1/status` = `"offline_unexpected"` (QoS 1, Retained); publishes `"online"` on connect and `"offline_graceful"` on clean shutdown
   - Subscribes to `microgrid/+/shadow/desired` (QoS 2, Retained) & `microgrid/+/ota/notify` (QoS 2) and updates Device Shadow state
   - Hooks `offline_buffer.py` so outages (`docker stop mg-mosquitto`) lose zero telemetry
5. Create `gateway/zone_simulator.py`:
   - Generates realistic physics-based microgrid telemetry for `zone1`, `zone2`, `zone3` (solar irradiance curve, evening peak surges, battery SoC charge/discharge, FSM transitions matching breaker states, optional `--loss-rate` packet drop simulation)
   - Sends via CoAP `POST /telemetry` (supporting `--fmt json|cbor` and `--interval`)
   - IMPORTANT: Optionally auto-launch a background simulator thread inside `coap_mqtt_bridge.py` when env `ENABLE_INTERNAL_SIM=true` (default `true` so `docker compose up -d` immediately streams live telemetry with zero extra commands!)
6. Create `gateway/tests/test_gateway.py` (pytest):
   - Tests JSON & CBOR decode parity, Device Shadow delta/version conflict rules, SQLite offline buffer FIFO drain & recovery
7. Create `benchmarks/network_protocol_bench.py`:
   - Measures real latency/throughput/reliability comparing:
     - MQTT QoS 0 vs QoS 1 vs QoS 2 (mean, p95, p99 latency & overhead)
     - CoAP CBOR vs CoAP JSON payload size & latency
     - Packet Delivery Ratio (PDR) & p95/p99 E2E latency across 0%, 5%, 15%, 25% simulated packet loss
   - Outputs `benchmarks/network_protocol_results.csv` + `benchmarks/network_protocol_benchmark.png`

VERIFY BEFORE FINISHING:
- `pytest -v gateway/tests/` passes 100%
- `docker compose restart edge-gateway` starts cleanly, connects to `mosquitto:8883` over mTLS, and streams live `zone1..zone3` telemetry
- LWT test: `docker stop mg-mosquitto` buffers messages; `docker start mg-mosquitto` drains buffer with 0 loss
- Run `python benchmarks/network_protocol_bench.py` and confirm CSV + PNG generated
- Commit each milestone cleanly (aim for 8-10 commits) and remind me to push `feat/gateway-protocols` and open a PR!
```

---

## PART 5 — Jamshaid (Role 3: Cloud Containers, Analytics, TinyML, Node-RED & Live WebUI)

### Quick Status for Jamshaid
- **Branch:** `feat/cloud-tinyml-webui`
- **Owned Folders:** `nodered/`, `grafana/provisioning/dashboards/`, `webui/`, `tinyml/`
- **Tip:** Do **not** commit `nodered/.npm/`, `nodered/lib/`, `nodered/node_modules/`, or `nodered/flows_cred.json` (already gitignored). **Do** commit `nodered/flows.json` and `nodered/package.json`.

### Copy-Paste This Prompt Into Antigravity (Jamshaid)
```text
I am Jamshaid working on Role 3 (Cloud Containers, Analytics, TinyML, Node-RED & Real-Time WebSocket Digital Twin UI) of the SE461T project SmartGrid-Twin (SP-02: Smart Microgrid Energy Management, Load-Shedding & Digital Twin System).

ALREADY DONE (do NOT modify or overwrite):
- docker-compose.yml ALREADY runs:
  - `mg-influxdb` (port 8086, org `se461t-microgrid`, bucket `energy_telemetry`, retention `30d`, token `se461t-dev-token-2026`)
  - `mg-grafana` (port 3000, admin / `microgrid_grafana_2026`, datasource `MicrogridInfluxDB` ALREADY auto-provisioned!)
  - `mg-nodered` (port 1880, mounts `./nodered:/data` and `./security/certs:/certs:ro`)
  - `mg-webui` (port 8000, mounts `./webui:/app` and `./security/certs:/certs:ro`, runs `pip install -r requirements.txt && uvicorn app:app --host 0.0.0.0 --port 8000`)
- security/ (mTLS Mosquitto on `mosquitto:8883` inside Docker / `localhost:8883` on host, client certs `nodered.crt/key` & `webui.crt/key`, test_mtls.py 11/11 PASS)
- ota/ (signed A/B OTA + rollback, 5/5 pytest PASS)
- .github/workflows/ci.yml (automatically runs `pytest -v tinyml/tests/` if present and installs `webui/requirements.txt` & `tinyml/requirements.txt`)
- docs/INTERFACE_CONTRACT.md (FROZEN v1.0 schemas — follow EXACTLY!)
- docs/TEAM_WORK_DIVISION.md (full project plan)

FIRST: Read docs/INTERFACE_CONTRACT.md and docs/TEAM_WORK_DIVISION.md, verify I am on branch `feat/cloud-tinyml-webui`, and do NOT edit security/, ota/, docker-compose.yml, .github/, firmware/, wokwi/, or gateway/.

MY TASKS (build step-by-step and make clean separate Conventional Commits for each):
1. Build TinyML Peak-Surge Classifier in `tinyml/`:
   - `tinyml/requirements.txt` (numpy, pandas, scikit-learn, matplotlib, pytest; keep TensorFlow optional/light or provide pure-numpy INT8 quantized MLP export so Docker/CI stays fast!)
   - `tinyml/generate_dataset.py`: realistic labeled microgrid dataset (`normal`, `peak_surge`, `battery_critical`, `sensor_fault`) saved to `tinyml/dataset.csv`
   - `tinyml/train_model.py`: trains lightweight MLP/classifier, outputs Accuracy, Precision, Recall, macro-F1, `tinyml/confusion_matrix.png`, and `tinyml/metrics.json`
   - `tinyml/export_tflite.py`: quantizes weights/biases to **INT8** (TFLite if TensorFlow installed, plus clean INT8 C header `tinyml/model_header.h` compatible with ESP32/TFLite Micro, recording RAM/Flash bytes in `tinyml/metrics.json`)
   - `tinyml/inference_service.py`: lightweight callable function returning `tinyml_risk` (0.0–1.0) and predicted class
   - `tinyml/tests/test_tinyml.py`: pytest smoke tests checking output range, schema, and accuracy threshold
2. Build Node-RED Pipeline in `nodered/flows.json` (plus `nodered/README.md`):
   - MQTT-in node connecting to `mosquitto:8883` using `/certs/ca.crt`, `/certs/nodered.crt`, `/certs/nodered.key` (mTLS!)
   - Subscribes to `microgrid/+/telemetry`, `microgrid/+/status`, `microgrid/+/shadow/reported`
   - Writes InfluxDB v2 line-protocol HTTP POST to `http://influxdb:8086/api/v2/write?org=se461t-microgrid&bucket=energy_telemetry&precision=s` (using token `se461t-dev-token-2026` — zero extra palette install needed!)
   - Automated load-shedding rule: if `battery_soc < 25` OR `tinyml_risk > 0.80`, publish `microgrid/{zone}/shadow/desired` (QoS 2, Retained) shedding `ev_charger` (and `hvac` if critical)
   - Multi-tier alert logger for overload and LWT `"offline_unexpected"`
3. Provision Grafana Dashboards in `grafana/provisioning/dashboards/`:
   - `dashboards.yml` provider loading JSON dashboards from `/etc/grafana/provisioning/dashboards`
   - `microgrid_overview.json` using datasource `MicrogridInfluxDB` (Flux queries on bucket `energy_telemetry`):
     - Panels: Solar vs Load vs Grid Import (kW), Battery SoC (%), Voltage/Current/Temp, Zone Breaker States, Online/LWT Status, TinyML Surge Risk gauge, plus alert rule metadata
4. Build Real-Time FastAPI WebSocket Digital Twin Panel in `webui/`:
   - `webui/requirements.txt` (`fastapi`, `uvicorn[standard]`, `websockets`, `paho-mqtt`)
   - `webui/app.py`:
     - Connects to `mosquitto:8883` using `/certs/ca.crt`, `/certs/webui.crt`, `/certs/webui.key` (mTLS!)
     - Subscribes to `microgrid/+/telemetry`, `microgrid/+/status`, `microgrid/+/shadow/reported`
     - Exposes `GET /`, `GET /api/state`, `POST /api/shadow/{zone}` (publishes `microgrid/{zone}/shadow/desired` QoS 2), and `WS /ws` broadcasting live JSON updates
   - `webui/static/index.html`: clean dark-mode responsive dashboard (Chart.js + WebSockets) showing zone selector, live Solar/Load/SoC/TinyML risk cards, Desired vs Reported breaker comparison + **Delta badge**, manual breaker toggles, AUTO_SHED/MANUAL toggle, LWT online badge, and live event log

VERIFY BEFORE FINISHING:
- `pytest -v tinyml/tests/` passes 100%
- `tinyml/model_header.h`, `tinyml/metrics.json`, and `tinyml/confusion_matrix.png` exist
- `docker compose restart nodered grafana webui` brings up all 3 cleanly with NO errors
- `http://localhost:3000` automatically displays the Microgrid Overview dashboard (no manual import!)
- `http://localhost:8000` streams live telemetry via WebSocket and clicking a breaker publishes `shadow/desired` over mTLS
- Commit each milestone cleanly (aim for 8-10 commits; do NOT commit `nodered/.npm/` or `nodered/lib/`) and remind me to push `feat/cloud-tinyml-webui` and open a PR!
```

---

## PART 6 — Numan's Final Integration Prompt (Run AFTER Teammates Merge PRs!)

### Copy-Paste This Prompt Into Antigravity (Numan — Final Integration)
```text
I am Numan (@BSSE23069) completing final integration for SmartGrid-Twin (SP-02) after Ahmed Umer, Zubair, and Jamshaid merged their branches into `main`.

ALREADY DONE ON MAIN:
- Role 4: docker-compose.yml, security/ (mTLS/ACL/test_mtls.py/THREAT_MODEL.md), ota/ (signed A/B rollback + tests), .github/workflows/ci.yml, benchmarks/security_ota_bench.py, README.md
- Role 1 (Ahmed Umer): firmware/, wokwi/, benchmarks/payload_size_bench.py
- Role 2 (Zubair): gateway/, benchmarks/network_protocol_bench.py
- Role 3 (Jamshaid): tinyml/, nodered/, grafana/provisioning/dashboards/, webui/

PLEASE DO:
1. Write `firmware/test/test_fsm.cpp` (PlatformIO Unity mocked-sensor unit tests mocking Ahmed Umer's `firmware/include/hal_sensors.h` & `hal_actuators.h` — test all 5 FSM states, hysteresis, NaN sensor fault fail-safe, and ring buffer FIFO wrap-around).
2. Run full verification suite:
   - `docker compose down -v && docker compose up -d --build` (fresh-start test!)
   - `python security/test_mtls.py` (expect 11/11 PASS)
   - `pytest -v ota/tests/ gateway/tests/ tinyml/tests/`
   - Verify live data appears in InfluxDB, Grafana (`:3000`), and WebUI (`:8000`), and clicking a breaker flips `shadow/reported` in <2s
   - Check `git ls-files` has zero `.env`, `*.key`, `security/certs/`, or `leactures/`
3. Update `README.md` with final screenshots/benchmark table and confirm GitHub Actions CI is green across all 3 jobs.
4. Help compile our 18-page IEEE report draft (with real plots from `benchmarks/` & `tinyml/` + signed Contribution Matrix) and 3-minute video recording checklist for Google Classroom submission before Dec 31, 2026.
```

---

## PART 7 — Quick WhatsApp Message to Send to Your Group Right Now

```text
Assalam-o-Alaikum team! My Role 4 foundation (Docker stack, mTLS PKI, ACLs 11/11 PASS, signed A/B OTA 5/5 PASS, GitHub Actions CI, STRIDE threat model, frozen JSON schema & README) is ready on:
https://github.com/BSSE23069/SmartGrid-Twin

Open `docs/TEAM_WORK_DIVISION.md` for our 25% split & 8-day plan, and open `docs/TEAM_HANDOFF_PROMPTS.md` to copy-paste YOUR exact step-by-step Antigravity prompt:
- Ahmed Umer -> Part 3 (branch: feat/firmware-wokwi) — push hal_sensors.h early!
- Zubair     -> Part 4 (branch: feat/gateway-protocols) — push bridge + simulator first so cloud gets live data!
- Jamshaid   -> Part 5 (branch: feat/cloud-tinyml-webui)

Rules: Commit from YOUR OWN GitHub account on your own branch (8-10 clean commits each + PR). On Windows, keep the repo on C:\ so Docker mounts work cleanly. Code freeze: Dec 29 night!
```
