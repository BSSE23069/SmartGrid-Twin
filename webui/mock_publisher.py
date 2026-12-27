#!/usr/bin/env python3
"""Dev mock publisher for SmartGrid-Twin (Role 3 verification).

Simulates 3 microgrid zones publishing MQTT telemetry/status/shadow over mTLS so
the Node-RED -> InfluxDB -> Grafana pipeline can be tested without firmware or
gateway code yet.

Topics (frozen contract, docs/INTERFACE_CONTRACT.md):
    microgrid/{zone}/telemetry         QoS 1, not retained (JSON)
    microgrid/{zone}/status            QoS 1, retained ("online"/"offline_graceful")
    microgrid/{zone}/shadow/reported   QoS 1, retained (JSON)
    microgrid/+/shadow/desired         subscribed QoS 2 (applies commanded breakers)

Certificates: uses security/certs/{ca.crt, edge-gateway.crt, edge-gateway.key}
(default) because the edge-gateway cert is allowed to read/write microgrid/#.

Usage:
    # dry run without MQTT: inspect generated payloads
    python webui/mock_publisher.py --dry-run --ticks 1 --scenario mixed

    # publish 5 ticks (1 per second) of mixed scenarios to local mTLS broker
    python webui/mock_publisher.py --ticks 5 --interval 1 --scenario mixed

    # trigger the battery-critical auto-shed path (Step 5)
    python webui/mock_publisher.py --scenario battery_critical --ticks 3

Requires: paho-mqtt>=2.0 (pip install paho-mqtt)
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import ssl
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ZONES = ["zone1", "zone2", "zone3"]
DEVICE_IDS = {"zone1": "esp32-node01", "zone2": "esp32-node02", "zone3": "esp32-node03"}
SOLAR_CAPACITY_KW = {"zone1": 7.5, "zone2": 9.0, "zone3": 6.5}
SCENARIOS = ["mixed", "normal", "peak_surge", "battery_critical", "sensor_fault", "random"]
BREAKERS = ("critical", "hvac", "ev_charger")
DEFAULT_CERTS_DIR = ROOT / "security" / "certs"

_MODEL_WARNED = False


def _diurnal_solar_factor(hour: float) -> float:
    if hour <= 6.0 or hour >= 18.0:
        return 0.0
    return float(math.sin(math.pi * (hour - 6.0) / 12.0))


def _fallback_risk(telemetry: dict[str, Any]) -> float:
    # Rough fallback only when TinyML artifacts have not been exported yet.
    volt = telemetry["voltage_v"]
    temp = telemetry["temp_c"]
    if not (180.0 <= volt <= 250.0) or temp > 80.0 or temp < 5.0:
        return 0.0  # sensor fault, not peak surge
    return 0.95 if telemetry["load_kw"] >= 6.5 else 0.03


def _score_risk(telemetry: dict[str, Any]) -> float:
    global _MODEL_WARNED
    try:
        from tinyml.inference_service import score_telemetry

        return float(score_telemetry(telemetry))
    except Exception as exc:  # missing artifacts / numpy issues
        if not _MODEL_WARNED:
            print(
                f"[warn] TinyML model unavailable ({exc}); using heuristic risk. "
                "Run: python tinyml/export_tflite.py",
                file=sys.stderr,
            )
            _MODEL_WARNED = True
        return _fallback_risk(telemetry)


@dataclass
class ZoneState:
    zone: str
    scenario: str
    device_id: str
    seq: int = 0
    battery_soc: float = 65.0
    reported_version: int = 0
    desired_version: int | None = None
    desired_mode: str | None = None
    desired_breakers: dict[str, bool] | None = None
    last_fsm_state: str = "NORMAL"
    breakers: dict[str, bool] = field(
        default_factory=lambda: {"critical": True, "hvac": True, "ev_charger": True}
    )

    def __post_init__(self) -> None:
        if self.scenario == "peak_surge":
            self.battery_soc = 55.0
        elif self.scenario == "battery_critical":
            self.battery_soc = 12.0


class ZoneSimulator:
    """Generates contract-compliant telemetry/reported payloads per zone."""

    def __init__(self, zones: list[str], scenario: str, seed: int | None = None) -> None:
        self._rng = random.Random(seed)
        self._zones = list(zones)
        self._scenario = scenario
        self._states: dict[str, ZoneState] = {}
        for idx, zone in enumerate(self._zones):
            if scenario == "mixed":
                # One clear scenario per zone so dashboards show variety.
                zone_scenario = ["normal", "peak_surge", "battery_critical"][idx % 3]
            elif scenario == "random":
                zone_scenario = "normal"
            else:
                zone_scenario = scenario
            self._states[zone] = ZoneState(
                zone=zone,
                scenario=zone_scenario,
                device_id=DEVICE_IDS.get(zone, f"esp32-{zone}"),
            )

    @property
    def states(self) -> dict[str, ZoneState]:
        return self._states

    def apply_desired(self, zone: str, payload: dict[str, Any]) -> None:
        state = self._states.get(zone)
        if state is None:
            return
        raw = payload.get("breakers")
        if isinstance(raw, dict):
            state.desired_breakers = {
                name: bool(raw.get(name, state.breakers.get(name, True))) for name in BREAKERS
            }
        mode = payload.get("mode")
        if mode in ("AUTO_SHED", "MANUAL"):
            state.desired_mode = mode
        version = payload.get("version")
        if isinstance(version, (int, float)):
            state.desired_version = int(version)

    def _current_scenario(self, state: ZoneState) -> str:
        if self._scenario == "random":
            return self._rng.choice(["normal", "peak_surge", "battery_critical", "sensor_fault"])
        return state.scenario

    def _generate_features(self, state: ZoneState) -> dict[str, float]:
        scenario = self._current_scenario(state)
        cap = SOLAR_CAPACITY_KW.get(state.zone, 7.5)
        hour = (time.time() % 86400.0) / 3600.0
        potential = _diurnal_solar_factor(hour)
        rng = self._rng

        if scenario == "normal":
            solar = cap * potential * rng.uniform(0.70, 1.00)
            load = rng.uniform(2.0, 5.0)
            state.battery_soc = min(90.0, max(35.0, state.battery_soc + rng.uniform(-0.2, 0.2)))
            voltage = rng.uniform(229.0, 235.0)
            temp = rng.uniform(28.0, 42.0)
        elif scenario == "peak_surge":
            solar = cap * potential * rng.uniform(0.45, 0.85)
            load = rng.uniform(8.0, 10.5)
            state.battery_soc = min(75.0, max(22.0, state.battery_soc + rng.uniform(-0.3, 0.05)))
            voltage = rng.uniform(222.0, 229.0)
            temp = rng.uniform(44.0, 54.0)
        elif scenario == "battery_critical":
            solar = cap * potential * rng.uniform(0.20, 0.45)
            load = rng.uniform(2.0, 4.2)
            state.battery_soc = min(19.5, max(4.0, state.battery_soc + rng.uniform(-0.25, 0.05)))
            voltage = rng.uniform(220.0, 227.0)
            temp = rng.uniform(30.0, 42.0)
        else:  # sensor_fault
            fault = rng.choice(["voltage", "temp", "current"])
            solar = cap * potential * rng.uniform(0.65, 0.95)
            load = rng.uniform(2.2, 4.6)
            state.battery_soc = min(86.0, max(40.0, state.battery_soc + rng.uniform(-0.2, 0.2)))
            voltage = rng.uniform(229.0, 235.0)
            temp = rng.uniform(28.0, 41.0)
            if fault == "voltage":
                voltage = rng.uniform(275.0, 295.0)
            elif fault == "temp":
                temp = rng.uniform(95.0, 120.0)
            else:
                load = rng.uniform(3.0, 4.5)

        current = (load * 1000.0) / max(voltage, 1.0) * rng.uniform(0.98, 1.02)
        if scenario == "sensor_fault" and fault == "current":
            current *= rng.uniform(3.0, 5.0)
        grid_import = load - solar + rng.normalvariate(0.0, 0.08)

        return {
            "solar_kw": round(solar, 2),
            "load_kw": round(load, 2),
            "grid_import_kw": round(grid_import, 2),
            "battery_soc": round(state.battery_soc, 2),
            "voltage_v": round(voltage, 2),
            "current_a": round(current, 2),
            "temp_c": round(temp, 2),
        }

    @staticmethod
    def _fsm_state(scenario: str, battery_soc: float, risk: float) -> str:
        if scenario == "sensor_fault":
            return "WARNING"
        if battery_soc < 10.0:
            return "CRITICAL_ISOLATION"
        if battery_soc < 20.0 or risk > 0.80:
            return "SHEDDING"
        if battery_soc < 32.0 or risk > 0.50:
            return "WARNING"
        return "NORMAL"

    @staticmethod
    def _auto_breakers(fsm_state: str) -> dict[str, bool]:
        if fsm_state in ("SHEDDING", "CRITICAL_ISOLATION"):
            return {"critical": True, "hvac": False, "ev_charger": False}
        if fsm_state == "WARNING":
            return {"critical": True, "hvac": True, "ev_charger": False}
        return {"critical": True, "hvac": True, "ev_charger": True}

    def next_messages(self, zone: str) -> tuple[dict[str, Any], dict[str, Any]]:
        state = self._states[zone]
        scenario = self._current_scenario(state)
        features = self._generate_features(state)
        risk = _score_risk(features)
        fsm_state = self._fsm_state(scenario, features["battery_soc"], risk)
        auto_breakers = self._auto_breakers(fsm_state)

        # Apply latest cloud/UI desired state if received; otherwise use FSM decision.
        if state.desired_breakers is not None:
            breakers = dict(state.desired_breakers)
        else:
            breakers = auto_breakers
        state.breakers = breakers
        state.last_fsm_state = fsm_state
        state.seq += 1
        now = int(time.time())

        telemetry: dict[str, Any] = {
            "device_id": state.device_id,
            "zone": zone,
            "seq": state.seq,
            "ts": now,
            **features,
            "fsm_state": fsm_state,
            "breakers": breakers,
            "tinyml_risk": round(risk, 4),
            "payload_fmt": "json",
        }

        desired_version = state.desired_version or 0
        state.reported_version = max(state.reported_version + 1, desired_version + 1)
        delta = state.desired_breakers is not None and breakers != state.desired_breakers
        reported: dict[str, Any] = {
            "version": state.reported_version,
            "ts": now,
            "fsm_state": fsm_state,
            "breakers": breakers,
            "delta": bool(delta),
            "fw_version": "1.0.0",
        }
        return telemetry, reported


def _topic(zone: str, suffix: str) -> str:
    return f"microgrid/{zone}/{suffix}"


def _log(tick: int, zone: str, telemetry: dict[str, Any], reported: dict[str, Any], dry_run: bool) -> None:
    prefix = "[dry-run] " if dry_run else ""
    print(
        f"{prefix}[tick {tick}] {zone} telemetry seq={telemetry['seq']} "
        f"fsm={telemetry['fsm_state']} risk={telemetry['tinyml_risk']:.4f} "
        f"load={telemetry['load_kw']:.2f}kW soc={telemetry['battery_soc']:.1f}% "
        f"-> microgrid/{zone}/telemetry"
    )
    print(
        f"{prefix}[tick {tick}] {zone} reported v={reported['version']} "
        f"breakers={reported['breakers']} delta={reported['delta']} "
        f"-> microgrid/{zone}/shadow/reported"
    )


def _make_mqtt_client(args: argparse.Namespace, zones: list[str]) -> mqtt.Client:
    certs_dir = Path(args.certs_dir)
    ca_path = certs_dir / "ca.crt"
    cert_path = certs_dir / f"{args.cert_name}.crt"
    key_path = certs_dir / f"{args.cert_name}.key"
    for path in (ca_path, cert_path, key_path):
        if not path.exists():
            raise SystemExit(
                f"Certificate file not found: {path}\n"
                "Generate certificates first: docker compose up -d cert-gen"
            )

    if hasattr(mqtt, "CallbackAPIVersion"):
        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=args.client_id,
            protocol=mqtt.MQTTv311,
        )
    else:  # paho-mqtt 1.x fallback
        client = mqtt.Client(client_id=args.client_id, protocol=mqtt.MQTTv311)

    # Local development only: MQTT_TLS=0 talks plain TCP to a local broker.
    if os.getenv("MQTT_TLS", "1").strip() == "0":
        print("[dev] MQTT_TLS=0: plain TCP (no client certificates)")
    else:
        client.tls_set(
            ca_certs=str(ca_path),
            certfile=str(cert_path),
            keyfile=str(key_path),
            tls_version=ssl.PROTOCOL_TLS_CLIENT,
        )
        client.tls_insecure_set(False)
    # LWT: if the mock dies unexpectedly the retained status flips to offline_unexpected.
    client.will_set(
        _topic(zones[0], "status"),
        payload=json.dumps("offline_unexpected"),
        qos=1,
        retain=True,
    )
    return client


def _parse_zones(raw: str) -> list[str]:
    zones = [z.strip() for z in raw.split(",") if z.strip()]
    if not zones:
        raise ValueError("at least one zone is required")
    return zones


def main() -> None:
    parser = argparse.ArgumentParser(description="Mock 3-zone SmartGrid-Twin MQTT publisher (mTLS)")
    parser.add_argument("--host", default="localhost", help="MQTT broker host (default: localhost)")
    parser.add_argument("--port", type=int, default=8883, help="MQTT broker mTLS port (default: 8883)")
    parser.add_argument("--certs-dir", type=Path, default=DEFAULT_CERTS_DIR, help="certificates directory")
    parser.add_argument("--cert-name", default="edge-gateway", help="client cert CN base name (default: edge-gateway)")
    parser.add_argument("--client-id", default="smartgrid-mock-publisher", help="MQTT client id")
    parser.add_argument("--zones", default="zone1,zone2,zone3", help="comma-separated zones")
    parser.add_argument("--scenario", choices=SCENARIOS, default="mixed", help="simulation scenario (default: mixed)")
    parser.add_argument("--interval", type=float, default=1.0, help="seconds between ticks (default: 1.0)")
    parser.add_argument("--ticks", type=int, default=0, help="number of ticks to publish (0 = forever)")
    parser.add_argument("--seed", type=int, default=42, help="random seed (default: 42)")
    parser.add_argument("--dry-run", action="store_true", help="generate and print messages without MQTT")
    args = parser.parse_args()

    zones = _parse_zones(args.zones)
    sim = ZoneSimulator(zones=zones, scenario=args.scenario, seed=args.seed)

    if args.dry_run:
        ticks = args.ticks if args.ticks > 0 else 1
        for tick in range(1, ticks + 1):
            for zone in zones:
                telemetry, reported = sim.next_messages(zone)
                _log(tick, zone, telemetry, reported, dry_run=True)
                print("[dry-run] telemetry payload:", json.dumps(telemetry))
                print("[dry-run] reported payload :", json.dumps(reported))
            if args.interval > 0 and tick < ticks:
                time.sleep(min(args.interval, 0.05))
        return

    client = _make_mqtt_client(args, zones)
    connected = threading.Event()
    stop_event = threading.Event()
    error_holder: list[str] = []

    def on_connect(c: mqtt.Client, userdata: Any, flags: Any, reason_code: Any, properties: Any = None) -> None:
        failed = bool(getattr(reason_code, "is_failure", reason_code != 0))
        if failed:
            error_holder.append(f"MQTT connect refused: {reason_code}")
            connected.set()
            return
        print(f"[ok] connected mTLS to {args.host}:{args.port} as {args.cert_name}")
        c.subscribe("microgrid/+/shadow/desired", qos=2)
        connected.set()

    def on_disconnect(c: mqtt.Client, userdata: Any, *args: Any) -> None:
        stop_event.set()

    def on_message(c: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
        parts = msg.topic.split("/")
        zone = parts[1] if len(parts) >= 4 else "?"
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except Exception:
            print(f"[warn] desired: invalid JSON on {msg.topic}")
            return
        if not isinstance(payload, dict):
            return
        sim.apply_desired(zone, payload)
        state = sim.states.get(zone)
        if state is not None:
            print(
                f"[desired] zone={zone} version={state.desired_version} "
                f"mode={state.desired_mode} breakers={state.desired_breakers}"
            )

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message

    try:
        client.connect(args.host, args.port, keepalive=60)
    except Exception as exc:
        raise SystemExit(f"MQTT connection to {args.host}:{args.port} failed: {exc}")
    client.loop_start()

    if not connected.wait(timeout=10):
        client.loop_stop()
        raise SystemExit("Timed out waiting for MQTT CONNACK")
    if error_holder:
        client.loop_stop()
        raise SystemExit(error_holder[0])

    for zone in zones:
        client.publish(
            _topic(zone, "status"),
            payload=json.dumps("online"),
            qos=1,
            retain=True,
        )

    tick = 0
    try:
        while not stop_event.is_set():
            tick += 1
            for zone in zones:
                telemetry, reported = sim.next_messages(zone)
                client.publish(
                    _topic(zone, "telemetry"),
                    payload=json.dumps(telemetry),
                    qos=1,
                    retain=False,
                )
                client.publish(
                    _topic(zone, "shadow/reported"),
                    payload=json.dumps(reported),
                    qos=1,
                    retain=True,
                )
                _log(tick, zone, telemetry, reported, dry_run=False)
            if args.ticks > 0 and tick >= args.ticks:
                break
            if stop_event.wait(timeout=max(args.interval, 0.0)):
                break
    except KeyboardInterrupt:
        print("\n[info] interrupt received, shutting down gracefully...")
    finally:
        # Publish graceful-offline statuses, then cleanly close.
        if not stop_event.is_set():
            for zone in zones:
                try:
                    client.publish(
                        _topic(zone, "status"),
                        payload=json.dumps("offline_graceful"),
                        qos=1,
                        retain=True,
                    ).wait_for_publish(timeout=2)
                except Exception:
                    pass
        time.sleep(0.15)
        client.loop_stop()
        try:
            client.disconnect()
        except Exception:
            pass
        print(f"[ok] mock publisher stopped after {tick} tick(s)")


if __name__ == "__main__":
    main()
