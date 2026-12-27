#!/usr/bin/env python3
"""SmartGrid-Twin WebUI backend (Role 3 - Step 7).

FastAPI + WebSocket digital-twin backend for the SmartGrid-Twin microgrid:
  * connects to Mosquitto over mTLS using /certs/webui.crt + /certs/webui.key
  * subscribes to telemetry, status (including LWT) and shadow/reported topics
  * maintains desired vs reported state, delta indicator and a deduplicated
    real-time INFO/WARN/CRITICAL event log
  * publishes manual/AUTO_SHED shadow/desired commands with QoS 2 + retained
  * streams snapshots and live updates to browser clients over /ws
  * exposes REST endpoints (/api/health, /api/state, /api/zones/{zone}/desired)

Frozen interface: docs/INTERFACE_CONTRACT.md

MQTT ACL note: the `webui` certificate is allowed to read telemetry, status and
shadow/reported, and write shadow/desired. It is NOT allowed to read desired, so
the backend tracks desired state from commands it publishes and, until a command
is sent, infers desired from the latest reported shadow (clearly marked as
inferred). Once a command is sent, desired vs reported delta is computed from the
command and incoming reported shadows.

Usage (local):
    uvicorn app:app --host 0.0.0.0 --port 8000
    # or from repo root:
    uvicorn webui.app:app --host 0.0.0.0 --port 8000

Usage (Docker compose webui service):
    uvicorn app:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import ssl
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

LOGGER = logging.getLogger("smartgrid.webui")
logging.basicConfig(
    level=os.getenv("WEBUI_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

WEBUI_DIR = Path(__file__).resolve().parent
ROOT = WEBUI_DIR.parent
STATIC_DIR = WEBUI_DIR / "static"

ZONES = ("zone1", "zone2", "zone3")
BREAKERS = ("critical", "hvac", "ev_charger")
MODES = ("AUTO_SHED", "MANUAL")

EVENT_LOG_LIMIT = 200
TELEMETRY_TOPIC = "microgrid/+/telemetry"
STATUS_TOPIC = "microgrid/+/status"
REPORTED_TOPIC = "microgrid/+/shadow/reported"
DESIRED_TOPIC_TEMPLATE = "microgrid/{zone}/shadow/desired"

THRESHOLDS: dict[str, dict[str, float]] = {
    "battery_soc": {"low": 25.0, "critical": 15.0, "recover": 30.0},
    "tinyml_risk": {"warn": 0.80, "critical": 0.95, "recover": 0.60},
    "overload_kw": {"warn": 7.5, "critical": 9.5},
    "sensor": {
        "voltage_min": 180.0,
        "voltage_max": 250.0,
        "temp_min": 5.0,
        "temp_max": 80.0,
        "current_max": 60.0,
    },
}


def _utc_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _resolve_mqtt_host() -> str:
    env = os.getenv("MQTT_HOST", "").strip()
    if env:
        return env
    # Container mounts certs at /certs; local dev keeps them under security/certs.
    if Path("/certs/ca.crt").exists():
        return "mosquitto"
    return "localhost"


def _resolve_mqtt_port() -> int:
    raw = os.getenv("MQTT_PORT", "8883").strip()
    try:
        port = int(raw)
    except ValueError:
        port = 8883
    return port


def _resolve_certs_dir() -> Path:
    env = os.getenv("MQTT_CERTS_DIR", "").strip()
    if env:
        return Path(env)
    if Path("/certs/webui.crt").exists():
        return Path("/certs")
    return ROOT / "security" / "certs"


def _normalise_breakers(raw: Any, base: dict[str, bool] | None = None) -> dict[str, bool] | None:
    if not isinstance(raw, dict):
        return None
    fallback = base or {name: True for name in BREAKERS}
    return {name: bool(raw.get(name, fallback.get(name, True))) for name in BREAKERS}


def _breakers_text(breakers: dict[str, bool] | None) -> str:
    if not breakers:
        return "unknown"
    return " ".join(f"{name}={'ON' if breakers.get(name) else 'OFF'}" for name in BREAKERS)


def _as_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return number


class DesiredCommand(BaseModel):
    """Payload accepted by REST / WebSocket desired commands."""

    breakers: dict[str, bool] = Field(default_factory=dict)
    mode: str = "MANUAL"

    @field_validator("mode")
    @classmethod
    def _validate_mode(cls, value: str) -> str:
        normalised = str(value).strip().upper()
        if normalised not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}")
        return normalised

    @field_validator("breakers")
    @classmethod
    def _validate_breakers(cls, value: dict[str, bool]) -> dict[str, bool]:
        unknown = set(value) - set(BREAKERS)
        if unknown:
            raise ValueError(
                f"unknown breaker(s): {', '.join(sorted(unknown))}; allowed: {', '.join(BREAKERS)}"
            )
        return {name: bool(state) for name, state in value.items()}


class TwinController:
    """Thread-safe digital-twin state, event log and alert transitions."""

    def __init__(self, mqtt_host: str, mqtt_port: int) -> None:
        self._lock = threading.RLock()
        self._zones: dict[str, dict[str, Any]] = {
            zone: self._empty_zone(zone) for zone in ZONES
        }
        self._events: deque[dict[str, Any]] = deque(maxlen=EVENT_LOG_LIMIT)
        self._event_id = 0
        self._flags: dict[str, dict[str, Any]] = {zone: {} for zone in ZONES}
        self._mqtt: dict[str, Any] = {
            "connected": False,
            "host": mqtt_host,
            "port": mqtt_port,
            "error": None,
            "last_connected": None,
            "last_disconnected": None,
        }

    @staticmethod
    def _empty_zone(zone: str) -> dict[str, Any]:
        return {
            "zone": zone,
            "telemetry": None,
            "telemetry_received_at": None,
            "status": "unknown",
            "online": None,
            "lwt": False,
            "reported": None,
            "desired": None,
            "desired_source": None,
            "desired_inferred": False,
            "delta": False,
            "delta_breakers": {name: False for name in BREAKERS},
            "mode": "MANUAL",
            "last_update": None,
        }

    def _add_event_locked(
        self,
        zone: str,
        severity: str,
        code: str,
        message: str,
        *,
        value: float | int | str | None = None,
        threshold: float | int | str | None = None,
    ) -> dict[str, Any]:
        self._event_id += 1
        event: dict[str, Any] = {
            "id": self._event_id,
            "ts": int(time.time()),
            "time": _utc_iso(),
            "zone": zone,
            "severity": severity,
            "code": code,
            "message": message,
        }
        if value is not None:
            event["value"] = value
        if threshold is not None:
            event["threshold"] = threshold
        self._events.append(event)
        LOGGER.info("event [%s] %s %s: %s", severity, zone, code, message)
        return event

    @staticmethod
    def _event_message(event: dict[str, Any]) -> dict[str, Any]:
        return {"type": "event", "event": event}

    def _recompute_delta_locked(self, zone_state: dict[str, Any]) -> None:
        desired = zone_state.get("desired") or {}
        reported = zone_state.get("reported") or {}
        desired_breakers = _normalise_breakers(desired.get("breakers"))
        reported_breakers = _normalise_breakers(reported.get("breakers"))
        if desired_breakers is not None and reported_breakers is not None:
            delta_breakers = {
                name: desired_breakers[name] != reported_breakers[name]
                for name in BREAKERS
            }
            delta = any(delta_breakers.values()) or bool(reported.get("delta", False))
        else:
            delta_breakers = {name: False for name in BREAKERS}
            delta = False
        zone_state["delta"] = delta
        zone_state["delta_breakers"] = delta_breakers

    def _infer_mode(self, fsm_state: Any, breakers: dict[str, bool]) -> str:
        if fsm_state in ("SHEDDING", "CRITICAL_ISOLATION") and breakers.get("hvac") is False:
            return "AUTO_SHED"
        if fsm_state in ("SHEDDING", "CRITICAL_ISOLATION") and breakers.get("ev_charger") is False:
            return "AUTO_SHED"
        return "MANUAL"

    def set_mqtt_status(self, connected: bool, error: str | None = None) -> dict[str, Any]:
        with self._lock:
            self._mqtt["connected"] = bool(connected)
            self._mqtt["error"] = error
            now = _utc_iso()
            if connected:
                self._mqtt["last_connected"] = now
            else:
                self._mqtt["last_disconnected"] = now
            return {
                "type": "mqtt",
                "connected": bool(connected),
                "error": error,
                "host": self._mqtt["host"],
                "port": self._mqtt["port"],
                "time": now,
            }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            events = [copy.deepcopy(event) for event in reversed(self._events)]
            return {
                "service": "smartgrid-twin-webui",
                "server_time": _utc_iso(),
                "mqtt": copy.deepcopy(self._mqtt),
                "zones": {
                    zone: copy.deepcopy(self._zones[zone]) for zone in ZONES
                },
                "events": events,
                "config": {
                    "zones": list(ZONES),
                    "breakers": list(BREAKERS),
                    "modes": list(MODES),
                    "thresholds": copy.deepcopy(THRESHOLDS),
                    "topics": {
                        "telemetry": TELEMETRY_TOPIC,
                        "status": STATUS_TOPIC,
                        "reported": REPORTED_TOPIC,
                        "desired": "microgrid/{zone}/shadow/desired",
                    },
                },
            }

    def zone_snapshot(self, zone: str) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._zones[zone])

    # ------------------------------------------------------------------
    # Incoming MQTT messages (called from paho thread)
    # ------------------------------------------------------------------
    def handle_telemetry(self, zone: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
        if zone not in ZONES:
            return []
        with self._lock:
            zone_state = self._zones[zone]
            now = _utc_iso()
            zone_state["telemetry"] = copy.deepcopy(payload)
            zone_state["telemetry_received_at"] = now
            zone_state["last_update"] = now
            events = self._evaluate_telemetry_locked(zone, payload)
            messages: list[dict[str, Any]] = [
                {
                    "type": "telemetry",
                    "zone": zone,
                    "telemetry": copy.deepcopy(payload),
                    "received_at": now,
                    "state": copy.deepcopy(zone_state),
                }
            ]
            messages.extend(self._event_message(event) for event in events)
            return messages

    def handle_status(self, zone: str, status: str) -> list[dict[str, Any]]:
        if zone not in ZONES:
            return []
        with self._lock:
            zone_state = self._zones[zone]
            flags = self._flags[zone]
            now = _utc_iso()
            status = status.strip()
            if status not in ("online", "offline_graceful", "offline_unexpected"):
                status = status or "unknown"
            zone_state["status"] = status
            zone_state["online"] = status == "online"
            zone_state["lwt"] = status == "offline_unexpected"
            zone_state["last_update"] = now

            events: list[dict[str, Any]] = []
            previous_status = flags.get("status")
            if previous_status != status:
                flags["status"] = status
                if status == "online":
                    events.append(
                        self._add_event_locked(
                            zone, "INFO", "STATUS_ONLINE", f"{zone} node online"
                        )
                    )
                elif status == "offline_graceful":
                    events.append(
                        self._add_event_locked(
                            zone,
                            "WARN",
                            "NODE_OFFLINE_GRACEFUL",
                            f"{zone} node went offline gracefully",
                        )
                    )
                elif status == "offline_unexpected":
                    events.append(
                        self._add_event_locked(
                            zone,
                            "CRITICAL",
                            "LWT_OFFLINE_UNEXPECTED",
                            f"{zone} LWT: offline_unexpected",
                        )
                    )
                else:
                    events.append(
                        self._add_event_locked(
                            zone,
                            "WARN",
                            "STATUS_UNKNOWN",
                            f"{zone} reported unknown status: {status}",
                        )
                    )

            messages: list[dict[str, Any]] = [
                {
                    "type": "status",
                    "zone": zone,
                    "status": status,
                    "online": zone_state["online"],
                    "lwt": zone_state["lwt"],
                    "received_at": now,
                    "state": copy.deepcopy(zone_state),
                }
            ]
            messages.extend(self._event_message(event) for event in events)
            return messages

    def handle_reported(self, zone: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
        if zone not in ZONES:
            return []
        with self._lock:
            zone_state = self._zones[zone]
            flags = self._flags[zone]
            now = _utc_iso()
            previous_delta = bool(zone_state["delta"])
            previous_reported = zone_state.get("reported")
            previous_breakers = (
                _normalise_breakers(previous_reported.get("breakers"))
                if isinstance(previous_reported, dict)
                else None
            )
            zone_state["reported"] = copy.deepcopy(payload)
            zone_state["last_update"] = now

            reported_breakers = _normalise_breakers(payload.get("breakers"))
            fsm_state = payload.get("fsm_state", flags.get("fsm_state"))

            if reported_breakers is not None:
                if zone_state["desired"] is None or zone_state["desired_inferred"]:
                    # No explicit web UI command yet (or desired still inferred):
                    # mirror the gateway-reported state as the inferred desired.
                    zone_state["desired"] = {
                        "version": payload.get("version", 0),
                        "ts": payload.get("ts", int(time.time())),
                        "source": "gateway-inferred",
                        "breakers": dict(reported_breakers),
                        "mode": self._infer_mode(fsm_state, reported_breakers),
                    }
                    zone_state["desired_source"] = "gateway-inferred"
                    zone_state["desired_inferred"] = True
                    zone_state["mode"] = zone_state["desired"]["mode"]

            self._recompute_delta_locked(zone_state)

            events: list[dict[str, Any]] = []
            if reported_breakers is not None and previous_breakers is not None:
                if reported_breakers != previous_breakers:
                    events.append(
                        self._add_event_locked(
                            zone,
                            "INFO",
                            "REPORTED_BREAKERS_CHANGED",
                            f"{zone} reported breakers: {_breakers_text(reported_breakers)}",
                        )
                    )
            if fsm_state and fsm_state != flags.get("fsm_state"):
                if flags.get("fsm_state") is not None:
                    events.append(
                        self._add_event_locked(
                            zone,
                            "INFO",
                            "FSM_STATE_CHANGED",
                            f"{zone} FSM: {flags.get('fsm_state')} -> {fsm_state}",
                        )
                    )
                flags["fsm_state"] = fsm_state

            if zone_state["delta"] != previous_delta:
                if zone_state["delta"]:
                    desired_breakers = (zone_state.get("desired") or {}).get("breakers")
                    events.append(
                        self._add_event_locked(
                            zone,
                            "WARN",
                            "SHADOW_DELTA",
                            f"{zone} shadow delta: desired [{_breakers_text(desired_breakers)}] "
                            f"!= reported [{_breakers_text(reported_breakers)}]",
                        )
                    )
                else:
                    events.append(
                        self._add_event_locked(
                            zone,
                            "INFO",
                            "SHADOW_SYNCED",
                            f"{zone} desired and reported breaker state synced: "
                            f"{_breakers_text(reported_breakers)}",
                        )
                    )

            messages: list[dict[str, Any]] = [
                {
                    "type": "shadow",
                    "zone": zone,
                    "desired": copy.deepcopy(zone_state["desired"]),
                    "reported": copy.deepcopy(zone_state["reported"]),
                    "desired_inferred": zone_state["desired_inferred"],
                    "delta": zone_state["delta"],
                    "delta_breakers": copy.deepcopy(zone_state["delta_breakers"]),
                    "received_at": now,
                    "state": copy.deepcopy(zone_state),
                }
            ]
            messages.extend(self._event_message(event) for event in events)
            return messages

    def _evaluate_telemetry_locked(
        self, zone: str, payload: dict[str, Any]
    ) -> list[dict[str, Any]]:
        flags = self._flags[zone]
        events: list[dict[str, Any]] = []

        # Battery SoC (with recovery hysteresis)
        soc = _as_float(payload.get("battery_soc"))
        if soc is not None:
            previous = flags.get("battery", "normal")
            if soc < THRESHOLDS["battery_soc"]["critical"]:
                current = "critical"
            elif soc < THRESHOLDS["battery_soc"]["low"]:
                current = "warn"
            elif soc >= THRESHOLDS["battery_soc"]["recover"]:
                current = "normal"
            else:
                current = previous
            if current != previous:
                flags["battery"] = current
                if current == "critical":
                    events.append(
                        self._add_event_locked(
                            zone,
                            "CRITICAL",
                            "BATTERY_CRITICAL",
                            f"Battery SoC {soc:.1f}% below "
                            f"{THRESHOLDS['battery_soc']['critical']:.0f}% (critical)",
                            value=round(soc, 2),
                            threshold=THRESHOLDS["battery_soc"]["critical"],
                        )
                    )
                elif current == "warn":
                    events.append(
                        self._add_event_locked(
                            zone,
                            "WARN",
                            "BATTERY_LOW",
                            f"Battery SoC {soc:.1f}% below "
                            f"{THRESHOLDS['battery_soc']['low']:.0f}% (load-shed threshold)",
                            value=round(soc, 2),
                            threshold=THRESHOLDS["battery_soc"]["low"],
                        )
                    )
                elif previous != "normal":
                    events.append(
                        self._add_event_locked(
                            zone,
                            "INFO",
                            "BATTERY_RECOVERED",
                            f"Battery SoC recovered to {soc:.1f}%",
                            value=round(soc, 2),
                            threshold=THRESHOLDS["battery_soc"]["recover"],
                        )
                    )

        # TinyML peak-surge risk (with recovery hysteresis)
        risk = _as_float(payload.get("tinyml_risk"))
        if risk is not None:
            previous = flags.get("risk", "normal")
            if risk > THRESHOLDS["tinyml_risk"]["critical"]:
                current = "critical"
            elif risk > THRESHOLDS["tinyml_risk"]["warn"]:
                current = "warn"
            elif risk <= THRESHOLDS["tinyml_risk"]["recover"]:
                current = "normal"
            else:
                current = previous
            if current != previous:
                flags["risk"] = current
                if current == "critical":
                    events.append(
                        self._add_event_locked(
                            zone,
                            "CRITICAL",
                            "TINYML_RISK_CRITICAL",
                            f"TinyML peak-surge risk {risk:.3f} above "
                            f"{THRESHOLDS['tinyml_risk']['critical']:.2f} (critical)",
                            value=round(risk, 4),
                            threshold=THRESHOLDS["tinyml_risk"]["critical"],
                        )
                    )
                elif current == "warn":
                    events.append(
                        self._add_event_locked(
                            zone,
                            "WARN",
                            "TINYML_RISK_WARN",
                            f"TinyML peak-surge risk {risk:.3f} above "
                            f"{THRESHOLDS['tinyml_risk']['warn']:.2f}",
                            value=round(risk, 4),
                            threshold=THRESHOLDS["tinyml_risk"]["warn"],
                        )
                    )
                elif previous != "normal":
                    events.append(
                        self._add_event_locked(
                            zone,
                            "INFO",
                            "TINYML_RISK_CLEARED",
                            f"TinyML peak-surge risk cleared at {risk:.3f}",
                            value=round(risk, 4),
                            threshold=THRESHOLDS["tinyml_risk"]["recover"],
                        )
                    )

        # Overload (load_kw)
        load = _as_float(payload.get("load_kw"))
        if load is not None:
            previous = flags.get("overload", "normal")
            if load >= THRESHOLDS["overload_kw"]["critical"]:
                current = "critical"
            elif load >= THRESHOLDS["overload_kw"]["warn"]:
                current = "warn"
            else:
                current = "normal"
            if current != previous:
                flags["overload"] = current
                if current == "critical":
                    events.append(
                        self._add_event_locked(
                            zone,
                            "CRITICAL",
                            "OVERLOAD_CRITICAL",
                            f"Load {load:.2f} kW >= "
                            f"{THRESHOLDS['overload_kw']['critical']:.1f} kW (critical)",
                            value=round(load, 2),
                            threshold=THRESHOLDS["overload_kw"]["critical"],
                        )
                    )
                elif current == "warn":
                    events.append(
                        self._add_event_locked(
                            zone,
                            "WARN",
                            "OVERLOAD_WARN",
                            f"Load {load:.2f} kW >= "
                            f"{THRESHOLDS['overload_kw']['warn']:.1f} kW",
                            value=round(load, 2),
                            threshold=THRESHOLDS["overload_kw"]["warn"],
                        )
                    )
                else:
                    events.append(
                        self._add_event_locked(
                            zone,
                            "INFO",
                            "OVERLOAD_CLEARED",
                            f"Load {load:.2f} kW returned below warning threshold",
                            value=round(load, 2),
                            threshold=THRESHOLDS["overload_kw"]["warn"],
                        )
                    )

        # Sensor fault (voltage out of range, temperature out of range, current)
        voltage = _as_float(payload.get("voltage_v"))
        temp = _as_float(payload.get("temp_c"))
        current = _as_float(payload.get("current_a"))
        sensor_limits = THRESHOLDS["sensor"]
        fault_reasons: list[str] = []
        if voltage is not None and not (
            sensor_limits["voltage_min"] <= voltage <= sensor_limits["voltage_max"]
        ):
            fault_reasons.append(f"voltage {voltage:.1f} V")
        if temp is not None and not (
            sensor_limits["temp_min"] <= temp <= sensor_limits["temp_max"]
        ):
            fault_reasons.append(f"temperature {temp:.1f} C")
        if current is not None and current > sensor_limits["current_max"]:
            fault_reasons.append(f"current {current:.1f} A")
        sensor_fault = bool(fault_reasons)
        previous_fault = bool(flags.get("sensor_fault", False))
        if sensor_fault and not previous_fault:
            events.append(
                self._add_event_locked(
                    zone,
                    "CRITICAL",
                    "SENSOR_FAULT",
                    f"{zone} sensor fault: {', '.join(fault_reasons)}",
                )
            )
        elif previous_fault and not sensor_fault:
            events.append(
                self._add_event_locked(
                    zone,
                    "INFO",
                    "SENSOR_RECOVERED",
                    f"{zone} sensor readings returned to normal range",
                )
            )
        flags["sensor_fault"] = sensor_fault

        return events

    # ------------------------------------------------------------------
    # Outgoing desired commands (called from FastAPI event loop)
    # ------------------------------------------------------------------
    def build_desired_payload(
        self, zone: str, breakers: dict[str, bool], mode: str
    ) -> dict[str, Any]:
        with self._lock:
            zone_state = self._zones[zone]
            base: dict[str, bool] | None = None
            desired = zone_state.get("desired")
            if isinstance(desired, dict):
                base = _normalise_breakers(desired.get("breakers"))
            if base is None:
                reported = zone_state.get("reported")
                if isinstance(reported, dict):
                    base = _normalise_breakers(reported.get("breakers"))
            if base is None:
                telemetry = zone_state.get("telemetry")
                if isinstance(telemetry, dict):
                    base = _normalise_breakers(telemetry.get("breakers"))
            merged = dict(base or {name: True for name in BREAKERS})
            for name, state in breakers.items():
                merged[name] = bool(state)

            reported = zone_state.get("reported")
            reported_version = 0
            if isinstance(reported, dict):
                raw_version = reported.get("version")
                if isinstance(raw_version, (int, float)):
                    reported_version = int(raw_version)
            desired_version = 0
            if isinstance(desired, dict):
                raw_version = desired.get("version")
                if isinstance(raw_version, (int, float)):
                    desired_version = int(raw_version)
            next_version = max(desired_version, reported_version) + 1
            return {
                "version": next_version,
                "ts": int(time.time()),
                "source": "webui",
                "breakers": merged,
                "mode": mode,
            }

    def apply_sent_desired(
        self, zone: str, payload: dict[str, Any]
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        with self._lock:
            zone_state = self._zones[zone]
            now = _utc_iso()
            zone_state["desired"] = copy.deepcopy(payload)
            zone_state["desired_source"] = "webui"
            zone_state["desired_inferred"] = False
            zone_state["mode"] = payload.get("mode", "MANUAL")
            zone_state["last_update"] = now
            self._recompute_delta_locked(zone_state)
            event = self._add_event_locked(
                zone,
                "INFO",
                "DESIRED_COMMAND",
                f"{zone} desired v{payload['version']} ({payload['mode']}): "
                f"{_breakers_text(payload.get('breakers'))}",
            )
            messages: list[dict[str, Any]] = [
                {
                    "type": "shadow",
                    "zone": zone,
                    "desired": copy.deepcopy(zone_state["desired"]),
                    "reported": copy.deepcopy(zone_state["reported"]),
                    "desired_inferred": False,
                    "delta": zone_state["delta"],
                    "delta_breakers": copy.deepcopy(zone_state["delta_breakers"]),
                    "received_at": now,
                    "state": copy.deepcopy(zone_state),
                },
                self._event_message(event),
            ]
            result = {
                "zone": zone,
                "desired": copy.deepcopy(payload),
                "delta": zone_state["delta"],
                "delta_breakers": copy.deepcopy(zone_state["delta_breakers"]),
                "state": copy.deepcopy(zone_state),
            }
            return messages, result


class ConnectionManager:
    """Tracks browser WebSocket clients and serialises per-client sends."""

    def __init__(self) -> None:
        self._clients: dict[WebSocket, asyncio.Lock] = {}
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._clients[websocket] = asyncio.Lock()

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._clients.pop(websocket, None)

    @property
    def count(self) -> int:
        return len(self._clients)

    async def send_to(self, websocket: WebSocket, message: dict[str, Any]) -> bool:
        async with self._lock:
            lock = self._clients.get(websocket)
        if lock is None:
            return False
        try:
            async with lock:
                await asyncio.wait_for(websocket.send_json(message), timeout=5.0)
            return True
        except Exception:
            await self.disconnect(websocket)
            return False

    async def broadcast(self, message: dict[str, Any]) -> None:
        async with self._lock:
            clients = list(self._clients.items())
        dead: list[WebSocket] = []
        for websocket, lock in clients:
            try:
                async with lock:
                    await asyncio.wait_for(websocket.send_json(message), timeout=5.0)
            except Exception:
                dead.append(websocket)
        for websocket in dead:
            await self.disconnect(websocket)

    async def broadcast_many(self, messages: list[dict[str, Any]]) -> None:
        for message in messages:
            await self.broadcast(message)


class MqttBridge:
    """mTLS Mosquitto bridge using the least-privilege `webui` certificate."""

    def __init__(
        self,
        controller: TwinController,
        manager: ConnectionManager,
        *,
        host: str,
        port: int,
        certs_dir: Path,
        cert_name: str = "webui",
        client_id: str = "smartgrid-webui",
    ) -> None:
        self.controller = controller
        self.manager = manager
        self.host = host
        self.port = port
        self.certs_dir = certs_dir
        self.cert_name = cert_name
        self.client_id = client_id
        self._client: mqtt.Client | None = None
        self._connected = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None

    @property
    def connected(self) -> bool:
        return self._client is not None and self._connected.is_set()

    def _schedule(self, messages: list[dict[str, Any]]) -> None:
        if not messages:
            return
        loop = self._loop
        if loop is None or loop.is_closed() or not loop.is_running():
            return
        try:
            future = asyncio.run_coroutine_threadsafe(
                self.manager.broadcast_many(messages), loop
            )
        except RuntimeError:
            return

        def _report_exception(fut: Any) -> None:
            try:
                fut.result()
            except Exception as exc:  # pragma: no cover - defensive logging
                LOGGER.debug("broadcast failed: %s", exc)

        future.add_done_callback(_report_exception)

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        ca_path = self.certs_dir / "ca.crt"
        cert_path = self.certs_dir / f"{self.cert_name}.crt"
        key_path = self.certs_dir / f"{self.cert_name}.key"
        missing = [str(p) for p in (ca_path, cert_path, key_path) if not p.exists()]
        if missing:
            message = "missing certificate file(s): " + ", ".join(missing)
            LOGGER.error("MQTT bridge disabled: %s", message)
            self._schedule([self.controller.set_mqtt_status(False, message)])
            return

        if hasattr(mqtt, "CallbackAPIVersion"):
            client = mqtt.Client(
                mqtt.CallbackAPIVersion.VERSION2,
                client_id=self.client_id,
                protocol=mqtt.MQTTv311,
            )
        else:  # pragma: no cover - paho-mqtt 1.x fallback
            client = mqtt.Client(client_id=self.client_id, protocol=mqtt.MQTTv311)

        # Local development only: MQTT_TLS=0 talks plain TCP to a local broker.
        # Production / Docker Compose keep mTLS (the default).
        if os.getenv("MQTT_TLS", "1").strip() == "0":
            LOGGER.warning("MQTT_TLS=0: plain TCP (local dev only, not for deployment)")
        else:
            client.tls_set(
                ca_certs=str(ca_path),
                certfile=str(cert_path),
                keyfile=str(key_path),
                tls_version=ssl.PROTOCOL_TLS_CLIENT,
            )
            client.tls_insecure_set(False)
        client.reconnect_delay_set(min_delay=1, max_delay=10)
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        self._client = client

        try:
            client.connect_async(self.host, self.port, keepalive=60)
            client.loop_start()
            LOGGER.info(
                "MQTT bridge connecting to %s:%s as cert CN=%s",
                self.host,
                self.port,
                self.cert_name,
            )
        except Exception as exc:
            self._client = None
            message = f"MQTT start failed: {exc}"
            LOGGER.error(message)
            self._schedule([self.controller.set_mqtt_status(False, message)])

    async def stop(self) -> None:
        client = self._client
        self._client = None
        self._connected.clear()
        if client is not None:
            try:
                client.disconnect()
            except Exception:
                pass
            try:
                client.loop_stop()
            except Exception:
                pass
        self.controller.set_mqtt_status(False, None)

    def _on_connect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        failed = bool(getattr(reason_code, "is_failure", reason_code != 0))
        if failed:
            self._connected.clear()
            message = f"MQTT connect refused: {reason_code}"
            LOGGER.error(message)
            self._schedule([self.controller.set_mqtt_status(False, message)])
            return
        self._connected.set()
        LOGGER.info("MQTT connected to %s:%s", self.host, self.port)
        try:
            client.subscribe(
                [
                    (TELEMETRY_TOPIC, 1),
                    (STATUS_TOPIC, 1),
                    (REPORTED_TOPIC, 1),
                ]
            )
        except Exception as exc:
            LOGGER.error("MQTT subscribe failed: %s", exc)
        self._schedule([self.controller.set_mqtt_status(True, None)])

    def _on_disconnect(self, client: mqtt.Client, userdata: Any, *args: Any) -> None:
        self._connected.clear()
        # paho v2: (flags, reason_code, properties); paho v1: (rc,)
        reason = args[1] if len(args) >= 2 else (args[0] if args else "")
        is_failure = bool(getattr(reason, "is_failure", False))
        if getattr(reason, "value", None) == 0 or reason == 0:
            is_failure = False
        message = f"disconnected: {reason}" if is_failure else None
        LOGGER.warning("MQTT disconnected (%s)", reason)
        self._schedule([self.controller.set_mqtt_status(False, message)])

    def _on_message(
        self, client: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage
    ) -> None:
        parts = msg.topic.split("/")
        if len(parts) < 3 or parts[0] != "microgrid":
            return
        zone = parts[1]
        if zone not in ZONES:
            return
        suffix = "/".join(parts[2:])
        try:
            raw_text = msg.payload.decode("utf-8")
        except UnicodeDecodeError:
            LOGGER.warning("invalid UTF-8 on %s", msg.topic)
            return
        try:
            payload: Any = json.loads(raw_text)
        except json.JSONDecodeError:
            # Status may be published as a plain string without JSON quotes.
            if suffix == "status":
                payload = raw_text
            else:
                LOGGER.warning("invalid JSON on %s", msg.topic)
                return

        if suffix == "telemetry":
            if not isinstance(payload, dict):
                return
            messages = self.controller.handle_telemetry(zone, payload)
        elif suffix == "status":
            if isinstance(payload, str):
                status = payload
            elif isinstance(payload, dict):
                status = str(payload.get("status", ""))
            else:
                status = str(payload)
            messages = self.controller.handle_status(zone, status)
        elif suffix == "shadow/reported":
            if not isinstance(payload, dict):
                return
            messages = self.controller.handle_reported(zone, payload)
        else:
            return
        self._schedule(messages)

    async def publish_desired(self, zone: str, payload: dict[str, Any]) -> None:
        if not self.connected or self._client is None:
            raise RuntimeError("MQTT broker is not connected")
        topic = DESIRED_TOPIC_TEMPLATE.format(zone=zone)
        data = json.dumps(payload)
        await asyncio.to_thread(self._publish_sync, topic, data)

    def _publish_sync(self, topic: str, data: str) -> None:
        client = self._client
        if client is None:
            raise RuntimeError("MQTT client is not initialised")
        info = client.publish(topic, payload=data, qos=2, retain=True)
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            raise RuntimeError(f"MQTT publish failed: rc={info.rc}")
        try:
            info.wait_for_publish(timeout=5.0)
        except TypeError:  # pragma: no cover - paho-mqtt 1.x fallback
            info.wait_for_publish()
        if not info.is_published():
            raise RuntimeError("MQTT publish did not complete before timeout")


# ----------------------------------------------------------------------
# Application wiring
# ----------------------------------------------------------------------
mqtt_host = _resolve_mqtt_host()
mqtt_port = _resolve_mqtt_port()
certs_dir = _resolve_certs_dir()
cert_name = os.getenv("MQTT_CERT_NAME", "webui").strip() or "webui"
client_id = os.getenv("MQTT_CLIENT_ID", f"smartgrid-webui-{os.getpid()}").strip()

controller = TwinController(mqtt_host=mqtt_host, mqtt_port=mqtt_port)
manager = ConnectionManager()
bridge = MqttBridge(
    controller,
    manager,
    host=mqtt_host,
    port=mqtt_port,
    certs_dir=certs_dir,
    cert_name=cert_name,
    client_id=client_id,
)
_command_lock = asyncio.Lock()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await bridge.start()
    try:
        yield
    finally:
        await bridge.stop()


app = FastAPI(
    title="SmartGrid-Twin WebUI",
    description="Live WebSocket digital-twin backend for the SmartGrid-Twin 3-zone microgrid.",
    version="1.0.0",
    lifespan=lifespan,
)
app.state.controller = controller
app.state.manager = manager
app.state.bridge = bridge

if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


async def execute_desired_command(
    zone: str, breakers: dict[str, bool], mode: str
) -> dict[str, Any]:
    if zone not in ZONES:
        raise ValueError(f"unknown zone '{zone}'; allowed: {', '.join(ZONES)}")
    async with _command_lock:
        payload = controller.build_desired_payload(zone, breakers, mode)
        try:
            await bridge.publish_desired(zone, payload)
        except Exception as exc:
            raise RuntimeError(str(exc)) from exc
        messages, result = controller.apply_sent_desired(zone, payload)
        await manager.broadcast_many(messages)
        return result


@app.get("/")
async def root():
    index_path = STATIC_DIR / "index.html"
    if index_path.exists():
        return FileResponse(index_path)
    return JSONResponse(
        {
            "service": "smartgrid-twin-webui",
            "status": "backend-ready",
            "frontend": "webui/static/index.html not present yet (Step 8)",
            "websocket": "/ws",
            "endpoints": {
                "health": "/api/health",
                "state": "/api/state",
                "desired": "POST /api/zones/{zone}/desired",
            },
        }
    )


@app.get("/api/health")
async def health():
    connected = bridge.connected
    return {
        "status": "ok" if connected else "degraded",
        "service": "smartgrid-twin-webui",
        "mqtt_connected": connected,
        "mqtt_host": mqtt_host,
        "mqtt_port": mqtt_port,
        "certs_dir": str(certs_dir),
        "cert_name": cert_name,
        "zones": list(ZONES),
        "connected_clients": manager.count,
        "timestamp": _utc_iso(),
    }


@app.get("/api/state")
async def state():
    return controller.snapshot()


@app.get("/api/zones/{zone}")
async def zone_state(zone: str):
    if zone not in ZONES:
        raise HTTPException(status_code=404, detail=f"unknown zone '{zone}'")
    return controller.zone_snapshot(zone)


@app.post("/api/zones/{zone}/desired")
async def set_desired(zone: str, command: DesiredCommand):
    if zone not in ZONES:
        raise HTTPException(
            status_code=404,
            detail=f"unknown zone '{zone}'; allowed: {', '.join(ZONES)}",
        )
    try:
        result = await execute_desired_command(zone, command.breakers, command.mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"ok": True, **result}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        await manager.send_to(
            websocket, {"type": "snapshot", "data": controller.snapshot()}
        )
        while True:
            raw = await websocket.receive_text()
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                await manager.send_to(
                    websocket,
                    {"type": "error", "message": "invalid JSON message"},
                )
                continue
            if not isinstance(message, dict):
                await manager.send_to(
                    websocket,
                    {"type": "error", "message": "message must be a JSON object"},
                )
                continue
            msg_type = str(message.get("type", "")).lower()
            if msg_type == "ping":
                await manager.send_to(
                    websocket, {"type": "pong", "ts": int(time.time())}
                )
                continue
            if msg_type in ("desired", "command", "set_desired"):
                zone = str(message.get("zone", ""))
                try:
                    command = DesiredCommand(
                        breakers=message.get("breakers") or {},
                        mode=message.get("mode", "MANUAL"),
                    )
                    result = await execute_desired_command(
                        zone, command.breakers, command.mode
                    )
                    await manager.send_to(
                        websocket,
                        {
                            "type": "ack",
                            "action": "desired",
                            "zone": zone,
                            "desired": result["desired"],
                            "ts": int(time.time()),
                        },
                    )
                except Exception as exc:
                    await manager.send_to(
                        websocket,
                        {"type": "error", "action": "desired", "message": str(exc)},
                    )
                continue
            await manager.send_to(
                websocket,
                {"type": "error", "message": f"unknown message type '{msg_type}'"},
            )
    except WebSocketDisconnect:
        pass
    except Exception as exc:  # pragma: no cover - defensive websocket logging
        LOGGER.warning("WebSocket error: %s", exc)
    finally:
        await manager.disconnect(websocket)
