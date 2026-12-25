#pragma once

#include <stdint.h>

namespace hal {

// One snapshot of the microgrid smart-meter sensors.
// Field names mirror docs/INTERFACE_CONTRACT.md telemetry schema.
struct SensorReading {
  float solar_kw = 0.0f;
  float load_kw = 0.0f;
  float grid_import_kw = 0.0f;
  float battery_soc = 0.0f;
  float voltage_v = 0.0f;
  float current_a = 0.0f;
  float temp_c = 0.0f;
  float tinyml_risk = 0.0f;  // 0..1 peak-surge risk from TinyML hook
  bool valid = true;         // false when a sensor is missing/out of range
};

// Hardware abstraction for sensor reads so FSM/codec logic can be tested
// natively with a mocked implementation.
class ISensorHal {
 public:
  virtual ~ISensorHal() = default;
  virtual bool begin() = 0;
  virtual SensorReading read() = 0;
};

}  // namespace hal
