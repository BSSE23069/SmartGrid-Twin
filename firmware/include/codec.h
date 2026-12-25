#pragma once

#include <stddef.h>
#include <stdint.h>

#include "fsm.h"
#include "hal_actuators.h"
#include "hal_sensors.h"

namespace codec {

// Canonical telemetry payload from docs/INTERFACE_CONTRACT.md.
struct Telemetry {
  const char* device_id = "esp32-node01";
  const char* zone = "zone1";
  uint32_t seq = 0;
  uint32_t ts = 0;
  hal::SensorReading reading{};
  fsm::State fsm_state = fsm::State::NORMAL;
  hal::BreakerState breakers{};
};

struct EncodeResult {
  size_t bytes;
  bool ok;

  EncodeResult(size_t n = 0, bool success = false) : bytes(n), ok(success) {}
};

struct SizeComparison {
  size_t json_bytes;
  size_t cbor_bytes;
  bool json_ok;
  bool cbor_ok;
};

// Serialize the canonical telemetry payload as JSON using ArduinoJson.
EncodeResult encodeJson(const Telemetry& telemetry, char* out, size_t out_size);

// Serialize the same payload as compact CBOR (deterministic key order).
EncodeResult encodeCbor(const Telemetry& telemetry, uint8_t* out, size_t out_size);

// Encode both formats into internal buffers and return their byte sizes.
SizeComparison compareSizes(const Telemetry& telemetry);

}  // namespace codec
