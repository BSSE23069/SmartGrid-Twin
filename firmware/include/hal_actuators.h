#pragma once

namespace hal {

struct BreakerState {
  bool critical = true;
  bool hvac = true;
  bool ev_charger = true;
};

// Hardware abstraction for relay/LED actuation so the FSM can be tested
// without physical GPIOs.
class IActuatorHal {
 public:
  virtual ~IActuatorHal() = default;
  virtual bool begin() = 0;
  virtual void applyBreakers(const BreakerState& state) = 0;
  virtual BreakerState readBreakers() const = 0;
};

}  // namespace hal
