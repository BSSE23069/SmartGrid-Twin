#pragma once

// TinyML integration hook for the ESP32 load-shedding firmware.
//
// Jamshaid's tinyml/export_tflite.py generates
// tinyml/artifacts/model_header.h (INT8 MLP 7 -> 16 -> 8 -> 4, input order:
// solar_kw, load_kw, grid_import_kw, battery_soc, voltage_v, current_a,
// temp_c). The generated artifact folder is gitignored, so this header is
// guarded with __has_include: the firmware still builds on a fresh clone and
// falls back to the heuristic reading.tinyml_risk supplied by the sensor HAL.
//
// To run the real INT8 model on-device, add TensorFlow Lite Micro to
// firmware/platformio.ini and pass a RiskRunner that invokes the interpreter
// on tinyml_model_tflite / tinyml_model_tflite_len, writing P(peak_surge)
// in [0, 1] to risk_out. Until then, applyRiskPrediction() leaves the HAL's
// heuristic risk untouched when no runner is supplied.

#include <cmath>
#include <cstddef>
#include <cstdint>

#include "hal_sensors.h"

#if defined(__has_include)
#if __has_include("../../tinyml/artifacts/model_header.h")
#include "../../tinyml/artifacts/model_header.h"
#define TINYML_HOOK_MODEL_HEADER 1
#else
#define TINYML_HOOK_MODEL_HEADER 0
#endif
#else
#define TINYML_HOOK_MODEL_HEADER 0
#endif

namespace tinyml_hook {

// Frozen feature/class dimensions from docs/INTERFACE_CONTRACT.md and
// tinyml/generate_dataset.py.
constexpr size_t kInputDim = 7;
constexpr size_t kOutputDim = 4;

#if TINYML_HOOK_MODEL_HEADER
static_assert(TINYML_MODEL_INPUT_DIM == kInputDim,
              "TinyML model input dimension does not match firmware hook");
static_assert(TINYML_MODEL_OUTPUT_DIM == kOutputDim,
              "TinyML model output dimension does not match firmware hook");
#endif

// A TFLite Micro runner supplied by the application. It receives the
// generated model flatbuffer plus the INT8-quantised feature vector and
// returns true with risk_out = P(peak_surge) in [0, 1] on success.
using RiskRunner = bool (*)(const unsigned char* model, unsigned int model_len,
                            const int8_t* quantized_input, float* risk_out,
                            void* context);

// True when tinyml/artifacts/model_header.h was found at compile time.
inline bool modelCompiledIn() { return TINYML_HOOK_MODEL_HEADER != 0; }

// StandardScaler -> INT8 input quantisation matching tinyml/export_tflite.py:
//   scaled = (x - mean) / scale
//   q      = clamp(round(scaled / input_scale) + input_zero_point, -128, 127)
inline bool quantizeInput(const hal::SensorReading& reading,
                          int8_t out[kInputDim]) {
#if TINYML_HOOK_MODEL_HEADER
  if (out == nullptr) return false;
  const float features[kInputDim] = {
      reading.solar_kw,   reading.load_kw,    reading.grid_import_kw,
      reading.battery_soc, reading.voltage_v, reading.current_a,
      reading.temp_c,
  };
  for (size_t i = 0; i < kInputDim; ++i) {
    if (!std::isfinite(features[i])) return false;
    const float scaled =
        (features[i] - tinyml_scaler_mean[i]) / tinyml_scaler_scale[i];
    const float q = std::round(scaled / TINYML_MODEL_INPUT_QUANT_SCALE) +
                    static_cast<float>(TINYML_MODEL_INPUT_ZERO_POINT);
    int value = static_cast<int>(q);
    if (value < -128) value = -128;
    if (value > 127) value = 127;
    out[i] = static_cast<int8_t>(value);
  }
  return true;
#else
  (void)reading;
  (void)out;
  return false;
#endif
}

// Runs the supplied interpreter hook and validates the returned risk.
// Returns false if the model header is missing, the runner is null, the
// reading has a non-finite feature, or the runner fails/produces out-of-range
// risk.
inline bool runRiskInference(const hal::SensorReading& reading,
                             RiskRunner runner, void* context,
                             float* risk_out) {
#if TINYML_HOOK_MODEL_HEADER
  if (runner == nullptr || risk_out == nullptr) return false;
  int8_t quantized[kInputDim];
  if (!quantizeInput(reading, quantized)) return false;

  float risk = 0.0f;
  if (!runner(tinyml_model_tflite, tinyml_model_tflite_len, quantized, &risk,
              context)) {
    return false;
  }
  if (!std::isfinite(risk) || risk < 0.0f || risk > 1.0f) return false;
  *risk_out = risk;
  return true;
#else
  (void)reading;
  (void)runner;
  (void)context;
  (void)risk_out;
  return false;
#endif
}

// Returns a copy of the reading with tinyml_risk replaced by the model's
// peak-surge probability when inference succeeds; otherwise returns the
// reading unchanged so the HAL heuristic keeps the FSM operational.
inline hal::SensorReading applyRiskPrediction(const hal::SensorReading& reading,
                                              RiskRunner runner,
                                              void* context) {
  hal::SensorReading result = reading;
  float risk = 0.0f;
  if (runRiskInference(reading, runner, context, &risk)) {
    result.tinyml_risk = risk;
  }
  return result;
}

}  // namespace tinyml_hook
