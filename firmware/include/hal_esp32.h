#pragma once

#include "hal_actuators.h"
#include "hal_sensors.h"

namespace hal {

class Esp32SensorHal : public ISensorHal {
 public:
  bool begin() override;
  SensorReading read() override;

 private:
  float last_temp_c_ = 25.0f;
  uint32_t last_temp_read_ms_ = 0;
  bool temp_initialized_ = false;
};

class Esp32ActuatorHal : public IActuatorHal {
 public:
  bool begin() override;
  void applyBreakers(const BreakerState& state) override;
  BreakerState readBreakers() const override;

 private:
  BreakerState state_{};
};

}  // namespace hal
