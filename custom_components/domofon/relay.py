"""Rozmowa z ekranu HA: przekazuje wiadomości między kartą a domofonem w imieniu zalogowanej osoby.

Dźwięk idzie wprost między telefonem a domofonem (WebRTC), tędy przechodzi tylko sygnalizacja.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import ssl
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Any
from uuid import uuid4

import aiohttp

from .const import HELLO_TIMEOUT_S, RECONNECT_S

_LOGGER = logging.getLogger(__name__)

type Sink = Callable[[dict[str, Any]], None]

# Tylko to wolno wysłać z karty.
ALLOWED = {
    "call.accept",
    "call.reject",
    "call.hangup",
    "call.state",
    "webrtc.answer",
    "webrtc.ice",
    "camera.offer",
    "door.ticket",
    "door.open",
}
_MAX_REFS = 50


class PersonRelay:
    """Jedno połączenie z domofonem dla jednej osoby i dowolnej liczby jej otwartych ekranów."""

    def __init__(self, session: aiohttp.ClientSession, url: str, token: str, context: ssl.SSLContext, user: str) -> None:
        """Przygotuj połączenie."""
        self._session = session
        self._url = f"{url}/ha/v1/phone".replace("https://", "wss://", 1)
        self._headers = {"Authorization": f"Bearer {token}", "X-HA-User": user}
        self._context = context
        self._sinks: dict[str, Sink] = {}
        self._active: str | None = None  # ekran, na którym trwa rozmowa
        self._call: str = ""
        self._welcome: dict[str, Any] | None = None
        self._rings: dict[str, tuple[dict[str, Any], float]] = {}  # dzwonek i chwila, w której przyszedł
        self._refs: OrderedDict[str, str] = OrderedDict()
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._task: asyncio.Task[None] | None = None

    @property
    def talking(self) -> bool:
        """Czy trwa rozmowa odebrana na którymś z ekranów."""
        return bool(self._call)

    @property
    def idle(self) -> bool:
        """Czy nie ma już żadnego ekranu."""
        return not self._sinks

    def attach(self, client: str, sink: Sink) -> None:
        """Dodaj ekran i od razu pokaż mu bieżący stan."""
        self._sinks[client] = sink
        sink({"type": "status", "data": {"assigned": True, "online": self._welcome is not None}})
        if self._welcome is not None:
            sink({"type": "welcome", "data": self._welcome})
        for ring, received in self._rings.values():
            elapsed = ring.get("elapsed_ms", 0) + int((time.monotonic() - received) * 1000)
            sink({"type": "ring", "data": {**ring, "elapsed_ms": elapsed}})
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    async def detach(self, client: str) -> None:
        """Usuń ekran. Rozmowa bez ekranu nie ma sensu, więc się kończy."""
        self._sinks.pop(client, None)
        if client == self._active:
            call, self._active = self._call, None
            if call:
                await self._send("call.hangup", {"call_id": call})
        if self.idle:
            await self.close()

    async def close(self) -> None:
        """Rozłącz się z domofonem."""
        task, self._task = self._task, None
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def send(self, client: str, typ: str, data: dict[str, Any]) -> str:
        """Przekaż wiadomość z karty. Zwraca numer, po którym karta pozna odpowiedź."""
        if typ not in ALLOWED or client not in self._sinks:
            raise ValueError("niedozwolona wiadomość")
        if typ == "call.accept":
            self._active = client
        elif typ == "call.hangup" and client == self._active:
            self._active, self._call = None, ""  # po rozłączeniu żaden ekran nie przyjmie już dźwięku
        elif typ.startswith(("webrtc.", "call.state")) and client != self._active:
            raise ValueError("rozmowa trwa na innym ekranie")
        ident = uuid4().hex
        self._refs[ident] = client
        while len(self._refs) > _MAX_REFS:
            self._refs.popitem(last=False)
        if not await self._send(typ, data, ident):
            raise ConnectionError("domofon nie jest połączony")
        return ident

    async def _send(self, typ: str, data: dict[str, Any], ident: str | None = None) -> bool:
        if self._ws is None:
            return False
        try:
            frame = {"v": 1, "type": typ, "id": ident or uuid4().hex, "ts": int(time.time() * 1000), "data": data}
            await self._ws.send_json(frame)
        except (aiohttp.ClientError, ConnectionError):
            return False
        return True

    async def _run(self) -> None:
        attempt = 0
        while True:
            try:
                await self._connect_once()
                attempt = 0
            except (aiohttp.ClientError, TimeoutError, OSError) as err:
                _LOGGER.debug("Rozmowa: brak połączenia z domofonem: %s", err)
            finally:
                self._ws, self._welcome = None, None
                self._rings.clear()
                self._broadcast("status", {"assigned": True, "online": False})
            await asyncio.sleep(RECONNECT_S[min(attempt, len(RECONNECT_S) - 1)] * random.uniform(1, 1.2))
            attempt += 1

    async def _connect_once(self) -> None:
        async with asyncio.timeout(HELLO_TIMEOUT_S):
            ws = await self._session.ws_connect(
                self._url, headers=self._headers, ssl=self._context, heartbeat=20, max_msg_size=64 * 1024
            )
        try:
            self._ws = ws
            await self._send("hello", {"app": "home-assistant", "call_id": self._call})
            async for msg in ws:
                if msg.type is aiohttp.WSMsgType.TEXT:
                    self._receive(msg.data)
        finally:
            await ws.close()

    def _receive(self, raw: str) -> None:
        try:
            msg = json.loads(raw)
            typ, data = msg["type"], msg["data"]
        except (ValueError, KeyError, TypeError):
            return
        if typ == "welcome":
            first, self._welcome = self._welcome is None, data
            if first:
                self._broadcast("status", {"assigned": True, "online": True})
            self._broadcast(typ, data)
        elif typ == "ring":
            self._ring(data)
        elif typ == "call.end":
            self._rings.pop(data.get("call_id"), None)
            self._broadcast(typ, data)
            if data.get("call_id") == self._call:
                self._active, self._call = None, ""
        elif typ in ("webrtc.offer", "webrtc.ice", "call.state"):
            self._to(self._active, typ, data)
        elif "ref" in data:
            self._to(self._refs.pop(str(data["ref"]), None), typ, data)
        else:
            self._broadcast(typ, data)

    def _ring(self, ring: dict[str, Any]) -> None:
        call_id = ring.get("call_id", "")
        if ring.get("state") == "ringing":
            self._rings[call_id] = (ring, time.monotonic())
            self._broadcast("ring", ring)
            return
        self._rings.pop(call_id, None)
        if ring.get("state") != "answered":
            self._broadcast("ring", ring)
            return
        self._call = call_id
        for client in list(self._sinks):
            stopped = {"call_id": call_id, "state": "stopped", "reason": "Odebrano na innym ekranie"}
            self._to(client, "ring", ring if client == self._active else stopped)

    def _broadcast(self, typ: str, data: dict[str, Any]) -> None:
        for client in list(self._sinks):
            self._to(client, typ, data)

    def _to(self, client: str | None, typ: str, data: dict[str, Any]) -> None:
        if client and (sink := self._sinks.get(client)):
            sink({"type": typ, "data": data})
