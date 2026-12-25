"""End-to-end in-process CoAP resource tests (no broker required)."""

from __future__ import annotations

import asyncio
import json
import socket

from unittest.mock import patch

import aiocoap
import pytest
from aiocoap.resource import Site

from coap_mqtt_bridge import (
    GatewayConfig,
    EdgeGateway,
    ShadowResource,
    TelemetryResource,
    run,
)
from schema import encode_payload
from test_gateway import sample_desired, sample_telemetry


def _free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_coap_post_telemetry_json_cbor_and_get_shadow(tmp_path):
    port = _free_udp_port()

    async def scenario() -> None:
        config = GatewayConfig(
            mqtt_host="127.0.0.1",
            mqtt_port=8883,
            certs_dir=tmp_path,
            coap_host="127.0.0.1",
            coap_port=port,
            buffer_db=tmp_path / "buffer.sqlite3",
            sim_enabled=False,
            sim_interval=1.0,
            sim_fmt="json",
            sim_packet_loss=0.0,
            sim_seed=1,
        )
        gateway = EdgeGateway(config)
        site = Site()
        site.add_resource(("telemetry",), TelemetryResource(gateway))
        site.add_resource(("shadow",), ShadowResource(gateway))
        server = await aiocoap.Context.create_server_context(
            site, bind=(config.coap_host, config.coap_port)
        )
        client = await aiocoap.Context.create_client_context()
        try:
            for fmt in ("json", "cbor"):
                body = encode_payload(sample_telemetry(payload_fmt=fmt), fmt)
                request = aiocoap.Message(
                    code=aiocoap.POST,
                    uri=f"coap://127.0.0.1:{port}/telemetry",
                    payload=body,
                    content_format=60 if fmt == "cbor" else 50,
                )
                response = await asyncio.wait_for(client.request(request).response, timeout=5)
                assert response.code == aiocoap.CHANGED
                assert json.loads(response.payload)["ok"] is True

            # Invalid schema must be rejected with 4.00 Bad Request.
            bad = aiocoap.Message(
                code=aiocoap.POST,
                uri=f"coap://127.0.0.1:{port}/telemetry",
                payload=b'{"zone":"zone99"}',
                content_format=50,
            )
            bad_response = await asyncio.wait_for(client.request(bad).response, timeout=5)
            assert bad_response.code == aiocoap.BAD_REQUEST

            gateway.shadow.update_desired("zone1", sample_desired())
            shadow_req = aiocoap.Message(
                code=aiocoap.GET,
                uri=f"coap://127.0.0.1:{port}/shadow?zone=zone1",
            )
            shadow_res = await asyncio.wait_for(client.request(shadow_req).response, timeout=5)
            assert shadow_res.code == aiocoap.CONTENT
            shadow = json.loads(shadow_res.payload)
            assert shadow["version"] == 12
            assert shadow["source"] == "webui"
            assert shadow["breakers"]["hvac"] is False
            assert shadow["delta"] is True

            # No MQTT broker is running: both telemetry frames must be buffered.
            assert gateway.buffer.size() >= 2
        finally:
            await client.shutdown()
            await server.shutdown()
            gateway.buffer.close()

    asyncio.run(scenario())


def test_gateway_run_loop_simulator_and_buffer(tmp_path):
    """Full ``run()`` loop: CoAP server + 3-zone simulator + SQLite buffer."""
    port = _free_udp_port()

    async def scenario() -> None:
        stop = asyncio.Event()

        async def stop_soon() -> None:
            await asyncio.sleep(0.9)
            stop.set()

        asyncio.create_task(stop_soon())
        config = GatewayConfig(
            mqtt_host="127.0.0.1",
            mqtt_port=8883,
            certs_dir=tmp_path,
            coap_host="127.0.0.1",
            coap_port=port,
            buffer_db=tmp_path / "loop_buffer.sqlite3",
            sim_enabled=True,
            sim_interval=0.15,
            sim_fmt="cbor",
            sim_packet_loss=0.0,
            sim_seed=11,
        )
        with patch.object(EdgeGateway, "start_mqtt", return_value=None):
            gateway = await run(config, stop_event=stop)
        stats = gateway.stats()
        assert stats["coap_received"] >= 6
        assert stats["mqtt_buffered"] >= 6
        assert stats["shadow"]["pending_deltas"] == 0

    asyncio.run(scenario())
