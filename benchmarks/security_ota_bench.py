#!/usr/bin/env python3
"""
SE461T SmartGrid-Twin (SP-02) — Security & Signed OTA Benchmark
Role 4 (Numan): Quantitative metrics for IEEE Report Section VIII-D.

Measures:
  1. Plain TCP connect latency vs. full TLS 1.3 mTLS handshake latency (localhost:8883)
  2. Signed A/B OTA verification timing across 4 scenarios:
       - Valid upgrade (Slot A -> Slot B commit)
       - 1-byte tampered binary (SHA-256 reject, Slot A kept)
       - Forged RSA signature (signature reject, Slot A kept)
       - Failed post-boot health check (automatic rollback B -> A)

Outputs:
  - benchmarks/security_ota_results.csv
  - benchmarks/security_ota_benchmark.png
"""

from __future__ import annotations

import csv
import os
import socket
import ssl
import statistics
import sys
import tempfile
import time
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from cryptography.hazmat.primitives import serialization

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "ota"))

from ota_verify import ABPartitionManager  # noqa: E402
from sign_ota import ensure_keypair, sign_firmware  # noqa: E402

CERT_DIR = Path(os.getenv("CERT_DIR", REPO_ROOT / "security" / "certs"))
BROKER_HOST = os.getenv("MQTT_HOST", "localhost")
BROKER_PORT = int(os.getenv("MQTT_PORT", "8883"))


def bench_tcp_vs_mtls(iterations: int = 30) -> tuple[list[float], list[float]]:
    tcp_ms: list[float] = []
    mtls_ms: list[float] = []

    ca_file = str(CERT_DIR / "ca.crt")
    cert_file = str(CERT_DIR / "edge-gateway.crt")
    key_file = str(CERT_DIR / "edge-gateway.key")

    for _ in range(iterations):
        # Plain TCP connect
        t0 = time.perf_counter()
        with socket.create_connection((BROKER_HOST, BROKER_PORT), timeout=5.0):
            tcp_ms.append((time.perf_counter() - t0) * 1000.0)

        # Full mTLS handshake
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_verify_locations(cafile=ca_file)
        ctx.load_cert_chain(certfile=cert_file, keyfile=key_file)
        t0 = time.perf_counter()
        with socket.create_connection((BROKER_HOST, BROKER_PORT), timeout=5.0) as sock:
            with ctx.wrap_socket(sock, server_hostname=BROKER_HOST):
                mtls_ms.append((time.perf_counter() - t0) * 1000.0)

    return tcp_ms, mtls_ms


def bench_ota(iterations: int = 50) -> dict[str, list[float]]:
    timings: dict[str, list[float]] = {
        "valid_commit": [],
        "tampered_sha256": [],
        "forged_sig": [],
        "health_rollback": [],
    }

    with tempfile.TemporaryDirectory() as tmp:
        tp = Path(tmp)
        priv, pub = ensure_keypair(tp / "good.key", tp / "good_pub.pem")
        evil_priv, _ = ensure_keypair(tp / "evil.key", tp / "evil_pub.pem")
        pub_pem = pub.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        fw = b"SMARTGRID-ESP32-FW-BENCHMARK:" + b"A" * 4096
        tampered = bytearray(fw)
        tampered[100] ^= 0x01
        tampered_b = bytes(tampered)

        valid_manifest = sign_firmware(fw, priv, version="1.1.0", slot="B", min_battery_soc=30)
        forged_manifest = sign_firmware(fw, evil_priv, version="1.1.0", slot="B", min_battery_soc=30)

        for _ in range(iterations):
            m1 = ABPartitionManager(pub_pem)
            timings["valid_commit"].append(m1.apply_update(valid_manifest, fw, 75.0, lambda _: True).elapsed_ms)

            m2 = ABPartitionManager(pub_pem)
            timings["tampered_sha256"].append(m2.apply_update(valid_manifest, tampered_b, 75.0).elapsed_ms)

            m3 = ABPartitionManager(pub_pem)
            timings["forged_sig"].append(m3.apply_update(forged_manifest, fw, 75.0).elapsed_ms)

            m4 = ABPartitionManager(pub_pem)
            timings["health_rollback"].append(m4.apply_update(valid_manifest, fw, 75.0, lambda _: False).elapsed_ms)

    return timings


def summarize(samples: list[float]) -> tuple[float, float, float]:
    s = sorted(samples)
    p95 = s[int(0.95 * (len(s) - 1))]
    return statistics.mean(s), p95, max(s)


def main() -> None:
    out_dir = REPO_ROOT / "benchmarks"
    out_dir.mkdir(parents=True, exist_ok=True)

    print("=== Running Security & OTA Benchmarks ===")
    tcp_ms, mtls_ms = bench_tcp_vs_mtls(iterations=30)
    ota_timings = bench_ota(iterations=50)

    rows = []
    tcp_mean, tcp_p95, tcp_max = summarize(tcp_ms)
    mtls_mean, mtls_p95, mtls_max = summarize(mtls_ms)
    rows.append(("TCP Connect (baseline)", len(tcp_ms), tcp_mean, tcp_p95, tcp_max))
    rows.append(("Full mTLS Handshake (TLS 1.3)", len(mtls_ms), mtls_mean, mtls_p95, mtls_max))

    labels_map = {
        "valid_commit": "OTA Valid Commit (A->B)",
        "tampered_sha256": "OTA Tampered Reject (SHA-256)",
        "forged_sig": "OTA Forged Reject (RSA-2048)",
        "health_rollback": "OTA Auto-Rollback (B->A)",
    }
    for key, label in labels_map.items():
        mean_v, p95_v, max_v = summarize(ota_timings[key])
        rows.append((label, len(ota_timings[key]), mean_v, p95_v, max_v))

    csv_path = out_dir / "security_ota_results.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["metric", "iterations", "mean_ms", "p95_ms", "max_ms"])
        for label, n, m, p95, mx in rows:
            writer.writerow([label, n, f"{m:.3f}", f"{p95:.3f}", f"{mx:.3f}"])
            print(f"  {label:<32} | mean={m:7.3f} ms | p95={p95:7.3f} ms | max={mx:7.3f} ms")

    # Plot 2-panel figure for IEEE report
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.5, 4.2))
    fig.suptitle("SmartGrid-Twin: mTLS Handshake & Signed A/B OTA Overhead", fontsize=12, fontweight="bold")

    ax1.bar(["TCP\n(No TLS)", "Full mTLS\n(RSA-2048/TLS 1.3)"], [tcp_mean, mtls_mean], color=["#64748b", "#0f766e"], width=0.55)
    ax1.errorbar(["TCP\n(No TLS)", "Full mTLS\n(RSA-2048/TLS 1.3)"], [tcp_mean, mtls_mean], yerr=[[0, 0], [tcp_p95 - tcp_mean, mtls_p95 - mtls_mean]], fmt="none", ecolor="#111827", capsize=5)
    ax1.set_ylabel("Latency (ms)")
    ax1.set_title("Connection Handshake Latency (Mean & p95)")
    ax1.grid(axis="y", linestyle="--", alpha=0.4)

    ota_labels = ["Valid\nCommit", "Tampered\nSHA-256", "Forged\nRSA Sig", "Health\nRollback"]
    ota_means = [summarize(ota_timings[k])[0] for k in ["valid_commit", "tampered_sha256", "forged_sig", "health_rollback"]]
    ota_colors = ["#16a34a", "#dc2626", "#ea580c", "#ca8a04"]
    ax2.bar(ota_labels, ota_means, color=ota_colors, width=0.6)
    ax2.set_ylabel("Verification Time (ms)")
    ax2.set_title("Signed A/B OTA Processing Time (4 KB Image)")
    ax2.grid(axis="y", linestyle="--", alpha=0.4)

    plt.tight_layout()
    png_path = out_dir / "security_ota_benchmark.png"
    fig.savefig(png_path, dpi=200)
    plt.close(fig)

    print(f"\nSaved: {csv_path}")
    print(f"Saved: {png_path}")


if __name__ == "__main__":
    main()
