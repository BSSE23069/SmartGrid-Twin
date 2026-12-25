#!/usr/bin/env python3
"""Train the TinyML peak-surge classifier on the generated microgrid dataset.

Model: a tiny fully-connected MLP (StandardScaler -> MLPClassifier, 4 outputs).
Outputs (in ``tinyml/artifacts/``):
    model.joblib                 fitted scaler + model + class/feature metadata
    metrics.json                 accuracy, precision, recall, F1, confusion matrix
    classification_report.txt    sklearn per-class text report
    confusion_matrix.png         raw + row-normalised confusion matrix

Usage:
    python tinyml/train_model.py
    python tinyml/train_model.py --hidden 16,8 --test-size 0.2 --seed 42
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import joblib
import matplotlib

matplotlib.use("Agg")  # headless-safe (CI / terminal)
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.metrics import (  # noqa: E402
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.model_selection import train_test_split  # noqa: E402
from sklearn.neural_network import MLPClassifier  # noqa: E402
from sklearn.pipeline import Pipeline  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402

try:  # running as `python tinyml/train_model.py`
    from generate_dataset import CLASSES, FEATURES, generate_dataset
except ImportError:  # imported as `tinyml.train_model` from repo root
    from tinyml.generate_dataset import CLASSES, FEATURES, generate_dataset

DEFAULT_DATA = Path(__file__).resolve().parent / "data" / "microgrid_telemetry.csv"
DEFAULT_OUT_DIR = Path(__file__).resolve().parent / "artifacts"


def _parse_hidden(value: str) -> tuple[int, ...]:
    try:
        layers = tuple(int(x.strip()) for x in value.split(",") if x.strip())
    except ValueError as exc:
        raise argparse.ArgumentTypeError("hidden must be comma-separated ints, e.g. 16,8") from exc
    if not layers or any(x < 1 for x in layers):
        raise argparse.ArgumentTypeError("hidden layers must be positive integers")
    return layers


def load_dataset(path: Path) -> pd.DataFrame:
    if not path.exists():
        print(f"Dataset not found at {path}; generating the default dataset first...")
        path.parent.mkdir(parents=True, exist_ok=True)
        generate_dataset(days=21, interval_min=15, seed=42).to_csv(path, index=False)
    df = pd.read_csv(path)
    missing = [c for c in [*FEATURES, "label"] if c not in df.columns]
    if missing:
        raise ValueError(f"Dataset is missing required columns: {missing}")
    unknown = sorted(set(df["label"].unique()) - set(CLASSES))
    if unknown:
        raise ValueError(f"Dataset contains unknown labels: {unknown}")
    return df


def plot_confusion_matrix(
    cm: np.ndarray,
    class_names: list[str],
    out_path: Path,
    accuracy: float,
    f1_macro: float,
) -> None:
    cm_norm = cm.astype(float) / np.maximum(cm.sum(axis=1, keepdims=True), 1)

    fig, axes = plt.subplots(1, 2, figsize=(13, 5.4), dpi=150)
    fig.patch.set_facecolor("#0f172a")

    for ax, matrix, title, fmt, vmax in (
        (axes[0], cm, "Confusion Matrix (counts)", "d", cm.max()),
        (axes[1], cm_norm, "Confusion Matrix (row-normalised)", ".2f", 1.0),
    ):
        ax.set_facecolor("#111c33")
        im = ax.imshow(matrix, interpolation="nearest", cmap="YlGnBu", vmin=0, vmax=vmax)
        cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
        cbar.ax.tick_params(colors="#cbd5e1", labelsize=8)
        cbar.outline.set_edgecolor("#334155")

        ax.set_title(title, color="#f8fafc", fontsize=11, pad=10, weight="bold")
        ax.set_xticks(np.arange(len(class_names)))
        ax.set_yticks(np.arange(len(class_names)))
        ax.set_xticklabels(class_names, rotation=25, ha="right", color="#cbd5e1")
        ax.set_yticklabels(class_names, color="#cbd5e1")
        ax.set_xlabel("Predicted label", color="#94a3b8")
        ax.set_ylabel("True label", color="#94a3b8")
        ax.tick_params(colors="#94a3b8")

        thresh = matrix.max() / 2.0
        for i in range(matrix.shape[0]):
            for j in range(matrix.shape[1]):
                val = matrix[i, j]
                text = f"{int(val)}" if fmt == "d" else f"{val:.2f}"
                ax.text(
                    j,
                    i,
                    text,
                    ha="center",
                    va="center",
                    fontsize=9,
                    color="#0f172a" if val > thresh else "#e2e8f0",
                    weight="bold",
                )

    fig.suptitle(
        f"SmartGrid-Twin TinyML Peak-Surge Classifier — Test Set (accuracy={accuracy * 100:.2f}%, macro-F1={f1_macro * 100:.2f}%)",
        color="#f8fafc",
        fontsize=12,
        weight="bold",
        y=0.99,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close(fig)


def train_model(
    data_path: Path = DEFAULT_DATA,
    out_dir: Path = DEFAULT_OUT_DIR,
    seed: int = 42,
    test_size: float = 0.2,
    hidden_layers: tuple[int, ...] = (16, 8),
    max_iter: int = 500,
) -> dict:
    df = load_dataset(data_path)
    x = df[FEATURES].to_numpy(dtype=np.float64)
    label_to_idx = {name: idx for idx, name in enumerate(CLASSES)}
    y = df["label"].map(label_to_idx).to_numpy(dtype=np.int64)

    x_train, x_test, y_train, y_test = train_test_split(
        x,
        y,
        test_size=test_size,
        random_state=seed,
        stratify=y,
    )

    pipeline = Pipeline(
        [
            ("scaler", StandardScaler()),
            (
                "mlp",
                MLPClassifier(
                    hidden_layer_sizes=hidden_layers,
                    activation="relu",
                    solver="adam",
                    alpha=1e-3,
                    batch_size=64,
                    learning_rate_init=1e-3,
                    max_iter=max_iter,
                    early_stopping=True,
                    validation_fraction=0.15,
                    n_iter_no_change=25,
                    random_state=seed,
                ),
            ),
        ]
    )
    pipeline.fit(x_train, y_train)
    y_pred = pipeline.predict(x_test)

    accuracy = float(accuracy_score(y_test, y_pred))
    precision_macro = float(precision_score(y_test, y_pred, average="macro", zero_division=0))
    recall_macro = float(recall_score(y_test, y_pred, average="macro", zero_division=0))
    f1_macro = float(f1_score(y_test, y_pred, average="macro", zero_division=0))
    precision_weighted = float(precision_score(y_test, y_pred, average="weighted", zero_division=0))
    recall_weighted = float(recall_score(y_test, y_pred, average="weighted", zero_division=0))
    f1_weighted = float(f1_score(y_test, y_pred, average="weighted", zero_division=0))
    cm = confusion_matrix(y_test, y_pred, labels=list(range(len(CLASSES))))

    per_class = classification_report(
        y_test,
        y_pred,
        labels=list(range(len(CLASSES))),
        target_names=CLASSES,
        output_dict=True,
        zero_division=0,
    )
    report_text = classification_report(
        y_test,
        y_pred,
        labels=list(range(len(CLASSES))),
        target_names=CLASSES,
        zero_division=0,
    )

    mlp = pipeline.named_steps["mlp"]
    n_params = int(sum(w.size for w in mlp.coefs_) + sum(b.size for b in mlp.intercepts_))

    metrics = {
        "task": "4-class microgrid telemetry classification (peak-surge risk)",
        "features": FEATURES,
        "classes": CLASSES,
        "model": {
            "type": "sklearn.neural_network.MLPClassifier",
            "architecture": [len(FEATURES), *hidden_layers, len(CLASSES)],
            "hidden_layer_sizes": list(hidden_layers),
            "activation": "relu",
            "optimizer": "adam",
            "alpha": 1e-3,
            "batch_size": 64,
            "learning_rate_init": 1e-3,
            "early_stopping": True,
            "n_iter_no_change": 25,
            "iterations_run": int(mlp.n_iter_),
            "parameter_count": n_params,
            "parameter_count_float32_bytes": n_params * 4,
            "random_state": seed,
        },
        "split": {
            "total": int(len(df)),
            "train": int(len(x_train)),
            "test": int(len(x_test)),
            "test_size": test_size,
        },
        "metrics": {
            "accuracy": round(accuracy, 6),
            "precision_macro": round(precision_macro, 6),
            "recall_macro": round(recall_macro, 6),
            "f1_macro": round(f1_macro, 6),
            "precision_weighted": round(precision_weighted, 6),
            "recall_weighted": round(recall_weighted, 6),
            "f1_weighted": round(f1_weighted, 6),
        },
        "per_class": {
            name: {
                "precision": round(float(per_class[name]["precision"]), 6),
                "recall": round(float(per_class[name]["recall"]), 6),
                "f1": round(float(per_class[name]["f1-score"]), 6),
                "support": int(per_class[name]["support"]),
            }
            for name in CLASSES
        },
        "confusion_matrix": {
            "labels": CLASSES,
            "matrix": cm.tolist(),
        },
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    metrics_path = out_dir / "metrics.json"
    plot_path = out_dir / "confusion_matrix.png"
    report_path = out_dir / "classification_report.txt"
    model_path = out_dir / "model.joblib"

    metrics_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    report_path.write_text(report_text, encoding="utf-8")
    plot_confusion_matrix(cm, CLASSES, plot_path, accuracy, f1_macro)

    bundle = {
        "pipeline": pipeline,
        "scaler": pipeline.named_steps["scaler"],
        "model": mlp,
        "features": FEATURES,
        "classes": CLASSES,
        "layers": [len(FEATURES), *hidden_layers, len(CLASSES)],
        "seed": seed,
    }
    joblib.dump(bundle, model_path)

    metrics["artifacts"] = {
        "model": str(model_path),
        "metrics": str(metrics_path),
        "confusion_matrix": str(plot_path),
        "classification_report": str(report_path),
    }
    return metrics


def print_summary(metrics: dict) -> None:
    print(f"Architecture  : {' -> '.join(str(x) for x in metrics['model']['architecture'])} ({metrics['model']['parameter_count']} params)")
    print(f"Iterations    : {metrics['model']['iterations_run']} (early stopping)")
    print(
        "Split         : "
        f"train={metrics['split']['train']}  test={metrics['split']['test']}"
    )
    m = metrics["metrics"]
    print("\nTest metrics:")
    print(f"  Accuracy          : {m['accuracy'] * 100:6.2f}%")
    print(f"  Precision (macro) : {m['precision_macro'] * 100:6.2f}%")
    print(f"  Recall (macro)    : {m['recall_macro'] * 100:6.2f}%")
    print(f"  F1-score (macro)  : {m['f1_macro'] * 100:6.2f}%")
    print(f"  F1-score (weighted): {m['f1_weighted'] * 100:6.2f}%")

    print("\nPer-class metrics:")
    print(f"  {'class':<18} {'precision':>9} {'recall':>9} {'f1':>9} {'support':>8}")
    for name in metrics["classes"]:
        c = metrics["per_class"][name]
        print(
            f"  {name:<18} {c['precision'] * 100:>8.2f}% {c['recall'] * 100:>8.2f}% "
            f"{c['f1'] * 100:>8.2f}% {c['support']:>8}"
        )

    labels = metrics["confusion_matrix"]["labels"]
    matrix = metrics["confusion_matrix"]["matrix"]
    print("\nConfusion matrix (rows=true, cols=predicted):")
    print(f"  {'':<18}" + "".join(f"{name:>18}" for name in labels))
    for name, row in zip(labels, matrix):
        print(f"  {name:<18}" + "".join(f"{v:>18}" for v in row))

    print("\nSaved artifacts:")
    for name, path in metrics["artifacts"].items():
        print(f"  {name:<22} {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Train the SmartGrid-Twin TinyML classifier")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA, help="input telemetry CSV")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="artifact output directory")
    parser.add_argument("--seed", type=int, default=42, help="random seed (default: 42)")
    parser.add_argument("--test-size", type=float, default=0.2, help="held-out test fraction (default: 0.2)")
    parser.add_argument(
        "--hidden",
        type=_parse_hidden,
        default=(16, 8),
        help="comma-separated hidden layer sizes (default: 16,8)",
    )
    parser.add_argument("--max-iter", type=int, default=500, help="max training epochs (default: 500)")
    args = parser.parse_args()

    if not 0.05 <= args.test_size <= 0.5:
        parser.error("--test-size must be between 0.05 and 0.5")

    metrics = train_model(
        data_path=args.data,
        out_dir=args.out_dir,
        seed=args.seed,
        test_size=args.test_size,
        hidden_layers=args.hidden,
        max_iter=args.max_iter,
    )
    print_summary(metrics)


if __name__ == "__main__":
    # Keep console output readable on Windows terminals.
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    main()
