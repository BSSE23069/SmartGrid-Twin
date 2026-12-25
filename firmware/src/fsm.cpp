#include "fsm.h"

#include <cmath>

namespace fsm {

LoadSheddingFsm::LoadSheddingFsm(const Thresholds& thresholds)
    : thresholds_(thresholds) {}

void LoadSheddingFsm::reset() { state_ = State::NORMAL; }

const char* LoadSheddingFsm::stateName(State state) {
  switch (state) {
    case State::NORMAL:
      return "NORMAL";
    case State::WARNING:
      return "WARNING";
    case State::SHEDDING:
      return "SHEDDING";
    case State::CRITICAL_ISOLATION:
      return "CRITICAL_ISOLATION";
    case State::RECOVERY:
      return "RECOVERY";
  }
  return "UNKNOWN";
}

hal::BreakerState LoadSheddingFsm::breakersFor(State state) {
  switch (state) {
    case State::NORMAL:
    case State::WARNING:
      return hal::BreakerState{true, true, true};
    case State::SHEDDING:
    case State::RECOVERY:
      // Shed EV charger first; restore HVAC during recovery, EV last.
      return hal::BreakerState{true, true, false};
    case State::CRITICAL_ISOLATION:
      // Keep only critical loads energised.
      return hal::BreakerState{true, false, false};
  }
  return hal::BreakerState{true, false, false};
}

bool LoadSheddingFsm::isSensorFault(const hal::SensorReading& r) {
  if (!r.valid) return true;
  if (!std::isfinite(r.solar_kw) || !std::isfinite(r.load_kw) ||
      !std::isfinite(r.grid_import_kw) || !std::isfinite(r.battery_soc) ||
      !std::isfinite(r.voltage_v) || !std::isfinite(r.current_a) ||
      !std::isfinite(r.temp_c) || !std::isfinite(r.tinyml_risk)) {
    return true;
  }
  if (r.solar_kw < 0.0f || r.load_kw < 0.0f) return true;
  if (r.battery_soc < 0.0f || r.battery_soc > 100.0f) return true;
  if (r.voltage_v < 180.0f || r.voltage_v > 250.0f) return true;
  if (r.temp_c < -40.0f || r.temp_c > 125.0f) return true;
  if (r.tinyml_risk < 0.0f || r.tinyml_risk > 1.0f) return true;
  return false;
}

bool LoadSheddingFsm::anyWarning(const hal::SensorReading& r) const {
  return r.battery_soc < thresholds_.warn_soc ||
         r.load_kw > thresholds_.warn_load_kw ||
         r.grid_import_kw > thresholds_.warn_grid_import_kw ||
         r.temp_c > thresholds_.warn_temp_c ||
         r.tinyml_risk > thresholds_.warn_tinyml_risk;
}

bool LoadSheddingFsm::allNormal(const hal::SensorReading& r) const {
  return r.battery_soc >= thresholds_.normal_soc &&
         r.load_kw <= thresholds_.normal_load_kw &&
         r.grid_import_kw <= thresholds_.normal_grid_import_kw &&
         r.temp_c <= thresholds_.normal_temp_c &&
         r.tinyml_risk <= thresholds_.normal_tinyml_risk;
}

bool LoadSheddingFsm::anyShed(const hal::SensorReading& r) const {
  return r.battery_soc < thresholds_.shed_soc ||
         r.load_kw > thresholds_.shed_load_kw ||
         r.grid_import_kw > thresholds_.shed_grid_import_kw ||
         r.temp_c > thresholds_.shed_temp_c ||
         r.tinyml_risk > thresholds_.shed_tinyml_risk;
}

bool LoadSheddingFsm::allUnshed(const hal::SensorReading& r) const {
  return r.battery_soc >= thresholds_.unshed_soc &&
         r.load_kw <= thresholds_.unshed_load_kw &&
         r.grid_import_kw <= thresholds_.unshed_grid_import_kw &&
         r.temp_c <= thresholds_.unshed_temp_c &&
         r.tinyml_risk <= thresholds_.unshed_tinyml_risk;
}

bool LoadSheddingFsm::anyCritical(const hal::SensorReading& r) const {
  return r.battery_soc < thresholds_.critical_soc ||
         r.load_kw > thresholds_.critical_load_kw ||
         r.grid_import_kw > thresholds_.critical_grid_import_kw ||
         r.temp_c > thresholds_.critical_temp_c ||
         r.tinyml_risk > thresholds_.critical_tinyml_risk;
}

bool LoadSheddingFsm::allRecover(const hal::SensorReading& r) const {
  return r.battery_soc >= thresholds_.recover_soc &&
         r.load_kw <= thresholds_.recover_load_kw &&
         r.grid_import_kw <= thresholds_.recover_grid_import_kw &&
         r.temp_c <= thresholds_.recover_temp_c &&
         r.tinyml_risk <= thresholds_.recover_tinyml_risk;
}

bool LoadSheddingFsm::allRecovered(const hal::SensorReading& r) const {
  return r.battery_soc >= thresholds_.recovered_soc &&
         r.load_kw <= thresholds_.recovered_load_kw &&
         r.grid_import_kw <= thresholds_.recovered_grid_import_kw &&
         r.temp_c <= thresholds_.recovered_temp_c &&
         r.tinyml_risk <= thresholds_.recovered_tinyml_risk;
}

Output LoadSheddingFsm::update(const hal::SensorReading& reading) {
  if (isSensorFault(reading)) {
    // Fail safe: invalid readings cannot be trusted, so isolate non-critical
    // loads until a valid reading returns.
    state_ = State::CRITICAL_ISOLATION;
    return Output{state_, breakersFor(state_), true};
  }

  switch (state_) {
    case State::NORMAL:
      if (anyCritical(reading)) {
        state_ = State::CRITICAL_ISOLATION;
      } else if (anyShed(reading)) {
        state_ = State::SHEDDING;
      } else if (anyWarning(reading)) {
        state_ = State::WARNING;
      }
      break;

    case State::WARNING:
      if (anyCritical(reading)) {
        state_ = State::CRITICAL_ISOLATION;
      } else if (anyShed(reading)) {
        state_ = State::SHEDDING;
      } else if (allNormal(reading)) {
        state_ = State::NORMAL;
      }
      break;

    case State::SHEDDING:
      if (anyCritical(reading)) {
        state_ = State::CRITICAL_ISOLATION;
      } else if (allUnshed(reading)) {
        state_ = State::WARNING;
      }
      break;

    case State::CRITICAL_ISOLATION:
      if (allRecover(reading)) {
        state_ = State::RECOVERY;
      }
      break;

    case State::RECOVERY:
      if (anyCritical(reading)) {
        state_ = State::CRITICAL_ISOLATION;
      } else if (anyShed(reading)) {
        state_ = State::SHEDDING;
      } else if (allRecovered(reading)) {
        state_ = State::NORMAL;
      }
      break;
  }

  return Output{state_, breakersFor(state_), false};
}

}  // namespace fsm
