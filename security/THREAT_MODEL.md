# Threat Model, Security Architecture & GDPR Compliance (`SmartGrid-Twin` SP-02)

**Author:** Numan (`@BSSE23069`) — Role 4: Security (mTLS), DevOps CI/CD, OTA & QA Lead  
**Scope:** Full 5-layer Smart Microgrid Energy Management, Load-Shedding & Digital Twin Platform  
**Standards Referenced:** STRIDE, OWASP IoT Top 10 (2018/2024), NIST SP 800-82, GDPR (EU 2016/679)

---

## 1. Security Objectives & Trust Boundaries

| Property | Microgrid Requirement | Mechanism Implemented |
| :--- | :--- | :--- |
| **Confidentiality** | Prevent eavesdropping on energy usage & breaker commands | TLS 1.2+ / TLS 1.3 (`TLS_AES_256_GCM_SHA384`) on port `8883` |
| **Authenticity** | Ensure only provisioned devices/services join the broker | X.509 mutual TLS (`require_certificate true`, `MicrogridRootCA`) |
| **Authorization** | Prevent a compromised sensor from flipping breakers or pushing OTA | `use_identity_as_username true` + least-privilege `security/aclfile` |
| **Integrity** | Prevent malicious/corrupted firmware updates | SHA-256 digest + RSA/ECDSA signature + A/B Slot rollback (`ota/`) |
| **Availability** | Survive broker outages & lossy links without losing telemetry | MQTT QoS 1/2, LWT (`offline_unexpected`), SQLite offline queue, FSM safe mode |
| **Auditability** | Reproducible QA & leak prevention on every commit | GitHub Actions CI (`docker compose config`, pytest, Unity, secret check) |

**Trust Boundaries:**
1. **TB-1 (Field ↔ Edge Gateway):** ESP32/Wokwi smart meters communicating over CoAP/UDP `5683` inside the isolated local microgrid subnet.
2. **TB-2 (Edge Gateway / Cloud Services ↔ Mosquitto Broker):** All MQTT traffic crosses port `8883` guarded by X.509 **mTLS** and per-identity **ACLs**.
3. **TB-3 (CI/CD & OTA Server → Field Devices):** Firmware artifacts must carry a valid cryptographic signature generated outside the device before installation.
4. **TB-4 (Operator Browser ↔ FastAPI WebUI / Grafana):** Operator commands trigger `shadow/desired` writes logged with `source` and monotonic `version`.

---

## 2. STRIDE Threat Matrix

| Threat Category | Concrete Attack Scenario | Layer Affected | Severity | Mitigation Implemented | Verification |
| :--- | :--- | :--- | :---: | :--- | :--- |
| **S — Spoofing** | Rogue ESP32 impersonates `esp32-node01` to inject fake low-load readings | TB-2 (MQTT) | High | mTLS with unique per-device X.509 cert signed by `MicrogridRootCA`; `allow_anonymous false` | `security/test_mtls.py` (no-cert & rogue-CA rejected) |
| **T — Tampering** | MITM modifies `shadow/desired` to shut down `critical` breaker | TB-2 (MQTT) | Critical | TLS 1.3 authenticated encryption (`AES-256-GCM`) + broker ACL blocks sensor writes | `security/test_mtls.py` (`esp32-node01` write to `shadow/desired` denied) |
| **T — Tampering** | Attacker pushes trojanized firmware binary via `ota/notify` | TB-3 (OTA) | Critical | Detached RSA/ECDSA signature + SHA-256 hash verified before flashing inactive Slot B; auto-rollback | `ota/tests/test_ota.py` (1-byte corruption rejected → Slot A kept) |
| **R — Repudiation** | Disputed breaker command causes blackout with no audit trail | TB-4 / Cloud | Medium | Every `shadow/desired` includes `source`, `version`, and `ts`; persisted in InfluxDB | InfluxDB audit query + Mosquitto stdout logs |
| **I — Information Disclosure** | `ota-publisher` or passive sniffer reads household telemetry | TB-2 (MQTT) | High | Encrypted TLS channel; `ota-publisher` ACL has zero read permissions | `security/test_mtls.py` (`ota-publisher` read telemetry denied) |
| **I — Information Disclosure** | Developer commits `.env` tokens or `ca.key` to public GitHub | DevOps / Repo | High | `.gitignore` blocks `.env`, `*.key`, `security/certs/`; CI fails if tracked | `.github/workflows/ci.yml` secret-leak job |
| **D — Denial of Service** | Broker crash or WAN cut drops telemetry & leaves breakers stuck | Edge / Broker | High | Autonomous local ESP32 FSM (zero cloud dependency for safety); QoS 1/2 + LWT + SQLite ring buffer | Stop `mg-mosquitto` outage & recovery test |
| **E — Elevation of Privilege** | Compromised smart meter attempts to publish `ota/notify` or `shadow/desired` | TB-2 (MQTT) | Critical | Strict per-CN topic ACLs in `security/aclfile`; no wildcard `#` except `edge-gateway` | `security/test_mtls.py` ACL matrix checks |

---

## 3. OWASP IoT Top 10 Mapping

| OWASP ID | Risk | Project Control |
| :--- | :--- | :--- |
| **I1** | Weak, Guessable, or Hardcoded Passwords | Zero MQTT passwords — X.509 2048-bit RSA client certificates; `.env` overrides defaults in deployment |
| **I2** | Insecure Network Services | Plaintext MQTT (`1883`) **disabled**; only mTLS `8883` exposed |
| **I3** | Insecure Ecosystem Interfaces | Frozen schema contract (`INTERFACE_CONTRACT.md`); least-privilege topic ACLs |
| **I4** | Lack of Secure Update Mechanism | Signed A/B dual-slot OTA (`ota/sign_ota.py`, `ota/ota_verify.py`) with battery guard (`min_battery_soc >= 30%`) and rollback |
| **I5** | Use of Insecure/Outdated Components | Pinned Docker base images (`eclipse-mosquitto:2.0`, `influxdb:2.7-alpine`, `grafana:11.1.0`, `node-red:3.1`, `python:3.11-slim`) |
| **I6** | Insufficient Privacy Protection | Pseudonymized device IDs (`esp32-node01`), 30-day InfluxDB retention, zero PII collected (see Section 5) |
| **I7** | Insecure Data Transfer & Storage | TLS 1.3 transport; `server.key` (`1883:1883`, `600`) and `nodered.key` (`1000:1000`, `600`) restricted permissions |
| **I8** | Lack of Device Management | LWT (`offline_unexpected`) presence monitoring, Device Shadow drift (`delta`) tracking, versioned OTA |
| **I9** | Insecure Default Settings | `allow_anonymous false`, `require_certificate true`, read-only (`:ro`) config/cert mounts in Docker |
| **I10** | Lack of Physical Hardening | Simulation-first scope; production hardware note: enable ESP32 Secure Boot v2 + Flash Encryption + eFuse key storage |

---

## 4. Certificate Lifecycle & Revocation Plan

- **Generation:** Automated, idempotent `security/gen_certs.sh` via `mg-cert-gen` container (`2048-bit RSA`, `SHA-256`, `365-day` validity, SANs `DNS:mosquitto,DNS:localhost,IP:127.0.0.1`).
- **Rotation:** Re-issue client cert before expiry (30-day alert window) without rotating `MicrogridRootCA`.
- **Revocation (Production Upgrade):** Maintain an OpenSSL CRL (`crl.pem`) mounted via `crlfile /mosquitto/certs/crl.pem` in `mosquitto.conf`, and publish CRL updates on device decommission or key compromise.
- **Known Lab Limitation:** `coap://` (`5683/udp`) inside the local container network is unencrypted for simulation simplicity and RFC 7252 testing; production deployment upgrades TB-1 to **DTLS 1.2/1.3 (PSK or X.509)** on port `5684/udp` (`coaps://`).

---

## 5. GDPR & Ethical Engineering Reflection

Smart-meter load curves can reveal occupancy patterns (a classic smart-grid privacy risk). `SmartGrid-Twin` applies Privacy-by-Design:

1. **Data Minimization (Art. 5(1)(c)):** Telemetry captures aggregate electrical metrics (`solar_kw`, `load_kw`, `battery_soc`, `voltage_v`) — no names, emails, addresses, GPS coordinates, or appliance-level user identities.
2. **Pseudonymization (Art. 25):** Meters are identified only by zone-scoped device tokens (`esp32-node01`, `zone1`), decoupled from homeowner records.
3. **Storage Limitation (Art. 5(1)(e)):** InfluxDB enforces an explicit `30d` automatic retention policy (`INFLUXDB_RETENTION=30d`).
4. **Access Control & Security of Processing (Art. 32):** mTLS + least-privilege ACLs restrict telemetry reads to authorized analytics containers (`nodered`, `webui`, `edge-gateway`).
5. **Safety & Transparency:** Load-shedding prioritizes `critical` circuits (e.g., medical/lighting) and supports explicit `MANUAL` operator override in the digital twin panel.
