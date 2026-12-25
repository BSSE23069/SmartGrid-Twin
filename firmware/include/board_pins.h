#pragma once

// ESP32 pin map shared by firmware and the Wokwi simulation.
namespace board {

constexpr int PIN_POT_SOLAR = 34;
constexpr int PIN_POT_LOAD = 35;
constexpr int PIN_POT_SOC = 32;
constexpr int PIN_DHT22 = 4;
constexpr int PIN_LED_CRITICAL = 25;
constexpr int PIN_LED_HVAC = 26;
constexpr int PIN_LED_EV_CHARGER = 27;
constexpr int PIN_BUTTON_OVERRIDE = 14;
constexpr int PIN_OLED_SDA = 21;
constexpr int PIN_OLED_SCL = 22;

}  // namespace board
