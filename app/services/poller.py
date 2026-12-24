"""Background RTLog poller that persists events to SQLite and streams them via SSE."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from typing import Any

from app.config import settings
from app.database import db_cursor, now_iso
from app.driver.inbio_native import InBioManager

logger = logging.getLogger("zkpanel.poller")


class RTLogPoller:
    def __init__(self, panel: InBioManager):
        self.panel = panel
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._subscribers: set[asyncio.Queue] = set()
        self._sub_lock = threading.Lock()

    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="rtlog-poller", daemon=True)
        self._thread.start()
        logger.info("RTLog poller iniciado (intervalo=%.1fs)", settings.RTLOG_POLL_INTERVAL)

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)
        logger.info("RTLog poller detenido")

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=100)
        with self._sub_lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        with self._sub_lock:
            self._subscribers.discard(q)

    def _broadcast(self, payload: dict[str, Any]) -> None:
        if not self._loop:
            return
        with self._sub_lock:
            subs = list(self._subscribers)
        for q in subs:
            try:
                self._loop.call_soon_threadsafe(self._safe_put, q, payload)
            except Exception:
                pass

    @staticmethod
    def _safe_put(q: asyncio.Queue, item: dict[str, Any]) -> None:
        if q.full():
            try:
                q.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            q.put_nowait(item)
        except asyncio.QueueFull:
            pass

    def _lookup_user_name(self, pin: str) -> str:
        if not pin:
            return ""
        with db_cursor() as cur:
            cur.execute("SELECT name FROM users WHERE pin = ?", (pin,))
            row = cur.fetchone()
            return row["name"] if row else ""

    def _save_event(self, ev: dict[str, Any]) -> dict[str, Any]:
        user_name = self._lookup_user_name(ev.get("pin", ""))
        ev["user_name"] = user_name
        created = now_iso()
        with db_cursor() as cur:
            cur.execute(
                """
                INSERT INTO events (
                    event_time, pin, user_name, card_no, door_id,
                    event_type, event_label, severity,
                    verify_mode, verify_label, direction, direction_label, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ev["event_time"],
                    ev["pin"],
                    user_name,
                    ev["card_no"],
                    ev["door_id"],
                    ev["event_type"],
                    ev["event_label"],
                    ev["severity"],
                    ev["verify_mode"],
                    ev["verify_label"],
                    ev["direction"],
                    ev["direction_label"],
                    created,
                ),
            )
            ev["id"] = cur.lastrowid
        return ev

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                events = self.panel.poll_rtlog()
                for ev in events:
                    saved = self._save_event(ev)
                    self._broadcast({"type": "event", "data": saved})
                # Also broadcast live door states periodically
                self._broadcast({
                    "type": "doors",
                    "data": list(self.panel._door_states.values()),
                })
            except Exception as exc:
                logger.warning("Error en polling RTLog: %s", exc)
            self._stop_event.wait(settings.RTLOG_POLL_INTERVAL)
