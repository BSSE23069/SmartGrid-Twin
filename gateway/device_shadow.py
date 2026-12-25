#!/usr/bin/env python3
"""Device Shadow / Digital Twin engine for the CoAP/MQTT edge gateway.

Tracks the last commanded ``desired`` state (from MQTT ``shadow/desired``),
the last physical ``reported`` state (from CoAP telemetry), the resulting
``delta``, and a monotonically increasing shadow ``version``.

Conflict policy (documented for the IEEE report):
  * ``desired`` writes are order-checked by ``version``: a lower version than
    the currently applied command is rejected as stale.
  * Equal-version writes with identical breakers/mode are deduplicated.
  * Equal-version writes with different breakers are resolved by latest
    ``ts`` (tie -> higher source priority ``nodered`` > ``webui`` > ``gateway``)
    and counted as a conflict.
  * The reported version advances only once the reported breaker state matches
    the desired breaker state, so a delta can never be silently cleared.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from schema import BREAKERS, ZONES, SchemaError, validate_desired

SOURCE_PRIORITY = {"gateway": 0, "webui": 1, "nodered": 2}


class DeviceShadow:
    """Thread-safe desired/reported shadow store for all microgrid zones."""

    def __init__(self, zones: tuple[str, ...] = ZONES, fw_version: str = "1.0.0") -> None:
        self._lock = threading.RLock()
        self.fw_version = fw_version
        self._zones: dict[str, dict[str, Any]] = {zone: self._empty() for zone in zones}
        self._conflicts = 0
        self._stale_writes = 0

    @staticmethod
    def _empty() -> dict[str, Any]:
        return {
            "desired_version": 0,
            "desired_ts": 0,
            "desired_source": "gateway",
            "desired_mode": "AUTO_SHED",
            "desired_breakers": {name: True for name in BREAKERS},
            "reported_version": 0,
            "reported_ts": 0,
            "reported_fsm_state": "NORMAL",
            "reported_breakers": {name: True for name in BREAKERS},
            "has_desired": False,
            "has_reported": False,
        }

    @staticmethod
    def _delta_breakers(state: dict[str, Any]) -> dict[str, bool]:
        return {
            name: state["desired_breakers"][name] != state["reported_breakers"][name]
            for name in BREAKERS
        }

    def _is_delta(self, state: dict[str, Any]) -> bool:
        return any(self._delta_breakers(state).values())

    def update_desired(self, zone: str, raw: dict[str, Any]) -> dict[str, Any] | None:
        """Apply an incoming ``shadow/desired`` command; return effective command.

        Returns ``None`` if the command was stale (older version than currently
        applied), in which case no state mutation occurs.
        """
        if zone not in self._zones:
            raise SchemaError(f"unknown zone '{zone}'")
        desired = validate_desired(raw)

        with self._lock:
            state = self._zones[zone]
            same_state = (
                state["desired_breakers"] == desired["breakers"]
                and state["desired_mode"] == desired["mode"]
            )
            if state["has_desired"] and desired["version"] < state["desired_version"]:
                self._stale_writes += 1
                return None
            if state["has_desired"] and desired["version"] == state["desired_version"]:
                if same_state:
                    return self._desired_payload(zone, state)
                old_priority = SOURCE_PRIORITY.get(state["desired_source"], 0)
                new_priority = SOURCE_PRIORITY.get(desired["source"], 0)
                wins = (desired["ts"], new_priority) >= (state["desired_ts"], old_priority)
                self._conflicts += 1
                if not wins:
                    return self._desired_payload(zone, state)
                # Conflict winner bumps the monotonic version to signal a new command.
                version = state["desired_version"] + 1
            else:
                version = max(desired["version"], state["desired_version"] + 1)

            state["desired_version"] = version
            state["desired_ts"] = desired["ts"]
            state["desired_source"] = desired["source"]
            state["desired_mode"] = desired["mode"]
            state["desired_breakers"] = dict(desired["breakers"])
            state["has_desired"] = True
            return self._desired_payload(zone, state)

    def update_reported(self, zone: str, telemetry: dict[str, Any]) -> dict[str, Any] | None:
        """Update reported state from a canonical telemetry payload.

        Returns a canonical ``shadow/reported`` dictionary when the reported
        view changed (or when a delta is still pending), else ``None``.
        """
        if zone not in self._zones:
            raise SchemaError(f"unknown zone '{zone}'")
        breakers = {name: bool(telemetry["breakers"][name]) for name in BREAKERS}
        fsm_state = str(telemetry.get("fsm_state", "NORMAL"))
        ts = int(telemetry.get("ts", int(time.time())))

        with self._lock:
            state = self._zones[zone]
            # No desired command yet: the physical state *is* the baseline,
            # so there is nothing to reconcile (delta must be False).
            if not state["has_desired"]:
                state["desired_breakers"] = dict(breakers)
                state["desired_ts"] = ts

            changed = (
                not state["has_reported"]
                or state["reported_breakers"] != breakers
                or state["reported_fsm_state"] != fsm_state
            )
            state["reported_breakers"] = breakers
            state["reported_fsm_state"] = fsm_state
            state["reported_ts"] = ts
            state["has_reported"] = True

            delta = self._is_delta(state)
            if not delta:
                state["reported_version"] = max(state["reported_version"], state["desired_version"])
            return self._reported_payload(zone, state, force=changed or delta)

    @staticmethod
    def _desired_payload(zone: str, state: dict[str, Any]) -> dict[str, Any]:
        return {
            "version": state["desired_version"],
            "ts": state["desired_ts"],
            "source": state["desired_source"],
            "mode": state["desired_mode"],
            "breakers": dict(state["desired_breakers"]),
            "zone": zone,
        }

    def _reported_payload(
        self, zone: str, state: dict[str, Any], *, force: bool = False
    ) -> dict[str, Any] | None:
        delta = self._is_delta(state)
        # Cache the last emitted reported payload on the state to avoid flooding
        # retained MQTT messages with byte-identical data on every telemetry frame.
        last = state.get("_last_reported")
        payload = {
            "version": state["reported_version"],
            "ts": state["reported_ts"],
            "fsm_state": state["reported_fsm_state"],
            "breakers": dict(state["reported_breakers"]),
            "delta": delta,
            "fw_version": self.fw_version,
        }
        if not force and last == payload:
            return None
        state["_last_reported"] = dict(payload)
        return payload

    def get_shadow(self, zone: str) -> dict[str, Any]:
        """Return the CoAP ``GET /shadow`` representation for a zone."""
        if zone not in self._zones:
            raise SchemaError(f"unknown zone '{zone}'")
        with self._lock:
            state = self._zones[zone]
            return {
                "zone": zone,
                "version": state["desired_version"],
                "ts": state["desired_ts"],
                "source": state["desired_source"],
                "mode": state["desired_mode"],
                "breakers": dict(state["desired_breakers"]),
                "delta": self._is_delta(state),
                "delta_breakers": self._delta_breakers(state),
                "reported": {
                    "version": state["reported_version"],
                    "ts": state["reported_ts"],
                    "fsm_state": state["reported_fsm_state"],
                    "breakers": dict(state["reported_breakers"]),
                    "fw_version": self.fw_version,
                },
            }

    def has_reported(self, zone: str) -> bool:
        if zone not in self._zones:
            return False
        with self._lock:
            return bool(self._zones[zone]["has_reported"])

    def has_delta(self, zone: str) -> bool:
        if zone not in self._zones:
            return False
        with self._lock:
            return self._is_delta(self._zones[zone])

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "conflicts": self._conflicts,
                "stale_writes": self._stale_writes,
                "pending_deltas": sum(1 for zone in self._zones if self._is_delta(self._zones[zone])),
            }
