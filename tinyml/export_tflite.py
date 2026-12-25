#!/usr/bin/env python3
"""Export the trained TinyML MLP to an INT8 quantised TFLite model.

Pipeline:
    1. Load ``tinyml/artifacts/model.joblib`` (auto-train if missing).
    2. Quantize the StandardScaler + 3-layer MLP to full-integer INT8:
         - input/int8 activations (asymmetric per-tensor)
         - int8 symmetric per-tensor weights
         - int32 bias (scale = input_scale * weight_scale)
         - RELU fused on hidden layers, NONE on output layer
    3. Serialize a valid TFLite flatbuffer via ``ai_edge_litert.schema_py_generated``.
    4. Verify with the LiteRT interpreter on the held-out test set and report
       INT8 accuracy/precision/recall/F1 + confusion matrix.
    5. Emit:
         tinyml/artifacts/peak_surge_int8.tflite
         tinyml/artifacts/model_header.h          (C array for ESP32 TFLite Micro)
         tinyml/artifacts/model_float.npz         (float weights for fast numpy inference)
         tinyml/artifacts/quant_report.json
         tinyml/metrics.json                      (committed float + INT8 metrics + footprint)

Usage:
    python tinyml/export_tflite.py
    python tinyml/export_tflite.py --seed 42
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.model_selection import train_test_split

from ai_edge_litert import schema_py_generated as schema
from ai_edge_litert.tools import flatbuffer_utils

try:  # running as `python tinyml/export_tflite.py`
    from generate_dataset import CLASSES, FEATURES
    from train_model import load_dataset, train_model
except ImportError:  # imported as `tinyml.export_tflite` from repo root
    from tinyml.generate_dataset import CLASSES, FEATURES
    from tinyml.train_model import load_dataset, train_model

ROOT = Path(__file__).resolve().parent
DEFAULT_DATA = ROOT / "data" / "microgrid_telemetry.csv"
DEFAULT_MODEL = ROOT / "artifacts" / "model.joblib"
DEFAULT_OUT_DIR = ROOT / "artifacts"
DEFAULT_METRICS_OUT = ROOT / "metrics.json"


def _portable_path(path: Path) -> str:
    """Return a repo-relative POSIX path when possible so committed metrics are portable."""
    resolved = path.resolve()
    try:
        return resolved.relative_to(ROOT.parent).as_posix()
    except ValueError:
        return resolved.as_posix()


QMIN, QMAX = -128, 127


# --------------------------------------------------------------------------- #
# Quantisation helpers
# --------------------------------------------------------------------------- #
def _quant_range_asymmetric(min_val: float, max_val: float) -> tuple[float, int]:
    """Uniform asymmetric int8 quantisation params for a float range."""
    if max_val <= min_val:
        max_val = min_val + 1e-6
    scale = (max_val - min_val) / 255.0
    zero_point = int(round(QMIN - min_val / scale))
    zero_point = max(QMIN, min(QMAX, zero_point))
    return float(scale), zero_point


def _quantize_matrix_symmetric(matrix: np.ndarray) -> tuple[np.ndarray, float]:
    """Symmetric per-tensor int8 weight quantisation (zero_point = 0)."""
    max_abs = float(np.max(np.abs(matrix)))
    scale = max_abs / 127.0 if max_abs > 0 else 1.0
    q = np.clip(np.round(matrix / scale), -127, 127).astype(np.int8)
    return q, float(scale)


def _quantize_bias(bias: np.ndarray, in_scale: float, weight_scale: float) -> tuple[np.ndarray, float]:
    bias_scale = float(in_scale * weight_scale)
    if bias_scale <= 0:
        bias_scale = 1e-9
    q = np.clip(np.round(bias / bias_scale), -(2**31), 2**31 - 1).astype(np.int32)
    return q, bias_scale


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - logits.max(axis=-1, keepdims=True)
    exp = np.exp(shifted)
    return exp / exp.sum(axis=-1, keepdims=True)


# --------------------------------------------------------------------------- #
# TFLite flatbuffer construction
# --------------------------------------------------------------------------- #
def _make_quant(scale: float, zero_point: int) -> schema.QuantizationParametersT:
    q = schema.QuantizationParametersT()
    q.scale = [float(scale)]
    q.zeroPoint = [int(zero_point)]
    q.quantizedDimension = 0
    return q


def _make_tensor(
    name: str,
    shape: list[int],
    tensor_type: int,
    buffer_index: int,
    scale: float,
    zero_point: int,
) -> schema.TensorT:
    t = schema.TensorT()
    t.name = name
    t.shape = list(shape)
    t.type = tensor_type
    t.buffer = buffer_index
    t.quantization = _make_quant(scale, zero_point)
    return t


def _make_buffer(data: bytes | None) -> schema.BufferT:
    b = schema.BufferT()
    b.data = bytearray(data) if data is not None else None
    return b


def build_tflite_int8(
    weights: list[np.ndarray],
    biases: list[np.ndarray],
    layer_quant: list[dict],
    input_quant: dict,
    output_quant: dict,
) -> bytes:
    """Build a 3-layer quantised FullyConnected TFLite model.

    ``weights`` are TFLite-oriented (out_features, in_features) float arrays.
    ``layer_quant[i]`` holds the effective input/output quant params for layer i.
    """
    tensors: list[schema.TensorT] = []
    operators: list[schema.OperatorT] = []
    buffers: list[schema.BufferT] = [_make_buffer(None)]  # buffer 0 = empty sentinel

    # Input tensor (index 0)
    tensors.append(
        _make_tensor(
            "input",
            [1, len(FEATURES)],
            int(schema.TensorType.INT8),
            0,
            input_quant["scale"],
            input_quant["zero_point"],
        )
    )
    prev_idx = 0

    for layer_idx, (w_float, b_float) in enumerate(zip(weights, biases)):
        is_last = layer_idx == len(weights) - 1
        lq = layer_quant[layer_idx]
        out_dim, in_dim = w_float.shape

        w_q, w_scale = _quantize_matrix_symmetric(w_float)
        b_q, b_scale = _quantize_bias(b_float, lq["input_scale"], w_scale)

        # Weight buffer (int8, shape [out, in])
        buffers.append(_make_buffer(w_q.tobytes(order="C")))
        w_idx = len(tensors)
        tensors.append(
            _make_tensor(
                f"fc{layer_idx}_weights",
                [out_dim, in_dim],
                int(schema.TensorType.INT8),
                len(buffers) - 1,
                w_scale,
                0,
            )
        )

        # Bias buffer (int32, shape [out])
        buffers.append(_make_buffer(b_q.astype("<i4").tobytes(order="C")))
        b_idx = len(tensors)
        tensors.append(
            _make_tensor(
                f"fc{layer_idx}_bias",
                [out_dim],
                int(schema.TensorType.INT32),
                len(buffers) - 1,
                b_scale,
                0,
            )
        )

        # Output tensor (int8)
        out_name = "output" if is_last else f"fc{layer_idx}_relu"
        out_scale = output_quant["scale"] if is_last else lq["out_scale"]
        out_zp = output_quant["zero_point"] if is_last else lq["out_zero_point"]
        out_idx = len(tensors)
        tensors.append(
            _make_tensor(
                out_name,
                [1, out_dim],
                int(schema.TensorType.INT8),
                0,
                out_scale,
                out_zp,
            )
        )

        opts = schema.FullyConnectedOptionsT()
        opts.fusedActivationFunction = int(
            schema.ActivationFunctionType.NONE
            if is_last
            else schema.ActivationFunctionType.RELU
        )
        opts.weightsFormat = int(schema.FullyConnectedOptionsWeightsFormat.DEFAULT)
        opts.keepNumDims = False
        opts.asymmetricQuantizeInputs = False

        op = schema.OperatorT()
        op.opcodeIndex = 0
        op.inputs = [prev_idx, w_idx, b_idx]
        op.outputs = [out_idx]
        op.builtinOptionsType = int(schema.BuiltinOptions.FullyConnectedOptions)
        op.builtinOptions = opts
        op.customOptions = bytearray()
        operators.append(op)
        prev_idx = out_idx

    opcode = schema.OperatorCodeT()
    opcode.deprecatedBuiltinCode = int(schema.BuiltinOperator.FULLY_CONNECTED)
    opcode.builtinCode = int(schema.BuiltinOperator.FULLY_CONNECTED)
    opcode.version = 1

    subgraph = schema.SubGraphT()
    subgraph.name = "main"
    subgraph.tensors = tensors
    subgraph.inputs = [0]
    subgraph.outputs = [prev_idx]
    subgraph.operators = operators

    model = schema.ModelT()
    model.version = 3
    model.description = "SmartGrid-Twin TinyML peak-surge classifier (INT8 MLP 7-16-8-4)"
    model.operatorCodes = [opcode]
    model.subgraphs = [subgraph]
    model.buffers = buffers

    return bytes(flatbuffer_utils.convert_object_to_bytearray(model))


# --------------------------------------------------------------------------- #
# Header + inference helper export
# --------------------------------------------------------------------------- #
def _write_c_header(
    model_bytes: bytes,
    path: Path,
    input_quant: dict,
    output_quant: dict,
    scaler,
) -> None:
    means = ", ".join(f"{float(v):.8g}f" for v in scaler.mean_)
    scales = ", ".join(f"{float(v):.8g}f" for v in scaler.scale_)
    lines = [
        "// Auto-generated by tinyml/export_tflite.py - do not edit by hand.",
        "// SmartGrid-Twin TinyML peak-surge classifier (INT8 MLP 7 -> 16 -> 8 -> 4).",
        "// Input order: solar_kw, load_kw, grid_import_kw, battery_soc, voltage_v, current_a, temp_c",
        "#ifndef TINYML_MODEL_HEADER_H",
        "#define TINYML_MODEL_HEADER_H",
        "",
        "#include <stddef.h>",
        "#include <stdint.h>",
        "",
        f"#define TINYML_MODEL_INPUT_DIM {len(FEATURES)}",
        f"#define TINYML_MODEL_OUTPUT_DIM {len(CLASSES)}",
        f"#define TINYML_MODEL_INPUT_QUANT_SCALE {input_quant['scale']:.10g}f",
        f"#define TINYML_MODEL_INPUT_ZERO_POINT {int(input_quant['zero_point'])}",
        f"#define TINYML_MODEL_OUTPUT_QUANT_SCALE {output_quant['scale']:.10g}f",
        f"#define TINYML_MODEL_OUTPUT_ZERO_POINT {int(output_quant['zero_point'])}",
        "",
        "// Preprocessing: x_scaled = (x - mean) / scale, then quantise to INT8.",
        f"static const float tinyml_scaler_mean[{len(FEATURES)}] = {{ {means} }};",
        f"static const float tinyml_scaler_scale[{len(FEATURES)}] = {{ {scales} }};",
        "",
        "#if defined(__cplusplus)",
        '#define TINYML_ALIGNAS(x) alignas(x)',
        "#else",
        "#define TINYML_ALIGNAS(x) __attribute__((aligned(x)))",
        "#endif",
        "",
        "TINYML_ALIGNAS(8) const unsigned char tinyml_model_tflite[] = {",
    ]
    per_line = 12
    for start in range(0, len(model_bytes), per_line):
        chunk = model_bytes[start : start + per_line]
        lines.append("    " + ", ".join(f"0x{b:02x}" for b in chunk) + ",")
    lines += [
        "};",
        "",
        f"const unsigned int tinyml_model_tflite_len = {len(model_bytes)}u;",
        "",
        "#endif  // TINYML_MODEL_HEADER_H",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def _save_float_npz(npz_path: Path, scaler, weights: list[np.ndarray], biases: list[np.ndarray]) -> None:
    arrays: dict[str, np.ndarray] = {
        "scaler_mean": np.asarray(scaler.mean_, dtype=np.float64),
        "scaler_scale": np.asarray(scaler.scale_, dtype=np.float64),
    }
    for i, (w, b) in enumerate(zip(weights, biases)):
        # Store TFLite orientation (out, in); inference uses x @ W.T + b
        arrays[f"W{i}"] = np.asarray(w, dtype=np.float64)
        arrays[f"b{i}"] = np.asarray(b, dtype=np.float64)
    np.savez(npz_path, **arrays)


def _evaluate_tflite(
    model_path: Path,
    x_test_scaled: np.ndarray,
    y_test: np.ndarray,
) -> tuple[dict, np.ndarray]:
    from ai_edge_litert.interpreter import Interpreter

    interpreter = Interpreter(model_path=str(model_path))
    interpreter.allocate_tensors()
    input_details = interpreter.get_input_details()[0]
    output_details = interpreter.get_output_details()[0]

    in_scale, in_zp = input_details["quantization"]
    out_scale, out_zp = output_details["quantization"]

    y_pred = np.empty(len(x_test_scaled), dtype=np.int64)
    probs_all = np.empty((len(x_test_scaled), len(CLASSES)), dtype=np.float64)

    for idx, row in enumerate(x_test_scaled):
        q_in = np.clip(np.round(row / in_scale) + in_zp, QMIN, QMAX).astype(np.int8)
        interpreter.set_tensor(input_details["index"], q_in.reshape(1, -1))
        interpreter.invoke()
        q_out = interpreter.get_tensor(output_details["index"]).reshape(-1).astype(np.float64)
        logits = (q_out - out_zp) * out_scale
        probs = _softmax(logits.reshape(1, -1))[0]
        probs_all[idx] = probs
        y_pred[idx] = int(np.argmax(probs))

    accuracy = float(accuracy_score(y_test, y_pred))
    metrics = {
        "accuracy": round(accuracy, 6),
        "precision_macro": round(float(precision_score(y_test, y_pred, average="macro", zero_division=0)), 6),
        "recall_macro": round(float(recall_score(y_test, y_pred, average="macro", zero_division=0)), 6),
        "f1_macro": round(float(f1_score(y_test, y_pred, average="macro", zero_division=0)), 6),
        "precision_weighted": round(float(precision_score(y_test, y_pred, average="weighted", zero_division=0)), 6),
        "recall_weighted": round(float(recall_score(y_test, y_pred, average="weighted", zero_division=0)), 6),
        "f1_weighted": round(float(f1_score(y_test, y_pred, average="weighted", zero_division=0)), 6),
    }
    return metrics, probs_all


def export(
    model_path: Path = DEFAULT_MODEL,
    data_path: Path = DEFAULT_DATA,
    out_dir: Path = DEFAULT_OUT_DIR,
    metrics_out_path: Path = DEFAULT_METRICS_OUT,
    seed: int = 42,
    test_size: float = 0.2,
) -> dict:
    if not model_path.exists():
        print(f"Model not found at {model_path}; training the default model first...")
        train_model(data_path=data_path, out_dir=out_dir, seed=seed, test_size=test_size)

    import joblib

    bundle = joblib.load(model_path)
    scaler = bundle["scaler"]
    mlp = bundle["model"]
    pipeline = bundle["pipeline"]
    classes = list(bundle["classes"])
    features = list(bundle["features"])
    if features != FEATURES or classes != CLASSES:
        raise ValueError("Saved model metadata does not match the frozen feature/class contract")

    df = load_dataset(data_path)
    x_all = df[FEATURES].to_numpy(dtype=np.float64)
    label_to_idx = {name: idx for idx, name in enumerate(CLASSES)}
    y_all = df["label"].map(label_to_idx).to_numpy(dtype=np.int64)
    x_train, x_test, y_train, y_test = train_test_split(
        x_all, y_all, test_size=test_size, random_state=seed, stratify=y_all
    )

    x_train_scaled = scaler.transform(x_train)
    x_test_scaled = scaler.transform(x_test)

    # sklearn weight orientation: (in, out) -> TFLite: (out, in)
    weights = [np.asarray(w, dtype=np.float64).T for w in mlp.coefs_]
    biases = [np.asarray(b, dtype=np.float64) for b in mlp.intercepts_]

    # --- Calibration: float layer activations on training split ---
    h = x_train_scaled
    hidden_pre_acts = []
    for idx in range(len(weights) - 1):
        h = np.maximum(0.0, h @ weights[idx].T + biases[idx])
        hidden_pre_acts.append(h)
    logits_calib = h @ weights[-1].T + biases[-1]

    # Input quantisation with 5% headroom around training scaled values
    in_min, in_max = float(x_train_scaled.min()), float(x_train_scaled.max())
    span = max(in_max - in_min, 1e-3)
    in_scale, in_zp = _quant_range_asymmetric(in_min - 0.05 * span, in_max + 0.05 * span)
    input_quant = {"scale": in_scale, "zero_point": in_zp}

    layer_quant: list[dict] = []
    prev_scale = in_scale
    for idx in range(len(weights)):
        if idx < len(weights) - 1:
            act_max = float(hidden_pre_acts[idx].max())
            out_scale, out_zp = _quant_range_asymmetric(0.0, max(act_max * 1.02, 1e-3))
        else:
            lo, hi = float(logits_calib.min()), float(logits_calib.max())
            lspan = max(hi - lo, 1e-3)
            out_scale, out_zp = _quant_range_asymmetric(lo - 0.05 * lspan, hi + 0.05 * lspan)
        layer_quant.append(
            {
                "input_scale": prev_scale,
                "output_scale": out_scale,
                "out_scale": out_scale,
                "out_zero_point": out_zp,
            }
        )
        prev_scale = out_scale
    output_quant = {
        "scale": layer_quant[-1]["output_scale"],
        "zero_point": layer_quant[-1]["out_zero_point"],
    }

    tflite_bytes = build_tflite_int8(weights, biases, layer_quant, input_quant, output_quant)

    out_dir.mkdir(parents=True, exist_ok=True)
    tflite_path = out_dir / "peak_surge_int8.tflite"
    header_path = out_dir / "model_header.h"
    npz_path = out_dir / "model_float.npz"
    quant_report_path = out_dir / "quant_report.json"

    tflite_path.write_bytes(tflite_bytes)
    _write_c_header(tflite_bytes, header_path, input_quant, output_quant, scaler)
    _save_float_npz(npz_path, scaler, weights, biases)

    # --- Float reference evaluation on the same test split ---
    y_pred_float = pipeline.predict(x_test)
    float_metrics = {
        "accuracy": round(float(accuracy_score(y_test, y_pred_float)), 6),
        "precision_macro": round(float(precision_score(y_test, y_pred_float, average="macro", zero_division=0)), 6),
        "recall_macro": round(float(recall_score(y_test, y_pred_float, average="macro", zero_division=0)), 6),
        "f1_macro": round(float(f1_score(y_test, y_pred_float, average="macro", zero_division=0)), 6),
        "precision_weighted": round(float(precision_score(y_test, y_pred_float, average="weighted", zero_division=0)), 6),
        "recall_weighted": round(float(recall_score(y_test, y_pred_float, average="weighted", zero_division=0)), 6),
        "f1_weighted": round(float(f1_score(y_test, y_pred_float, average="weighted", zero_division=0)), 6),
    }

    # --- INT8 TFLite evaluation via interpreter ---
    int8_metrics, probs_int8 = _evaluate_tflite(tflite_path, x_test_scaled, y_test)
    y_pred_int8 = probs_int8.argmax(axis=1)
    cm_int8 = confusion_matrix(y_test, y_pred_int8, labels=list(range(len(CLASSES))))

    # Parity between float and INT8 predictions on the test set
    y_pred_float_idx = np.asarray([label_to_idx[v] if isinstance(v, str) else int(v) for v in y_pred_float])
    agreement = float(np.mean(y_pred_int8 == y_pred_float_idx))

    # --- Footprint accounting ---
    weight_q_bytes = sum(int(w.size) for w in weights)
    bias_q_bytes = sum(int(b.size) * 4 for b in biases)
    input_bytes = len(FEATURES)
    hidden_dims = [int(weights[i].shape[0]) for i in range(len(weights) - 1)]
    activation_bytes = input_bytes + sum(hidden_dims) + len(CLASSES)  # int8 activations
    header_source_bytes = header_path.stat().st_size

    footprint = {
        "parameter_count": int(sum(w.size for w in weights) + sum(b.size for b in biases)),
        "weight_int8_bytes": weight_q_bytes,
        "bias_int32_bytes": bias_q_bytes,
        "raw_tensor_bytes": weight_q_bytes + bias_q_bytes,
        "tflite_file_bytes": len(tflite_bytes),
        "tflite_file_kb": round(len(tflite_bytes) / 1024.0, 2),
        "firmware_flash_bytes": len(tflite_bytes),
        "firmware_flash_kb": round(len(tflite_bytes) / 1024.0, 2),
        "c_header_source_file_bytes": header_source_bytes,
        "c_header_source_file_kb": round(header_source_bytes / 1024.0, 2),
        "activation_buffer_bytes_int8": activation_bytes,
        "input_int8_bytes": input_bytes,
        "output_int8_bytes": len(CLASSES),
        "estimated_runtime_ram_bytes": activation_bytes,
        "note": "Firmware Flash = firmware_flash_bytes (the TFLite byte array; C header source text is larger because of hex formatting). Runtime RAM estimate covers int8 input/hidden/output activations only; TFLite Micro interpreter/tensor-arena overhead is additional.",
    }

    quant_report = {
        "model_file": _portable_path(tflite_path),
        "architecture": [len(FEATURES), *[int(w.shape[0]) for w in weights]],
        "input_quantization": input_quant,
        "layers": [
            {
                "layer": i,
                "shape_in": int(weights[i].shape[1]),
                "shape_out": int(weights[i].shape[0]),
                "weight_scale": round(float(_quantize_matrix_symmetric(weights[i])[1]), 8),
                "bias_scale": round(
                    float(layer_quant[i]["input_scale"] * _quantize_matrix_symmetric(weights[i])[1]), 10
                ),
                "output_scale": layer_quant[i]["output_scale"],
                "output_zero_point": layer_quant[i]["out_zero_point"],
                "activation": "RELU" if i < len(weights) - 1 else "NONE (logits)",
            }
            for i in range(len(weights))
        ],
        "output_quantization": output_quant,
        "classes": CLASSES,
        "float_metrics_same_split": float_metrics,
        "int8_metrics": int8_metrics,
        "float_int8_prediction_agreement": round(agreement, 6),
        "int8_confusion_matrix": {
            "labels": CLASSES,
            "matrix": cm_int8.tolist(),
        },
        "footprint": footprint,
        "artifacts": {
            "tflite": _portable_path(tflite_path),
            "header": _portable_path(header_path),
            "float_weights": _portable_path(npz_path),
            "quant_report": _portable_path(quant_report_path),
        },
    }
    quant_report_path.write_text(json.dumps(quant_report, indent=2), encoding="utf-8")

    # --- Consolidated committed metrics.json (Step 2 + Step 3) ---
    existing_metrics_path = out_dir / "metrics.json"
    training_metrics: dict = {}
    if existing_metrics_path.exists():
        training_metrics = json.loads(existing_metrics_path.read_text(encoding="utf-8"))
        training_metrics.pop("artifacts", None)

    consolidated = dict(training_metrics)
    consolidated["split"] = {
        "total": int(len(df)),
        "train": int(len(x_train)),
        "test": int(len(x_test)),
        "test_size": float(test_size),
    }
    consolidated["metrics"] = training_metrics.get("metrics", float_metrics)
    consolidated["float_metrics_recomputed"] = float_metrics
    consolidated["int8_metrics"] = int8_metrics
    consolidated["int8_confusion_matrix"] = quant_report["int8_confusion_matrix"]
    consolidated["float_int8_prediction_agreement"] = round(agreement, 6)
    consolidated["footprint"] = footprint
    consolidated["quantization"] = {
        "input": input_quant,
        "output": output_quant,
        "scheme": "full-integer INT8 (per-tensor symmetric weights, asymmetric activations, INT32 bias)",
        "layers": quant_report["layers"],
    }
    consolidated["export_artifacts"] = quant_report["artifacts"]
    metrics_out_path.write_text(json.dumps(consolidated, indent=2), encoding="utf-8")

    return {
        "quant_report": quant_report,
        "quant_report_path": quant_report_path,
        "metrics_path": metrics_out_path,
    }


def print_summary(result: dict) -> None:
    qr = result["quant_report"]
    fp = qr["footprint"]
    print(f"Architecture        : {' -> '.join(str(x) for x in qr['architecture'])}")
    print(f"Quantization        : {qr['input_quantization']} -> {qr['output_quantization']}")
    print(f"\nFloat metrics (reference, same test split):")
    fm = qr["float_metrics_same_split"]
    print(f"  Accuracy={fm['accuracy'] * 100:.2f}%  macro-F1={fm['f1_macro'] * 100:.2f}%  weighted-F1={fm['f1_weighted'] * 100:.2f}%")
    print(f"\nINT8 TFLite metrics (LiteRT interpreter):")
    im = qr["int8_metrics"]
    print(f"  Accuracy={im['accuracy'] * 100:.2f}%  macro-F1={im['f1_macro'] * 100:.2f}%  weighted-F1={im['f1_weighted'] * 100:.2f}%")
    print(f"  Float/INT8 prediction agreement: {qr['float_int8_prediction_agreement'] * 100:.2f}%")
    print("\nINT8 confusion matrix (rows=true, cols=predicted):")
    labels = qr["int8_confusion_matrix"]["labels"]
    matrix = qr["int8_confusion_matrix"]["matrix"]
    print(f"  {'':<18}" + "".join(f"{name:>18}" for name in labels))
    for name, row in zip(labels, matrix):
        print(f"  {name:<18}" + "".join(f"{v:>18}" for v in row))
    print("\nFootprint:")
    print(f"  Parameters            : {fp['parameter_count']}")
    print(f"  Raw quantized tensors : {fp['raw_tensor_bytes']} B (weights int8 {fp['weight_int8_bytes']} B + bias int32 {fp['bias_int32_bytes']} B)")
    print(f"  TFLite / Flash        : {fp['firmware_flash_bytes']} B ({fp['firmware_flash_kb']} KB)")
    print(f"  C header source text  : {fp['c_header_source_file_bytes']} B ({fp['c_header_source_file_kb']} KB)")
    print(f"  Activations (int8)    : {fp['activation_buffer_bytes_int8']} B (input {fp['input_int8_bytes']} + hidden + output {fp['output_int8_bytes']})")
    print("\nSaved artifacts:")
    for name, path in qr["artifacts"].items():
        print(f"  {name:<16} {path}")
    print(f"  {'metrics':<16} {result['metrics_path']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Export TinyML MLP to INT8 TFLite + C header")
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL, help="input model.joblib")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA, help="dataset CSV for calibration/eval")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="artifact output directory")
    parser.add_argument("--metrics-out", type=Path, default=DEFAULT_METRICS_OUT, help="consolidated metrics JSON path")
    parser.add_argument("--seed", type=int, default=42, help="random seed for split (default: 42)")
    parser.add_argument("--test-size", type=float, default=0.2, help="held-out test fraction (default: 0.2)")
    args = parser.parse_args()

    result = export(
        model_path=args.model,
        data_path=args.data,
        out_dir=args.out_dir,
        metrics_out_path=args.metrics_out,
        seed=args.seed,
        test_size=args.test_size,
    )
    print_summary(result)


if __name__ == "__main__":
    main()
