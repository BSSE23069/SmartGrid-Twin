#!/usr/bin/env python3
"""Role 2 benchmark: CoAP vs MQTT QoS latency, PDR, throughput & overhead.

Deterministic, hardware-free network simulation matching the Role 2 gateway
(``gateway/``) and frozen interface contract (``docs/INTERFACE_CONTRACT.md``).
Canonical telemetry is generated with ``gateway/zone_simulator.py`` and encoded
with ``gateway/schema.py`` (JSON and CBOR), then sent through a lossy link model
with optional retransmissions:

  * ``CoAP-NON`` / ``MQTT-QoS0``: fire-and-forget (no retries)
  * ``CoAP-CON`` : confirmable UDP with Exponential backoff (RFC 7252)
  * ``MQTT-QoS1``: PUBACK with retry
  * ``MQTT-QoS2``: 4-way PUBREC / PUBREL / PUBCOMP with retry

Results show PDR, p50/p95/p99 latency, throughput and wire-byte overhead under
0%, 5%, 15% and 25% simulated packet loss.

Outputs:
  benchmarks/network_protocol_results.csv
  benchmarks/network_protocol_summary.json
  benchmarks/plots/network_qos_pdr.png
  benchmarks/plots/network_qos_latency.png
  benchmarks/plots/network_coap_vs_mqtt_throughput.png
  benchmarks/plots/network_wire_overhead.png

Usage:
  python benchmarks/network_protocol_bench.py
  python benchmarks/network_protocol_bench.py --packets 600 --loss 0,0.05,0.15,0.25
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import statistics
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "gateway"))

from schema import encode_payload  # noqa: E402
from zone_simulator import ZoneSimulator  # noqa: E402

OUT_DIR = ROOT / "benchmarks"
PLOT_DIR = OUT_DIR / "plots"
TOPIC = "microgrid/zone1/telemetry"

# Protocol / QoS characteristics (simulated one-way RTT halves).
PROTOCOLS: dict[str, dict[str, float | int | bool]] = {
    "CoAP-NON": {"rtt_ms": 6.0, "base_ms": 1.5, "reliable": False, "backoff_ms": 0.0, "rounds": 1},
    "CoAP-CON": {"rtt_ms": 6.0, "base_ms": 1.5, "reliable": True, "backoff_ms": 12.0, "rounds": 1},
    "MQTT-QoS0": {"rtt_ms": 11.0, "base_ms": 3.0, "reliable": False, "backoff_ms": 0.0, "rounds": 1},
    "MQTT-QoS1": {"rtt_ms": 11.0, "base_ms": 3.0, "reliable": True, "backoff_ms": 20.0, "rounds": 1},
    "MQTT-QoS2": {"rtt_ms": 11.0, "base_ms": 3.0, "reliable": True, "backoff_ms": 20.0, "rounds": 2},
}
MAX_RETRIES = 3
DEFAULT_LOSSES = (0.0, 0.05, 0.15, 0.25)
PROTOCOL_SEED_OFFSETS = {name: i * 101 for i, name in enumerate(PROTOCOLS)}


def protocol_overhead_bytes(protocol: str, payload_bytes: int) -> int:
    """Header bytes added on the wire (excluding the application payload)."""
    fixed_mqtt = 2 if payload_bytes < 128 else 3
    topic_bytes = len(TOPIC.encode("utf-8"))
    if protocol.startswith("CoAP"):
        return 8 + 4 + 12  # UDP + CoAP base header + token/Uri-Path/Content-Format
    packet_id = 2 if protocol in ("MQTT-QoS1", "MQTT-QoS2") else 0
    return 5 + fixed_mqtt + topic_bytes + packet_id  # TLS record + MQTT headers


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = (len(ordered) - 1) * q
    low = math.floor(index)
    high = math.ceil(index)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (index - low)


def simulate_packet(
    protocol: str,
    payload_bytes: int,
    loss: float,
    rng: random.Random,
) -> tuple[bool, float, int, int]:
    """Return ``(delivered, latency_ms, retransmissions, wire_bytes)``."""
    cfg = PROTOCOLS[protocol]
    rtt = float(cfg["rtt_ms"])
    base = float(cfg["base_ms"])
    reliable = bool(cfg["reliable"])
    backoff = float(cfg["backoff_ms"])
    rounds = int(cfg["rounds"])
    attempts_allowed = (MAX_RETRIES + 1) if reliable else 1

    elapsed = 0.0
    retransmissions = 0
    first_attempt = True

    for _round in range(rounds):
        round_ok = False
        for attempt in range(attempts_allowed):
            if not first_attempt:
                elapsed += backoff * (2 ** min(attempt, 3))
                retransmissions += 1
            first_attempt = False
            # Data leg: payload must arrive AND (for reliable protocols) the ACK must arrive.
            data_ok = rng.random() >= loss
            ack_ok = (not reliable) or (rng.random() >= loss)
            elapsed += base + rtt + rng.uniform(-0.25, 0.45)
            if data_ok and ack_ok:
                round_ok = True
                break
        if not round_ok:
            return False, elapsed, retransmissions, protocol_overhead_bytes(protocol, payload_bytes)

    return True, elapsed, retransmissions, protocol_overhead_bytes(protocol, payload_bytes)


def generate_samples(count: int, seed: int) -> dict[str, list[bytes]]:
    """Create deterministic canonical payloads in JSON and CBOR."""
    sim = ZoneSimulator(seed=seed, ticks_per_day=240)
    frames: dict[str, list[bytes]] = {"json": [], "cbor": []}
    for _ in range(count):
        sim.tick_all()  # advance physics deterministically across zones
        sample = sim.sample("zone1")
        for fmt in ("json", "cbor"):
            tagged = dict(sample)
            tagged["payload_fmt"] = fmt
            frames[fmt].append(encode_payload(tagged, fmt))
    return frames


def run_benchmark(
    packets: int,
    losses: tuple[float, ...],
    seed: int,
) -> tuple[list[dict[str, float | str | int]], dict[str, object]]:
    frames = generate_samples(packets, seed)
    rows: list[dict[str, float | str | int]] = []

    for loss in losses:
        for protocol in PROTOCOLS:
            rng = random.Random(seed + int(loss * 1000) + PROTOCOL_SEED_OFFSETS[protocol])
            latencies: list[float] = []
            wire_bytes: list[int] = []
            delivered = 0
            total_retrans = 0
            elapsed_ms = 0.0

            for i in range(packets):
                # Alternate JSON/CBOR in equal halves for realistic mixed traffic.
                fmt = "json" if i % 2 == 0 else "cbor"
                payload = frames[fmt][i]
                ok, latency_ms, retrans, overhead = simulate_packet(
                    protocol, len(payload), loss, rng
                )
                elapsed_ms += latency_ms
                total_retrans += retrans
                if ok:
                    delivered += 1
                    latencies.append(latency_ms)
                    wire_bytes.append(len(payload) + overhead)

            elapsed_s = max(elapsed_ms / 1000.0, 1e-6)
            delivered_payload_bytes = sum(
                len(frames["json" if i % 2 == 0 else "cbor"][i]) for i in range(packets)
            ) * (delivered / packets)
            rows.append(
                {
                    "protocol": protocol,
                    "payload_format": "json+cbor (50/50)",
                    "packet_loss_pct": round(loss * 100, 1),
                    "packets_sent": packets,
                    "packets_delivered": delivered,
                    "pdr_pct": round(100.0 * delivered / packets, 2),
                    "retransmissions": total_retrans,
                    "latency_p50_ms": round(percentile(latencies, 0.50), 2),
                    "latency_p95_ms": round(percentile(latencies, 0.95), 2),
                    "latency_p99_ms": round(percentile(latencies, 0.99), 2),
                    "latency_mean_ms": round(statistics.fmean(latencies) if latencies else 0.0, 2),
                    "throughput_pps": round(delivered / elapsed_s, 1),
                    "throughput_kbps": round(delivered_payload_bytes * 8 / elapsed_s / 1000.0, 2),
                    "mean_wire_bytes": round(statistics.fmean(wire_bytes) if wire_bytes else 0.0, 1),
                }
            )

    summary = {
        "packets_per_scenario": packets,
        "packet_loss_levels": list(losses),
        "seed": seed,
        "max_retries": MAX_RETRIES,
        "json_payload_bytes": round(statistics.fmean(len(b) for b in frames["json"]), 1),
        "cbor_payload_bytes": round(statistics.fmean(len(b) for b in frames["cbor"]), 1),
        "scenarios": rows,
    }
    return rows, summary


def save_csv(rows: list[dict[str, float | str | int]], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def plot_results(rows: list[dict[str, float | str | int]], summary: dict[str, object]) -> list[Path]:
    PLOT_DIR.mkdir(parents=True, exist_ok=True)
    protocols = list(PROTOCOLS)
    losses = [float(x) for x in summary["packet_loss_levels"]]  # type: ignore[arg-type]
    colors = {
        "CoAP-NON": "#e76f51",
        "CoAP-CON": "#f4a261",
        "MQTT-QoS0": "#2a9d8f",
        "MQTT-QoS1": "#264653",
        "MQTT-QoS2": "#457b9d",
    }
    paths: list[Path] = []

    def _series(metric: str, protocol: str) -> list[float]:
        lookup = {(r["protocol"], r["packet_loss_pct"]): r for r in rows}
        return [float(lookup[(protocol, round(loss * 100, 1))][metric]) for loss in losses]

    x_labels = [f"{int(loss * 100)}%" for loss in losses]
    for metric, filename, ylabel, title in (
        ("pdr_pct", "network_qos_pdr.png", "Packet Delivery Ratio (%)", "PDR vs Simulated Packet Loss"),
        ("latency_p95_ms", "network_qos_latency.png", "p95 Latency (ms)", "p95 Delivery Latency vs Packet Loss"),
        ("throughput_pps", "network_coap_vs_mqtt_throughput.png", "Throughput (packets/s)", "CoAP vs MQTT Throughput vs Packet Loss"),
    ):
        fig, ax = plt.subplots(figsize=(8.2, 4.6))
        for protocol in protocols:
            ax.plot(
                x_labels,
                _series(metric, protocol),
                marker="o",
                linewidth=2,
                label=protocol,
                color=colors[protocol],
            )
        ax.set_title(f"SmartGrid-Twin Role 2 -- {title}")
        ax.set_xlabel("Simulated packet loss")
        ax.set_ylabel(ylabel)
        ax.grid(alpha=0.3, linestyle="--")
        ax.legend(ncol=2)
        fig.tight_layout()
        path = PLOT_DIR / filename
        fig.savefig(path, dpi=150)
        plt.close(fig)
        paths.append(path)

    # Wire-byte overhead breakdown for JSON vs CBOR across transports.
    fig, ax = plt.subplots(figsize=(8.2, 4.6))
    json_bytes = float(summary["json_payload_bytes"])  # type: ignore[arg-type]
    cbor_bytes = float(summary["cbor_payload_bytes"])  # type: ignore[arg-type]
    clean = [p for p in protocols]
    x = range(len(clean))
    json_wire = [json_bytes + protocol_overhead_bytes(p, int(json_bytes)) for p in clean]
    cbor_wire = [cbor_bytes + protocol_overhead_bytes(p, int(cbor_bytes)) for p in clean]
    ax.bar([i - 0.2 for i in x], json_wire, width=0.38, label="JSON payload", color="#264653")
    ax.bar([i + 0.2 for i in x], cbor_wire, width=0.38, label="CBOR payload", color="#2a9d8f")
    ax.set_xticks(list(x))
    ax.set_xticklabels(clean)
    ax.set_title("SmartGrid-Twin Role 2 -- Mean Wire Bytes per Telemetry Frame")
    ax.set_ylabel("Bytes (payload + protocol headers)")
    ax.grid(axis="y", alpha=0.3, linestyle="--")
    ax.legend()
    fig.tight_layout()
    path = PLOT_DIR / "network_wire_overhead.png"
    fig.savefig(path, dpi=150)
    plt.close(fig)
    paths.append(path)
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description="Role 2 CoAP/MQTT protocol benchmark")
    parser.add_argument("--packets", type=int, default=400, help="packets per scenario")
    parser.add_argument("--loss", default="0,0.05,0.15,0.25", help="comma-separated loss fractions")
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()

    losses = tuple(float(x) for x in args.loss.split(",") if x.strip())
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rows, summary = run_benchmark(args.packets, losses, args.seed)
    csv_path = OUT_DIR / "network_protocol_results.csv"
    json_path = OUT_DIR / "network_protocol_summary.json"
    save_csv(rows, csv_path)
    json_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    plots = plot_results(rows, summary)

    print(f"Wrote {csv_path} ({len(rows)} scenarios)")
    print(f"Wrote {json_path}")
    for plot in plots:
        print(f"Wrote {plot}")
    print(
        f"Canonical payload: JSON={summary['json_payload_bytes']} B, "
        f"CBOR={summary['cbor_payload_bytes']} B"
    )
    for row in rows:
        if row["packet_loss_pct"] in (0.0, 25.0):
            print(
                f"  loss={row['packet_loss_pct']:>4}% {row['protocol']:<10} "
                f"PDR={row['pdr_pct']:>6}% p95={row['latency_p95_ms']:>7}ms "
                f"throughput={row['throughput_pps']:>6}pps"
            )


if __name__ == "__main__":
    main()
