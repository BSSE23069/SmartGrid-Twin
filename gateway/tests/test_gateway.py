"""Unit tests for Role 2 gateway: CBOR/JSON codec, shadow delta, offline FIFO."""

from __future__ import annotations

import asyncio
import json
import math
import time

import pytest

from device_shadow import DeviceShadow
from offline_buffer import OfflineBuffer
from schema import (
    SchemaError,
    decode_payload,
    encode_payload,
    validate_desired,
    validate_telemetry,
)
from zone_simulator import ZoneSimulator


def sample_telemetry(**overrides):
    payload = {
        "device_id": "esp32-node01",
        "zone": "zone1",
        "seq": 1042,
        "ts": 1766450000,
        "solar_kw": 4.25,
        "load_kw": 5.10,
        "grid_import_kw": 0.85,
        "battery_soc": 62.4,
        "voltage_v": 229.8,
        "current_a": 22.19,
        "temp_c": 34.2,
        "fsm_state": "WARNING",
        "breakers": {"critical": True, "hvac": True, "ev_charger": False},
        "tinyml_risk": 0.71,
        "payload_fmt": "json",
    }
    payload.update(overrides)
    return payload


def sample_desired(**overrides):
    payload = {
        "version": 12,
        "ts": 1766450010,
        "source": "webui",
        "breakers": {"critical": True, "hvac": False, "ev_charger": False},
        "mode": "AUTO_SHED",
    }
    payload.update(overrides)
    return payload


class FakeMqttInfo:
    def __init__(self, rc: int = 0):
        self.rc = rc

    def wait_for_publish(self, timeout=5.0):
        if self.rc != 0:
            raise RuntimeError("publish failed")


class FakeMqttClient:
    def __init__(self, connected: bool = True, fail_on: set[str] | None = None):
        self._connected = connected
        self.fail_on = fail_on or set()
        self.published: list[tuple[str, bytes, int, bool]] = []

    def is_connected(self) -> bool:
        return self._connected

    def publish(self, topic, payload, qos=0, retain=False):
        if topic in self.fail_on:
            return FakeMqttInfo(rc=7)
        self.published.append((topic, bytes(payload), int(qos), bool(retain)))
        return FakeMqttInfo(rc=0)


# ----------------------------------------------------------------------
# CBOR / JSON auto-detection and schema validation
# ----------------------------------------------------------------------
@pytest.mark.parametrize("fmt,content_format", [("json", None), ("json", 50), ("cbor", None), ("cbor", 60)])
def test_decode_and_validate_json_cbor_roundtrip(fmt, content_format):
    raw = sample_telemetry(payload_fmt=fmt)
    body = encode_payload(raw, fmt)
    decoded, detected = decode_payload(body, content_format)
    assert detected == fmt
    canonical = validate_telemetry(decoded, detected_fmt=detected)
    assert canonical["payload_fmt"] == fmt
    for key in ("device_id", "zone", "seq", "ts", "fsm_state", "breakers"):
        assert canonical[key] == raw[key]
    assert canonical["solar_kw"] == pytest.approx(4.25)
    assert canonical["tinyml_risk"] == pytest.approx(0.71)


def test_decode_rejects_garbage_and_unknown_content_format():
    with pytest.raises(SchemaError):
        decode_payload(b"")
    with pytest.raises(SchemaError):
        decode_payload(b"{not valid json")
    with pytest.raises(SchemaError):
        decode_payload(b'{"zone":"zone1"}', content_format=999)


@pytest.mark.parametrize(
    "overrides",
    [
        {"zone": "zone9"},
        {"fsm_state": "EXPLODED"},
        {"battery_soc": 150.0},
        {"tinyml_risk": math.nan},
        {"breakers": {"critical": True}},
        {"seq": -1},
    ],
)
def test_validate_telemetry_rejects_contract_violations(overrides):
    raw = sample_telemetry(**overrides)
    with pytest.raises(SchemaError):
        validate_telemetry(raw, detected_fmt="json")


def test_validate_desired_defaults_and_enums():
    result = validate_desired(sample_desired(mode="manual", source="NODERED"))
    assert result["mode"] == "MANUAL"
    assert result["source"] == "nodered"
    assert result["breakers"] == {"critical": True, "hvac": False, "ev_charger": False}
    with pytest.raises(SchemaError):
        validate_desired(sample_desired(mode="INVALID"))


# ----------------------------------------------------------------------
# Device shadow delta + conflict resolution
# ----------------------------------------------------------------------
def test_shadow_delta_computation_and_convergence():
    shadow = DeviceShadow()
    # First reported state (all breakers closed) -> no desired command yet -> no delta.
    reported = shadow.update_reported("zone1", sample_telemetry())
    assert reported is not None and reported["delta"] is False

    desired = shadow.update_desired("zone1", sample_desired())
    assert desired["version"] == 12
    assert shadow.has_delta("zone1") is True
    coap_shadow = shadow.get_shadow("zone1")
    assert coap_shadow["delta"] is True
    assert coap_shadow["delta_breakers"] == {
        "critical": False,
        "hvac": True,
        "ev_charger": False,
    }

    # Node applies the command: hvac=False now, delta clears and version advances.
    after = shadow.update_reported(
        "zone1", sample_telemetry(breakers={"critical": True, "hvac": False, "ev_charger": False})
    )
    assert after is not None and after["delta"] is False
    assert after["version"] == 12
    assert shadow.has_delta("zone1") is False
    # Identical repeated report is deduplicated.
    assert shadow.update_reported("zone1", sample_telemetry(breakers={"critical": True, "hvac": False, "ev_charger": False})) is None


def test_shadow_stale_write_and_equal_version_conflict():
    shadow = DeviceShadow()
    shadow.update_desired("zone1", sample_desired(version=10, ts=100))
    assert shadow.update_desired("zone1", sample_desired(version=9, ts=200)) is None
    assert shadow.stats()["stale_writes"] == 1
    assert shadow.get_shadow("zone1")["version"] == 10

    # Equal version, different breakers, lower-priority source & older ts -> loses.
    loser = sample_desired(version=10, ts=50, source="gateway", breakers={"critical": True, "hvac": True, "ev_charger": True})
    assert shadow.update_desired("zone1", loser)["breakers"]["hvac"] is False
    # Higher-priority Node-RED wins and bumps version monotonically.
    winner = sample_desired(version=10, ts=200, source="nodered", breakers={"critical": True, "hvac": False, "ev_charger": True})
    result = shadow.update_desired("zone1", winner)
    assert result["version"] == 11
    assert result["breakers"]["ev_charger"] is True
    assert shadow.stats()["conflicts"] == 2


# ----------------------------------------------------------------------
# Store-and-forward SQLite queue
# ----------------------------------------------------------------------
def test_offline_buffer_fifo_replay_and_partial_failure(tmp_path):
    db = tmp_path / "buffer.sqlite3"
    with OfflineBuffer(db) as buf:
        for i in range(3):
            buf.enqueue(f"microgrid/zone1/telemetry", json.dumps({"seq": i}).encode(), qos=1)
        assert buf.size() == 3
        assert [row["payload"] for row in buf.pending()] == [
            b'{"seq": 0}',
            b'{"seq": 1}',
            b'{"seq": 2}',
        ]

        disconnected = FakeMqttClient(connected=False)
        assert buf.flush(disconnected) == (0, 3)

        flaky = FakeMqttClient(fail_on={"microgrid/zone1/telemetry"})
        assert buf.flush(flaky) == (0, 3)
        assert flaky.published == []

        healthy = FakeMqttClient()
        assert buf.flush(healthy) == (3, 0)
        assert [p[1] for p in healthy.published] == [b'{"seq": 0}', b'{"seq": 1}', b'{"seq": 2}']
        assert all(p[2] == 1 for p in healthy.published)
        assert buf.pending() == []


def test_offline_buffer_persists_across_reopen(tmp_path):
    db = tmp_path / "persist.sqlite3"
    with OfflineBuffer(db) as buf:
        buf.enqueue("microgrid/zone2/status", b'"online"', qos=1, retained=True)
    with OfflineBuffer(db) as buf:
        assert buf.size() == 1
        delivered, remaining = buf.flush(FakeMqttClient())
        assert (delivered, remaining) == (1, 0)


# ----------------------------------------------------------------------
# Multi-zone simulator
# ----------------------------------------------------------------------
def test_zone_simulator_deterministic_and_canonical():
    s1 = ZoneSimulator(seed=7, fmt="cbor")
    s2 = ZoneSimulator(seed=7, fmt="cbor")
    f1 = s1.tick_all()
    f2 = s2.tick_all()
    assert [z for z, _, _ in f1] == ["zone1", "zone2", "zone3"]
    assert [body for _, body, _ in f1] == [body for _, body, _ in f2]

    for _, body, fmt in f1:
        decoded, detected = decode_payload(body, 60)
        assert detected == fmt == "cbor"
        canonical = validate_telemetry(decoded, detected_fmt=detected)
        assert 0 <= canonical["battery_soc"] <= 100
        assert 0 <= canonical["tinyml_risk"] <= 1
        assert canonical["voltage_v"] > 180
        assert canonical["fsm_state"] in ("NORMAL", "WARNING", "SHEDDING", "CRITICAL_ISOLATION", "RECOVERY")


def test_zone_simulator_honours_desired_shadow_and_packet_loss():
    sim = ZoneSimulator(
        seed=1,
        packet_loss=0.0,
        desired_provider=lambda zone: {"breakers": {"critical": True, "hvac": False, "ev_charger": False}},
    )
    captured: list[dict] = []

    async def collect(_zone, body, fmt):
        decoded, _ = decode_payload(body, 60 if fmt == "cbor" else 50)
        captured.append(decoded)
        return decoded

    assert asyncio.run(sim.run(collect, max_ticks=1)) is None
    assert sim.sent == 3
    assert sim.dropped == 0
    assert len(captured) == 3
    assert all(frame["breakers"]["hvac"] is False for frame in captured)

    lossy = ZoneSimulator(seed=1, packet_loss=1.0)
    assert asyncio.run(lossy.run(collect, max_ticks=2)) is None
    assert lossy.sent == 0 and lossy.dropped == 6
