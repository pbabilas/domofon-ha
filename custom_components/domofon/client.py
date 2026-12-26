"""Połączenie z serwerem domofonu: parowanie i WebSocket."""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import json
import logging
import random
import ssl
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import aiohttp

from .const import HELLO_TIMEOUT_S, RECONNECT_S, SET_TIMEOUT_S

_LOGGER = logging.getLogger(__name__)

_TIMEOUT = aiohttp.ClientTimeout(total=10)


class DomofonError(Exception):
    """Podstawa błędów. Tekst można pokazać użytkownikowi."""


class InvalidKeyError(DomofonError):
    """Klucz jest uszkodzony albo zużyty."""


class CannotConnectError(DomofonError):
    """Serwer nie odpowiada."""


class UntrustedServerError(DomofonError):
    """Certyfikat serwera jest inny niż w kluczu."""


class UnauthorizedError(DomofonError):
    """Domofon cofnął dostęp."""


@dataclass(frozen=True)
class ConnectionKey:
    """Treść klucza wklejanego w HA."""

    url: str
    code: str
    fingerprint: str

    @classmethod
    def parse(cls, text: str) -> ConnectionKey:
        """Odczytaj klucz skopiowany ze strony ustawień domofonu."""
        text = "".join(text.split())
        try:
            raw = json.loads(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)))
            key = cls(raw["u"].rstrip("/"), raw["c"], raw["f"].upper())
        except (ValueError, binascii.Error, KeyError, TypeError, AttributeError) as err:
            raise InvalidKeyError from err
        if not key.url.startswith("https://") or len(key.fingerprint) != 64:
            raise InvalidKeyError
        return key


@dataclass(frozen=True)
class Pairing:
    """Wynik parowania."""

    token: str
    instance_id: str
    ca: str


def ssl_context(ca: str) -> ssl.SSLContext:
    """Zaufaj tylko urzędowi tego domofonu. Czyta pliki, więc poza pętlą zdarzeń."""
    context = ssl.create_default_context(cadata=ca)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


async def async_pair(session: aiohttp.ClientSession, key: ConnectionKey, name: str) -> Pairing:
    """Pobierz certyfikat, porównaj go z odciskiem z klucza i dopiero wtedy wyślij kod."""
    try:
        # Tu serwer nie jest jeszcze sprawdzony, ale nic tajnego nie wychodzi: zaufanie daje odcisk z klucza.
        async with session.get(f"{key.url}/ca.crt", ssl=False, timeout=_TIMEOUT) as resp:
            resp.raise_for_status()
            ca = await resp.text()
        try:
            der = ssl.PEM_cert_to_DER_cert(ca)
        except ValueError as err:
            raise UntrustedServerError from err
        if hashlib.sha256(der).hexdigest().upper() != key.fingerprint:
            raise UntrustedServerError
        ca = ssl.DER_cert_to_PEM_cert(der)  # tylko sprawdzony certyfikat, bez niczego doklejonego
        context = await asyncio.to_thread(ssl_context, ca)
        async with session.post(
            f"{key.url}/api/v1/ha/pair", json={"code": key.code, "name": name}, ssl=context, timeout=_TIMEOUT
        ) as resp:
            if resp.status in (400, 429):
                raise InvalidKeyError
            resp.raise_for_status()
            body = await resp.json()
            return Pairing(body["token"], body["id"], ca)
    except (aiohttp.ClientError, TimeoutError, KeyError, ValueError) as err:
        raise CannotConnectError(str(err)) from err


type Handler = Callable[[dict[str, Any]], Awaitable[None] | None]


class DomofonClient:
    """Trzyma jedno połączenie i wraca po zerwaniu."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        url: str,
        token: str,
        context: ssl.SSLContext,
        hello: Callable[[], dict[str, Any]],
        handlers: dict[str, Handler],
        on_connection: Callable[[bool], None],
    ) -> None:
        """Przygotuj połączenie. Startuje dopiero w run."""
        self._session = session
        self._url = f"{url}/ha/v1/ws".replace("https://", "wss://", 1)
        self._token = token
        self._context = context
        self._hello = hello
        self._handlers = handlers
        self._on_connection = on_connection
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._waiting: dict[str, asyncio.Future[dict[str, Any]]] = {}

    async def run(self) -> None:
        """Łącz się aż do anulowania. UnauthorizedError kończy pracę, bo potrzebny jest nowy klucz."""
        attempt = 0
        while True:
            started = time.monotonic()
            try:
                await self._connect_once()
            except aiohttp.WSServerHandshakeError as err:
                if err.status == 401:
                    raise UnauthorizedError from err
                _LOGGER.debug("Połączenie odrzucone: %s", err.status)
            except (aiohttp.ClientError, TimeoutError, OSError) as err:
                _LOGGER.debug("Brak połączenia z domofonem: %s", err)
            if time.monotonic() - started > 60:
                attempt = 0
            delay = RECONNECT_S[min(attempt, len(RECONNECT_S) - 1)] * random.uniform(1, 1.2)
            attempt += 1
            await asyncio.sleep(delay)

    async def _connect_once(self) -> None:
        async with asyncio.timeout(HELLO_TIMEOUT_S):
            ws = await self._session.ws_connect(
                self._url,
                headers={"Authorization": f"Bearer {self._token}"},
                ssl=self._context,
                heartbeat=20,
                max_msg_size=64 * 1024,
            )
        self._ws = ws
        try:
            await self.send("hello", self._hello())
            async for msg in ws:
                if msg.type is aiohttp.WSMsgType.TEXT:
                    await self._receive(msg.data)
        finally:
            self._ws = None
            for future in self._waiting.values():
                if not future.done():
                    future.set_exception(CannotConnectError("połączenie zerwane"))
            self._waiting.clear()
            self._on_connection(False)
            await ws.close()

    async def _receive(self, raw: str) -> None:
        try:
            msg = json.loads(raw)
            typ, data = msg["type"], msg["data"]
        except (ValueError, KeyError, TypeError):
            _LOGGER.warning("Niezrozumiała wiadomość z domofonu")
            return
        if not isinstance(data, dict):
            return
        if typ in ("ha.result", "error"):
            future = self._waiting.pop(str(data.get("ref")), None)
            if future and not future.done():
                future.set_result(data)
            elif typ == "error":
                _LOGGER.warning("Domofon zgłosił błąd: %s", data.get("code"))
            return
        if handler := self._handlers.get(typ):
            try:
                result = handler(data)
                if result is not None:
                    await result
            except (KeyError, TypeError, ValueError, AttributeError):
                # Zła wiadomość nie może wyłączyć integracji aż do restartu HA.
                _LOGGER.warning("Niepoprawna wiadomość z domofonu: %s", typ)

    async def send(self, typ: str, data: dict[str, Any]) -> str:
        """Wyślij wiadomość i zwróć jej numer."""
        if self._ws is None:
            raise CannotConnectError("domofon nie jest połączony")
        ident = uuid4().hex
        try:
            await self._ws.send_json({"v": 1, "type": typ, "id": ident, "ts": int(time.time() * 1000), "data": data})
        except (aiohttp.ClientError, ConnectionError) as err:
            raise CannotConnectError(str(err)) from err
        return ident

    async def set(self, key: str, **value: Any) -> None:
        """Zmień jedno ustawienie i poczekaj na potwierdzenie domofonu."""
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        ident = await self.send("ha.set", {"key": key, **value})
        self._waiting[ident] = future
        try:
            async with asyncio.timeout(SET_TIMEOUT_S):
                result = await future
        except TimeoutError as err:
            raise CannotConnectError("domofon nie potwierdził zmiany") from err
        finally:
            self._waiting.pop(ident, None)
        if not result.get("ok"):
            raise DomofonError(result.get("error") or result.get("message") or "domofon odrzucił zmianę")
