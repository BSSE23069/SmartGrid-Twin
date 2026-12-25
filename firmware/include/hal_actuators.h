#pragma once

namespace hal {

struct BreakerState {
  bool critical;
  bool hvac;
  bool ev_charger;

  BreakerState(bool critical_on = true, bool hvac_on = true,
               bool ev_charger_on = true)
      : critical(critical_on),
        hvac(hvac_on),
        ev_charger(ev_charger_on) {}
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
