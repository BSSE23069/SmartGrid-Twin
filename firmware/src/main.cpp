#include <Arduino.h>

#include "hal_esp32.h"

namespace {
hal::Esp32SensorHal sensors;
hal::Esp32ActuatorHal actuators;
uint32_t last_heartbeat_ms = 0;
constexpr uint32_t HEARTBEAT_INTERVAL_MS = 1000;
}  // namespace

void setup() {
  Serial.begin(115200);
  sensors.begin();
  actuators.begin();
  Serial.println("[boot] SmartGrid-Twin firmware scaffold ready");
}

void loop() {
  const uint32_t now = millis();
  if (now - last_heartbeat_ms >= HEARTBEAT_INTERVAL_MS) {
    last_heartbeat_ms = now;
    const hal::SensorReading reading = sensors.read();
    Serial.printf("[heartbeat] solar=%.2fkW load=%.2fkW soc=%.1f%%\n",
                  reading.solar_kw, reading.load_kw, reading.battery_soc);
  }
}
