#include "hal_esp32.h"

#include <Arduino.h>
#include <DHT.h>

#include "board_pins.h"

namespace hal {
namespace {

DHT dht_sensor(board::PIN_DHT22, DHT22);

float readNormalized(int pin) {
  return static_cast<float>(analogRead(pin)) / 4095.0f;
}

}  // namespace

bool Esp32SensorHal::begin() {
  pinMode(board::PIN_POT_SOLAR, INPUT);
  pinMode(board::PIN_POT_LOAD, INPUT);
  pinMode(board::PIN_POT_SOC, INPUT);
  dht_sensor.begin();
  return true;
}

SensorReading Esp32SensorHal::read() {
  SensorReading r;
  r.solar_kw = readNormalized(board::PIN_POT_SOLAR) * 7.5f;
  r.load_kw = readNormalized(board::PIN_POT_LOAD) * 10.0f;
  r.battery_soc = readNormalized(board::PIN_POT_SOC) * 100.0f;
  r.grid_import_kw = (r.load_kw > r.solar_kw) ? (r.load_kw - r.solar_kw) : 0.0f;
  r.voltage_v = 230.0f;
  r.current_a = (r.load_kw * 1000.0f) / r.voltage_v;

  // DHT22 needs at least ~2 s between reads; cache the last valid sample.
  const uint32_t now = millis();
  if (!temp_initialized_ || (now - last_temp_read_ms_) >= 2000UL) {
    const float temp = dht_sensor.readTemperature();
    last_temp_read_ms_ = now;
    if (!isnan(temp)) {
      last_temp_c_ = temp;
      temp_initialized_ = true;
    }
  }
  r.temp_c = last_temp_c_;
  r.valid = true;
  return r;
}

bool Esp32ActuatorHal::begin() {
  pinMode(board::PIN_LED_CRITICAL, OUTPUT);
  pinMode(board::PIN_LED_HVAC, OUTPUT);
  pinMode(board::PIN_LED_EV_CHARGER, OUTPUT);
  pinMode(board::PIN_BUTTON_OVERRIDE, INPUT_PULLUP);
  applyBreakers(state_);
  return true;
}

void Esp32ActuatorHal::applyBreakers(const BreakerState& state) {
  state_ = state;
  digitalWrite(board::PIN_LED_CRITICAL, state.critical ? HIGH : LOW);
  digitalWrite(board::PIN_LED_HVAC, state.hvac ? HIGH : LOW);
  digitalWrite(board::PIN_LED_EV_CHARGER, state.ev_charger ? HIGH : LOW);
}

BreakerState Esp32ActuatorHal::readBreakers() const { return state_; }

}  // namespace hal
