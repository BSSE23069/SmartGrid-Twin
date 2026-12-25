#!/usr/bin/env python3
"""Multi-zone smart-grid physics simulator for SmartGrid-Twin (Role 2).

Generates realistic 3-zone telemetry (solar generation curve, diurnal load with
surges, battery SoC energy balance, voltage/current/temperature, load-shedding
FSM state, breaker states, TinyML surge risk) and posts it to the gateway over
CoAP ``POST /telemetry``. This lets the entire Docker Compose stack show live,
moving dashboards with one command even when Wokwi / physical ESP32 nodes are
not running.

Supports deterministic seeding and configurable packet-loss injection for the
network protocol benchmark.
"""

from __future__ import annotations

import asyncio
import logging
import math
import random
import time
from typing import Any, Awaitable, Callable

import aiocoap

from schema import BREAKERS, ZONES, encode_payload

LOGGER = logging.getLogger("smartgrid.gateway.simulator")

# 240 simulated ticks represent one full 24-hour solar/load cycle.
TICKS_PER_DAY = 240
BATTERY_CAPACITY_KWH = 12.0
ZONE_PROFILES: dict[str, dict[str, float]] = {
    "zone1": {"load_scale": 1.00, "solar_scale": 1.10, "soc_init": 68.0},
    "zone2": {"load_scale": 0.78, "solar_scale": 0.95, "soc_init": 74.0},
    "zone3": {"load_scale": 1.22, "solar_scale": 0.85, "soc_init": 55.0},
}


class CoapSender:
    """Reusable aiocoap client context for ``POST /telemetry``."""

    def __init__(self, host: str = "127.0.0.1", port: int = 5683, timeout: float = 3.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self._context: aiocoap.Context | None = None

    async def __aenter__(self) -> "CoapSender":
        self._context = await aiocoap.Context.create_client_context()
        return self

    async def __aexit__(self, *_exc: object) -> None:
        if self._context is not None:
            await self._context.shutdown()
            self._context = None

    async def post(self, payload: bytes, fmt: str) -> str:
        if self._context is None:
            raise RuntimeError("CoapSender must be used as an async context manager")
        request = aiocoap.Message(
            code=aiocoap.POST,
            uri=f"coap://{self.host}:{self.port}/telemetry",
            payload=payload,
        )
        request.opt.content_format = 60 if fmt == "cbor" else 50
        response = await asyncio.wait_for(
            self._context.request(request).response, timeout=self.timeout
        )
        return str(response.code)


class ZoneSimulator:
    """Deterministic per-zone physics model and CoAP send loop."""

    def __init__(
        self,
        zones: tuple[str, ...] = ZONES,
        *,
        interval: float = 1.0,
        packet_loss: float = 0.0,
        seed: int | None = 42,
        fmt: str = "json",
        ticks_per_day: int = TICKS_PER_DAY,
        desired_provider: Callable[[str], dict[str, Any] | None] | None = None,
    ) -> None:
        if fmt not in ("json", "cbor"):
            raise ValueError(f"unsupported format '{fmt}'")
        if not 0.0 <= packet_loss <= 1.0:
            raise ValueError("packet_loss must be in [0.0, 1.0]")
        self.zones = zones
        self.interval = interval
        self.packet_loss = packet_loss
        self.rng = random.Random(seed)
        self.fmt = fmt
        self.ticks_per_day = ticks_per_day
        self.desired_provider = desired_provider
        self._tick = 0
        self._seq = {zone: 0 for zone in zones}
        self._soc = {
            zone: ZONE_PROFILES.get(zone, ZONE_PROFILES["zone1"])["soc_init"]
            for zone in zones
        }
        self._surge = {zone: 0.0 for zone in zones}
        self.dropped = 0
        self.sent = 0

    def sample(self, zone: str, *, ts: int | None = None) -> dict[str, Any]:
        """Advance the physics model one tick and return a canonical telemetry dict."""
        profile = ZONE_PROFILES.get(zone, ZONE_PROFILES["zone1"])
        phase = (self._tick % self.ticks_per_day) / self.ticks_per_day  # 0..1

        # Daylight solar curve peaking at phase 0.5 (noon); smooth clipped sine.
        daylight = max(0.0, math.sin(math.pi * (phase - 0.15) / 0.70))
        solar_kw = round(
            daylight * 6.4 * profile["solar_scale"] * self.rng.uniform(0.94, 1.04), 3
        )

        # Diurnal load: morning/evening peaks + stochastic surge events.
        diurnal = (
            0.55
            + 0.35 * math.exp(-((phase - 0.30) / 0.10) ** 2)
            + 0.50 * math.exp(-((phase - 0.78) / 0.11) ** 2)
        )
        self._surge[zone] *= 0.72
        if self.rng.random() < 0.06:
            self._surge[zone] = self.rng.uniform(1.2, 3.4)
        load_kw = round(
            max(0.4, (diurnal * 4.2 + self._surge[zone] + self.rng.uniform(-0.25, 0.25)) * profile["load_scale"]),
            3,
        )

        # Battery energy balance over one simulated tick (24h / ticks_per_day).
        hours_per_tick = 24.0 / self.ticks_per_day
        net_kw = solar_kw - load_kw
        soc = self._soc[zone] + (net_kw * hours_per_tick / BATTERY_CAPACITY_KWH) * 100.0
        soc = max(5.0, min(100.0, soc))
        self._soc[zone] = soc

        # Grid imports whatever solar + battery cannot cover (and charges when surplus).
        grid_import_kw = round(max(0.0, load_kw - solar_kw - (soc - 5.0) / 100.0 * 4.0), 3)
        voltage_v = round(230.0 - 1.15 * load_kw + self.rng.uniform(-1.2, 1.2), 2)
        current_a = round(load_kw * 1000.0 / max(voltage_v, 1.0), 2)
        temp_c = round(
            27.0 + 0.85 * load_kw + 0.35 * grid_import_kw + self.rng.uniform(-0.6, 0.6), 2
        )

        risk = min(
            1.0,
            max(
                0.0,
                0.06
                + 0.075 * max(0.0, load_kw - 4.5)
                + 0.008 * max(0.0, 35.0 - soc)
                + 0.02 * self._surge[zone],
            ),
        )

        # Non-blocking load-shedding FSM state + resulting breaker state.
        if soc < 15.0 or load_kw > 10.0:
            fsm_state = "CRITICAL_ISOLATION"
            breakers = {"critical": True, "hvac": False, "ev_charger": False}
        elif load_kw > 7.5 or soc < 25.0 or risk > 0.80:
            fsm_state = "SHEDDING"
            breakers = {"critical": True, "hvac": False, "ev_charger": False}
        elif soc < 35.0 or load_kw > 6.2 or risk > 0.60:
            fsm_state = "WARNING"
            breakers = {"critical": True, "hvac": True, "ev_charger": False}
        elif soc > 60.0 and load_kw < 4.8:
            fsm_state = "RECOVERY"
            breakers = {name: True for name in BREAKERS}
        else:
            fsm_state = "NORMAL"
            breakers = {name: True for name in BREAKERS}

        # Apply any commanded shadow/desired breaker state so that a WebUI /
        # Node-RED toggle visibly converges in telemetry and clears the delta.
        if self.desired_provider is not None:
            desired = self.desired_provider(zone)
            if desired is not None:
                commanded = desired.get("breakers", {})
                breakers = {
                    name: (True if name == "critical" else bool(commanded.get(name, breakers[name])))
                    for name in BREAKERS
                }
                if breakers != {name: True for name in BREAKERS} and fsm_state == "NORMAL":
                    fsm_state = "SHEDDING"

        self._seq[zone] += 1
        return {
            "device_id": f"esp32-node{zone[-2:]}",
            "zone": zone,
            "seq": self._seq[zone],
            "ts": int(time.time()) if ts is None else ts,
            "solar_kw": solar_kw,
            "load_kw": load_kw,
            "grid_import_kw": grid_import_kw,
            "battery_soc": round(soc, 2),
            "voltage_v": voltage_v,
            "current_a": current_a,
            "temp_c": temp_c,
            "fsm_state": fsm_state,
            "breakers": breakers,
            "tinyml_risk": round(risk, 3),
            "payload_fmt": self.fmt,
        }

    def tick_all(self, *, ts: int | None = None) -> list[tuple[str, bytes, str]]:
        """Produce one encoded telemetry frame per zone (advances global tick)."""
        frames: list[tuple[str, bytes, str]] = []
        for zone in self.zones:
            payload = self.sample(zone, ts=ts)
            frames.append((zone, encode_payload(payload, self.fmt), self.fmt))
        self._tick += 1
        return frames

    async def run(
        self,
        send: Callable[[str, bytes, str], Awaitable[Any]],
        *,
        stop: asyncio.Event | None = None,
        max_ticks: int | None = None,
    ) -> None:
        """Continuously send zone telemetry through ``send`` (CoAP by default)."""
        ticks = 0
        while stop is None or not stop.is_set():
            for zone, body, fmt in self.tick_all():
                if self.packet_loss > 0 and self.rng.random() < self.packet_loss:
                    self.dropped += 1
                    LOGGER.debug("simulated packet loss for %s", zone)
                    continue
                try:
                    await send(zone, body, fmt)
                    self.sent += 1
                except Exception as exc:  # noqa: BLE001 - simulator never dies on one UDP loss
                    self.dropped += 1
                    LOGGER.warning("CoAP send failed for %s: %s", zone, exc)
            ticks += 1
            if max_ticks is not None and ticks >= max_ticks:
                return
            if stop is not None:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=self.interval)
                except asyncio.TimeoutError:
                    pass
            else:
                await asyncio.sleep(self.interval)
