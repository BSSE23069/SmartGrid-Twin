"""TinyML contract and smoke tests for the SmartGrid-Twin CI pipeline."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tinyml.generate_dataset import CLASSES, FEATURES, generate_dataset

METRICS_PATH = ROOT / "tinyml" / "metrics.json"
ARTIFACTS_DIR = ROOT / "tinyml" / "artifacts"


def test_committed_metrics_contract() -> None:
    metrics = json.loads(METRICS_PATH.read_text(encoding="utf-8"))

    assert metrics["features"] == list(FEATURES)
    assert metrics["classes"] == list(CLASSES)

    model_metrics = metrics["metrics"]
    int8_metrics = metrics["int8_metrics"]
    assert model_metrics["accuracy"] >= 0.99
    assert model_metrics["f1_macro"] >= 0.99
    assert int8_metrics["accuracy"] >= 0.99
    assert metrics["float_int8_prediction_agreement"] == 1.0

    footprint = metrics["footprint"]
    assert 0 < footprint["parameter_count"] <= 1000
    assert 0 < footprint["tflite_file_bytes"] <= 8192


def test_dataset_generation_is_deterministic_and_contract_shaped() -> None:
    first = generate_dataset(days=21, interval_min=15, seed=42)
    second = generate_dataset(days=21, interval_min=15, seed=42)

    expected_columns = ["sample_id", "ts", "zone", *FEATURES, "label"]
    assert list(first.columns) == expected_columns
    assert len(first) == 6048
    assert first.equals(second)
    assert not first.isna().any().any()
    assert set(first["label"]) == set(CLASSES)
    assert set(first["zone"]) == {"zone1", "zone2", "zone3"}


def test_float_and_int8_inference_agree_on_demo_samples() -> None:
    npz_path = ARTIFACTS_DIR / "model_float.npz"
    tflite_path = ARTIFACTS_DIR / "peak_surge_int8.tflite"
    if not npz_path.exists() or not tflite_path.exists():
        pytest.skip(
            "TinyML artifacts are gitignored; run `python tinyml/export_tflite.py` to test inference"
        )

    from tinyml.inference_service import DEMO_SAMPLES, TinyMLSurgeScorer

    float_scorer = TinyMLSurgeScorer(backend="float")
    tflite_scorer = TinyMLSurgeScorer(backend="tflite")
    risks: dict[str, float] = {}
    for title, sample in DEMO_SAMPLES:
        float_result = float_scorer.predict_reading(sample)
        int8_result = tflite_scorer.predict_reading(sample)
        assert float_result["label"] == title
        assert int8_result["label"] == title
        assert abs(float_result["tinyml_risk"] - int8_result["tinyml_risk"]) <= 0.05
        assert 0.0 <= float_result["tinyml_risk"] <= 1.0
        assert float_result["tinyml_risk"] == float_scorer.predict_reading(sample)["tinyml_risk"]
        risks[title] = float_result["tinyml_risk"]

    assert risks["peak_surge"] > 0.80
    assert risks["normal"] < 0.20
