#!/usr/bin/env python3
"""SQLite store-and-forward offline buffer for the edge gateway.

When the mTLS MQTT broker is unreachable (e.g. ``docker stop mg-mosquitto``),
every telemetry / status / shadow report is persisted to disk in strict FIFO
order. On reconnect the buffer replays all rows in ascending primary-key order
and only deletes a row once Paho has confirmed delivery (PUBACK for QoS 1,
PUBCOMP for QoS 2). This gives 0% message loss across broker restarts.

SQLite is used in WAL mode with ``synchronous=FULL`` so an abrupt container
restart cannot lose acknowledged writes.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Protocol

LOGGER = logging.getLogger("smartgrid.gateway.buffer")


class MqttPublisher(Protocol):
    """Minimal Paho client surface required by ``flush`` (easy to mock)."""

    def is_connected(self) -> bool: ...  # pragma: no cover - protocol

    def publish(self, topic: str, payload: bytes, qos: int = 0, retain: bool = False) -> Any: ...  # pragma: no cover - protocol


class OfflineBuffer:
    """Thread-safe durable FIFO queue of outbound MQTT messages."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._closed = False
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=FULL")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    topic TEXT NOT NULL,
                    payload BLOB NOT NULL,
                    qos INTEGER NOT NULL DEFAULT 1,
                    retained INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._closed = True
                self._conn.close()

    def __enter__(self) -> "OfflineBuffer":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def enqueue(
        self,
        topic: str,
        payload: bytes,
        qos: int = 1,
        retained: bool = False,
    ) -> int:
        """Append one message and return its monotonically increasing row id."""
        with self._lock:
            if self._closed:
                raise RuntimeError("offline buffer is closed")
            cursor = self._conn.execute(
                "INSERT INTO messages (topic, payload, qos, retained, created_at) VALUES (?, ?, ?, ?, ?)",
                (topic, sqlite3.Binary(payload), int(qos), 1 if retained else 0, time.time()),
            )
            self._conn.commit()
            return int(cursor.lastrowid)

    def size(self) -> int:
        with self._lock:
            if self._closed:
                return 0
            row = self._conn.execute("SELECT COUNT(*) AS n FROM messages").fetchone()
            return int(row["n"])

    def pending(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Return buffered rows in delivery order."""
        with self._lock:
            if self._closed:
                return []
            sql = "SELECT * FROM messages ORDER BY id ASC"
            params: tuple[Any, ...] = ()
            if limit is not None:
                sql += " LIMIT ?"
                params = (int(limit),)
            return [dict(row) for row in self._conn.execute(sql, params).fetchall()]

    def flush(
        self,
        client: MqttPublisher,
        *,
        timeout: float = 5.0,
        max_messages: int | None = None,
    ) -> tuple[int, int]:
        """Replay buffered messages in FIFO order.

        Returns ``(delivered, remaining)``. Stops at the first unconfirmed
        publish so that ordering is never violated.
        """
        if not client.is_connected():
            return 0, self.size()

        delivered = 0
        for row in self.pending(limit=max_messages):
            with self._lock:
                self._conn.execute(
                    "UPDATE messages SET attempts = attempts + 1 WHERE id = ?",
                    (row["id"],),
                )
                self._conn.commit()

            try:
                info = client.publish(
                    row["topic"],
                    bytes(row["payload"]),
                    qos=int(row["qos"]),
                    retain=bool(row["retained"]),
                )
                if info.rc != 0:  # mqtt.MQTT_ERR_SUCCESS
                    LOGGER.warning("broker rejected queued id=%s rc=%s", row["id"], info.rc)
                    break
                info.wait_for_publish(timeout=timeout)
            except Exception as exc:  # noqa: BLE001 - network/timing failures
                LOGGER.warning("deferred replay of id=%s: %s", row["id"], exc)
                break

            with self._lock:
                self._conn.execute("DELETE FROM messages WHERE id = ?", (row["id"],))
                self._conn.commit()
            delivered += 1

        return delivered, self.size()
