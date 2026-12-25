#include "transport.h"

#include <Arduino.h>

namespace transport {

bool StubTransport::begin() {
  Serial.println("[transport] stub transport ready (CoAP link pending)");
  return true;
}

bool StubTransport::connected() { return connected_; }

bool StubTransport::sendTelemetry(const uint8_t* payload, size_t length,
                                  bool cbor) {
  if (!connected_ || payload == nullptr || length == 0) return false;
  Serial.printf("[tx] %s payload %u bytes\n", cbor ? "CBOR" : "JSON",
                static_cast<unsigned>(length));
  return true;
}

bool StubTransport::pollShadow(ShadowDesired& out) {
  if (!has_pending_) return false;
  out = pending_;
  has_pending_ = false;
  return true;
}

void StubTransport::injectDesired(const ShadowDesired& desired) {
  pending_ = desired;
  pending_.valid = true;
  has_pending_ = true;
}

}  // namespace transport
