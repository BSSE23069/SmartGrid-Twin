# SmartGrid-Twin (SE461T SP-02)

[![SE461T SmartGrid-Twin CI](https://github.com/BSSE23069/SmartGrid-Twin/actions/workflows/ci.yml/badge.svg)](https://github.com/BSSE23069/SmartGrid-Twin/actions/workflows/ci.yml)

**Smart Microgrid Energy Management, Load-Shedding & Digital Twin System** — a full-stack, simulation-first IoT platform built for **SE461T: Internet of Things (Fall 2026)** covering all 4 CLOs:

- **Embedded Firmware (CLO-1, CLO-2):** Modular HAL, non-blocking load-shedding FSM, JSON/CBOR serialization, offline ring buffer, and Wokwi ESP32 simulation (`firmware/`, `wokwi/`).
- **Constrained Networking & Edge Gateway (CLO-1, CLO-3):** `aiocoap` UDP CoAP-to-MQTT bridge, QoS 1/2 + LWT (`offline_unexpected`), Device Shadow delta sync, SQLite offline buffer, and 3-zone simulator (`gateway/`).
- **Cloud Analytics, TinyML & Digital Twin UI (CLO-1, CLO-4):** Dockerized Node-RED, InfluxDB 2.7, provisioned Grafana dashboards, FastAPI WebSocket control panel, and INT8 TinyML peak-surge classifier (`nodered/`, `grafana/`, `webui/`, `tinyml/`).
- **Zero-Trust Security, CI/CD & Signed A/B OTA (CLO-2, CLO-4):** Automated X.509 PKI + TLS 1.3 mTLS broker, least-privilege ACLs, STRIDE/OWASP threat model, GitHub Actions CI, Unity mocked-sensor tests, and signed A/B OTA rollback (`security/`, `ota/`, `.github/workflows/`).

---

## One-Command Startup

**Prerequisites:** Docker Desktop (with Compose v2) and Git.

> **Windows Note:** Place the repo on a WSL2-mounted drive such as `C:\Users\<you>\SmartGrid-Twin` (not an unmounted secondary drive).

```bash
git clone https://github.com/BSSE23069/SmartGrid-Twin.git
cd SmartGrid-Twin
cp .env.example .env
docker compose up -d --build
```

Check container status:
```bash
docker compose ps
```

### Services & Default Local Credentials

| Service | URL / Port | Credentials | Notes |
| :--- | :--- | :--- | :--- |
| **Grafana 11.1** | `http://localhost:3000` | `admin` / `microgrid_grafana_2026` | Auto-provisions `MicrogridInfluxDB` datasource |
| **InfluxDB 2.7** | `http://localhost:8086` | `admin` / `microgrid_admin_pass` | Org: `se461t-microgrid`, Bucket: `energy_telemetry` (`30d`) |
| **Node-RED 3.1** | `http://localhost:1880` | *(none)* | mTLS MQTT ingestion & load-shedding rules |
| **FastAPI WebUI** | `http://localhost:8000` | *(none)* | Real-time WebSocket Digital Twin control panel |
| **Mosquitto (mTLS)** | `localhost:8883` (TCP) | X.509 client certs (`security/certs/`) | `allow_anonymous false`, plaintext `1883` disabled |
| **Edge Gateway (CoAP)** | `localhost:5683` (UDP) | Local subnet | `POST /telemetry` (CBOR/JSON), `GET /shadow` |

*(Certs are automatically generated on first startup by the `mg-cert-gen` container and are gitignored.)*

---

## Architecture & Team Division (25% Equal Share Each)

See [`docs/INTERFACE_CONTRACT.md`](docs/INTERFACE_CONTRACT.md) for frozen schemas/topics and [`docs/TEAM_WORK_DIVISION.md`](docs/TEAM_WORK_DIVISION.md) for the full 8-day sprint, IEEE report split, and 3-minute video script.

| Member | Role | Owned Directories |
| :--- | :--- | :--- |
| **Ahmed Umer** | Role 1 — Embedded Firmware, HAL, FSM & Wokwi | `firmware/{include,src}`, `wokwi/`, `benchmarks/payload_size_bench.py` |
| **Zubair** | Role 2 — CoAP/MQTT Gateway, Shadow & Protocols | `gateway/`, `benchmarks/network_protocol_bench.py` |
| **Jamshaid** | Role 3 — Cloud, Node-RED, Grafana, WebUI & TinyML | `nodered/`, `grafana/provisioning/dashboards/`, `webui/`, `tinyml/` |
| **Numan** (`@BSSE23069`) | Role 4 — mTLS Security, CI/CD, Signed OTA & QA | `docker-compose.yml`, `security/`, `ota/`, `.github/workflows/`, `firmware/test/`, `benchmarks/security_ota_bench.py` |

---

## Verification & Demo Commands

Install Python verification tools (once):
```bash
pip install paho-mqtt cryptography pytest matplotlib pyyaml
```

### 1. Verify mTLS & Least-Privilege ACLs (11 checks)
```bash
python security/test_mtls.py
```

### 2. Sign, Verify & Test A/B OTA Rollback
```bash
python ota/sign_ota.py --version 1.1.0 --slot B
pytest -v ota/tests/
# Optional: publish signed manifest to live broker (QoS 2)
python ota/ota_publish.py --zone zone1
```

### 3. Run Security & OTA Benchmark (generates CSV + PNG plot)
```bash
python benchmarks/security_ota_bench.py
```

---

## Documentation
- [`docs/INTERFACE_CONTRACT.md`](docs/INTERFACE_CONTRACT.md) — Frozen CoAP/MQTT endpoints, JSON/CBOR schemas, and ACL matrix
- [`docs/TEAM_WORK_DIVISION.md`](docs/TEAM_WORK_DIVISION.md) — Team plan, Git workflow, 8-day timeline, IEEE report & video script
- [`security/THREAT_MODEL.md`](security/THREAT_MODEL.md) — STRIDE matrix, OWASP IoT Top 10 mapping, cert lifecycle & GDPR compliance

## Troubleshooting
- **Windows bind-mount error (`not a directory` / `Is a directory`):** Docker Desktop WSL 2 may not mount secondary drives (e.g., `N:\`). Move the repo to `C:\Users\<you>\SmartGrid-Twin` and run `docker compose down && docker compose up -d`.
- **Re-generate a missing client certificate:** `docker compose up -d --force-recreate cert-gen mosquitto` (idempotent — preserves existing CA).
- **Reset everything cleanly:** `docker compose down -v && docker compose up -d --build`.
