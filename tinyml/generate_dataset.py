#!/usr/bin/env python3
"""Generate a synthetic labelled microgrid telemetry dataset.

Classes (4):
    normal            normal operating point
    peak_surge        short-term demand surge (high load, voltage sag, heating)
    battery_critical  battery SoC below the load-shedding threshold
    sensor_fault      physically impossible / inconsistent sensor readings

Features match the frozen telemetry contract in docs/INTERFACE_CONTRACT.md:
    solar_kw, load_kw, grid_import_kw, battery_soc, voltage_v, current_a, temp_c

Usage:
    python tinyml/generate_dataset.py
    python tinyml/generate_dataset.py --days 21 --interval-min 15 --seed 42 --preview 8
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

FEATURES = [
    "solar_kw",
    "load_kw",
    "grid_import_kw",
    "battery_soc",
    "voltage_v",
    "current_a",
    "temp_c",
]
CLASSES = ["normal", "peak_surge", "battery_critical", "sensor_fault"]

# Class priors for balanced-but-realistic generation.
CLASS_PROBS = {
    "normal": 0.52,
    "peak_surge": 0.20,
    "battery_critical": 0.15,
    "sensor_fault": 0.13,
}

# Thresholds used to create / describe the classes (also referenced in README).
BATTERY_CRITICAL_SOC = 20.0
PEAK_SURGE_LOAD_KW = 6.5
VOLTAGE_FAULT_RANGE = (180.0, 250.0)  # outside this range is a sensor fault
TEMP_FAULT_RANGE = (80.0, 5.0)  # above 80 C or below 5 C is a sensor fault
CURRENT_MISMATCH_RATIO = 0.45  # relative error vs P/V expected current


def _diurnal_solar_factor(hour: float) -> float:
    """Solar availability in [0, 1] for a 6am-6pm clear-sky curve."""
    if hour <= 6.0 or hour >= 18.0:
        return 0.0
    return float(np.sin(np.pi * (hour - 6.0) / 12.0))


def _base_load_kw(hour: float, rng: np.random.Generator, zone_index: int) -> float:
    """Base diurnal demand with small morning/evening peaks."""
    base = 2.1 + 0.35 * zone_index + rng.normal(0.0, 0.18)
    morning = 0.9 * np.exp(-0.5 * ((hour - 8.5) / 1.8) ** 2)
    evening = 1.35 * np.exp(-0.5 * ((hour - 19.5) / 2.2) ** 2)
    afternoon = 0.55 * np.exp(-0.5 * ((hour - 14.0) / 3.0) ** 2)
    return float(max(0.8, base + morning + evening + afternoon + rng.normal(0.0, 0.12)))


def _sample_zone_times(days: int, interval_min: int) -> list[tuple[str, int, float]]:
    slots_per_day = (24 * 60) // interval_min
    start_ts = 1_767_225_600  # 2026-01-01 00:00:00 UTC
    result: list[tuple[str, int, float]] = []
    for zone_index in range(3):
        zone = f"zone{zone_index + 1}"
        for day in range(days):
            for slot in range(slots_per_day):
                hour = (slot * interval_min) / 60.0
                ts = start_ts + day * 86_400 + slot * interval_min * 60
                result.append((zone, ts, hour))
    return result


def _make_normal(hour: float, rng: np.random.Generator, capacity: float) -> dict[str, float]:
    solar = capacity * _diurnal_solar_factor(hour) * rng.uniform(0.70, 1.00)
    load = np.clip(_base_load_kw(hour, rng, rng.integers(0, 3)), 1.2, 6.2)
    soc = rng.uniform(32.0, 95.0)
    voltage = rng.uniform(228.0, 236.0) - rng.uniform(0.0, 1.2)
    temp = rng.uniform(26.0, 43.0)
    return _finish(solar, load, soc, voltage, temp, rng)


def _make_peak_surge(hour: float, rng: np.random.Generator, capacity: float) -> dict[str, float]:
    solar = capacity * _diurnal_solar_factor(hour) * rng.uniform(0.35, 0.9)
    # High demand episode: HVAC/EV clusters kicking on together.
    load = rng.uniform(PEAK_SURGE_LOAD_KW + 0.3, 11.5)
    soc = rng.uniform(21.0, 78.0)  # above battery-critical threshold
    voltage = rng.uniform(222.0, 230.5)  # voltage sag under heavy load
    temp = rng.uniform(38.0, 56.0)
    return _finish(solar, load, soc, voltage, temp, rng)


def _make_battery_critical(hour: float, rng: np.random.Generator, capacity: float) -> dict[str, float]:
    solar = capacity * _diurnal_solar_factor(hour) * rng.uniform(0.15, 0.55)
    load = np.clip(_base_load_kw(hour, rng, 0), 1.2, 5.4)
    soc = rng.uniform(4.0, BATTERY_CRITICAL_SOC - 0.5)
    voltage = rng.uniform(219.0, 228.0)
    temp = rng.uniform(29.0, 45.0)
    return _finish(solar, load, soc, voltage, temp, rng)


def _finish(
    solar: float,
    load: float,
    soc: float,
    voltage: float,
    temp: float,
    rng: np.random.Generator,
) -> dict[str, float]:
    grid_import = load - solar + rng.normal(0.0, 0.12)
    current = (load * 1000.0) / voltage * rng.uniform(0.97, 1.03)
    return {
        "solar_kw": float(solar),
        "load_kw": float(load),
        "grid_import_kw": float(grid_import),
        "battery_soc": float(soc),
        "voltage_v": float(voltage),
        "current_a": float(current),
        "temp_c": float(temp),
    }


def _make_sensor_fault(
    hour: float, rng: np.random.Generator, capacity: float
) -> dict[str, float]:
    # Start from a plausible operating point, then corrupt 1-3 channels.
    base = _make_peak_surge(hour, rng, capacity) if rng.random() < 0.35 else _make_normal(hour, rng, capacity)
    fault_type = rng.choice(["voltage", "temp", "negative", "current", "stuck"], p=[0.20, 0.20, 0.18, 0.24, 0.18])

    if fault_type == "voltage":
        base["voltage_v"] = float(rng.choice([rng.uniform(0.0, 165.0), rng.uniform(252.0, 300.0)]))
        # Current stays roughly plausible but P/V mismatch is now large.
        base["current_a"] = base["current_a"] * rng.uniform(0.2, 0.6)
    elif fault_type == "temp":
        base["temp_c"] = float(rng.choice([rng.uniform(-35.0, 2.0), rng.uniform(88.0, 145.0)]))
    elif fault_type == "negative":
        if rng.random() < 0.5:
            base["solar_kw"] = float(-rng.uniform(0.5, 7.0))
        else:
            base["load_kw"] = float(-rng.uniform(0.5, 5.0))
        base["grid_import_kw"] = base["load_kw"] - base["solar_kw"]
        base["current_a"] = max(base["current_a"], 0.0)
    elif fault_type == "current":
        expected = max(base["load_kw"], 0.1) * 1000.0 / max(base["voltage_v"], 1.0)
        mode = rng.choice(["spike", "dropped"])
        if mode == "spike":
            base["current_a"] = expected * rng.uniform(2.6, 6.5)
        else:
            base["current_a"] = expected * rng.uniform(0.0, 0.25)
    else:  # stuck / frozen value inconsistent with load
        base["load_kw"] = float(rng.uniform(6.8, 10.5))
        base["current_a"] = float(rng.uniform(0.0, 1.5))
        base["grid_import_kw"] = base["load_kw"] - base["solar_kw"]

    # Occasionally stack a second independent fault for robustness.
    if rng.random() < 0.25:
        base["temp_c"] = float(rng.uniform(90.0, 150.0))
    if rng.random() < 0.20 and base["voltage_v"] > 150.0:
        base["voltage_v"] = float(rng.uniform(260.0, 295.0))

    # Guarantee the physical-validity supervisor would flag this row.
    _ensure_fault_signature(base, rng)
    return base


def _ensure_fault_signature(row: dict[str, float], rng: np.random.Generator) -> None:
    voltage_bad = not (VOLTAGE_FAULT_RANGE[0] <= row["voltage_v"] <= VOLTAGE_FAULT_RANGE[1])
    temp_bad = row["temp_c"] > TEMP_FAULT_RANGE[0] or row["temp_c"] < TEMP_FAULT_RANGE[1]
    negative_bad = row["solar_kw"] < 0 or row["load_kw"] < 0
    expected_current = max(row["load_kw"], 0.1) * 1000.0 / max(row["voltage_v"], 1.0)
    current_bad = abs(row["current_a"] - expected_current) / expected_current > CURRENT_MISMATCH_RATIO
    if not (voltage_bad or temp_bad or negative_bad or current_bad):
        row["temp_c"] = float(rng.uniform(95.0, 140.0))


def generate_dataset(
    days: int = 21,
    interval_min: int = 15,
    seed: int = 42,
) -> pd.DataFrame:
    if days < 1:
        raise ValueError("days must be >= 1")
    if interval_min < 1 or (24 * 60) % interval_min != 0:
        raise ValueError("interval-min must be a divisor of 1440 (e.g. 5, 15, 30)")

    rng = np.random.default_rng(seed)
    zones = _sample_zone_times(days, interval_min)
    capacities = {"zone1": 7.5, "zone2": 9.0, "zone3": 6.5}

    rows: list[dict[str, float | int | str]] = []
    sample_id = 0
    class_names = list(CLASS_PROBS.keys())
    probs = np.array([CLASS_PROBS[c] for c in class_names], dtype=float)
    probs = probs / probs.sum()

    for zone, ts, hour in zones:
        label = str(rng.choice(class_names, p=probs))
        cap = capacities[zone]
        if label == "normal":
            feat = _make_normal(hour, rng, cap)
        elif label == "peak_surge":
            feat = _make_peak_surge(hour, rng, cap)
        elif label == "battery_critical":
            feat = _make_battery_critical(hour, rng, cap)
        else:
            feat = _make_sensor_fault(hour, rng, cap)
            label = "sensor_fault"

        row: dict[str, float | int | str] = {
            "sample_id": sample_id,
            "ts": ts,
            "zone": zone,
        }
        row.update({k: round(v, 2) for k, v in feat.items()})
        row["label"] = label
        rows.append(row)
        sample_id += 1

    df = pd.DataFrame(rows)
    df = df.sample(frac=1.0, random_state=seed).reset_index(drop=True)
    df["sample_id"] = np.arange(len(df))
    return df[["sample_id", "ts", "zone", *FEATURES, "label"]]


def summarize(df: pd.DataFrame, seed: int, days: int, interval_min: int) -> dict:
    class_counts = {c: int((df["label"] == c).sum()) for c in CLASSES}
    feature_stats = {}
    for feature in FEATURES:
        series = df[feature]
        feature_stats[feature] = {
            "mean": round(float(series.mean()), 3),
            "std": round(float(series.std(ddof=0)), 3),
            "min": round(float(series.min()), 3),
            "max": round(float(series.max()), 3),
        }
    return {
        "seed": seed,
        "days": days,
        "interval_min": interval_min,
        "zones": sorted(df["zone"].unique().tolist()),
        "total_samples": int(len(df)),
        "features": FEATURES,
        "classes": CLASSES,
        "class_counts": class_counts,
        "feature_stats": feature_stats,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate labelled SmartGrid-Twin TinyML dataset")
    parser.add_argument("--days", type=int, default=21, help="days of simulated telemetry (default: 21)")
    parser.add_argument("--interval-min", type=int, default=15, help="sample interval in minutes (default: 15)")
    parser.add_argument("--seed", type=int, default=42, help="random seed (default: 42)")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).resolve().parent / "data" / "microgrid_telemetry.csv",
        help="output CSV path",
    )
    parser.add_argument("--preview", type=int, default=5, help="rows of preview to print (default: 5)")
    args = parser.parse_args()

    df = generate_dataset(days=args.days, interval_min=args.interval_min, seed=args.seed)
    summary = summarize(df, args.seed, args.days, args.interval_min)

    out_path = args.out.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out_path, index=False)
    summary_path = out_path.with_name("dataset_summary.json")
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(f"Saved dataset : {out_path}")
    print(f"Saved summary : {summary_path}")
    print(f"Rows          : {summary['total_samples']}  ({args.days} days x 3 zones x {1440 // args.interval_min} samples/day)")
    print("\nClass balance:")
    for name in CLASSES:
        count = summary["class_counts"][name]
        pct = 100.0 * count / summary["total_samples"]
        print(f"  {name:<18} {count:>5}  ({pct:5.1f}%)")
    print("\nFeature ranges:")
    for feature in FEATURES:
        s = summary["feature_stats"][feature]
        print(f"  {feature:<16} mean={s['mean']:>8.2f}  min={s['min']:>8.2f}  max={s['max']:>8.2f}")
    if args.preview > 0:
        print(f"\nPreview (first {args.preview} rows):")
        print(df.head(args.preview).to_string(index=False))


if __name__ == "__main__":
    main()
