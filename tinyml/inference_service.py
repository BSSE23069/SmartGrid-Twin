#!/usr/bin/env python3
"""Callable TinyML inference service for SmartGrid-Twin.

Loads the exported TinyML model (float weights or INT8 TFLite) and scores one
telemetry reading, returning:
    - ``tinyml_risk`` : probability of the ``peak_surge`` class in [0, 1]
    - ``label``       : predicted class (normal / peak_surge / battery_critical / sensor_fault)
    - ``probabilities`` for all four classes

The risk score is ready to be injected into the telemetry payload as
``tinyml_risk`` and used by Node-RED's auto-shed rule (``tinyml_risk > 0.80``).

Usage:
    # demo on 4 representative readings (one per class)
    python tinyml/inference_service.py

    # score a JSON telemetry payload
    python tinyml/inference_service.py --json "{\"solar_kw\":3.5,\"load_kw\":8.6,\"grid_import_kw\":5.1,\"battery_soc\":55,\"voltage_v\":225,\"current_a\":38.2,\"temp_c\":48}"

    # machine-readable output
    python tinyml/inference_service.py --json "{...}" --raw

Python API:
    from tinyml.inference_service import score_telemetry, predict_reading
    risk = score_telemetry({"solar_kw": ..., "load_kw": ..., ...})
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

try:  # running as script / imported from repo root
    from tinyml.generate_dataset import CLASSES, FEATURES
except ImportError:  # running from inside tinyml/
    from generate_dataset import CLASSES, FEATURES

ROOT = Path(__file__).resolve().parent
DEFAULT_FLOAT_NPZ = ROOT / "artifacts" / "model_float.npz"
DEFAULT_TFLITE = ROOT / "artifacts" / "peak_surge_int8.tflite"
RISK_CLASS = "peak_surge"
QMIN, QMAX = -128, 127


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - np.max(logits, axis=-1, keepdims=True)
    exp = np.exp(shifted)
    return exp / np.sum(exp, axis=-1, keepdims=True)


def _extract_features(reading: Mapping[str, Any] | Sequence[float] | np.ndarray) -> np.ndarray:
    if isinstance(reading, Mapping):
        missing = [name for name in FEATURES if name not in reading]
        if missing:
            raise ValueError(f"telemetry reading is missing required fields: {missing}")
        values = [reading[name] for name in FEATURES]
    else:
        values = list(reading.tolist() if isinstance(reading, np.ndarray) else reading)
        if len(values) != len(FEATURES):
            raise ValueError(
                f"expected {len(FEATURES)} feature values in order {FEATURES}, got {len(values)}"
            )
    try:
        x = np.asarray([float(v) for v in values], dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise ValueError("telemetry features must be numeric") from exc
    if not np.all(np.isfinite(x)):
        raise ValueError("telemetry features must be finite numbers (no NaN/inf)")
    return x


class TinyMLSurgeScorer:
    """Scores telemetry readings with the exported TinyML MLP."""

    def __init__(
        self,
        backend: str = "float",
        npz_path: Path | str = DEFAULT_FLOAT_NPZ,
        tflite_path: Path | str = DEFAULT_TFLITE,
    ) -> None:
        if backend not in ("float", "tflite"):
            raise ValueError("backend must be 'float' or 'tflite'")
        self.backend = backend
        self.npz_path = Path(npz_path)
        self.tflite_path = Path(tflite_path)
        self._interpreter = None
        self._in_details = None
        self._out_details = None

        # Both backends need the StandardScaler preprocessing constants.
        if not self.npz_path.exists():
            raise FileNotFoundError(
                f"Model artifacts not found at {self.npz_path}. Run: python tinyml/export_tflite.py"
            )
        data = np.load(self.npz_path)
        self._mean = data["scaler_mean"].astype(np.float64)
        self._scale = data["scaler_scale"].astype(np.float64)

        if backend == "tflite":
            if not self.tflite_path.exists():
                raise FileNotFoundError(
                    f"TFLite model not found at {self.tflite_path}. Run: python tinyml/export_tflite.py"
                )
            try:
                from ai_edge_litert.interpreter import Interpreter
            except ImportError as exc:
                raise RuntimeError(
                    "ai-edge-litert is required for the tflite backend. "
                    "Install with: pip install -r tinyml/requirements.txt"
                ) from exc
            self._interpreter = Interpreter(model_path=str(self.tflite_path))
            self._interpreter.allocate_tensors()
            self._in_details = self._interpreter.get_input_details()[0]
            self._out_details = self._interpreter.get_output_details()[0]
        else:
            layer_ids = sorted(
                int(k[1:]) for k in data.files if k.startswith("W") and k[1:].isdigit()
            )
            self._weights = [data[f"W{i}"].astype(np.float64) for i in layer_ids]
            self._biases = [data[f"b{i}"].astype(np.float64) for i in layer_ids]

    def _predict_proba_float(self, x: np.ndarray) -> np.ndarray:
        h = (x - self._mean) / self._scale
        for idx, (w, b) in enumerate(zip(self._weights, self._biases)):
            h = h @ w.T + b
            if idx < len(self._weights) - 1:
                h = np.maximum(0.0, h)
        return _softmax(h)

    def _predict_proba_tflite(self, x: np.ndarray) -> np.ndarray:
        in_scale, in_zp = self._in_details["quantization"]
        out_scale, out_zp = self._out_details["quantization"]
        # Apply the same StandardScaler first (quantised inside the TFLite input).
        x_scaled = (x - self._mean) / self._scale
        q_in = np.clip(np.round(x_scaled / in_scale) + in_zp, QMIN, QMAX).astype(np.int8)
        self._interpreter.set_tensor(self._in_details["index"], q_in.reshape(1, -1))
        self._interpreter.invoke()
        q_out = self._interpreter.get_tensor(self._out_details["index"]).reshape(-1).astype(np.float64)
        logits = (q_out - out_zp) * out_scale
        return _softmax(logits.reshape(1, -1))[0]

    def predict_proba(self, reading: Mapping[str, Any] | Sequence[float] | np.ndarray) -> np.ndarray:
        x = _extract_features(reading)
        if self.backend == "tflite":
            return self._predict_proba_tflite(x)
        return self._predict_proba_float(x)

    def score_telemetry(self, reading: Mapping[str, Any] | Sequence[float] | np.ndarray) -> float:
        """Return ``tinyml_risk`` = P(peak_surge) in [0, 1]."""
        probs = self.predict_proba(reading)
        return float(np.clip(probs[CLASSES.index(RISK_CLASS)], 0.0, 1.0))

    def predict_reading(self, reading: Mapping[str, Any] | Sequence[float] | np.ndarray) -> dict[str, Any]:
        probs = self.predict_proba(reading)
        idx = int(np.argmax(probs))
        return {
            "label": CLASSES[idx],
            "confidence": round(float(probs[idx]), 6),
            "tinyml_risk": round(float(np.clip(probs[CLASSES.index(RISK_CLASS)], 0.0, 1.0)), 6),
            "probabilities": {name: round(float(p), 6) for name, p in zip(CLASSES, probs)},
            "backend": self.backend,
        }


_DEFAULT_SCORER: TinyMLSurgeScorer | None = None


def get_scorer(backend: str = "float") -> TinyMLSurgeScorer:
    global _DEFAULT_SCORER
    if _DEFAULT_SCORER is None or _DEFAULT_SCORER.backend != backend:
        _DEFAULT_SCORER = TinyMLSurgeScorer(backend=backend)
    return _DEFAULT_SCORER


def score_telemetry(reading: Mapping[str, Any] | Sequence[float] | np.ndarray, backend: str = "float") -> float:
    """Convenience API: return tinyml_risk (P(peak_surge)) for one reading."""
    return get_scorer(backend).score_telemetry(reading)


def predict_reading(reading: Mapping[str, Any] | Sequence[float] | np.ndarray, backend: str = "float") -> dict[str, Any]:
    """Convenience API: return full prediction dict for one reading."""
    return get_scorer(backend).predict_reading(reading)


DEMO_SAMPLES: list[tuple[str, dict[str, float]]] = [
    (
        "normal",
        {
            "solar_kw": 4.25,
            "load_kw": 3.10,
            "grid_import_kw": -1.15,
            "battery_soc": 72.0,
            "voltage_v": 232.0,
            "current_a": 13.36,
            "temp_c": 33.0,
        },
    ),
    (
        "peak_surge",
        {
            "solar_kw": 3.50,
            "load_kw": 8.60,
            "grid_import_kw": 5.10,
            "battery_soc": 55.0,
            "voltage_v": 225.0,
            "current_a": 38.22,
            "temp_c": 48.0,
        },
    ),
    (
        "battery_critical",
        {
            "solar_kw": 0.40,
            "load_kw": 3.80,
            "grid_import_kw": 3.40,
            "battery_soc": 12.0,
            "voltage_v": 223.0,
            "current_a": 17.04,
            "temp_c": 36.0,
        },
    ),
    (
        "sensor_fault",
        {
            "solar_kw": 4.00,
            "load_kw": 3.00,
            "grid_import_kw": -1.00,
            "battery_soc": 60.0,
            "voltage_v": 290.0,
            "current_a": 10.0,
            "temp_c": 34.0,
        },
    ),
]


def _print_prediction(title: str, result: dict[str, Any]) -> None:
    probs = "  ".join(f"{name}={value:.4f}" for name, value in result["probabilities"].items())
    print(f"{title}")
    print(f"  label={result['label']}  confidence={result['confidence'] * 100:.2f}%  tinyml_risk={result['tinyml_risk']:.4f}")
    print(f"  probabilities: {probs}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Score telemetry with the SmartGrid-Twin TinyML model")
    parser.add_argument(
        "--json",
        dest="payload",
        type=str,
        default=None,
        help="JSON object/array telemetry payload (contract feature names)",
    )
    parser.add_argument("--backend", choices=["float", "tflite"], default="float", help="inference backend")
    parser.add_argument("--raw", action="store_true", help="print JSON only")
    args = parser.parse_args()

    scorer = None  # instantiate after parsing so errors are clean

    if args.payload is not None:
        try:
            payload = json.loads(args.payload)
        except json.JSONDecodeError as exc:
            print(f"Invalid JSON payload: {exc}", file=sys.stderr)
            raise SystemExit(2)
        scorer = TinyMLSurgeScorer(backend=args.backend)
        try:
            if isinstance(payload, list) and payload and isinstance(payload[0], dict):
                results = [scorer.predict_reading(item) for item in payload]
            elif isinstance(payload, dict) and all(k in payload for k in FEATURES):
                results = scorer.predict_reading(payload)
            elif isinstance(payload, dict):
                # Allow a dict of named readings: {"zone1": {...}, ...}
                results = {name: scorer.predict_reading(item) for name, item in payload.items()}
            else:
                results = scorer.predict_reading(payload)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            raise SystemExit(2)
        if args.raw:
            print(json.dumps(results, indent=2))
        elif isinstance(results, list):
            for idx, item in enumerate(results):
                _print_prediction(f"Reading #{idx + 1}", item)
        elif isinstance(results, dict) and "label" in results:
            _print_prediction("Telemetry reading", results)
        else:
            for name, item in results.items():
                _print_prediction(name, item)
        return

    scorer = TinyMLSurgeScorer(backend=args.backend)
    if args.raw:
        out = {title: scorer.predict_reading(sample) for title, sample in DEMO_SAMPLES}
        print(json.dumps(out, indent=2))
        return

    print(f"Backend: {args.backend}  |  classes: {', '.join(CLASSES)}")
    print(f"tinyml_risk = P({RISK_CLASS}) in [0, 1]\n")
    for title, sample in DEMO_SAMPLES:
        _print_prediction(f"Demo sample ({title})", scorer.predict_reading(sample))


if __name__ == "__main__":
    main()
