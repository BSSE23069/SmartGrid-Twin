# Role 3 Report Notes — Cloud, Node-RED, Grafana WebUI & TinyML

**Project:** SmartGrid-Twin (SE461T SP-02)  
**Owner:** Jamshaid (BSSE23012) — Role 3  
**Scope of this file:** Evidence index, IEEE report draft material for Section VI and Section VIII-C, figure placement,
and reproducible verification commands for the cloud/TinyML stack.

---

## 1. Evidence Index

| Evidence | Repository path | What it demonstrates |
| :--- | :--- | :--- |
| WebUI digital twin dashboard | [`webui_dashboard.png`](webui_dashboard.png) | Live responsive WebSocket dashboard: telemetry charts, battery SoC and TinyML risk gauges, desired/reported state, delta indicator, event log, breaker controls, AUTO/MANUAL modes, LWT badge. |
| Grafana status and breakers | [`../../grafana/provisioning/dashboards/evidence/grafana_status_and_breakers.png`](../../grafana/provisioning/dashboards/evidence/grafana_status_and_breakers.png) | Provisioned Grafana overview: per-zone TinyML surge risk, breaker states, online/LWT status, and telemetry charts. |
| Grafana trends and alerts | [`../../grafana/provisioning/dashboards/evidence/grafana_trends_and_alerts.png`](../../grafana/provisioning/dashboards/evidence/grafana_trends_and_alerts.png) | Live Flux time-series panels, Flux threshold alert-rule table (`risk > 0.80`, `SoC < 25%`, `load >= 9.5 kW`), and alert-event log. |
| TinyML confusion matrix | [`../../tinyml/evidence/confusion_matrix.png`](../../tinyml/evidence/confusion_matrix.png) | Held-out test confusion matrix for the 4-class MLP classifier. The PNG is copied from the deterministic training artifact so it is committed with the evidence. |
| Machine-readable metrics | [`../../tinyml/metrics.json`](../../tinyml/metrics.json) | Final float and INT8 metrics, confusion matrix, quantization parameters, and Flash/RAM footprint. Artifact paths are repo-relative for portability. |

Screenshots were captured from the live local Docker stack (`http://localhost:8000` and `http://localhost:3000`) while
`webui/mock_publisher.py --scenario mixed` supplied three-zone telemetry. The WebUI screenshot shows all three zones
online; the Grafana screenshots show live values, breaker states, LWT status, charts, threshold table, and alert rows.

---

## 2. Draft for IEEE Report Section VI

### VI. Cloud Analytics, Digital Twin, and TinyML Implementation

#### A. Cloud Architecture and Trust Boundaries

The SmartGrid-Twin cloud tier is deployed as a Docker Compose stack that isolates broker, storage,
rules, visualization, and UI services. Eclipse Mosquitto 2.0 exposes only the mTLS listener on port `8883`
(plaintext `1883` is disabled), and every service authenticates with a distinct X.509 client certificate issued
by the project CA (`nodered`, `webui`, `edge-gateway`). Mosquitto enforces least-privilege topic ACLs so that
the WebUI reads telemetry/status/reported shadow topics and publishes commands, but cannot subscribe to
`shadow/desired`. InfluxDB 2.7 stores the time series in the `energy_telemetry` bucket, Grafana 11.1 is
provisioned from version-controlled YAML/JSON, and the FastAPI WebUI provides REST and WebSocket access.

#### B. Node-RED Ingestion and Time-Series Persistence

`nodered/flows.json` uses only Node-RED core nodes (18 nodes total; no extra palette dependencies) and loads
automatically in the `nodered/node-red:3.1` container. Three mTLS MQTT inputs subscribe to:

- `microgrid/+/telemetry` (QoS 1) to `microgrid_telemetry`
- `microgrid/+/status` (QoS 1) to `microgrid_status`
- `microgrid/+/shadow/reported` (QoS 1) to `microgrid_shadow_reported`

A function node maps each payload into InfluxDB line protocol with zone tags and numeric fields, and an HTTP
request node writes the batch to `POST /api/v2/write` (`bucket=energy_telemetry`, second precision). Alert and
load-shedding transitions are written to `microgrid_alerts`. Using a core `http request` node keeps the flow
portable and avoids a third-party InfluxDB palette dependency.

#### C. Autonomous Load-Shedding and Multi-Tier Alerts

The rules flow evaluates telemetry and status in real time. Automatic load shedding engages when either
`battery_soc < 25%` or the TinyML surge risk exceeds `0.80`. It publishes a QoS 2 retained command to
`microgrid/{zone}/shadow/desired` with `source: "nodered"` and `mode: "AUTO_SHED"`, shedding
`ev_charger` first and then `hvac` while keeping the critical circuit energized. Release uses hysteresis:
the state manager requires `battery_soc >= 30%`, `tinyml_risk <= 0.60`, and the edge FSM to be neither
`SHEDDING` nor `CRITICAL_ISOLATION` before restoring all breakers. Retained desired messages keep late-joining
devices synchronized.

Node-RED also classifies events into INFO, WARN, and CRITICAL tiers, including LWT (`offline_unexpected`)
handling, overload warnings/criticals, battery low/recovered, and TinyML risk warnings/criticals. Alerts are
emitted on state transitions rather than on every telemetry sample, preventing alert storms. The CRITICAL
LWT path is verified end-to-end: broker LWT -> Node-RED alert -> InfluxDB `microgrid_alerts` -> WebUI CRITICAL
event -> Grafana alert log.

#### D. Grafana Provisioning and Observability

Grafana provisioning (`grafana/provisioning/dashboards/dashboards.yml`) loads the `SmartGrid-Twin` folder
automatically. The InfluxDB datasource (`MicrogridInfluxDB`, UID `P9876FA89054346A5`) is also provisioned, so a
fresh clone requires no manual datasource or dashboard clicks. The dashboard (`microgrid_overview.json`, UID
`smartgrid-twin-overview`) contains 18 panels refreshed every 5 seconds: per-zone battery SoC, TinyML surge
risk, breaker states, online/LWT status, aggregate solar/load/grid-import power, voltage, current,
temperature, a Flux threshold alert-rule table, and an alert-event table.

The threshold rule is implemented as a Flux query over the latest point per zone. It emits `BREACH` when
`tinyml_risk > 0.80`, `battery_soc < 25%`, or `load_kw >= 9.5 kW`, and labels each row with the applicable
rule (`TINYML_SURGE`, `BATTERY_LOW`, `OVERLOAD`). This makes both normal and breached zones visible in one
table for operators and for the report screenshots.

#### E. Digital Twin WebUI and Real-Time Control

The FastAPI backend (`webui/app.py`) runs a lifespan-managed mTLS MQTT bridge using the `webui` certificate.
It exposes health/state/zone REST endpoints and a WebSocket endpoint (`/ws`). On connection the UI receives a
`snapshot`; subsequently it receives `telemetry`, `status`, `shadow`, `event`, and `mqtt` messages. The
dashboard supports ping/pong keepalive and inbound desired-state commands, with explicit `ack`/`error` replies.

The frontend (`webui/static/index.html`) is a responsive, dark-mode dashboard built with WebSockets and a
locally vendored Chart.js 4.4.7 bundle, so the UI works without CDN access. It renders live telemetry charts,
battery SoC and TinyML surge-risk gauges, desired versus reported breaker states with a delta indicator,
FSM and LWT badges, a real-time event log, manual breaker toggles, and AUTO/MANUAL mode controls. Manual
breaker changes publish retained QoS 2 commands to `microgrid/{zone}/shadow/desired` with `source: "webui"`
and a monotonic shadow version. Because the least-privilege ACL prevents the WebUI from subscribing to
`shadow/desired`, the backend tracks explicit commands it issues and otherwise reconstructs the effective
desired state from `shadow/reported` (marked `desired_inferred` in the UI); this is a deliberate security
trade-off that avoids weakening the ACL.

#### F. TinyML Pipeline and Cloud Integration

The TinyML pipeline is deterministic and reproducible with a fixed random seed. `tinyml/generate_dataset.py`
synthesizes 6,048 labeled readings across seven features (`solar_kw`, `load_kw`, `grid_import_kw`,
`battery_soc`, `voltage_v`, `current_a`, `temp_c`) and four classes: `normal` (3,110 samples), `peak_surge`
(1,222), `battery_critical` (948), and `sensor_fault` (768). `tinyml/train_model.py` fits a scikit-learn
`MLPClassifier` with architecture `7 -> 16 -> 8 -> 4` (300 parameters), ReLU activations, Adam, early
stopping, and `random_state=42`, using a stratified 80/20 split (4,838 train / 1,210 test).

`tinyml/export_tflite.py` performs full-integer INT8 quantization (symmetric per-tensor int8 weights,
int32 biases, asymmetric int8 activations) and emits the INT8 `.tflite` model, a C header array for ESP32
TFLite Micro, a quantized float-weights bundle, and `metrics.json`. `tinyml/inference_service.py` provides
the callable scorer used by the cloud publisher/analytics path; it returns `tinyml_risk` in `[0, 1]` as the
`peak_surge` probability, which feeds both InfluxDB telemetry and Node-RED's auto-shed threshold.

---

## 3. Draft for IEEE Report Section VIII-C

### VIII-C. Cloud-to-TinyML Evaluation and Discussion

#### A. TinyML Classification Performance

On the 1,210-sample held-out test set, the float MLP and the INT8 TFLite model achieve identical metrics
(Table R3-1). Full-integer quantization therefore preserves both aggregate performance and per-sample
predictions on this test split (100.00% float/INT8 prediction agreement).

**Table R3-1. TinyML held-out test metrics (n = 1,210).**

| Metric | Float MLP | INT8 TFLite |
| :--- | ---: | ---: |
| Accuracy | 99.67% | 99.67% |
| Macro precision | 99.72% | 99.72% |
| Macro recall | 99.35% | 99.35% |
| Macro F1 | 99.53% | 99.53% |
| Weighted F1 | 99.67% | 99.67% |

The INT8 confusion matrix (rows = true, columns = predicted; order `normal`, `peak_surge`,
`battery_critical`, `sensor_fault`) is:

| True \ Predicted | normal | peak_surge | battery_critical | sensor_fault |
| :--- | ---: | ---: | ---: | ---: |
| normal | 622 | 0 | 0 | 0 |
| peak_surge | 0 | 244 | 0 | 0 |
| battery_critical | 0 | 0 | 190 | 0 |
| sensor_fault | 2 | 2 | 0 | 150 |

Peak-surge recall is 100% (244/244) and battery-critical classification is perfect (190/190). The only errors
are four `sensor_fault` samples misclassified as two `normal` and two `peak_surge` readings (sensor-fault
recall 97.40%). This is conservative for the safety objective: no true peak-surge event is missed, while a
small number of faulty readings could produce a false alarm. The committed confusion matrix figure is
`tinyml/evidence/confusion_matrix.png`.

#### B. Model Footprint

**Table R3-2. INT8 model footprint.**

| Component | Value |
| :--- | ---: |
| Parameters | 300 |
| INT8 weights | 272 B |
| INT32 biases | 112 B |
| Raw quantized tensors | 384 B |
| TFLite model / firmware Flash | 1,832 B (1.79 KB) |
| C header source text | 13,005 B (12.7 KB) |
| INT8 activation buffers | 35 B (7 input + hidden + 4 output) |

The 1.79 KB Flash footprint is small enough for resource-constrained ESP32-class nodes; the C header is larger
than the binary because of source hex formatting. The 35 B activation figure covers int8 input/hidden/output
buffers only; the TFLite Micro interpreter and tensor arena add runtime overhead and are not included in
that estimate.

#### C. End-to-End Cloud Verification

The live stack is verified by two repeatable checks. `python webui/smoke_test.py` executes 16 integration
checks against the running Docker services and passed `16/16` (0 failed, 0 skipped):
frontend assets, WebUI health and mTLS MQTT connection, 18-node Node-RED flows, InfluxDB health, Grafana
dashboard structure and datasource, committed TinyML metrics, deterministic float/INT8 inference, REST
validation, WebSocket snapshot/ping-pong, telemetry ingestion through Node-RED into InfluxDB, LWT handling,
WebSocket desired-command QoS 2 retained round trip with delta/sync, Node-RED auto-shed trigger and hysteresis
release, REST restore, and a live Grafana Flux query. `python -m pytest -v tinyml/tests/` passes `3/3`
(metrics contract, deterministic dataset generation, float/INT8 inference agreement).

The screenshots in Section 1 provide visual evidence of the integrated system: three-zone live telemetry and
breaker control in the WebUI, and provisioned Grafana panels with TinyML risk, breaker state, LWT status,
time-series trends, threshold-rule rows, and alert history.

#### D. Discussion and Limitations

The implementation meets the Role 3 objectives: containerized cloud services, secure mTLS ingestion, a
deterministic edge-oriented INT8 model, and a live operator dashboard. The auto-shed path couples TinyML risk
to actuation with hysteresis and retained QoS 2 commands, and the transition-based alerting avoids repeated
alerts under steady conditions. Using core Node-RED nodes and a locally vendored Chart.js bundle keeps the
stack reproducible offline after images are available.

Several limitations should be stated. First, the dataset is synthetic; the near-perfect metrics demonstrate
pipeline correctness and separability of the generated regimes, but deployment would require calibration on
real feeder traces and dust/temperature drift. Second, the WebUI infers desired state from reported state when
it has not issued a command because its ACL intentionally denies `shadow/desired`; an operator may therefore
see `desired_inferred` until the next explicit command. Third, InfluxDB writes use second precision, so
demonstration publishers should use intervals of at least one second to avoid same-timestamp overwrites.
Fourth, the activation-buffer RAM figure excludes TFLite Micro runtime overhead. Finally, the current cloud
demo uses `webui/mock_publisher.py` for repeatable multi-zone traffic; the same topics and payload contract are
used by the edge gateway container in the full system.

---

## 4. Figure Placement Suggestions for the Report

| Figure | Suggested caption | Source file |
| :--- | :--- | :--- |
| Fig. R3-1 | Confusion matrix of the INT8 TinyML peak-surge classifier on the held-out test set. | `tinyml/evidence/confusion_matrix.png` |
| Fig. R3-2 | Provisioned Grafana dashboard showing per-zone TinyML risk, breaker states, and LWT status. | `grafana/provisioning/dashboards/evidence/grafana_status_and_breakers.png` |
| Fig. R3-3 | Grafana telemetry trends, Flux threshold alert table, and alert-event log. | `grafana/provisioning/dashboards/evidence/grafana_trends_and_alerts.png` |
| Fig. R3-4 | WebSocket digital twin UI with live telemetry, gauges, desired/reported shadow state, and manual/auto controls. | `webui/evidence/webui_dashboard.png` |

---

## 5. Reproducibility and Live Demonstration Commands

```bash
# 1. Start the stack (from repository root after copying .env.example to .env)
docker compose up -d --build

# 2. Open the live dashboards
#    Grafana : http://localhost:3000  (admin / microgrid_grafana_2026)
#    WebUI   : http://localhost:8000
#    Node-RED: http://localhost:1880

# 3. Regenerate deterministic TinyML dataset / model / metrics when needed
python tinyml/generate_dataset.py
python tinyml/train_model.py
python tinyml/export_tflite.py

# 4. Generate live three-zone telemetry for the dashboards (Ctrl+C to stop)
python webui/mock_publisher.py --ticks 120 --interval 1 --scenario mixed

# 5. Verification suite
python -m pytest -v tinyml/tests/
python webui/smoke_test.py --verbose
```

Latest local verification before this evidence commit:

- `python -m pytest -v tinyml/tests/` -> **3 passed**
- `python webui/smoke_test.py --verbose` -> **16 passed, 0 failed, 0 skipped**
- `python tinyml/export_tflite.py` -> accuracy **99.67%**, macro-F1 **99.53%**, INT8 agreement **100.00%**,
  Flash **1,832 B**, parameters **300**
