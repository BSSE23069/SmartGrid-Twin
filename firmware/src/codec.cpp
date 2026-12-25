#include "codec.h"

#include <ArduinoJson.h>

#include <cstring>

namespace codec {
namespace {

// Minimal CBOR writer for the canonical telemetry map.
class CborWriter {
 public:
  CborWriter(uint8_t* buffer, size_t capacity)
      : buffer_(buffer), capacity_(capacity), position_(0), ok_(true) {}

  bool writeMap(size_t entries) { return writeTypeAndValue(5, entries); }
  bool writeUint(uint64_t value) { return writeTypeAndValue(0, value); }

  bool writeText(const char* text) {
    if (text == nullptr) text = "";
    const size_t length = std::strlen(text);
    if (!writeTypeAndValue(3, length)) return false;
    return writeBytes(reinterpret_cast<const uint8_t*>(text), length);
  }

  bool writeBool(bool value) { return writeByte(value ? 0xF5 : 0xF4); }

  bool writeFloat(float value) {
    uint32_t bits = 0;
    std::memcpy(&bits, &value, sizeof(bits));
    if (!writeByte(0xFA)) return false;  // float32 follows
    return writeByte(static_cast<uint8_t>(bits >> 24)) &&
           writeByte(static_cast<uint8_t>(bits >> 16)) &&
           writeByte(static_cast<uint8_t>(bits >> 8)) &&
           writeByte(static_cast<uint8_t>(bits));
  }

  size_t size() const { return position_; }
  bool ok() const { return ok_; }

 private:
  bool writeByte(uint8_t value) {
    if (!ok_ || position_ >= capacity_) {
      ok_ = false;
      return false;
    }
    buffer_[position_++] = value;
    return true;
  }

  bool writeBytes(const uint8_t* data, size_t length) {
    if (!ok_ || length > capacity_ - position_) {
      ok_ = false;
      return false;
    }
    std::memcpy(buffer_ + position_, data, length);
    position_ += length;
    return true;
  }

  bool writeTypeAndValue(uint8_t major, uint64_t value) {
    const uint8_t prefix = static_cast<uint8_t>(major << 5);
    if (value < 24) return writeByte(static_cast<uint8_t>(prefix | value));
    if (value <= 0xFF) {
      return writeByte(static_cast<uint8_t>(prefix | 24)) &&
             writeByte(static_cast<uint8_t>(value));
    }
    if (value <= 0xFFFF) {
      return writeByte(static_cast<uint8_t>(prefix | 25)) &&
             writeByte(static_cast<uint8_t>(value >> 8)) &&
             writeByte(static_cast<uint8_t>(value));
    }
    if (value <= 0xFFFFFFFFULL) {
      return writeByte(static_cast<uint8_t>(prefix | 26)) &&
             writeByte(static_cast<uint8_t>(value >> 24)) &&
             writeByte(static_cast<uint8_t>(value >> 16)) &&
             writeByte(static_cast<uint8_t>(value >> 8)) &&
             writeByte(static_cast<uint8_t>(value));
    }
    return writeByte(static_cast<uint8_t>(prefix | 27)) &&
           writeByte(static_cast<uint8_t>(value >> 56)) &&
           writeByte(static_cast<uint8_t>(value >> 48)) &&
           writeByte(static_cast<uint8_t>(value >> 40)) &&
           writeByte(static_cast<uint8_t>(value >> 32)) &&
           writeByte(static_cast<uint8_t>(value >> 24)) &&
           writeByte(static_cast<uint8_t>(value >> 16)) &&
           writeByte(static_cast<uint8_t>(value >> 8)) &&
           writeByte(static_cast<uint8_t>(value));
  }

  uint8_t* buffer_;
  size_t capacity_;
  size_t position_;
  bool ok_;
};

}  // namespace

EncodeResult encodeJson(const Telemetry& telemetry, char* out, size_t out_size) {
  if (out == nullptr || out_size == 0) return EncodeResult{0, false};

  JsonDocument doc;
  doc["device_id"] = telemetry.device_id;
  doc["zone"] = telemetry.zone;
  doc["seq"] = telemetry.seq;
  doc["ts"] = telemetry.ts;
  doc["solar_kw"] = telemetry.reading.solar_kw;
  doc["load_kw"] = telemetry.reading.load_kw;
  doc["grid_import_kw"] = telemetry.reading.grid_import_kw;
  doc["battery_soc"] = telemetry.reading.battery_soc;
  doc["voltage_v"] = telemetry.reading.voltage_v;
  doc["current_a"] = telemetry.reading.current_a;
  doc["temp_c"] = telemetry.reading.temp_c;
  doc["fsm_state"] = fsm::LoadSheddingFsm::stateName(telemetry.fsm_state);

  JsonObject breakers = doc["breakers"].to<JsonObject>();
  breakers["critical"] = telemetry.breakers.critical;
  breakers["hvac"] = telemetry.breakers.hvac;
  breakers["ev_charger"] = telemetry.breakers.ev_charger;

  doc["tinyml_risk"] = telemetry.reading.tinyml_risk;
  doc["payload_fmt"] = "json";

  const size_t written = serializeJson(doc, out, out_size);
  return EncodeResult{written, written > 0 && written < out_size};
}

EncodeResult encodeCbor(const Telemetry& telemetry, uint8_t* out,
                        size_t out_size) {
  if (out == nullptr || out_size == 0) return EncodeResult{0, false};

  CborWriter writer(out, out_size);
  writer.writeMap(15);

  writer.writeText("device_id");
  writer.writeText(telemetry.device_id);
  writer.writeText("zone");
  writer.writeText(telemetry.zone);
  writer.writeText("seq");
  writer.writeUint(telemetry.seq);
  writer.writeText("ts");
  writer.writeUint(telemetry.ts);
  writer.writeText("solar_kw");
  writer.writeFloat(telemetry.reading.solar_kw);
  writer.writeText("load_kw");
  writer.writeFloat(telemetry.reading.load_kw);
  writer.writeText("grid_import_kw");
  writer.writeFloat(telemetry.reading.grid_import_kw);
  writer.writeText("battery_soc");
  writer.writeFloat(telemetry.reading.battery_soc);
  writer.writeText("voltage_v");
  writer.writeFloat(telemetry.reading.voltage_v);
  writer.writeText("current_a");
  writer.writeFloat(telemetry.reading.current_a);
  writer.writeText("temp_c");
  writer.writeFloat(telemetry.reading.temp_c);
  writer.writeText("fsm_state");
  writer.writeText(fsm::LoadSheddingFsm::stateName(telemetry.fsm_state));
  writer.writeText("breakers");
  writer.writeMap(3);
  writer.writeText("critical");
  writer.writeBool(telemetry.breakers.critical);
  writer.writeText("hvac");
  writer.writeBool(telemetry.breakers.hvac);
  writer.writeText("ev_charger");
  writer.writeBool(telemetry.breakers.ev_charger);
  writer.writeText("tinyml_risk");
  writer.writeFloat(telemetry.reading.tinyml_risk);
  writer.writeText("payload_fmt");
  writer.writeText("cbor");

  return EncodeResult{writer.size(), writer.ok()};
}

SizeComparison compareSizes(const Telemetry& telemetry) {
  char json_buffer[512];
  uint8_t cbor_buffer[512];
  const EncodeResult json =
      encodeJson(telemetry, json_buffer, sizeof(json_buffer));
  const EncodeResult cbor =
      encodeCbor(telemetry, cbor_buffer, sizeof(cbor_buffer));
  return SizeComparison{json.bytes, cbor.bytes, json.ok, cbor.ok};
}

}  // namespace codec
