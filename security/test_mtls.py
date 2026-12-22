#!/usr/bin/env python3
"""
SE461T SmartGrid-Twin (SP-02) — Automated mTLS & ACL Verification Suite
Role 4 (Numan): Security Verification

Tests executed against the live Mosquitto broker (default: localhost:8883):
  1. Unauthenticated / no-client-cert TLS connection MUST be rejected.
  2. Wrong / self-signed client certificate (untrusted CA) MUST be rejected.
  3. Valid `edge-gateway` mTLS connection & pub/sub on telemetry MUST succeed.
  4. ACL enforcement: `esp32-node01` MUST be blocked from writing `shadow/desired`.
  5. ACL enforcement: `ota-publisher` MUST be able to write `ota/notify`,
     and MUST be blocked from reading `telemetry`.
  6. ACL enforcement: `webui` CAN write `shadow/desired` and read `telemetry`.

Usage:
    python security/test_mtls.py
"""

import os
import ssl
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import paho.mqtt.client as mqtt
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

REPO_ROOT = Path(__file__).resolve().parent.parent
CERT_DIR = Path(os.getenv("CERT_DIR", REPO_ROOT / "security" / "certs"))
BROKER_HOST = os.getenv("MQTT_HOST", "localhost")
BROKER_PORT = int(os.getenv("MQTT_PORT", "8883"))


def make_client(client_name: str, cert_file: Path | None, key_file: Path | None, ca_file: Path) -> mqtt.Client:
    """Create a paho-mqtt v2/v1-compatible client configured for TLS 1.2+."""
    cid = f"mtls-test-{client_name}-{uuid.uuid4().hex[:6]}"
    if hasattr(mqtt, "CallbackAPIVersion"):
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid, protocol=mqtt.MQTTv311)
    else:
        client = mqtt.Client(client_id=cid, protocol=mqtt.MQTTv311)

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_verify_locations(cafile=str(ca_file))
    ctx.check_hostname = True
    if cert_file and key_file:
        ctx.load_cert_chain(certfile=str(cert_file), keyfile=str(key_file))
    client.tls_set_context(ctx)
    return client


def generate_rogue_cert(tmp_dir: Path) -> tuple[Path, Path]:
    """Generate a self-signed certificate NOT signed by MicrogridRootCA."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, "PK"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "RogueAttacker"),
        x509.NameAttribute(NameOID.COMMON_NAME, "rogue-device"),
    ])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    cert_path = tmp_dir / "rogue.crt"
    key_path = tmp_dir / "rogue.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


def test_connection_rejected(label: str, cert_file: Path | None, key_file: Path | None, ca_file: Path) -> tuple[bool, str]:
    """Expect TLS handshake failure when no cert or an untrusted cert is supplied."""
    client = make_client(label, cert_file, key_file, ca_file)
    try:
        client.connect(BROKER_HOST, BROKER_PORT, keepalive=10)
        client.loop_start()
        time.sleep(1.5)
        connected = client.is_connected()
        client.loop_stop()
        client.disconnect()
        if connected:
            return False, "UNEXPECTEDLY ACCEPTED connection"
        return True, "Rejected by broker after handshake attempt"
    except (ssl.SSLError, ConnectionResetError, OSError) as exc:
        return True, f"Rejected ({type(exc).__name__}: {exc})"


def connect_valid(identity: str, ca_file: Path) -> tuple[mqtt.Client, bool]:
    connected = threading.Event()

    def on_connect(_client, _userdata, _flags, rc, *_args):
        rc_val = rc.value if hasattr(rc, "value") else rc
        if rc_val == 0:
            connected.set()

    client = make_client(identity, CERT_DIR / f"{identity}.crt", CERT_DIR / f"{identity}.key", ca_file)
    client.on_connect = on_connect
    client.connect(BROKER_HOST, BROKER_PORT, keepalive=15)
    client.loop_start()
    ok = connected.wait(timeout=5.0)
    return client, ok


def pubsub_check(pub_client: mqtt.Client, sub_client: mqtt.Client, topic: str, payload: str, timeout: float = 3.0) -> bool:
    received = threading.Event()

    def on_msg(_client, _userdata, msg):
        if msg.topic == topic and msg.payload.decode("utf-8", errors="ignore") == payload:
            received.set()

    sub_client.on_message = on_msg
    sub_client.subscribe(topic, qos=1)
    time.sleep(0.4)
    pub_client.publish(topic, payload, qos=1)
    return received.wait(timeout=timeout)


def run_all() -> int:
    ca_file = CERT_DIR / "ca.crt"
    if not ca_file.exists():
        print(f"[FAIL] CA certificate not found at {ca_file}. Run `docker compose up -d` first.")
        return 1

    results: list[tuple[str, bool, str]] = []
    print(f"\n=== SE461T mTLS & ACL Verification ({BROKER_HOST}:{BROKER_PORT}) ===\n")

    # 1. No client cert -> must fail
    ok, detail = test_connection_rejected("no-cert", None, None, ca_file)
    results.append(("No client cert rejected (mTLS enforced)", ok, detail))

    # 2. Rogue self-signed cert -> must fail
    with tempfile.TemporaryDirectory() as tmp:
        rogue_crt, rogue_key = generate_rogue_cert(Path(tmp))
        ok, detail = test_connection_rejected("rogue-ca", rogue_crt, rogue_key, ca_file)
        results.append(("Untrusted self-signed cert rejected", ok, detail))

    # Connect valid clients
    gw, gw_ok = connect_valid("edge-gateway", ca_file)
    esp, esp_ok = connect_valid("esp32-node01", ca_file)
    webui, web_ok = connect_valid("webui", ca_file)
    ota, ota_ok = connect_valid("ota-publisher", ca_file)

    try:
        results.append(("edge-gateway valid mTLS login", gw_ok, "TLSv1.2+ mutual auth succeeded" if gw_ok else "Failed to connect"))
        results.append(("esp32-node01 valid mTLS login", esp_ok, "TLSv1.2+ mutual auth succeeded" if esp_ok else "Failed to connect"))
        results.append(("webui valid mTLS login", web_ok, "TLSv1.2+ mutual auth succeeded" if web_ok else "Failed to connect"))
        results.append(("ota-publisher valid mTLS login", ota_ok, "TLSv1.2+ mutual auth succeeded" if ota_ok else "Failed to connect"))

        if gw_ok and esp_ok and web_ok and ota_ok:
            nonce = uuid.uuid4().hex[:8]

            # 3. esp32-node01 ALLOWED to write telemetry -> edge-gateway reads it
            allowed = pubsub_check(esp, gw, "microgrid/zone1/telemetry", f'{{"probe":"{nonce}"}}')
            results.append(("ACL allow: esp32-node01 -> write telemetry", allowed, "Message delivered to edge-gateway" if allowed else "Not delivered"))

            # 4. esp32-node01 DENIED writing shadow/desired
            blocked = not pubsub_check(esp, gw, "microgrid/zone1/shadow/desired", f'{{"attack":"{nonce}"}}', timeout=2.0)
            results.append(("ACL deny:  esp32-node01 -> write shadow/desired", blocked, "Unauthorized command dropped by broker" if blocked else "SECURITY BREACH: message leaked!"))

            # 5. webui ALLOWED to write shadow/desired -> esp32-node01 reads it
            allowed_cmd = pubsub_check(webui, esp, "microgrid/zone1/shadow/desired", f'{{"cmd":"{nonce}"}}')
            results.append(("ACL allow: webui -> write shadow/desired", allowed_cmd, "Command delivered to esp32-node01" if allowed_cmd else "Not delivered"))

            # 6. ota-publisher ALLOWED to write ota/notify -> esp32-node01 reads it
            allowed_ota = pubsub_check(ota, esp, "microgrid/zone1/ota/notify", f'{{"ota":"{nonce}"}}')
            results.append(("ACL allow: ota-publisher -> write ota/notify", allowed_ota, "OTA notification delivered to esp32-node01" if allowed_ota else "Not delivered"))

            # 7. ota-publisher DENIED reading telemetry
            denied_ota_read = not pubsub_check(gw, ota, "microgrid/zone1/telemetry", f'{{"secret":"{nonce}"}}', timeout=2.0)
            results.append(("ACL deny:  ota-publisher -> read telemetry", denied_ota_read, "Read blocked by least-privilege ACL" if denied_ota_read else "SECURITY BREACH: telemetry leaked!"))
    finally:
        for c in (gw, esp, webui, ota):
            c.loop_stop()
            c.disconnect()

    passed = 0
    for name, ok, detail in results:
        tag = "PASS" if ok else "FAIL"
        if ok:
            passed += 1
        print(f"[{tag}] {name:<50} | {detail}")

    print(f"\nSummary: {passed}/{len(results)} checks passed.\n")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(run_all())
