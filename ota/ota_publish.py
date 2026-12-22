#!/usr/bin/env python3
"""
SE461T SmartGrid-Twin (SP-02) — mTLS OTA Manifest Publisher
Role 4 (Numan): Publishes signed OTA manifest to `microgrid/{zone}/ota/notify` (QoS 2)
using the least-privilege `ota-publisher` X.509 client certificate.
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import uuid
from pathlib import Path

import paho.mqtt.client as mqtt

REPO_ROOT = Path(__file__).resolve().parent.parent
CERT_DIR = Path(os.getenv("CERT_DIR", REPO_ROOT / "security" / "certs"))


def publish_manifest(zone: str, manifest: dict, host: str, port: int) -> None:
    topic = f"microgrid/{zone}/ota/notify"
    cid = f"ota-pub-{uuid.uuid4().hex[:6]}"
    if hasattr(mqtt, "CallbackAPIVersion"):
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid, protocol=mqtt.MQTTv311)
    else:
        client = mqtt.Client(client_id=cid, protocol=mqtt.MQTTv311)

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_verify_locations(cafile=str(CERT_DIR / "ca.crt"))
    ctx.load_cert_chain(
        certfile=str(CERT_DIR / "ota-publisher.crt"),
        keyfile=str(CERT_DIR / "ota-publisher.key"),
    )
    client.tls_set_context(ctx)

    client.connect(host, port, keepalive=15)
    client.loop_start()
    info = client.publish(topic, json.dumps(manifest), qos=2, retain=False)
    info.wait_for_publish(timeout=5.0)
    client.loop_stop()
    client.disconnect()
    print(f"[OTA-PUB] Published QoS 2 manifest v{manifest['version']} -> {topic}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Publish signed OTA manifest over mTLS MQTT")
    parser.add_argument("--zone", default="zone1", choices=["zone1", "zone2", "zone3"])
    parser.add_argument("--manifest", type=Path, default=Path("ota/artifacts/manifest.json"))
    parser.add_argument("--host", default=os.getenv("MQTT_HOST", "localhost"))
    parser.add_argument("--port", type=int, default=int(os.getenv("MQTT_PORT", "8883")))
    args = parser.parse_args()

    if not args.manifest.exists():
        print(f"[ERR] Manifest not found: {args.manifest}. Run `python ota/sign_ota.py` first.")
        return 1

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    publish_manifest(args.zone, manifest, args.host, args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
