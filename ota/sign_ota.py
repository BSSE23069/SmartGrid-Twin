#!/usr/bin/env python3
"""
SE461T SmartGrid-Twin (SP-02) — Signed OTA Firmware Manifest Generator
Role 4 (Numan): OTA Lifecycle Security

Generates a firmware binary (if --firmware is not provided, creates a simulated
ESP32 image), computes its SHA-256 digest, signs the digest using RSA-2048
(PKCS#1 v1.5 + SHA-256), and outputs `manifest.json` matching INTERFACE_CONTRACT.md.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa


def ensure_keypair(priv_path: Path, pub_path: Path) -> tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey]:
    """Load existing RSA-2048 signing keypair or generate a new one."""
    if priv_path.exists() and pub_path.exists():
        priv = serialization.load_pem_private_key(priv_path.read_bytes(), password=None)
        pub = serialization.load_pem_public_key(pub_path.read_bytes())
        return priv, pub

    priv_path.parent.mkdir(parents=True, exist_ok=True)
    pub_path.parent.mkdir(parents=True, exist_ok=True)
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub = priv.public_key()
    priv_path.write_bytes(
        priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    pub_path.write_bytes(
        pub.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )
    return priv, pub


def sign_firmware(
    firmware_bytes: bytes,
    private_key: rsa.RSAPrivateKey,
    version: str,
    slot: str = "B",
    url: str = "http://ota-server:8090/firmware.bin",
    min_battery_soc: int = 30,
) -> dict:
    """Compute SHA-256 and RSA signature over firmware bytes, returning OTA manifest."""
    sha256_hex = hashlib.sha256(firmware_bytes).hexdigest()
    signature = private_key.sign(
        firmware_bytes,
        padding.PKCS1v15(),
        hashes.SHA256(),
    )
    return {
        "version": version,
        "slot": slot,
        "url": url,
        "sha256": sha256_hex,
        "signature": base64.b64encode(signature).decode("ascii"),
        "min_battery_soc": min_battery_soc,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Sign firmware image and emit OTA manifest.json")
    parser.add_argument("--version", default="1.1.0", help="Semantic firmware version")
    parser.add_argument("--slot", default="B", choices=["A", "B"], help="Target inactive partition")
    parser.add_argument("--firmware", type=Path, default=None, help="Existing .bin path (optional)")
    parser.add_argument("--out-dir", type=Path, default=Path("ota/artifacts"), help="Output directory")
    parser.add_argument("--priv-key", type=Path, default=Path("ota/ota_signing.key"), help="RSA private key (gitignored)")
    parser.add_argument("--pub-key", type=Path, default=Path("ota/ota_signing_pub.pem"), help="RSA public key")
    parser.add_argument("--min-soc", type=int, default=30, help="Minimum battery SoC (%) required to update")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    priv, _ = ensure_keypair(args.priv_key, args.pub_key)

    fw_path = args.firmware or (args.out_dir / f"firmware_v{args.version}.bin")
    if args.firmware is None:
        # Simulated deterministic ESP32 firmware image
        fw_bytes = (f"SMARTGRID-TWIN-ESP32-FW:{args.version}:HAL-FSM-v1\n".encode("utf-8") * 64)
        fw_path.write_bytes(fw_bytes)
    else:
        fw_bytes = fw_path.read_bytes()

    manifest = sign_firmware(
        firmware_bytes=fw_bytes,
        private_key=priv,
        version=args.version,
        slot=args.slot,
        url=f"http://ota-server:8090/{fw_path.name}",
        min_battery_soc=args.min_soc,
    )
    manifest_path = args.out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    print(f"[OTA] Firmware : {fw_path} ({len(fw_bytes)} bytes)")
    print(f"[OTA] SHA-256  : {manifest['sha256']}")
    print(f"[OTA] Manifest : {manifest_path}")
    print(f"[OTA] PubKey   : {args.pub_key}")


if __name__ == "__main__":
    main()
