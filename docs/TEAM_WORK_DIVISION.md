# SE461T Project Execution Plan & Team Work Division
**Project:** SP-02 — Smart Microgrid Energy Management, Load-Shedding & Digital Twin System (`SmartGrid-Twin`)
**Course:** SE461T – Internet of Things (Fall 2026) | Instructor: Engr. Dr. Bilal Ashfaq Ahmed
**Repository:** `https://github.com/BSSE23069/SmartGrid-Twin`
**Team (4 Members, 25% Equal Share Each):** Numan, Ahmed Umer, Zubair, Jamshaid
**Submission Deadline:** **December 31, 2026** (Google Classroom) | **Days Left from Dec 23:** 8 Days

---

## 1. Key Policies & Official Requirements (Announcement vs. Catalog)

> **Important:** Where the latest class announcement differs from the earlier Project Catalog PDF, follow the **latest class announcement** (stricter requirement).

| Requirement | Course Policy to Follow | Notes from Lecture PDFs & Catalog |
| :--- | :--- | :--- |
| **Weightage** | **20% of total course grade** | Catalog/Week 1 slides listed 15%; announcement updated it to 20%. |
| **Full-Stack CLOs** | **All 4 CLOs** (Firmware/HAL/FSM + Constrained Protocols + Docker/Cloud/TinyML + mTLS/CI-CD/OTA) | Every layer must be implemented and integrated end-to-end. |
| **Environment** | **Simulation-First (preferred)** | Wokwi, PlatformIO, `aiocoap`, Docker Compose, OpenSSL, GitHub Actions. No lab hardware required. |
| **Repo Deliverable** | Reproducible GitHub repo + **one-command startup `README.md`** | e.g., `cp .env.example .env && docker compose up -d --build`. |
| **Report Deliverable** | **15–20 page IEEE-format PDF** + **signed Contribution Matrix** | Catalog PDF said 8–10 pages; announcement requires **15–20 pages**. Target **18 pages**. |
| **Video Deliverable** | **3-minute video presentation** (architecture, all layers, implementation, results) | Replaces the live defense & individual technical viva. |
| **Individual Grading** | Scaled per student via **Git commit history, code authorship & demonstrated contribution** | Everyone must commit from their **own GitHub account** on their own branches/PRs. |
| **Deadline & Portal** | **On or before December 31, 2026** on **Google Classroom** | Freeze code by **Dec 29 night** so Dec 30–31 are safe for PDF, video & final QA. |

---

## 2. How Course Lectures Map to `SmartGrid-Twin` (SP-02)

Every member should cite the relevant lecture concepts in their code comments and IEEE report sections:

| Lecture / File | Core Topics Taught | Where It Appears in Our System |
| :--- | :--- | :--- |
| **Week 1** (Lec 1–2) | Cyber-physical loop (Sense → Process → Actuate), 3/5-layer architecture, SE view, CLOs | Architecture diagrams, end-to-end feedback loop (`meter → gateway → cloud → breaker`) |
| **Week 2** (Lec 3–4) | IoT Requirements (FR/NFR, Latency, SLAs), PlatformIO + Wokwi virtual prototyping | SLA table (`<500 ms` overload shed, `<2 s` shadow sync), `wokwi/` + `firmware/` |
| **Week 3** (Lec 5–6) | IoT Ecosystem, Sensors/Actuators, Smart Objects, Access Tech | Microgrid sensor/relay model, multi-zone smart meter design |
| **Week 4** (Lec 7–8) | Bare-metal vs. RTOS (FreeRTOS), non-blocking design, Hardware Abstraction Layer (HAL) | `firmware/include/hal_*.h`, zero `delay()` loops, FreeRTOS task/non-blocking design |
| **Week 5** (Lec 9–12) | DAQ, polling vs. interrupts, JSON serialization (ArduinoJson), Finite State Machines (FSMs) | 4-state Load-Shedding FSM, JSON vs. CBOR comparison |
| **Week 9** (Lec 17–18) | 6LoWPAN, IEEE 802.15.4, BLE, LoRaWAN, RFID/NFC | Comparative justification in report for CoAP/UDP + Wi-Fi/MQTT vs. LPWAN/6LoWPAN |
| **Week 10 & 11** *(identical decks)* | Constrained nodes (RFC 7228), IPv6/RPL, **CoAP**, **MQTT (QoS 0/1/2, Retained, LWT)**, **WebSockets**, **TLS** | `gateway/` (`aiocoap` + mTLS Mosquitto bridge), Device Shadow, live WebSocket UI |
| **Week 12** (Lec 23–24) | 5Vs of IoT Data, DIKW, Descriptive/Diagnostic/Predictive/Prescriptive analytics, Edge/Fog/Cloud | InfluxDB time-series, Grafana dashboards, TinyML peak-surge prediction |
| **Week 13** (Lec 25–26) | Cloud/NIST, Virtualization/Containers, IaaS/PaaS/SaaS, SLAs & Reliability | `docker-compose.yml` 7-service stack, reliability/recovery analysis |
| **Week 14** | IoT platforms (ThingsBoard, Kaa, open-source vs. commercial), cross-layer security | Platform comparison in Related Work, GDPR/zero-trust security layer |
| **Assignment 1** | PlatformIO + Wokwi + ESP32 + ArduinoJson + FSMs | Direct foundation for Role 1 firmware & Wokwi simulation |

---

## 3. Current Repository Audit & Day-0 Fixes (Do First!)

### What Is Already Done (by Numan — 3 commits)
- `docker-compose.yml` — 7 services wired up:
  - `cert-gen` (`alpine:3.20`, runs `security/gen_certs.sh`)
  - `mosquitto` (`eclipse-mosquitto:2.0`, port `8883`, mTLS)
  - `influxdb` (`influxdb:2.7-alpine`, port `8086`, org `se461t-microgrid`, bucket `energy_telemetry`, retention `30d`)
  - `nodered` (`nodered/node-red:3.1`, port `1880`, mounts `./nodered` & `./security/certs`)
  - `grafana` (`grafana/grafana:11.1.0`, port `3000`, mounts `./grafana/provisioning`)
  - `edge-gateway` (`python:3.11-slim`, UDP `5683:5683/udp`, expects `gateway/requirements.txt` + `gateway/coap_mqtt_bridge.py`)
  - `webui` (`python:3.11-slim`, port `8000:8000`, expects `webui/requirements.txt` + `webui/app.py`)
- `security/gen_certs.sh` — Auto-generates Root CA, broker server cert (SANs: `mosquitto`, `localhost`, `127.0.0.1`), and 4 client certs (`edge-gateway`, `nodered`, `webui`, `esp32-node01`). Proper UID permissions (`1883` Mosquitto, `1000` Node-RED).
- `security/mosquitto.conf` — Port 8883, `require_certificate true`, `use_identity_as_username true`, `allow_anonymous false`, `acl_file`.
- `security/aclfile` — Least-privilege topic ACLs for all 4 client certs.
- `grafana/provisioning/datasources/influxdb.yml` — Auto-provisions `MicrogridInfluxDB` (Flux).
- `docs/INTERFACE_CONTRACT.md` — Defines CoAP endpoints and MQTT topics.

### 4 Issues to Fix Immediately (Day 0, ~10 mins — Numan)
1. **Do NOT commit `leactures/`** (25+ MB of untracked course PDFs). Add `leactures/` to `.gitignore`.
2. **Restore `.env.example`** — It currently has uncommitted edits replacing values with `.` (`INFLUXDB_USER=.`). Restore working dev defaults matching `docker-compose.yml` so new clones run cleanly.
3. **Update `.gitignore`** — Also ignore `grafana_data/`, `nodered/node_modules/`, `nodered/.config.*`, `nodered/flows_cred.json`, `*.log`, `.DS_Store`. **Do** commit `nodered/flows.json` and `nodered/package.json`.
4. **Add `ota-publisher` ACL or route OTA through `edge-gateway`** — Currently in `security/aclfile`, only `edge-gateway` can write to `microgrid/zone1/ota/notify`. Either add an `ota-publisher` cert to `gen_certs.sh` + `aclfile`, or publish OTA notifications using `edge-gateway` credentials (document whichever you pick in `docs/INTERFACE_CONTRACT.md`).
5. **Provision Grafana dashboards folder** — `grafana/provisioning/datasources/` exists, but `grafana/provisioning/dashboards/` is still missing (Jamshaid will create it).

```bash
# Quick Day-0 check by Numan (run in repo root)
git restore .env.example
# Add leactures/, grafana_data/, nodered/node_modules/, nodered/.config.* to .gitignore
git status
```

---

## 4. System Architecture Diagram (All 4 Roles Visible)

```mermaid
flowchart LR
    subgraph R1["Role 1 — Ahmed Umer (Edge Node)"]
        ESP["ESP32 / Wokwi\nHAL + Non-blocking FSM\nJSON/CBOR + Ring Buffer"]
    end

    subgraph R2["Role 2 — Zubair (Gateway & Protocols)"]
        SIM["Multi-Zone Sim\n(Zones 1-3)"]
        GW["edge-gateway\naiocoap UDP 5683\n+ mTLS MQTT Bridge\n+ Device Shadow\n+ SQLite Buffer"]
    end

    subgraph R4["Role 4 — Numan (Security, CI/CD, OTA)"]
        PKI["OpenSSL X.509 PKI\n(cert-gen + ACLs)"]
        MQ["Mosquitto Broker\nmTLS Port 8883"]
        OTA["Signed A/B OTA\n+ Rollback Verifier"]
        CI["GitHub Actions CI\nUnity + pytest + compose"]
    end

    subgraph R3["Role 3 — Jamshaid (Cloud, Analytics, TinyML)"]
        NR["Node-RED\nRules & Ingestion\nPort 1880"]
        DB["InfluxDB 2.7\nenergy_telemetry\nPort 8086"]
        GF["Grafana 11.1\nProvisioned Dashboards\nPort 3000"]
        UI["FastAPI WebSocket UI\nDigital Twin Panel\nPort 8000"]
        ML["TinyML\nINT8 TFLite Model\nPeak-Surge Detector"]
    end

    ESP -->|"CoAP POST /telemetry\nGET /shadow (UDP 5683)"| GW
    SIM -->|"CoAP (CBOR/JSON)"| GW
    GW <-->|"MQTT QoS 1/2 + LWT\nmTLS 8883"| MQ
    PKI -.->|"X.509 certs"| MQ
    PKI -.->|"client certs"| GW
    PKI -.->|"client certs"| NR
    PKI -.->|"client certs"| UI
    OTA -->|"ota/notify (QoS 2)"| MQ
    MQ --> NR
    NR --> DB
    DB --> GF
    NR <--> ML
    MQ <--> UI
    NR -->|"shadow/desired (QoS 2)"| MQ
    UI -->|"shadow/desired (QoS 2)"| MQ
    CI -.->|"validates"| ESP
    CI -.->|"validates"| GW
    CI -.->|"validates"| UI
```

---

## 5. Frozen Shared Data Contract (Agree Before Coding!)

To prevent integration bugs, **all 4 members MUST use these exact JSON/CBOR field names and topics**.

### A. CoAP Endpoints (`edge-gateway`, UDP `5683`)
- `POST coap://<gateway>:5683/telemetry` — accepts `application/json` or `application/cbor`
- `GET coap://<gateway>:5683/shadow` — returns current `desired` breaker state & `version`

### B. MQTT Topics (mTLS Mosquitto `8883`)
| Topic | Direction | QoS | Retained | Notes |
| :--- | :--- | :---: | :---: | :--- |
| `microgrid/{zone}/telemetry` | Node/GW → Cloud | 1 | No | `{zone}` = `zone1`, `zone2`, `zone3` |
| `microgrid/{zone}/status` | Node/GW → Cloud | 1 | **Yes** | `"online"`, `"offline_graceful"`, or LWT `"offline_unexpected"` |
| `microgrid/{zone}/shadow/reported` | Node/GW → Cloud | 1 | **Yes** | Actual physical/simulated breaker state |
| `microgrid/{zone}/shadow/desired` | Cloud/UI → GW/Node | 2 | **Yes** | Commanded breaker state |
| `microgrid/{zone}/ota/notify` | OTA → GW/Node | 2 | No | Signed firmware update notification |

### C. Canonical Payload Schemas

**Telemetry (`microgrid/zone1/telemetry` & `POST /telemetry`):**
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

**Shadow Desired (`microgrid/zone1/shadow/desired`):**
```json
{
  "version": 12,
  "ts": 1766450010,
  "source": "webui",
  "breakers": { "critical": true, "hvac": false, "ev_charger": false },
  "mode": "AUTO_SHED"
}
```

**Shadow Reported (`microgrid/zone1/shadow/reported`):**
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

**OTA Notification (`microgrid/zone1/ota/notify`):**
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

## 6. Equal 4-Member Work Division (25% Each)

Each member owns **1 official SE461T role**, **exclusive folders** (zero merge conflicts), **concrete code + tests + benchmarks**, **~4–5 pages of the IEEE report**, and **~40 seconds of the 3-minute video**.

### Member 1: **Ahmed Umer** — Role 1: Embedded Firmware, HAL, FSM & Wokwi Lead *(25%)*
- **CLOs Owned:** CLO-1, CLO-2
- **Owned Folders:** `firmware/platformio.ini`, `firmware/include/`, `firmware/src/`, `wokwi/`, `benchmarks/payload_size_bench.py`
- **Deliverables:**
  1. **Modular HAL (`firmware/include/hal_sensors.h`, `hal_actuators.h`):** Clean abstraction separating sensor reads and relay actuation from business logic (so Numan's native Unity tests can mock the hardware!).
  2. **Non-Blocking Firmware / FreeRTOS:** Use `millis()` timers or FreeRTOS tasks (`xTaskCreatePinnedToCore`). **Zero blocking `delay()` calls** in loop.
  3. **Deterministic Load-Shedding FSM (`firmware/src/fsm.cpp`):** 4–5 states (`NORMAL` → `WARNING` → `SHEDDING` → `CRITICAL_ISOLATION` → `RECOVERY`) with hysteresis thresholds so relays never chatter.
  4. **JSON + CBOR Serialization (`firmware/src/codec.cpp`):** Serialize identical telemetry in both ArduinoJson and CBOR; log byte counts to compare overhead.
  5. **Wokwi Simulation (`wokwi/diagram.json`, `wokwi/wokwi.toml`, `wokwi/README.md`):** ESP32 + 3 potentiometers (solar, load, battery SoC) + DHT22 (temperature) + 3 LEDs/relays (`critical`, `hvac`, `ev_charger`) + OLED display showing state/SoC/kW + push button override.
  6. **Offline Ring Buffer (`firmware/src/ring_buffer.cpp`):** Fixed-size circular buffer storing readings when Wi-Fi/CoAP drops, draining on reconnect.
  7. **Benchmark:** `benchmarks/payload_size_bench.py` — JSON vs. CBOR payload size (bytes), estimated airtime/energy savings, FSM reaction latency.
  8. **Optional bonus:** `tinyml_hook.h` stub showing how Jamshaid's `tinyml/model_header.h` plugs into the ESP32 FSM.
- **Definition of Done:** `pio run` compiles cleanly, Wokwi runs smoothly with interactive sliders changing FSM states/LEDs, zero blocking delays, JSON & CBOR output verified.

---

### Member 2: **Zubair** — Role 2: Networking, CoAP/MQTT Edge Gateway & Device Shadow Lead *(25%)*
- **CLOs Owned:** CLO-1, CLO-3
- **Owned Folders:** `gateway/`, `benchmarks/network_protocol_bench.py`, `benchmarks/plots/` (network figures)
- **Deliverables:**
  1. **`gateway/requirements.txt`:** `aiocoap`, `cbor2`, `paho-mqtt`, `python-dotenv`, `pytest` (must match `docker-compose.yml` startup command!).
  2. **CoAP Server (`gateway/coap_mqtt_bridge.py`):**
     - `POST coap://0.0.0.0:5683/telemetry` — auto-detects **CBOR or JSON**, validates schema, forwards to MQTT.
     - `GET coap://0.0.0.0:5683/shadow` — returns latest desired breaker state & version.
  3. **mTLS MQTT Client:** Connects to `mosquitto:8883` using `/certs/ca.crt`, `/certs/edge-gateway.crt`, `/certs/edge-gateway.key`.
     - Publishes `microgrid/{zone}/telemetry` (QoS 1), `status` (QoS 1, Retained, **LWT = `"offline_unexpected"`**), `shadow/reported` (QoS 1, Retained).
     - Subscribes `microgrid/+/shadow/desired` (QoS 2, Retained) & `microgrid/+/ota/notify` (QoS 2).
  4. **Device Shadow / Digital Twin Engine (`gateway/device_shadow.py`):** Tracks `desired`, `reported`, `delta`, monotonic `version`, conflict handling, and syncs deltas back to CoAP nodes.
  5. **Store-and-Forward Offline Buffer (`gateway/offline_buffer.py`):** SQLite queue capturing telemetry when Mosquitto is unreachable (`docker stop mg-mosquitto`) and flushing in order on reconnect with **0% message loss**.
  6. **Multi-Zone Physics Simulator (`gateway/zone_simulator.py`):** Generates realistic 3-zone smart-grid data (solar curve, load surges, battery SoC physics, optional packet-loss injection) sending via CoAP so **the whole Docker stack runs live with one command** even without Wokwi open!
  7. **Unit Tests (`gateway/tests/test_gateway.py`):** Tests CBOR/JSON decoding, shadow delta computation, offline queue ordering.
  8. **Protocol Benchmark (`benchmarks/network_protocol_bench.py`):** Measures QoS 0 vs 1 vs 2 latency/overhead, CoAP vs MQTT throughput, PDR & p50/p95/p99 latency under 0%, 5%, 15%, 25% simulated packet loss. Saves CSV + Matplotlib graphs.
- **Definition of Done:** `docker compose up -d` starts `mg-edge-gateway` cleanly, logs show CoAP → mTLS MQTT flow, stopping/restarting Mosquitto proves LWT + zero-loss buffer recovery, benchmark plots generated.

---

### Member 3: **Jamshaid** — Role 3: Cloud Containers, Analytics, TinyML, Node-RED & Live WebUI Lead *(25%)*
- **CLOs Owned:** CLO-1, CLO-4
- **Owned Folders:** `nodered/`, `grafana/provisioning/dashboards/`, `webui/`, `tinyml/`
- **Deliverables:**
  1. **Node-RED Pipeline (`nodered/flows.json`, `nodered/package.json`):**
     - Connects to `mosquitto:8883` using `/certs/ca.crt`, `/certs/nodered.crt`, `/certs/nodered.key` (TLS config node).
     - Subscribes to `microgrid/+/telemetry`, `+/status`, `+/shadow/reported`.
     - Transforms & writes time-series points to InfluxDB (`energy_telemetry` bucket).
     - Implements automated load-shedding rules (e.g., if `battery_soc < 25` or `tinyml_risk > 0.80`, publish `shadow/desired` QoS 2 to shed `ev_charger` then `hvac`).
     - Triggers multi-tier alerts (INFO / WARN / CRITICAL) for overload or `offline_unexpected` LWT.
  2. **Provisioned Grafana Dashboards (`grafana/provisioning/dashboards/`):**
     - `dashboards.yml` provider + `microgrid_overview.json` dashboard auto-loaded at `http://localhost:3000`.
     - Panels: Solar vs. Load vs. Grid Import (kW), Battery SoC (%), Voltage/Current/Temp, Zone Breaker States, Online/LWT Status, TinyML Surge Risk, plus Flux threshold alert rule.
  3. **Live WebSocket Digital Twin Panel (`webui/`):**
     - `webui/requirements.txt`: `fastapi`, `uvicorn`, `websockets`, `paho-mqtt` (must match `docker-compose.yml`!).
     - `webui/app.py` + `webui/static/index.html` (clean responsive dark-mode dashboard using WebSockets + Chart.js):
       - Connects to `mosquitto:8883` using `/certs/webui.crt/key`.
       - Streams live telemetry, `desired` vs `reported` state, **delta indicator**, TinyML surge risk gauge, LWT status badge, and real-time event log.
       - Manual breaker toggle buttons + AUTO/MANUAL mode switch publishing `microgrid/zone1/shadow/desired` (QoS 2).
  4. **TinyML Peak-Surge Classifier (`tinyml/`):**
     - `generate_dataset.py` — realistic labeled microgrid time-series (`normal`, `peak_surge`, `battery_critical`, `sensor_fault`).
     - `train_model.py` — lightweight MLP / 1D-CNN, reports Accuracy, Precision, Recall, F1, Confusion Matrix plot.
     - `export_tflite.py` — quantizes to **INT8 TFLite** (`.tflite`), generates `model_header.h` (C array for ESP32 TFLite Micro), records RAM/Flash footprint in `tinyml/metrics.json`.
     - `inference_service.py` — lightweight callable scorer used by analytics/demo/tests.
- **Definition of Done:** Opening `http://localhost:3000` (Grafana) and `http://localhost:8000` (WebUI) immediately shows live moving charts and working breaker toggles; `tinyml/` outputs model + confusion matrix + footprint stats.

---

### Member 4: **Numan** — Role 4: Security (mTLS), DevOps CI/CD, Signed A/B OTA & QA Lead *(25%)*
- **CLOs Owned:** CLO-2, CLO-4
- **Already Completed:** `docker-compose.yml` skeleton, `security/{gen_certs.sh, mosquitto.conf, aclfile}`, `docs/INTERFACE_CONTRACT.md`, `grafana/provisioning/datasources/influxdb.yml`
- **Owned Folders:** `security/`, `ota/`, `.github/workflows/`, `firmware/test/`, `benchmarks/security_ota_bench.py`, root `README.md`, `.gitignore`, `.env.example`
- **Deliverables:**
  1. **Repo Hygiene & One-Command `README.md`:** Fix `.gitignore` (`leactures/` etc.), restore `.env.example`, write complete root `README.md` with architecture diagram, one-command startup, default credentials, service URLs, demo walkthrough, and troubleshooting.
  2. **Security Hardening & Verification (`security/`):**
     - Threat model document (`security/THREAT_MODEL.md`): **STRIDE matrix + OWASP IoT Top 10 mapping + GDPR/privacy reflection** (data minimization, pseudonymized device IDs, retention policy `30d`).
     - Automated verification script (`security/test_mtls.py`): Proves (a) anonymous/no-cert connection is **rejected**, (b) invalid/wrong-CA cert is **rejected**, (c) `esp32-node01` trying to publish to `shadow/desired` is **blocked by ACL**, (d) valid `edge-gateway` mTLS connection **succeeds**.
     - Update `aclfile`/`gen_certs.sh` if needed for OTA publisher.
  3. **Signed A/B OTA Pipeline (`ota/`):**
     - `sign_ota.py` — generates SHA-256 hash + RSA/ECDSA signature over firmware binary and builds `manifest.json`.
     - `ota_verify.py` — simulates ESP32 dual-slot (**Slot A / Slot B**) verifier: checks signature, checks SHA-256, checks `battery_soc >= min_battery_soc`, writes to inactive slot, runs post-boot health check, and **automatically rolls back to Slot A** if signature is tampered or health check fails!
     - `ota_publish.py` — publishes signed `microgrid/zone1/ota/notify` (QoS 2) over mTLS.
  4. **Mocked-Sensor Unit Tests (`firmware/test/test_fsm.cpp`):** PlatformIO Unity test suite mocking Ahmed Umer's HAL (`hal_sensors.h`) to test all FSM transitions, hysteresis, sensor-fault fallback (`NaN` / out-of-range), and ring-buffer wrap-around.
  5. **GitHub Actions CI/CD (`.github/workflows/ci.yml`):** Triggers on every push/PR:
     - Validates `docker compose config`.
     - Runs PlatformIO `pio test -e native` (or `pio run` build check).
     - Runs `pytest` for `gateway/tests/`, `ota/` signature/rollback tests, and `tinyml/` smoke test.
     - Checks no `.env` or private keys (`*.key`) were accidentally committed!
  6. **Security & OTA Benchmark (`benchmarks/security_ota_bench.py`):** Compares plaintext vs. TLS vs. mTLS handshake latency & CPU overhead, plus signed OTA valid-upgrade vs. tampered-rollback timing.
- **Definition of Done:** GitHub Actions shows a green ✅ badge on `main`, `test_mtls.py` prints PASS for all attack/ACL checks, OTA rollback demo catches tampered binary and restores Slot A, `README.md` works from a fresh `git clone`.

---

## 7. Equal Workload Balance Check

| Dimension | Ahmed Umer (R1) | Zubair (R2) | Jamshaid (R3) | Numan (R4) |
| :--- | :--- | :--- | :--- | :--- |
| **Core Stack** | Firmware + HAL + FSM + Wokwi | CoAP + mTLS MQTT + Shadow + Sim | Node-RED + InfluxDB/Grafana + WebUI + TinyML | Docker/PKI + Threat Model + CI/CD + Signed OTA + Unity QA |
| **Primary CLOs** | CLO-1, CLO-2 | CLO-1, CLO-3 | CLO-1, CLO-4 | CLO-2, CLO-4 |
| **Testing / Verification** | Wokwi fault scenarios | `test_gateway.py` + LWT outage test | TinyML confusion matrix + live UI test | `test_fsm.cpp` + `test_mtls.py` + CI + OTA rollback |
| **Quantitative Benchmark** | JSON vs CBOR bytes & FSM latency | QoS 0/1/2 + lossy PDR/p95/p99 | INT8 TinyML accuracy, F1, RAM/Flash | mTLS handshake tax + OTA rollback time |
| **IEEE Report Share** | ~4.5 pages | ~4.5 pages | ~4.5 pages | ~4.5 pages |
| **3-Min Video Share** | ~40 sec | ~40 sec | ~40 sec | ~40 sec (+ 20s intro/outro split) |
| **Target Share** | **25%** | **25%** | **25%** | **25%** |

---

## 8. Git Workflow & Commit Rules (Protects Everyone's Individual Grade!)

Because individual grades are scaled by **Git commit history and code authorship**, follow these rules strictly:

1. **Every member uses their OWN GitHub account** (`git config user.name` & `user.email` set to your GitHub email).
2. **Never push directly to `main`** after Day 0. Always work on your own branch:
   - Ahmed Umer: `feat/firmware-wokwi`
   - Zubair: `feat/gateway-protocols`
   - Jamshaid: `feat/cloud-tinyml-webui`
   - Numan: `feat/security-cicd-ota`
3. **Commit small, meaningful steps** (aim for **8–15 clean commits each** over the 8 days, NOT 1 giant dump at the end):
   - Use Conventional Commits: `feat(firmware): ...`, `feat(gateway): ...`, `feat(nodered): ...`, `feat(tinyml): ...`, `feat(webui): ...`, `feat(security): ...`, `feat(ota): ...`, `ci: ...`, `test: ...`, `docs: ...`
4. **Open Pull Requests (PRs)** into `main` and have a teammate review & merge.
5. **Never commit secrets or junk:** No `.env`, no `security/certs/*.key`, no `leactures/`, no `influxdb_data/`, no `grafana_data/`.

---

## 9. 8-Day Execution Timeline (Dec 23 – Dec 31, 2026)

| Date | Phase | Ahmed Umer (R1) | Zubair (R2) | Jamshaid (R3) | Numan (R4) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Dec 23** *(Day 1)* | **Setup & Contract** | Init `firmware/` PlatformIO + `hal_*.h` | `gateway/requirements.txt` + skeleton CoAP/MQTT | `tinyml/generate_dataset.py` + `webui/` skeleton | Day-0 fixes (`.gitignore`, `.env.example`), invite team, freeze contract |
| **Dec 24** *(Day 2)* | **Core Build 1** | Non-blocking FSM + JSON/CBOR codec | CoAP server + mTLS MQTT bridge + LWT | `tinyml/train_model.py` + Node-RED MQTT→InfluxDB | `security/THREAT_MODEL.md` + `security/test_mtls.py` |
| **Dec 25** *(Day 3)* | **Core Build 2** | Ring buffer + Wokwi `diagram.json` | `device_shadow.py` + `offline_buffer.py` (SQLite) | `grafana/provisioning/dashboards/` + `export_tflite.py` | `ota/sign_ota.py` + `ota_verify.py` (A/B rollback) |
| **Dec 26** *(Day 4)* | **Integration Day** | Connect Wokwi/MQTT & finalize `wokwi/` | `zone_simulator.py` live 3-zone feed | FastAPI WebSocket `webui/` + Node-RED auto-shed rule | `firmware/test/test_fsm.cpp` + `.github/workflows/ci.yml` |
| **Dec 27** *(Day 5)* | **End-to-End Test** | Full FSM demo + payload benchmark | Run QoS/lossy benchmarks + plots | Tune dashboard visuals + confusion matrix plot | Run `test_mtls.py`, OTA rollback test, `security_ota_bench.py` |
| **Dec 28** *(Day 6)* | **PR Merge & Freeze Prep** | Merge PR #1, fix integration issues | Merge PR #2, verify LWT outage recovery | Merge PR #3, verify fresh-clone charts | Merge PR #4, verify green CI & clean `docker compose up` |
| **Dec 29** *(Day 7)* | **Code Freeze & Report Draft** | Write IEEE Sec III-A/V-A (~4.5 pp) | Write IEEE Sec III-B/V-B (~4.5 pp) | Write IEEE Sec III-C/V-C (~4.5 pp) | Write IEEE Sec I/II/IV/V-D + `README.md` (~4.5 pp) |
| **Dec 30** *(Day 8)* | **Video + PDF Polish** | Record 40s clip | Record 40s clip | Record 40s clip | Record 40s clip, stitch 3:00 video, compile 18-pp IEEE PDF + sign Matrix |
| **Dec 31** *(Deadline)* | **Final Submission** | Review PDF & video | Review PDF & video | Review PDF & video | **Fresh clone smoke test + upload repo link, PDF & video to Google Classroom** |

> **Milestone Gate (Dec 26 Evening):** All 4 members do a 15-minute call to verify `docker compose up -d --build` runs the **full live pipeline** (Zone Simulator → CoAP → mTLS Mosquitto → Node-RED → InfluxDB → Grafana & WebUI) with zero errors.

---

## 10. 18-Page IEEE Report Outline (Target: 15–20 Pages)

Use the **official IEEE Conference two-column template** (Overleaf / Word). Total target: **18 pages** (safe center of 15–20).

| Section | Content | Pages | Primary Author |
| :--- | :--- | :---: | :--- |
| **Title, Abstract & Keywords** | Problem, full-stack solution, headline metrics | 0.5 | Numan (reviewed by all) |
| **I. Introduction** | Microgrid motivation, problem statement, objectives, contributions | 1.0 | Numan |
| **II. Literature Review & Related Work** | IoT energy platforms (ThingsBoard/Kaa/AWS IoT), CoAP vs. MQTT, TinyML & zero-trust gap table | 1.5 | Zubair + Jamshaid |
| **III. System Requirements & Architecture** | Functional/NFRs, SLAs, 5-layer architecture, cyber-physical loop, interface contract, sequence diagram | 2.0 | Numan + Zubair |
| **IV. Embedded Firmware & Wokwi Simulation (Role 1)** | HAL design, non-blocking/FreeRTOS task map, FSM state diagram & transition table, JSON vs. CBOR, ring buffer, Wokwi schematic screenshot | 2.5 | Ahmed Umer |
| **V. Constrained Networking, Edge Gateway & Shadow (Role 2)** | CoAP/MQTT rationale (vs. 6LoWPAN/LoRaWAN), QoS/LWT design, Device Shadow reconciliation algorithm, SQLite offline buffer, multi-zone sim | 2.5 | Zubair |
| **VI. Cloud Analytics, TinyML & Digital Twin UI (Role 3)** | Docker microservices, Node-RED rule flows, InfluxDB schema, Flux queries, Grafana screenshots, WebSocket UI screenshots, TinyML dataset/architecture/INT8 quantization | 2.5 | Jamshaid |
| **VII. Security, DevOps CI/CD, OTA & Ethics (Role 4)** | X.509 PKI & mTLS handshake, ACL matrix, STRIDE threat model, OWASP IoT Top 10, GitHub Actions pipeline, Unity mocked tests, signed A/B OTA rollback, GDPR/privacy | 2.0 | Numan |
| **VIII. Experimental Results & Benchmarks** | Consolidated tables & plots: (a) JSON vs CBOR + FSM latency (Ahmed), (b) QoS/lossy PDR & p95/p99 (Zubair), (c) TinyML confusion matrix/F1/footprint (Jamshaid), (d) mTLS tax & OTA rollback (Numan) | 2.0 | All (0.5 each) |
| **IX. Conclusion, Limitations & Future Work** | Key takeaways, simulation-vs-hardware limitations, lab ESP32/RPi migration path | 0.5 | Ahmed Umer |
| **References** | 20–25 IEEE-formatted citations (RFC 7252 CoAP, RFC 7228, MQTT 3.1.1/5.0, OWASP IoT, NIST, course concepts) | 0.5 | All (5–6 each) |
| **Appendix: Signed Contribution Matrix** | Exact table below with GitHub usernames, commit counts, roles & signatures | 0.5 | All 4 (signed) |
| **TOTAL** | | **18.0 pp** | **4.5 pp each** |

### Signed Contribution Matrix Template (Copy into Appendix)

| Team Member | Roll No. | GitHub Username | Assigned Role | Modules & Key Artifacts Owned | Report Sections | Est. Share | Signature |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| **Ahmed Umer** | `________` | `@________` | Role 1: Embedded & Firmware | `firmware/`, `wokwi/`, `benchmarks/payload_size_bench.py` | IV, VIII-A, IX | 25% | ___________ |
| **Zubair** | `________` | `@________` | Role 2: Networking & Gateway | `gateway/`, `benchmarks/network_protocol_bench.py` | II-A, V, VIII-B | 25% | ___________ |
| **Jamshaid** | `________` | `@________` | Role 3: Cloud, Analytics & TinyML | `nodered/`, `grafana/`, `webui/`, `tinyml/` | II-B, VI, VIII-C | 25% | ___________ |
| **Numan** | `________` | `@BSSE23069` | Role 4: Security, CI/CD, OTA & QA | `docker-compose.yml`, `security/`, `ota/`, `.github/`, `firmware/test/` | I, III, VII, VIII-D | 25% | ___________ |

---

## 11. 3-Minute Video Presentation Script Plan (180 Seconds Exact)

Since the video **replaces the live defense and viva**, every second counts! Record in 1080p, clear audio, crisp screen recordings (no tiny text).

| Time | Duration | Speaker | On-Screen Visuals | Key Talking Points |
| :--- | :---: | :--- | :--- | :--- |
| **0:00–0:20** | 20 s | **Numan** | Title slide + full architecture diagram | Project SP-02 (`SmartGrid-Twin`), team of 4, problem & end-to-end 5-layer stack covering all 4 CLOs. |
| **0:20–1:00** | 40 s | **Ahmed Umer** | Wokwi live simulation + JSON vs. CBOR chart | HAL + non-blocking FSM (slide potentiometer → WARNING → SHEDDING → relays flip), ring buffer, CBOR byte savings. |
| **1:00–1:40** | 40 s | **Zubair** | Terminal showing `aiocoap` + Mosquitto logs + LWT + lossy latency plot | CoAP→mTLS MQTT bridge, Device Shadow delta sync, offline SQLite buffer recovery (stop/start broker), QoS/lossy PDR & p95/p99 results. |
| **1:40–2:20** | 40 s | **Jamshaid** | Live Grafana (`:3000`) + FastAPI WebUI (`:8000`) toggle + TinyML matrix | Node-RED rules → InfluxDB → Grafana live graphs, clicking breaker on WebUI flips reported state in `<2s`, TinyML INT8 F1 & footprint. |
| **2:20–2:55** | 35 s | **Numan** | `test_mtls.py` PASS + GitHub Actions green ✅ + OTA rollback terminal | X.509 mTLS + ACL blocking unauthorized publish, CI/CD + Unity mocked tests, tampered OTA rejected & rolled back to Slot A. |
| **2:55–3:00** | 5 s | **Numan** | Closing slide (GitHub QR/link + Contribution Matrix summary) | One-command startup (`docker compose up -d --build`), thank you! |

---

## 12. Final Pre-Submission Checklist (Dec 31, 2026)

- [ ] Fresh clone test in a new folder: `cp .env.example .env && docker compose up -d --build` brings up all 7 containers cleanly with live data.
- [ ] `leactures/`, `.env`, `security/certs/*.key`, and data volumes are **NOT** in GitHub repo history.
- [ ] All 4 members have balanced, authentic commits from their own GitHub accounts on their feature branches/PRs.
- [ ] GitHub Actions CI badge is **green** on `main`.
- [ ] `docs/INTERFACE_CONTRACT.md`, `security/THREAT_MODEL.md`, and root `README.md` are complete and accurate.
- [ ] IEEE Report PDF is **15–20 pages**, properly formatted, with real screenshots/plots and **signed Contribution Matrix**.
- [ ] Video presentation is **≤ 3:00 minutes**, audible, 1080p, all 4 members speaking.
- [ ] Submitted to **Google Classroom** on or before **December 31, 2026** (confirm upload succeeded!).
