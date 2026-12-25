#!/usr/bin/env python3
"""SmartGrid-Twin Role 2: CoAP-to-mTLS-MQTT edge gateway + device shadow.

Endpoints (frozen contract ``docs/INTERFACE_CONTRACT.md``):
  * ``POST coap://0.0.0.0:5683/telemetry`` -- auto-detects CBOR (Content-Format
    60) or JSON (Content-Format 50 / text/plain), validates the canonical
    schema, updates the device shadow, and forwards to Mosquitto over mTLS.
  * ``GET  coap://0.0.0.0:5683/shadow[?zone=zone1]`` -- returns the latest
    desired breaker state and monotonic version (plus reported/delta info).

MQTT behaviour:
  * X.509 mTLS to ``mosquitto:8883`` with ``/certs/edge-gateway.{crt,key}``
  * publishes ``microgrid/{zone}/telemetry`` (QoS 1)
  * publishes retained ``microgrid/{zone}/status`` (QoS 1) with LWT
    ``offline_unexpected`` on ``microgrid/zone1/status``
  * publishes retained ``microgrid/{zone}/shadow/reported`` (QoS 1)
  * subscribes ``microgrid/+/shadow/desired`` (QoS 2) and
    ``microgrid/+/ota/notify`` (QoS 2)
  * SQLite store-and-forward buffer guarantees 0% loss across broker outages

A 3-zone physics simulator runs in-process by default so ``docker compose up -d``
immediately produces live telemetry; set ``SIM_ENABLED=0`` to run in
listen-only mode for external ESP32 / Wokwi nodes.

Local usage:
    python coap_mqtt_bridge.py
Docker usage (``docker-compose.yml`` edge-gateway service):
    python coap_mqtt_bridge.py
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import ssl
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiocoap
import paho.mqtt.client as mqtt
from aiocoap.resource import Resource, Site
from dotenv import load_dotenv

from device_shadow import DeviceShadow
from offline_buffer import OfflineBuffer
from schema import (
    ZONES,
    SchemaError,
    decode_payload,
    encode_payload,
    validate_telemetry,
)
from zone_simulator import CoapSender, ZoneSimulator

LOGGER = logging.getLogger("smartgrid.gateway")
logging.basicConfig(
    level=os.getenv("GATEWAY_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

GATEWAY_DIR = Path(__file__).resolve().parent
ROOT = GATEWAY_DIR.parent
load_dotenv(ROOT / ".env")

STATUS_LWT = "offline_unexpected"
DESIRED_TOPIC = "microgrid/+/shadow/desired"
OTA_TOPIC = "microgrid/+/ota/notify"


@dataclass(frozen=True)
class GatewayConfig:
    mqtt_host: str
    mqtt_port: int
    certs_dir: Path
    coap_host: str
    coap_port: int
    buffer_db: Path
    sim_enabled: bool
    sim_interval: float
    sim_fmt: str
    sim_packet_loss: float
    sim_seed: int
    publish_timeout: float = 5.0
    buffer_flush_interval: float = 2.0


def _resolve_certs_dir() -> Path:
    env = os.getenv("MQTT_CERTS_DIR", "").strip()
    if env:
        return Path(env)
    if Path("/certs/edge-gateway.crt").exists():
        return Path("/certs")
    return ROOT / "security" / "certs"


def resolve_config() -> GatewayConfig:
    if Path("/certs/ca.crt").exists():
        default_host = "mosquitto"
        default_db = Path("/tmp/smartgrid_gateway_buffer.sqlite3")
    else:
        default_host = "localhost"
        default_db = GATEWAY_DIR / "data" / "offline_buffer.sqlite3"

    def _float(name: str, default: float) -> float:
        try:
            return float(os.getenv(name, str(default)))
        except ValueError:
            return default

    return GatewayConfig(
        mqtt_host=os.getenv("MQTT_HOST", default_host).strip() or default_host,
        mqtt_port=int(_float("MQTT_PORT", 8883)),
        certs_dir=_resolve_certs_dir(),
        coap_host=os.getenv("COAP_HOST", "0.0.0.0").strip(),
        coap_port=int(_float("COAP_PORT", 5683)),
        buffer_db=Path(os.getenv("OFFLINE_BUFFER_DB", str(default_db))),
        sim_enabled=os.getenv("SIM_ENABLED", "1").strip().lower() not in ("0", "false", "no"),
        sim_interval=max(0.1, _float("SIM_INTERVAL", 1.0)),
        sim_fmt=os.getenv("SIM_FMT", "json").strip().lower(),
        sim_packet_loss=min(1.0, max(0.0, _float("SIM_PACKET_LOSS", 0.0))),
        sim_seed=int(_float("SIM_SEED", 42)),
    )


class TelemetryResource(Resource):
    """CoAP ``POST /telemetry`` resource."""

    def __init__(self, gateway: "EdgeGateway") -> None:
        super().__init__()
        self.gateway = gateway

    async def render_post(self, request: aiocoap.Message) -> aiocoap.Message:
        try:
            raw, fmt = decode_payload(request.payload, request.opt.content_format)
            canonical = validate_telemetry(raw, detected_fmt=fmt)
        except SchemaError as exc:
            LOGGER.warning("CoAP /telemetry rejected: %s", exc)
            return aiocoap.Message(
                code=aiocoap.BAD_REQUEST,
                payload=json.dumps({"error": str(exc)}).encode("utf-8"),
                content_format=50,
            )

        await asyncio.to_thread(self.gateway.handle_telemetry, canonical)
        response = {
            "ok": True,
            "zone": canonical["zone"],
            "seq": canonical["seq"],
            "payload_fmt": canonical["payload_fmt"],
            "buffered": self.gateway.buffer.size(),
        }
        return aiocoap.Message(
            code=aiocoap.CHANGED,
            payload=json.dumps(response, separators=(",", ":")).encode("utf-8"),
            content_format=50,
        )


class ShadowResource(Resource):
    """CoAP ``GET /shadow`` resource (optional ``?zone=zone1``)."""

    def __init__(self, gateway: "EdgeGateway") -> None:
        super().__init__()
        self.gateway = gateway

    async def render_get(self, request: aiocoap.Message) -> aiocoap.Message:
        query = request.opt.uri_query or ()
        zone = "zone1"
        for item in query:
            key, _, value = item.partition("=")
            if key == "zone" and value in ZONES:
                zone = value

        body = self.gateway.shadow.get_shadow(zone)
        body["zones"] = {z: self.gateway.shadow.get_shadow(z) for z in ZONES}
        fmt = "cbor" if request.opt.accept == 60 else "json"
        return aiocoap.Message(
            code=aiocoap.CONTENT,
            payload=encode_payload(body, fmt),
            content_format=60 if fmt == "cbor" else 50,
        )


class EdgeGateway:
    """Bridges CoAP telemetry/shadow with mTLS MQTT, shadow and offline buffer."""

    def __init__(self, config: GatewayConfig) -> None:
        self.config = config
        self.shadow = DeviceShadow()
        self.buffer = OfflineBuffer(config.buffer_db)
        self.ota_notifications: dict[str, dict[str, Any]] = {}
        self._client: mqtt.Client | None = None
        self._connected = False
        self._stats = {
            "coap_received": 0,
            "mqtt_published": 0,
            "mqtt_buffered": 0,
            "desired_received": 0,
            "ota_received": 0,
        }

    # ------------------------------------------------------------------
    # MQTT lifecycle
    # ------------------------------------------------------------------
    def start_mqtt(self) -> mqtt.Client:
        certs = self.config.certs_dir
        ca = certs / "ca.crt"
        crt = certs / "edge-gateway.crt"
        key = certs / "edge-gateway.key"
        for path in (ca, crt, key):
            if not path.exists():
                raise FileNotFoundError(
                    f"missing mTLS credential {path}; run 'docker compose up -d cert-gen' first"
                )

        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id="edge-gateway",
            protocol=mqtt.MQTTv311,
        )
        client.tls_set(
            ca_certs=str(ca),
            certfile=str(crt),
            keyfile=str(key),
            cert_reqs=ssl.CERT_REQUIRED,
            tls_version=ssl.PROTOCOL_TLS_CLIENT,
        )
        client.tls_insecure_set(False)
        client.reconnect_delay_set(min_delay=1, max_delay=10)
        client.will_set(
            f"microgrid/zone1/status",
            json.dumps(STATUS_LWT).encode("utf-8"),
            qos=1,
            retain=True,
        )
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message

        LOGGER.info(
            "connecting mTLS MQTT to %s:%s (certs=%s)",
            self.config.mqtt_host,
            self.config.mqtt_port,
            certs,
        )
        client.connect_async(self.config.mqtt_host, self.config.mqtt_port, keepalive=60)
        client.loop_start()
        self._client = client
        return client

    def _on_connect(self, client: mqtt.Client, userdata: Any, flags: Any, reason_code: Any, *args: Any) -> None:
        if reason_code != 0:
            LOGGER.error("MQTT connection refused: %s", reason_code)
            self._connected = False
            return
        self._connected = True
        LOGGER.info("MQTT mTLS connected; subscribing QoS 2 control topics")
        client.subscribe([(DESIRED_TOPIC, 2), (OTA_TOPIC, 2)])
        for zone in ZONES:
            self.publish(
                f"microgrid/{zone}/status",
                json.dumps("online").encode("utf-8"),
                qos=1,
                retained=True,
                wait=False,
            )
        # Replay any broker-outage backlog in a separate thread (never block
        # Paho's network loop inside on_connect).
        threading.Thread(target=self.flush_buffer, name="buffer-flush", daemon=True).start()

    def _on_disconnect(self, client: mqtt.Client, userdata: Any, *args: Any) -> None:
        self._connected = False
        LOGGER.warning("MQTT disconnected; telemetry will be buffered in SQLite")

    def _on_message(self, client: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
        parts = msg.topic.split("/")
        if len(parts) < 4 or parts[0] != "microgrid":
            return
        zone, kind = parts[1], parts[3]
        if zone not in ZONES:
            return
        try:
            raw = json.loads(msg.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            LOGGER.warning("invalid JSON on %s: %s", msg.topic, exc)
            return

        if kind == "desired":
            try:
                effective = self.shadow.update_desired(zone, raw)
            except SchemaError as exc:
                LOGGER.warning("invalid desired shadow on %s: %s", msg.topic, exc)
                return
            self._stats["desired_received"] += 1
            if effective is None:
                LOGGER.info("ignored stale desired command for %s", zone)
            else:
                LOGGER.info(
                    "desired shadow v%s for %s (source=%s, mode=%s) -> CoAP GET /shadow?zone=%s",
                    effective["version"],
                    zone,
                    effective["source"],
                    effective["mode"],
                    zone,
                )
        elif kind == "ota" and parts[2] == "notify":
            if isinstance(raw, dict):
                self.ota_notifications[zone] = raw
                self._stats["ota_received"] += 1
                LOGGER.info(
                    "OTA notification for %s: version=%s slot=%s sha256=%s",
                    zone,
                    raw.get("version"),
                    raw.get("slot"),
                    str(raw.get("sha256", ""))[:12],
                )

    # ------------------------------------------------------------------
    # Publish + store-and-forward
    # ------------------------------------------------------------------
    def publish(
        self,
        topic: str,
        payload: bytes | dict[str, Any],
        *,
        qos: int = 1,
        retained: bool = False,
        wait: bool = True,
    ) -> bool:
        body = payload if isinstance(payload, bytes) else encode_payload(payload, "json")
        if self._client is not None and self._connected:
            try:
                info = self._client.publish(topic, body, qos=qos, retain=retained)
                if info.rc != mqtt.MQTT_ERR_SUCCESS:
                    raise RuntimeError(f"paho publish rc={info.rc}")
                if wait:
                    info.wait_for_publish(timeout=self.config.publish_timeout)
                self._stats["mqtt_published"] += 1
                return True
            except Exception as exc:  # noqa: BLE001 - broker outage / timeout
                LOGGER.warning("publish to %s failed (%s); buffering", topic, exc)
                self._connected = False
        self.buffer.enqueue(topic, body, qos=qos, retained=retained)
        self._stats["mqtt_buffered"] += 1
        return False

    def flush_buffer(self) -> tuple[int, int]:
        if self._client is None or not self._client.is_connected():
            return 0, self.buffer.size()
        delivered, remaining = self.buffer.flush(
            self._client, timeout=self.config.publish_timeout
        )
        if delivered:
            self._stats["mqtt_published"] += delivered
            LOGGER.info("replayed %d buffered message(s); %d remaining", delivered, remaining)
        return delivered, remaining

    async def buffer_flush_loop(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            await asyncio.to_thread(self.flush_buffer)
            try:
                await asyncio.wait_for(stop.wait(), timeout=self.config.buffer_flush_interval)
            except asyncio.TimeoutError:
                pass

    # ------------------------------------------------------------------
    # CoAP telemetry ingress
    # ------------------------------------------------------------------
    def handle_telemetry(self, canonical: dict[str, Any]) -> None:
        zone = canonical["zone"]
        self._stats["coap_received"] += 1
        self.publish(f"microgrid/{zone}/telemetry", canonical, qos=1, retained=False)
        if not self.shadow.has_reported(zone):
            self.publish(
                f"microgrid/{zone}/status",
                json.dumps("online").encode("utf-8"),
                qos=1,
                retained=True,
            )
        reported = self.shadow.update_reported(zone, canonical)
        if reported is not None:
            self.publish(f"microgrid/{zone}/shadow/reported", reported, qos=1, retained=True)

    def desired_for_node(self, zone: str) -> dict[str, Any] | None:
        """Return the active desired shadow for the simulator (None if uncommanded)."""
        current = self.shadow.get_shadow(zone)
        return current if current["source"] != "gateway" else None

    def shutdown_graceful(self) -> None:
        for zone in ZONES:
            if self._client is not None and self._client.is_connected():
                self._client.publish(
                    f"microgrid/{zone}/status",
                    json.dumps("offline_graceful").encode("utf-8"),
                    qos=1,
                    retain=True,
                )
        if self._client is not None:
            self._client.loop_stop()
            self._client.disconnect()
        self.buffer.close()
        LOGGER.info("gateway shutdown complete; stats=%s", self._stats)

    def stats(self) -> dict[str, Any]:
        return {
            **self._stats,
            "buffered": self.buffer.size(),
            "shadow": self.shadow.stats(),
            "mqtt_connected": self._connected,
        }


async def run(
    config: GatewayConfig, stop_event: asyncio.Event | None = None
) -> EdgeGateway:
    gateway = EdgeGateway(config)
    gateway.start_mqtt()

    site = Site()
    site.add_resource(("telemetry",), TelemetryResource(gateway))
    site.add_resource(("shadow",), ShadowResource(gateway))
    server = await aiocoap.Context.create_server_context(
        site, bind=(config.coap_host, config.coap_port)
    )
    LOGGER.info(
        "CoAP server listening on coap://%s:%d/telemetry and /shadow",
        config.coap_host,
        config.coap_port,
    )

    stop = stop_event if stop_event is not None else asyncio.Event()
    if stop_event is None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except (NotImplementedError, ValueError):
                pass

    tasks: list[asyncio.Task[Any]] = [
        asyncio.create_task(gateway.buffer_flush_loop(stop), name="buffer-flush")
    ]
    sender: CoapSender | None = None
    if config.sim_enabled:
        simulator = ZoneSimulator(
            interval=config.sim_interval,
            packet_loss=config.sim_packet_loss,
            seed=config.sim_seed,
            fmt=config.sim_fmt,
            desired_provider=gateway.desired_for_node,
        )
        sender = CoapSender("127.0.0.1", config.coap_port)
        await sender.__aenter__()

        async def _send(_zone: str, body: bytes, fmt: str) -> str:
            assert sender is not None
            return await sender.post(body, fmt)

        tasks.append(
            asyncio.create_task(simulator.run(_send, stop=stop), name="zone-simulator")
        )
        LOGGER.info(
            "3-zone simulator active (interval=%.1fs fmt=%s loss=%.2f)",
            config.sim_interval,
            config.sim_fmt,
            config.sim_packet_loss,
        )
    else:
        LOGGER.info("SIM_ENABLED=0: listening for external CoAP nodes only")

    try:
        await stop.wait()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if sender is not None:
            await sender.__aexit__(None, None, None)
        gateway.shutdown_graceful()
        await server.shutdown()
    return gateway


def main() -> None:
    config = resolve_config()
    try:
        asyncio.run(run(config))
    except KeyboardInterrupt:
        LOGGER.info("gateway stopped by operator")


if __name__ == "__main__":
    main()
