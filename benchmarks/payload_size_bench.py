#!/usr/bin/env python3
"""Role 1 benchmark: JSON vs CBOR telemetry size and FSM reaction latency.

Generates deterministic microgrid telemetry samples matching
docs/INTERFACE_CONTRACT.md, encodes each as compact JSON and CBOR (the same
schema/encoding as firmware/src/codec.cpp), and reports:

  * payload bytes (mean/min/max) and CBOR savings
  * estimated airtime and TX energy savings at a configurable bitrate
  * FSM reaction latency (microseconds per update) and transition tick counts

Outputs:
  benchmarks/payload_size_results.csv
  benchmarks/payload_size_summary.json
  benchmarks/payload_size_benchmark.png

Usage:
  python benchmarks/payload_size_bench.py
  python benchmarks/payload_size_bench.py --samples 1000 --bitrate-bps 250000
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import statistics
import struct
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "benchmarks"

ZONES = ("zone1", "zone2", "zone3")
FSM_STATES = ("NORMAL", "WARNING", "SHEDDING", "CRITICAL_ISOLATION", "RECOVERY")
DEFAULT_BITRATE_BPS = 250_000.0  # conservative constrained-link assumption
DEFAULT_TX_POWER_MW = 100.0      # ESP32 Wi-Fi TX power assumption


# ---------------------------------------------------------------------------
# CBOR encoder matching firmware/src/codec.cpp (deterministic key order)
# ---------------------------------------------------------------------------
def _cbor_head(major: int, value: int) -> bytes:
    prefix = major << 5
    if value < 24:
        return bytes([prefix | value])
    if value <= 0xFF:
        return bytes([prefix | 24, value])
    if value <= 0xFFFF:
        return bytes([prefix | 25]) + value.to_bytes(2, "big")
    if value <= 0xFFFFFFFF:
        return bytes([prefix | 26]) + value.to_bytes(4, "big")
    return bytes([prefix | 27]) + value.to_bytes(8, "big")


def _cbor_text(text: str) -> bytes:
    raw = text.encode("utf-8")
    return _cbor_head(3, len(raw)) + raw


def _cbor_float(value: float) -> bytes:
    return b"\xfa" + struct.pack(">f", value)


def _cbor_bool(value: bool) -> bytes:
    return b"\xf5" if value else b"\xf4"


def encode_cbor(payload: dict) -> bytes:
    out = bytearray()
    out += _cbor_head(5, 15)
    out += _cbor_text("device_id") + _cbor_text(payload["device_id"])
    out += _cbor_text("zone") + _cbor_text(payload["zone"])
    out += _cbor_text("seq") + _cbor_head(0, int(payload["seq"]))
    out += _cbor_text("ts") + _cbor_head(0, int(payload["ts"]))
    out += _cbor_text("solar_kw") + _cbor_float(payload["solar_kw"])
    out += _cbor_text("load_kw") + _cbor_float(payload["load_kw"])
    out += _cbor_text("grid_import_kw") + _cbor_float(payload["grid_import_kw"])
    out += _cbor_text("battery_soc") + _cbor_float(payload["battery_soc"])
    out += _cbor_text("voltage_v") + _cbor_float(payload["voltage_v"])
    out += _cbor_text("current_a") + _cbor_float(payload["current_a"])
    out += _cbor_text("temp_c") + _cbor_float(payload["temp_c"])
    out += _cbor_text("fsm_state") + _cbor_text(payload["fsm_state"])
    out += _cbor_text("breakers") + _cbor_head(5, 3)
    out += _cbor_text("critical") + _cbor_bool(payload["breakers"]["critical"])
    out += _cbor_text("hvac") + _cbor_bool(payload["breakers"]["hvac"])
    out += _cbor_text("ev_charger") + _cbor_bool(payload["breakers"]["ev_charger"])
    out += _cbor_text("tinyml_risk") + _cbor_float(payload["tinyml_risk"])
    out += _cbor_text("payload_fmt") + _cbor_text("cbor")
    return bytes(out)


def encode_json(payload: dict) -> bytes:
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


# ---------------------------------------------------------------------------
# Sample telemetry generator
# ---------------------------------------------------------------------------
def make_samples(count: int, seed: int) -> list[dict]:
    rng = random.Random(seed)
    samples = []
    for i in range(count):
        zone = ZONES[i % len(ZONES)]
        solar = round(rng.uniform(0.0, 7.5), 2)
        load = round(rng.uniform(1.5, 11.5), 2)
        grid_import = round(max(0.0, load - solar), 2)
        voltage = round(rng.uniform(220.0, 240.0), 1)
        current = round((load * 1000.0) / voltage, 2)
        temp = round(rng.uniform(22.0, 78.0), 1)
        soc = round(rng.uniform(5.0, 95.0), 1)
        risk = round(rng.uniform(0.0, 1.0), 2)
        state = FSM_STATES[i % len(FSM_STATES)]
        breakers = {
            "critical": True,
            "hvac": state in ("NORMAL", "WARNING", "SHEDDING", "RECOVERY"),
            "ev_charger": state in ("NORMAL", "WARNING"),
        }
        samples.append(
            {
                "device_id": "esp32-node01",
                "zone": zone,
                "seq": 1000 + i,
                "ts": 1766450000 + i,
                "solar_kw": solar,
                "load_kw": load,
                "grid_import_kw": grid_import,
                "battery_soc": soc,
                "voltage_v": voltage,
                "current_a": current,
                "temp_c": temp,
                "fsm_state": state,
                "breakers": breakers,
                "tinyml_risk": risk,
                "payload_fmt": "json",
            }
        )
    return samples


# ---------------------------------------------------------------------------
# Python mirror of firmware/src/fsm.cpp for reaction-latency measurement
# ---------------------------------------------------------------------------
class FsmMirror:
    def __init__(self) -> None:
        self.state = "NORMAL"

    @staticmethod
    def _fault(r: dict) -> bool:
        if not r.get("valid", True):
            return True
        for key in (
            "solar_kw",
            "load_kw",
            "grid_import_kw",
            "battery_soc",
            "voltage_v",
            "current_a",
            "temp_c",
            "tinyml_risk",
        ):
            value = r.get(key, 0.0)
            if not math.isfinite(value):
                return True
        if r["solar_kw"] < 0 or r["load_kw"] < 0:
            return True
        if not 0 <= r["battery_soc"] <= 100:
            return True
        if not 180 <= r["voltage_v"] <= 250:
            return True
        if not -40 <= r["temp_c"] <= 125:
            return True
        if not 0 <= r["tinyml_risk"] <= 1:
            return True
        return False

    @staticmethod
    def _any_warning(r: dict) -> bool:
        return (
            r["battery_soc"] < 40
            or r["load_kw"] > 8
            or r["grid_import_kw"] > 4
            or r["temp_c"] > 45
            or r["tinyml_risk"] > 0.60
        )

    @staticmethod
    def _all_normal(r: dict) -> bool:
        return (
            r["battery_soc"] >= 45
            and r["load_kw"] <= 7.5
            and r["grid_import_kw"] <= 3.5
            and r["temp_c"] <= 42
            and r["tinyml_risk"] <= 0.50
        )

    @staticmethod
    def _any_shed(r: dict) -> bool:
        return (
            r["battery_soc"] < 25
            or r["load_kw"] > 9
            or r["grid_import_kw"] > 5
            or r["temp_c"] > 60
            or r["tinyml_risk"] > 0.80
        )

    @staticmethod
    def _all_unshed(r: dict) -> bool:
        return (
            r["battery_soc"] >= 30
            and r["load_kw"] <= 8.5
            and r["grid_import_kw"] <= 4.5
            and r["temp_c"] <= 55
            and r["tinyml_risk"] <= 0.70
        )

    @staticmethod
    def _any_critical(r: dict) -> bool:
        return (
            r["battery_soc"] < 10
            or r["load_kw"] > 11
            or r["grid_import_kw"] > 7
            or r["temp_c"] > 75
            or r["tinyml_risk"] > 0.95
        )

    @staticmethod
    def _all_recover(r: dict) -> bool:
        return (
            r["battery_soc"] >= 15
            and r["load_kw"] <= 9.5
            and r["grid_import_kw"] <= 5.5
            and r["temp_c"] <= 65
            and r["tinyml_risk"] <= 0.85
        )

    @staticmethod
    def _all_recovered(r: dict) -> bool:
        return (
            r["battery_soc"] >= 30
            and r["load_kw"] <= 8
            and r["grid_import_kw"] <= 4
            and r["temp_c"] <= 50
            and r["tinyml_risk"] <= 0.60
        )

    def update(self, r: dict) -> str:
        if self._fault(r):
            self.state = "CRITICAL_ISOLATION"
            return self.state
        if self.state == "NORMAL":
            if self._any_critical(r):
                self.state = "CRITICAL_ISOLATION"
            elif self._any_shed(r):
                self.state = "SHEDDING"
            elif self._any_warning(r):
                self.state = "WARNING"
        elif self.state == "WARNING":
            if self._any_critical(r):
                self.state = "CRITICAL_ISOLATION"
            elif self._any_shed(r):
                self.state = "SHEDDING"
            elif self._all_normal(r):
                self.state = "NORMAL"
        elif self.state == "SHEDDING":
            if self._any_critical(r):
                self.state = "CRITICAL_ISOLATION"
            elif self._all_unshed(r):
                self.state = "WARNING"
        elif self.state == "CRITICAL_ISOLATION":
            if self._all_recover(r):
                self.state = "RECOVERY"
        elif self.state == "RECOVERY":
            if self._any_critical(r):
                self.state = "CRITICAL_ISOLATION"
            elif self._any_shed(r):
                self.state = "SHEDDING"
            elif self._all_recovered(r):
                self.state = "NORMAL"
        return self.state


def base_reading() -> dict:
    return {
        "solar_kw": 5.0,
        "load_kw": 5.0,
        "grid_import_kw": 0.0,
        "battery_soc": 60.0,
        "voltage_v": 230.0,
        "current_a": 21.7,
        "temp_c": 30.0,
        "tinyml_risk": 0.1,
        "valid": True,
    }


def measure_fsm_latency(iterations: int) -> dict:
    fsm = FsmMirror()
    reading = base_reading()
    latencies_ns = []
    for _ in range(iterations):
        start = time.perf_counter_ns()
        fsm.update(reading)
        latencies_ns.append(time.perf_counter_ns() - start)
    latencies_ns.sort()
    p95 = latencies_ns[int(0.95 * (len(latencies_ns) - 1))]
    return {
        "iterations": iterations,
        "mean_us": statistics.mean(latencies_ns) / 1000.0,
        "p95_us": p95 / 1000.0,
        "max_us": max(latencies_ns) / 1000.0,
    }


def measure_transitions() -> list[dict]:
    scenarios = []

    def run(name: str, steps: list[dict], expected: str) -> None:
        fsm = FsmMirror()
        ticks = 0
        for reading in steps:
            ticks += 1
            state = fsm.update(reading)
            if state == expected:
                break
        scenarios.append(
            {"scenario": name, "expected_state": expected, "ticks": ticks, "reached": state == expected}
        )

    normal = base_reading()
    warning = base_reading()
    warning["battery_soc"] = 35.0
    shed = base_reading()
    shed["battery_soc"] = 20.0
    critical = base_reading()
    critical["battery_soc"] = 5.0
    fault = base_reading()
    fault["temp_c"] = float("nan")
    recovery = base_reading()
    recovery["battery_soc"] = 20.0
    recovered = base_reading()
    recovered["battery_soc"] = 40.0

    run("normal", [normal], "NORMAL")
    run("warning", [warning], "WARNING")
    run("shedding", [shed], "SHEDDING")
    run("critical_isolation", [critical], "CRITICAL_ISOLATION")
    run("sensor_fault", [fault], "CRITICAL_ISOLATION")
    run("critical_to_recovery", [critical, recovery], "RECOVERY")
    run("recovery_to_normal", [critical, recovery, recovered], "NORMAL")
    return scenarios


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=500)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--bitrate-bps", type=float, default=DEFAULT_BITRATE_BPS)
    parser.add_argument("--tx-power-mw", type=float, default=DEFAULT_TX_POWER_MW)
    parser.add_argument("--fsm-iterations", type=int, default=10000)
    args = parser.parse_args()

    samples = make_samples(args.samples, args.seed)
    rows = []
    json_sizes = []
    cbor_sizes = []
    for sample in samples:
        json_bytes = len(encode_json(sample))
        cbor_bytes = len(encode_cbor(sample))
        json_sizes.append(json_bytes)
        cbor_sizes.append(cbor_bytes)
        savings = json_bytes - cbor_bytes
        rows.append(
            {
                "seq": sample["seq"],
                "zone": sample["zone"],
                "fsm_state": sample["fsm_state"],
                "json_bytes": json_bytes,
                "cbor_bytes": cbor_bytes,
                "savings_bytes": savings,
                "savings_pct": round(100.0 * savings / json_bytes, 2),
            }
        )

    mean_json = statistics.mean(json_sizes)
    mean_cbor = statistics.mean(cbor_sizes)
    mean_savings = mean_json - mean_cbor
    savings_pct = 100.0 * mean_savings / mean_json

    airtime_json_ms = (mean_json * 8.0 / args.bitrate_bps) * 1000.0
    airtime_cbor_ms = (mean_cbor * 8.0 / args.bitrate_bps) * 1000.0
    energy_json_uj = airtime_json_ms / 1000.0 * args.tx_power_mw * 1000.0
    energy_cbor_uj = airtime_cbor_ms / 1000.0 * args.tx_power_mw * 1000.0

    fsm_latency = measure_fsm_latency(args.fsm_iterations)
    transitions = measure_transitions()

    summary = {
        "samples": args.samples,
        "seed": args.seed,
        "bitrate_bps": args.bitrate_bps,
        "tx_power_mw": args.tx_power_mw,
        "json_bytes": {
            "mean": round(mean_json, 2),
            "min": min(json_sizes),
            "max": max(json_sizes),
        },
        "cbor_bytes": {
            "mean": round(mean_cbor, 2),
            "min": min(cbor_sizes),
            "max": max(cbor_sizes),
        },
        "savings": {
            "mean_bytes": round(mean_savings, 2),
            "percent": round(savings_pct, 2),
        },
        "airtime_ms": {
            "json_mean": round(airtime_json_ms, 4),
            "cbor_mean": round(airtime_cbor_ms, 4),
            "saved_percent": round(savings_pct, 2),
        },
        "energy_uj_per_message": {
            "json_mean": round(energy_json_uj, 2),
            "cbor_mean": round(energy_cbor_uj, 2),
            "saved_percent": round(savings_pct, 2),
        },
        "fsm_latency": {k: round(v, 3) if isinstance(v, float) else v for k, v in fsm_latency.items()},
        "fsm_transitions": transitions,
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = OUT_DIR / "payload_size_results.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    summary_path = OUT_DIR / "payload_size_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    print("SmartGrid-Twin Role 1 Benchmark — JSON vs CBOR & FSM latency")
    print(f"Samples: {args.samples} (seed {args.seed})")
    print()
    print(f"JSON bytes : mean {mean_json:.2f}  min {min(json_sizes)}  max {max(json_sizes)}")
    print(f"CBOR bytes : mean {mean_cbor:.2f}  min {min(cbor_sizes)}  max {max(cbor_sizes)}")
    print(f"Savings    : {mean_savings:.2f} bytes/message ({savings_pct:.2f}%)")
    print(
        f"Airtime @ {args.bitrate_bps:.0f} bps : "
        f"JSON {airtime_json_ms:.4f} ms vs CBOR {airtime_cbor_ms:.4f} ms"
    )
    print(
        f"TX energy @ {args.tx_power_mw:.0f} mW : "
        f"JSON {energy_json_uj:.2f} uJ vs CBOR {energy_cbor_uj:.2f} uJ"
    )
    print()
    print(
        f"FSM update latency ({args.fsm_iterations} iterations): "
        f"mean {fsm_latency['mean_us']:.3f} us, "
        f"p95 {fsm_latency['p95_us']:.3f} us, "
        f"max {fsm_latency['max_us']:.3f} us"
    )
    print("FSM transition ticks:")
    for item in transitions:
        status = "OK" if item["reached"] else "FAIL"
        print(f"  {item['scenario']:<22} -> {item['expected_state']:<20} {item['ticks']} tick(s) [{status}]")

    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, axes = plt.subplots(1, 2, figsize=(11, 4.5))
        axes[0].bar(["JSON", "CBOR"], [mean_json, mean_cbor], color=["#4c78a8", "#f58518"])
        axes[0].set_ylabel("Bytes per telemetry message")
        axes[0].set_title("Mean payload size")
        for idx, value in enumerate([mean_json, mean_cbor]):
            axes[0].text(idx, value + 2, f"{value:.1f} B", ha="center")
        axes[0].set_ylim(0, max(mean_json, mean_cbor) * 1.2)

        savings_values = [row["savings_pct"] for row in rows]
        axes[1].hist(savings_values, bins=20, color="#54a24b", edgecolor="white")
        axes[1].set_xlabel("CBOR savings (%)")
        axes[1].set_ylabel("Samples")
        axes[1].set_title(f"Savings distribution (mean {savings_pct:.1f}%)")
        fig.suptitle("SmartGrid-Twin — JSON vs CBOR telemetry payload benchmark")
        fig.tight_layout()
        plot_path = OUT_DIR / "payload_size_benchmark.png"
        fig.savefig(plot_path, dpi=150)
        plt.close(fig)
        print(f"\nSaved plot: {plot_path.relative_to(ROOT)}")
    except Exception as exc:  # pragma: no cover - optional plotting dependency
        print(f"\nPlot skipped: {exc}")

    print(f"Saved CSV: {csv_path.relative_to(ROOT)}")
    print(f"Saved summary: {summary_path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
