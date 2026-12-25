#!/usr/bin/env python3
"""Frozen telemetry / shadow schema validation for the CoAP/MQTT edge gateway.

The field names, allowed enums and ranges come from
``docs/INTERFACE_CONTRACT.md`` (FROZEN v1.0). Both JSON and CBOR payloads are
decoded into the exact same canonical Python dictionary so that downstream
MQTT publishing is format-agnostic.
"""

from __future__ import annotations

import json
import math
import time
from typing import Any

import cbor2

ZONES = ("zone1", "zone2", "zone3")
BREAKERS = ("critical", "hvac", "ev_charger")
FSM_STATES = ("NORMAL", "WARNING", "SHEDDING", "CRITICAL_ISOLATION", "RECOVERY")
PAYLOAD_FMTS = ("json", "cbor")
MODES = ("AUTO_SHED", "MANUAL")
SOURCES = ("webui", "nodered", "gateway")

TELEMETRY_NUMERIC_FIELDS = (
    "solar_kw",
    "load_kw",
    "grid_import_kw",
    "battery_soc",
    "voltage_v",
    "current_a",
    "temp_c",
    "tinyml_risk",
)


class SchemaError(ValueError):
    """Raised when a CoAP or MQTT payload violates the interface contract."""


def decode_payload(body: bytes, content_format: int | None = None) -> tuple[dict[str, Any], str]:
    """Auto-detect CBOR vs JSON and return ``(canonical_dict, payload_fmt)``.

    CoAP Content-Format 60 = application/cbor, 50 = application/json,
    0 = text/plain. When the format is not declared, CBOR is attempted first
    because JSON never begins with a CBOR map/array major type (0xA0..0xBF or
    0x80..0x9F); otherwise JSON is parsed.
    """
    if not body:
        raise SchemaError("empty payload")

    looks_cbor = content_format == 60 or (
        content_format is None and (0x80 <= body[0] <= 0xBF)
    )
    if content_format not in (None, 50, 0, 60):
        raise SchemaError(f"unsupported CoAP content-format: {content_format}")

    if looks_cbor:
        try:
            decoded = cbor2.loads(body)
        except Exception as exc:  # noqa: BLE001 - cbor2 raises varied errors
            raise SchemaError(f"invalid CBOR payload: {exc}") from exc
        fmt = "cbor"
    else:
        try:
            decoded = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SchemaError(f"invalid JSON payload: {exc}") from exc
        fmt = "json"

    if not isinstance(decoded, dict):
        raise SchemaError("payload must be a JSON/CBOR object")
    return decoded, fmt


def _finite_number(value: Any, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise SchemaError(f"field '{name}' must be numeric") from exc
    if not math.isfinite(number):
        raise SchemaError(f"field '{name}' must be finite")
    return number


def _int_field(value: Any, name: str, *, minimum: int = 0) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise SchemaError(f"field '{name}' must be an integer") from exc
    if number < minimum:
        raise SchemaError(f"field '{name}' must be >= {minimum}")
    return number


def validate_telemetry(raw: dict[str, Any], *, detected_fmt: str | None = None) -> dict[str, Any]:
    """Validate and normalise a canonical telemetry payload.

    Required keys match the firmware ``codec.cpp`` encoder. ``ts`` and
    ``payload_fmt`` may be filled in by the gateway when omitted by a
    constrained node; all sensor and breaker fields are mandatory.
    """
    missing = [key for key in TELEMETRY_NUMERIC_FIELDS if key not in raw]
    missing += [key for key in ("device_id", "zone", "seq", "fsm_state", "breakers") if key not in raw]
    if missing:
        raise SchemaError(f"missing required telemetry field(s): {', '.join(missing)}")

    zone = str(raw["zone"]).strip()
    if zone not in ZONES:
        raise SchemaError(f"unknown zone '{zone}'; expected one of {', '.join(ZONES)}")

    device_id = str(raw["device_id"]).strip()
    if not device_id or len(device_id) > 64:
        raise SchemaError("device_id must be 1..64 characters")

    fsm_state = str(raw["fsm_state"]).strip().upper()
    if fsm_state not in FSM_STATES:
        raise SchemaError(f"invalid fsm_state '{fsm_state}'; expected one of {', '.join(FSM_STATES)}")

    breakers = raw["breakers"]
    if not isinstance(breakers, dict):
        raise SchemaError("field 'breakers' must be an object")
    missing_breakers = [name for name in BREAKERS if name not in breakers]
    if missing_breakers:
        raise SchemaError(f"missing breaker(s): {', '.join(missing_breakers)}")

    canonical: dict[str, Any] = {
        "device_id": device_id,
        "zone": zone,
        "seq": _int_field(raw["seq"], "seq"),
        "ts": _int_field(raw.get("ts", int(time.time())), "ts"),
        "fsm_state": fsm_state,
        "breakers": {name: bool(breakers[name]) for name in BREAKERS},
        "payload_fmt": str(raw.get("payload_fmt", detected_fmt or "json")).lower(),
    }
    if canonical["payload_fmt"] not in PAYLOAD_FMTS:
        raise SchemaError(
            f"invalid payload_fmt '{canonical['payload_fmt']}'; expected one of {', '.join(PAYLOAD_FMTS)}"
        )
    if detected_fmt and canonical["payload_fmt"] != detected_fmt:
        # The wire encoding is authoritative for the payload_fmt marker.
        canonical["payload_fmt"] = detected_fmt

    for field in TELEMETRY_NUMERIC_FIELDS:
        canonical[field] = _finite_number(raw[field], field)

    if not 0.0 <= canonical["battery_soc"] <= 100.0:
        raise SchemaError("battery_soc out of range [0, 100]")
    if not 0.0 <= canonical["tinyml_risk"] <= 1.0:
        raise SchemaError("tinyml_risk out of range [0, 1]")
    if canonical["solar_kw"] < 0 or canonical["load_kw"] < 0 or canonical["grid_import_kw"] < 0:
        raise SchemaError("power fields must be >= 0")
    if canonical["voltage_v"] < 0 or canonical["current_a"] < 0 or canonical["temp_c"] < -50:
        raise SchemaError("sensor measurement out of physical range")

    return canonical


def validate_desired(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate a ``microgrid/{zone}/shadow/desired`` command."""
    if not isinstance(raw, dict):
        raise SchemaError("desired shadow must be an object")
    version = _int_field(raw.get("version", 0), "version")
    ts = _int_field(raw.get("ts", int(time.time())), "ts")
    source = str(raw.get("source", "webui")).strip().lower()
    if source not in SOURCES:
        raise SchemaError(f"invalid source '{source}'; expected one of {', '.join(SOURCES)}")
    mode = str(raw.get("mode", "AUTO_SHED")).strip().upper()
    if mode not in MODES:
        raise SchemaError(f"invalid mode '{mode}'; expected one of {', '.join(MODES)}")
    breakers = raw.get("breakers")
    if not isinstance(breakers, dict):
        raise SchemaError("field 'breakers' must be an object")
    return {
        "version": version,
        "ts": ts,
        "source": source,
        "mode": mode,
        "breakers": {name: bool(breakers.get(name, True)) for name in BREAKERS},
    }


def encode_payload(payload: dict[str, Any], fmt: str) -> bytes:
    """Encode a canonical dict for CoAP/MQTT transport."""
    if fmt == "cbor":
        return cbor2.dumps(payload)
    if fmt == "json":
        return json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    raise SchemaError(f"unsupported payload_fmt '{fmt}'")
