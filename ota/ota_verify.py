#!/usr/bin/env python3
"""
SE461T SmartGrid-Twin (SP-02) — Simulated ESP32 Dual-Slot (A/B) OTA Verifier & Rollback
Role 4 (Numan): OTA Lifecycle Security

Enforces:
  1. Battery SoC safety guard (`battery_soc >= min_battery_soc`).
  2. SHA-256 integrity check against manifest.
  3. RSA-2048 signature verification using device-pinned public key.
  4. Flash to inactive slot (A <-> B) without overwriting running firmware.
  5. Post-boot health check with automatic rollback on boot/self-test failure.
"""

from __future__ import annotations

import base64
import hashlib
import time
from dataclasses import dataclass, field
from typing import Callable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding


@dataclass
class Partition:
    slot: str
    version: str
    sha256: str
    size_bytes: int
    healthy: bool = True


@dataclass
class OTAResult:
    accepted: bool
    rolled_back: bool
    active_slot: str
    active_version: str
    reason: str
    elapsed_ms: float


@dataclass
class ABPartitionManager:
    public_key_pem: bytes
    active_slot: str = "A"
    slots: dict[str, Partition] = field(default_factory=lambda: {
        "A": Partition(slot="A", version="1.0.0", sha256="baseline", size_bytes=2048, healthy=True),
        "B": Partition(slot="B", version="0.0.0", sha256="", size_bytes=0, healthy=False),
    })
    audit_log: list[str] = field(default_factory=list)

    def _inactive_slot(self) -> str:
        return "B" if self.active_slot == "A" else "A"

    def apply_update(
        self,
        manifest: dict,
        firmware_bytes: bytes,
        battery_soc: float,
        health_check: Callable[[bytes], bool] | None = None,
    ) -> OTAResult:
        t0 = time.perf_counter()
        prev_slot = self.active_slot
        prev_version = self.slots[prev_slot].version
        target_slot = self._inactive_slot()

        # 1. Battery safety gate (prevent bricking during power loss)
        min_soc = float(manifest.get("min_battery_soc", 30))
        if battery_soc < min_soc:
            msg = f"Deferred: battery SoC {battery_soc:.1f}% < required {min_soc:.1f}%"
            self.audit_log.append(f"[DEFER] {msg}")
            return OTAResult(False, False, prev_slot, prev_version, msg, (time.perf_counter() - t0) * 1000)

        # 2. SHA-256 digest verification
        actual_sha = hashlib.sha256(firmware_bytes).hexdigest()
        if actual_sha != manifest.get("sha256"):
            msg = "Rejected: SHA-256 digest mismatch (corrupted or tampered image)"
            self.audit_log.append(f"[REJECT] {msg}")
            return OTAResult(False, True, prev_slot, prev_version, msg, (time.perf_counter() - t0) * 1000)

        # 3. RSA-2048 cryptographic signature verification
        try:
            pub_key = serialization.load_pem_public_key(self.public_key_pem)
            sig = base64.b64decode(manifest["signature"])
            pub_key.verify(sig, firmware_bytes, padding.PKCS1v15(), hashes.SHA256())
        except (InvalidSignature, KeyError, ValueError, TypeError) as exc:
            msg = f"Rejected: invalid cryptographic signature ({type(exc).__name__})"
            self.audit_log.append(f"[REJECT] {msg}")
            return OTAResult(False, True, prev_slot, prev_version, msg, (time.perf_counter() - t0) * 1000)

        # 4. Write to inactive partition (A/B isolation)
        new_version = str(manifest.get("version", "unknown"))
        self.slots[target_slot] = Partition(
            slot=target_slot,
            version=new_version,
            sha256=actual_sha,
            size_bytes=len(firmware_bytes),
            healthy=False,
        )

        # 5. Tentative boot + health check
        self.active_slot = target_slot
        is_healthy = True if health_check is None else bool(health_check(firmware_bytes))
        if not is_healthy:
            # 6. Automatic rollback to previous known-good slot
            self.active_slot = prev_slot
            msg = f"Post-boot health check failed for v{new_version}; rolled back to Slot {prev_slot} (v{prev_version})"
            self.audit_log.append(f"[ROLLBACK] {msg}")
            return OTAResult(False, True, prev_slot, prev_version, msg, (time.perf_counter() - t0) * 1000)

        self.slots[target_slot].healthy = True
        msg = f"Committed v{new_version} on Slot {target_slot} (previous Slot {prev_slot} retained)"
        self.audit_log.append(f"[COMMIT] {msg}")
        return OTAResult(True, False, target_slot, new_version, msg, (time.perf_counter() - t0) * 1000)
