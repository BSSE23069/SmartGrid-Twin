#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <Arduino.h>
#include <Wire.h>

#include "board_pins.h"
#include "codec.h"
#include "fsm.h"
#include "hal_esp32.h"
#include "ring_buffer.h"
#include "tinyml_hook.h"
#include "transport.h"

namespace {
hal::Esp32SensorHal sensors;
hal::Esp32ActuatorHal actuators;
fsm::LoadSheddingFsm load_shedding_fsm;
buffer::TelemetryRingBuffer offline_buffer(16);
transport::StubTransport net_link;
Adafruit_SSD1306 display(128, 64, &Wire, -1);
bool display_ready = false;

uint32_t sequence = 0;
uint32_t last_sample_ms = 0;
uint32_t last_shadow_poll_ms = 0;
uint32_t last_drain_ms = 0;
uint32_t last_button_poll_ms = 0;

constexpr uint32_t SAMPLE_INTERVAL_MS = 1000;
constexpr uint32_t SHADOW_POLL_INTERVAL_MS = 500;
constexpr uint32_t DRAIN_INTERVAL_MS = 250;
constexpr uint32_t BUTTON_POLL_INTERVAL_MS = 50;

uint32_t last_desired_version = 0;
bool manual_mode = false;
bool last_button_pressed = false;

codec::Telemetry buildTelemetry(const hal::SensorReading& reading,
                                const fsm::Output& output,
                                const hal::BreakerState& applied) {
  codec::Telemetry telemetry;
  telemetry.device_id = "esp32-node01";
  telemetry.zone = "zone1";
  telemetry.seq = ++sequence;
  telemetry.ts = static_cast<uint32_t>(millis() / 1000UL);
  telemetry.reading = reading;
  telemetry.fsm_state = output.state;
  telemetry.breakers = applied;
  return telemetry;
}

bool sendTelemetry(const codec::Telemetry& telemetry) {
  uint8_t payload[256];
  const codec::EncodeResult encoded =
      codec::encodeCbor(telemetry, payload, sizeof(payload));
  if (!encoded.ok) return false;
  return net_link.sendTelemetry(payload, encoded.bytes, true);
}

void pollShadow() {
  transport::ShadowDesired desired;
  if (!net_link.pollShadow(desired) || !desired.valid) return;
  if (desired.version == last_desired_version) return;

  last_desired_version = desired.version;
  manual_mode = (desired.mode == transport::Mode::MANUAL);
  if (manual_mode) {
    actuators.applyBreakers(desired.breakers);
  }
  Serial.printf("[shadow] desired v=%lu mode=%s\n",
                static_cast<unsigned long>(desired.version),
                manual_mode ? "MANUAL" : "AUTO_SHED");
}

void pollOverrideButton() {
  const bool pressed = (digitalRead(board::PIN_BUTTON_OVERRIDE) == LOW);
  if (pressed && !last_button_pressed) {
    manual_mode = !manual_mode;
    Serial.printf("[button] override -> %s\n",
                  manual_mode ? "MANUAL" : "AUTO_SHED");
  }
  last_button_pressed = pressed;
}

void drainOfflineBuffer() {
  if (!net_link.connected()) return;
  codec::Telemetry queued;
  while (offline_buffer.peek(queued)) {
    if (!sendTelemetry(queued)) break;
    offline_buffer.pop(queued);
  }
}

void updateDisplay(const hal::SensorReading& reading,
                   const fsm::Output& output,
                   const hal::BreakerState& applied) {
  if (!display_ready) return;
  display.clearDisplay();
  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);
  display.setCursor(0, 0);
  display.print("State: ");
  display.println(fsm::LoadSheddingFsm::stateName(output.state));
  display.print("SoC: ");
  display.print(reading.battery_soc, 1);
  display.println("%");
  display.print("Solar: ");
  display.print(reading.solar_kw, 2);
  display.println(" kW");
  display.print("Load: ");
  display.print(reading.load_kw, 2);
  display.println(" kW");
  display.print("Temp: ");
  display.print(reading.temp_c, 1);
  display.println(" C");
  display.print("C:");
  display.print(applied.critical ? "ON" : "OFF");
  display.print(" H:");
  display.print(applied.hvac ? "ON" : "OFF");
  display.print(" E:");
  display.println(applied.ev_charger ? "ON" : "OFF");
  display.display();
}

}  // namespace

void setup() {
  Serial.begin(115200);
  sensors.begin();
  actuators.begin();
  net_link.begin();

  Wire.begin(board::PIN_OLED_SDA, board::PIN_OLED_SCL);
  display_ready = display.begin(SSD1306_SWITCHCAPVCC, 0x3C);
  if (display_ready) {
    display.clearDisplay();
    display.setTextSize(1);
    display.setTextColor(SSD1306_WHITE);
    display.setCursor(0, 0);
    display.println("SmartGrid-Twin");
    display.println("booting...");
    display.display();
  } else {
    Serial.println("[display] SSD1306 not detected");
  }

  Serial.println("[boot] SmartGrid-Twin firmware ready");
  Serial.printf("[tinyml] model header %s\n",
                tinyml_hook::modelCompiledIn()
                    ? "found (supply a TFLite Micro runner to enable)"
                    : "absent (using HAL heuristic risk)");
}

void loop() {
  const uint32_t now = millis();

  if (now - last_button_poll_ms >= BUTTON_POLL_INTERVAL_MS) {
    last_button_poll_ms = now;
    pollOverrideButton();
  }

  if (now - last_shadow_poll_ms >= SHADOW_POLL_INTERVAL_MS) {
    last_shadow_poll_ms = now;
    pollShadow();
  }

  if (now - last_sample_ms >= SAMPLE_INTERVAL_MS) {
    last_sample_ms = now;

    // The TinyML hook replaces the HAL heuristic risk only when a TFLite Micro
    // runner is supplied; with nullptr the heuristic `reading.tinyml_risk`
    // keeps the FSM operational in simulation and on fresh clones.
    const hal::SensorReading reading =
        tinyml_hook::applyRiskPrediction(sensors.read(), nullptr, nullptr);
    const fsm::Output output = load_shedding_fsm.update(reading);

    hal::BreakerState applied = output.breakers;
    if (manual_mode) {
      applied = actuators.readBreakers();
    } else {
      actuators.applyBreakers(output.breakers);
    }

    const codec::Telemetry telemetry = buildTelemetry(reading, output, applied);
    if (net_link.connected() && sendTelemetry(telemetry)) {
      // Sent immediately.
    } else {
      offline_buffer.push(telemetry);
    }

    updateDisplay(reading, output, applied);

    Serial.printf(
        "[tick] seq=%lu state=%s soc=%.1f%% load=%.2fkW buf=%u dropped=%lu\n",
        static_cast<unsigned long>(telemetry.seq),
        fsm::LoadSheddingFsm::stateName(output.state), reading.battery_soc,
        reading.load_kw, static_cast<unsigned>(offline_buffer.size()),
        static_cast<unsigned long>(offline_buffer.dropped()));
  }

  if (now - last_drain_ms >= DRAIN_INTERVAL_MS) {
    last_drain_ms = now;
    drainOfflineBuffer();
  }
}
