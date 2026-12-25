#pragma once

#include "hal_actuators.h"
#include "hal_sensors.h"

namespace fsm {

// Contract state names from docs/INTERFACE_CONTRACT.md.
enum class State {
  NORMAL,
  WARNING,
  SHEDDING,
  CRITICAL_ISOLATION,
  RECOVERY,
};

// Thresholds are separated into escalation and hysteresis bands so relays do
// not chatter when a reading hovers near a boundary.
struct Thresholds {
  // NORMAL -> WARNING (any condition)
  float warn_soc = 40.0f;
  float warn_load_kw = 8.0f;
  float warn_grid_import_kw = 4.0f;
  float warn_temp_c = 45.0f;
  float warn_tinyml_risk = 0.60f;

  // WARNING -> NORMAL (all conditions, hysteresis)
  float normal_soc = 45.0f;
  float normal_load_kw = 7.5f;
  float normal_grid_import_kw = 3.5f;
  float normal_temp_c = 42.0f;
  float normal_tinyml_risk = 0.50f;

  // WARNING -> SHEDDING (any condition)
  float shed_soc = 25.0f;
  float shed_load_kw = 9.0f;
  float shed_grid_import_kw = 5.0f;
  float shed_temp_c = 60.0f;
  float shed_tinyml_risk = 0.80f;

  // SHEDDING -> WARNING (all conditions, hysteresis)
  float unshed_soc = 30.0f;
  float unshed_load_kw = 8.5f;
  float unshed_grid_import_kw = 4.5f;
  float unshed_temp_c = 55.0f;
  float unshed_tinyml_risk = 0.70f;

  // SHEDDING -> CRITICAL_ISOLATION (any condition)
  float critical_soc = 10.0f;
  float critical_load_kw = 11.0f;
  float critical_grid_import_kw = 7.0f;
  float critical_temp_c = 75.0f;
  float critical_tinyml_risk = 0.95f;

  // CRITICAL_ISOLATION -> RECOVERY (all conditions)
  float recover_soc = 15.0f;
  float recover_load_kw = 9.5f;
  float recover_grid_import_kw = 5.5f;
  float recover_temp_c = 65.0f;
  float recover_tinyml_risk = 0.85f;

  // RECOVERY -> NORMAL (all conditions)
  float recovered_soc = 30.0f;
  float recovered_load_kw = 8.0f;
  float recovered_grid_import_kw = 4.0f;
  float recovered_temp_c = 50.0f;
  float recovered_tinyml_risk = 0.60f;
};

struct Output {
  State state;
  hal::BreakerState breakers;
  bool sensor_fault;

  Output(State s = State::NORMAL, const hal::BreakerState& b = hal::BreakerState{},
         bool fault = false)
      : state(s), breakers(b), sensor_fault(fault) {}
};

// Deterministic, hardware-independent load-shedding FSM.
// Feed it one SensorReading per tick; it returns the next state and the
// breaker configuration that should be applied through IActuatorHal.
class LoadSheddingFsm {
 public:
  explicit LoadSheddingFsm(const Thresholds& thresholds = Thresholds{});

  Output update(const hal::SensorReading& reading);
  State state() const { return state_; }
  void reset();

  static const char* stateName(State state);
  static hal::BreakerState breakersFor(State state);

 private:
  static bool isSensorFault(const hal::SensorReading& reading);

  bool anyWarning(const hal::SensorReading& r) const;
  bool allNormal(const hal::SensorReading& r) const;
  bool anyShed(const hal::SensorReading& r) const;
  bool allUnshed(const hal::SensorReading& r) const;
  bool anyCritical(const hal::SensorReading& r) const;
  bool allRecover(const hal::SensorReading& r) const;
  bool allRecovered(const hal::SensorReading& r) const;

  Thresholds thresholds_;
  State state_ = State::NORMAL;
};

}  // namespace fsm
