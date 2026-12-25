#pragma once

#include <stddef.h>
#include <stdint.h>

#include "hal_actuators.h"

namespace transport {

enum class Mode { AUTO_SHED, MANUAL };

// Shadow desired payload from docs/INTERFACE_CONTRACT.md.
struct ShadowDesired {
  uint32_t version = 0;
  hal::BreakerState breakers{};
  Mode mode = Mode::AUTO_SHED;
  bool valid = false;
};

// Network abstraction for the firmware. The CoAP/Wi-Fi implementation can be
// plugged in later without changing the control loop.
class ITransport {
 public:
  virtual ~ITransport() = default;
  virtual bool begin() = 0;
  virtual bool connected() = 0;
  virtual bool sendTelemetry(const uint8_t* payload, size_t length,
                             bool cbor) = 0;
  virtual bool pollShadow(ShadowDesired& out) = 0;
};

// Placeholder transport used until the CoAP link is wired in. It reports
// connected, logs outgoing payload sizes, and lets local code inject a desired
// shadow update to exercise the shadow-handling path.
class StubTransport : public ITransport {
 public:
  bool begin() override;
  bool connected() override;
  bool sendTelemetry(const uint8_t* payload, size_t length, bool cbor) override;
  bool pollShadow(ShadowDesired& out) override;

  void setConnected(bool connected) { connected_ = connected; }
  void injectDesired(const ShadowDesired& desired);

 private:
  bool connected_ = true;
  ShadowDesired pending_{};
  bool has_pending_ = false;
};

}  // namespace transport
