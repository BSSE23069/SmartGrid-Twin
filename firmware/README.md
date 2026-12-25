# SmartGrid-Twin Firmware (Role 1)

ESP32 firmware for the microgrid edge node: HAL, deterministic load-shedding
FSM, JSON/CBOR telemetry codec, offline ring buffer, non-blocking control loop,
and Wokwi simulation. The PlatformIO project is the source of truth; the Wokwi
web sketch is generated from it.

## Layout

| Path | Purpose |
| :--- | :--- |
| `platformio.ini` | `esp32dev` (Arduino) and `native` (Unity) environments |
| `include/hal_sensors.h`, `hal_actuators.h` | Hardware abstraction interfaces for mocked tests |
| `include/hal_esp32.h`, `src/hal_esp32.cpp` | ESP32 ADC/DHT22/relay implementation |
| `include/fsm.h`, `src/fsm.cpp` | 5-state load-shedding FSM with hysteresis and sensor-fault fail-safe |
| `include/codec.h`, `src/codec.cpp` | Canonical telemetry JSON (ArduinoJson) + deterministic CBOR |
| `include/ring_buffer.h`, `src/ring_buffer.cpp` | Fixed-size offline FIFO with overwrite/drop tracking |
| `include/transport.h`, `src/transport_stub.cpp` | Transport interface + stub until CoAP/Wi-Fi is wired |
| `include/tinyml_hook.h` | Optional INT8 TinyML integration hook for `tinyml/artifacts/model_header.h` |
| `src/main.cpp` | Non-blocking `millis()` loop, OLED, override button, shadow poll, buffer drain |

## Build & verify

```powershell
cd firmware
python -m platformio run
```

Native Unity tests live in `firmware/test/` (owned by Numan). When present:

```powershell
python -m platformio test -e native
```

## Verification evidence

- **Build (`pio run`, esp32dev):** SUCCESS — RAM 7.4% (24,312 / 327,680 B),
  Flash 23.8% (312,605 / 1,310,720 B) with `tinyml/artifacts/model_header.h`
  present. The generated Wokwi web bundle also compiles (Flash 312,485 B).
- **Non-blocking loop:** no `delay()` calls in `firmware/src/`; scheduling uses
  `millis()` intervals (sample 1 s, shadow poll 500 ms, buffer drain 250 ms,
  button poll 50 ms).
- **Codec benchmark** (`python benchmarks/payload_size_bench.py`, 500 samples,
  seed 42): JSON mean **315.48 B** vs CBOR mean **248.40 B** — **67.08 B
  (21.26%)** saved per message. At an assumed 250 kbps link and 100 mW TX:
  airtime 10.0954 ms → 7.9488 ms, TX energy 1009.54 µJ → 794.88 µJ.
- **FSM reaction latency** (Python mirror of `fsm.cpp` thresholds, 10,000
  updates): mean **3.28 µs**, p95 **5.50 µs**. Normal/warning/shedding/
  critical/sensor-fault transitions occur in **1 tick**; critical → recovery
  takes 2 ticks and recovery → normal takes 3 ticks. Results and plot are in
  `benchmarks/payload_size_results.csv`, `payload_size_summary.json`, and
  `payload_size_benchmark.png`.
- **Wokwi simulation:** see `wokwi/README.md` for the VS Code extension
  (real PlatformIO binary) and Wokwi web (generated `wokwi/sketch.ino`) flows.

## TinyML hook

`tinyml/export_tflite.py` generates `tinyml/artifacts/model_header.h` (INT8 MLP
`7 -> 16 -> 8 -> 4`, input order `solar_kw, load_kw, grid_import_kw,
battery_soc, voltage_v, current_a, temp_c`). The artifact folder is gitignored,
so `tinyml_hook.h` uses `__has_include` and degrades gracefully:

- **Header present:** `quantizeInput()` applies the exported StandardScaler and
  INT8 input quantisation; `runRiskInference()` passes `tinyml_model_tflite` /
  `tinyml_model_tflite_len` and the quantised vector to a caller-supplied
  `RiskRunner` (wire this to TensorFlow Lite Micro once the library is added to
  `platformio.ini`).
- **Header absent / no runner:** `applyRiskPrediction()` returns the reading
  unchanged, so the HAL heuristic `reading.tinyml_risk` keeps the FSM
  operational in Wokwi and on a fresh clone.

`main.cpp` already calls `tinyml_hook::applyRiskPrediction(sensors.read(),
nullptr, nullptr)` and logs whether the model header was compiled in at boot.
