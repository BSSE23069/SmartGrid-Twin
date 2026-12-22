"""Unit tests for signed A/B OTA verification and automatic rollback."""

import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ota_verify import ABPartitionManager  # noqa: E402
from sign_ota import ensure_keypair, sign_firmware  # noqa: E402


def _setup(tmp_path: Path):
    priv, pub = ensure_keypair(tmp_path / "ota_signing.key", tmp_path / "ota_signing_pub.pem")
    pub_pem = pub.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    fw = b"SMARTGRID-ESP32-FW-v1.1.0:" + b"X" * 1024
    manifest = sign_firmware(fw, priv, version="1.1.0", slot="B", min_battery_soc=30)
    mgr = ABPartitionManager(public_key_pem=pub_pem)
    return mgr, fw, manifest


def test_valid_signed_ota_commits_to_slot_b(tmp_path: Path):
    mgr, fw, manifest = _setup(tmp_path)
    res = mgr.apply_update(manifest, fw, battery_soc=65.0, health_check=lambda _: True)
    assert res.accepted is True
    assert res.rolled_back is False
    assert res.active_slot == "B"
    assert res.active_version == "1.1.0"


def test_tampered_binary_rejected_and_stays_on_slot_a(tmp_path: Path):
    mgr, fw, manifest = _setup(tmp_path)
    tampered = bytearray(fw)
    tampered[-1] ^= 0xFF  # Flip 1 byte
    res = mgr.apply_update(manifest, bytes(tampered), battery_soc=65.0)
    assert res.accepted is False
    assert res.rolled_back is True
    assert res.active_slot == "A"
    assert res.active_version == "1.0.0"
    assert "SHA-256" in res.reason


def test_forged_signature_rejected(tmp_path: Path):
    mgr, fw, manifest = _setup(tmp_path)
    _, _ = ensure_keypair(tmp_path / "evil.key", tmp_path / "evil_pub.pem")
    evil_priv, _ = ensure_keypair(tmp_path / "evil.key", tmp_path / "evil_pub.pem")
    forged_manifest = sign_firmware(fw, evil_priv, version="1.1.0", slot="B", min_battery_soc=30)
    res = mgr.apply_update(forged_manifest, fw, battery_soc=80.0)
    assert res.accepted is False
    assert res.rolled_back is True
    assert res.active_slot == "A"
    assert "signature" in res.reason.lower()


def test_low_battery_defers_ota(tmp_path: Path):
    mgr, fw, manifest = _setup(tmp_path)
    res = mgr.apply_update(manifest, fw, battery_soc=18.5)
    assert res.accepted is False
    assert res.rolled_back is False
    assert res.active_slot == "A"
    assert "battery" in res.reason.lower()


def test_failed_health_check_triggers_automatic_rollback(tmp_path: Path):
    mgr, fw, manifest = _setup(tmp_path)
    res = mgr.apply_update(manifest, fw, battery_soc=70.0, health_check=lambda _: False)
    assert res.accepted is False
    assert res.rolled_back is True
    assert res.active_slot == "A"
    assert res.active_version == "1.0.0"
    assert "rolled back" in res.reason.lower()
