"""Budzenie telefonów osób przez aplikację Home Assistant."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import slugify

from .const import (
    ACTION_REJECT,
    MAX_RINGS,
    MOBILE_APPS,
    PANEL_PATH,
    RING_MAX_S,
    RING_REPEAT_S,
    SERVICE_PREFIX,
    WAKE_CHECK_S,
    WAKE_OPEN_MAX,
    WAKE_REPEAT_S,
    WALL_BACK_S,
    WALL_CHANNEL,
)

_LOGGER = logging.getLogger(__name__)


def list_people(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Podaj osoby z HA i usługi powiadomień ich telefonów."""
    services = hass.services.async_services_for_domain("notify")
    phones: dict[str, list[dict[str, str]]] = {}
    for entry in hass.config_entries.async_entries("mobile_app"):
        service = SERVICE_PREFIX + slugify(entry.data.get("device_name") or "")
        # Zegarki i inne aplikacje bez własnej rozmowy pomija się, bo nie otworzą ekranu domofonu.
        if service in services and str(entry.data.get("app_id", "")).startswith(MOBILE_APPS):
            phones.setdefault(entry.data["user_id"], []).append({"id": service, "name": str(entry.data["device_name"])[:40]})
    return [
        {"user": user, "name": state.name[:40], "phones": sorted(phones.get(user, []), key=lambda phone: phone["id"])}
        for state in hass.states.async_all("person")
        if (user := state.attributes.get("user_id"))
    ]


def _plain(text: Any) -> str:
    """Zwykły tekst z domofonu. Aplikacja HA niektóre treści powiadomień wykonuje jako polecenia, więc te odpadają."""
    text = " ".join(str(text).split())[:80]
    if text.lower().startswith(("command_", "clear_", "remove_", "request_", "delete_", "update_")) or text.upper() == "TTS":
        return "Knefel"
    return text or "Knefel"


def ring_payload(message: dict[str, Any]) -> dict[str, Any]:
    """Złóż powiadomienie o dzwonku dla Androida i iPhone'a. Stuknięcie otwiera domofon w aplikacji HA."""
    quiet = message.get("quiet", False)
    return {
        "title": _plain(message["title"]),
        "message": _plain(message["text"]),
        "data": {
            "tag": _tag(message["call_id"]),
            "group": "knefel",
            "channel": "Knefel w nocy" if quiet else "Knefel",
            "importance": "low" if quiet else "high",
            "priority": "high",
            "ttl": 0,
            "timeout": RING_MAX_S,
            "color": "#0e5266",
            "notification_icon": "mdi:doorbell",
            "vibrationPattern": "0, 300, 150, 300, 150, 600",
            "clickAction": PANEL_PATH,
            "url": PANEL_PATH,
            "actions": [
                {"action": "URI", "title": "Odbierz", "uri": PANEL_PATH},
                {"action": f"{ACTION_REJECT}{message['call_id']}_{message['user']}", "title": "Odrzuć"},
            ],
            "push": {"interruption-level": "passive" if quiet else "time-sensitive"},
        },
    }


def wall_payload(message: dict[str, Any]) -> dict[str, Any]:
    """Złóż sam dźwięk dla ekranu na ścianie. Ważność „default” gra melodię, ale nie pokazuje okienka."""
    data = {
        "tag": _tag(message["call_id"]),
        "channel": WALL_CHANNEL,
        "importance": "default",
        "priority": "high",
        "ttl": 0,
        "timeout": RING_MAX_S,
        "notification_icon": "mdi:doorbell",
        "clickAction": PANEL_PATH,
    }
    return {"title": _plain(message["title"]), "message": _plain(message["text"]), "data": data}


def _tag(call_id: str) -> str:
    return f"knefel-{call_id}"


class Notifier:
    """Dzwoni do osób wskazanych przez domofon. Sam nikogo nie wybiera."""

    def __init__(
        self,
        hass: HomeAssistant,
        on_failed: Callable[[str, str], Awaitable[None]],
        is_talking: Callable[[str], bool],
        has_screen: Callable[[str], bool],
    ) -> None:
        """Zapamiętaj, komu zgłosić nieudane powiadomienie i skąd wiadomo o rozmowie i otwartym ekranie HA."""
        self._hass = hass
        self._has_screen = has_screen
        self._is_talking = is_talking
        self._walls: dict[str, asyncio.Task[None]] = {}  # konto: podtrzymanie ekranu na ścianie
        self._away: dict[str, list[str]] = {}  # konto: ekrany na ścianie zabrane z pulpitu na stronę domofonu
        self._shown: set[str] = set()  # konta, których karta pokazała bieżący dzwonek
        self._silenced: set[tuple[str, str]] = set()  # ktoś uciszył melodię, ale ogląda dalej
        self._on_failed = on_failed
        self._ringing: dict[tuple[str, str], tuple[asyncio.Task[None], list[str], list[str]]] = {}

    def handle(self, message: dict[str, Any]) -> None:
        """Zacznij albo skończ dzwonić do jednej osoby."""
        key = (str(message["call_id"])[:64], str(message["user"]))
        if message["state"] == "ringing":
            # Naraz dzwonią najwyżej dwa piętra. Więcej dzwonków jednej osoby to błąd serwera.
            if key in self._ringing or sum(user == key[1] for _, user in self._ringing) >= MAX_RINGS:
                return
            targets = next(
                ([phone["id"] for phone in p["phones"]] for p in list_people(self._hass) if p["user"] == key[1]), []
            )
            wall = [target for target in message.get("wall", []) if target in targets]
            task = self._hass.async_create_background_task(self._ring(key, targets, wall, message), "knefel dzwoni")
            self._ringing[key] = (task, targets, [] if message.get("quiet") else wall)
            if wall:
                self._wake(key, wall)
        elif ringing := self._ringing.pop(key, None):
            self._silenced.discard(key)
            ringing[0].cancel()
            self._hass.async_create_task(self._clear(key[0], ringing[1]))

    def stop_all(self) -> None:
        """Przerwij dzwonienie, na przykład gdy domofon się rozłączył."""
        for call_id, user in list(self._ringing):
            self.handle({"call_id": call_id, "user": user, "state": "stopped"})
        for task in self._walls.values():
            task.cancel()
        self._walls.clear()
        for user in list(self._away):
            self._hass.async_create_task(self._go_back(user))

    def shown(self, user: str) -> None:
        """Karta zgłosiła, że dzwonek jest widoczny na ekranie."""
        self._shown.add(user)

    def silence(self, user: str) -> None:
        """Ucisz melodię tej osoby. Dzwonek trwa dalej, więc można jeszcze odebrać."""
        for key, (_, targets, _) in self._ringing.items():
            if key[1] == user and key not in self._silenced:
                self._silenced.add(key)
                self._hass.async_create_task(self._clear(key[0], targets))

    async def app_rings(self, user: str) -> bool:
        """Powiedz karcie, czy dzwoni już aplikacja na ekranie na ścianie. Wtedy karta milczy."""
        for _ in range(10):  # dzwonek na karcie i ten do telefonów idą osobnymi połączeniami
            if found := [wall for (_, ringing), (_, _, wall) in self._ringing.items() if ringing == user]:
                return any(found)
            await asyncio.sleep(0.1)
        return False

    def _wake(self, key: tuple[str, str], wall: list[str]) -> None:
        user = key[1]
        self._shown.discard(user)
        if old := self._walls.pop(user, None):
            old.cancel()
        self._walls[user] = self._hass.async_create_background_task(self._keep_awake(key, wall), "knefel ekran na ścianie")

    async def _keep_awake(self, key: tuple[str, str], wall: list[str]) -> None:
        """Włącz ekran i nie daj mu zgasnąć, dopóki ktoś dzwoni albo rozmawia.

        Uśpiony tablet nie ma połączenia z HA, więc aplikacja otwiera się od razu z włączeniem ekranu. Otwiera samą
        stronę domofonu, bo cały pulpit wczytuje się na tablecie kilka sekund. Na pulpit wraca po wszystkim. Gdy HA
        jest już na ekranie, karta wyskakuje sama i strona otwiera się tylko wtedy, gdy się nie zgłosi.
        """
        opened = 0
        while key in self._ringing or self._is_talking(key[1]):
            await self._command(wall, "command_screen_on")
            opening = not opened and not self._has_screen(key[1])
            if not opening:
                await asyncio.sleep(WAKE_CHECK_S)
                opening = opened < WAKE_OPEN_MAX and key in self._ringing and key[1] not in self._shown
            if opening:
                opened += 1
                self._away[key[1]] = wall
                await self._command(wall, "command_webview", PANEL_PATH)
            await asyncio.sleep(WAKE_REPEAT_S - WAKE_CHECK_S)
        await self._go_back(key[1])

    async def _go_back(self, user: str) -> None:
        """Wróć na pulpit konta. Polecenie bez ścieżki otwiera jego domyślny widok."""
        if user in self._away:
            await asyncio.sleep(WALL_BACK_S)
            if wall := self._away.pop(user, None):
                await self._command(wall, "command_webview")

    async def _command(self, targets: list[str], command: str, path: str = "") -> None:
        payload = {"message": command, "data": {"ttl": 0, "priority": "high", **({"command": path} if path else {})}}
        await asyncio.gather(*(self._send(target, payload) for target in targets))

    async def _ring(self, key: tuple[str, str], targets: list[str], wall: list[str], message: dict[str, Any]) -> None:
        payload = ring_payload(message)
        quiet = message.get("quiet", False)
        phones = [target for target in targets if target not in wall]
        for turn in range(RING_MAX_S // RING_REPEAT_S):
            if key in self._silenced:
                return
            # Cichy dzwonek w nocy pokazuje się raz, a ekran na ścianie wtedy milczy.
            calls = [self._send(target, payload) for target in phones if turn == 0 or not quiet]
            if not quiet:  # melodia alarmu trwa kilka sekund, powtarzana daje ciągły dzwonek
                calls += [self._send(target, wall_payload(message)) for target in wall]
            if (calls or not targets) and not any(await asyncio.gather(*calls)):
                self._ringing.pop(key, None)
                await self._on_failed(*key)
                return
            await asyncio.sleep(RING_REPEAT_S)

    async def _clear(self, call_id: str, targets: list[str]) -> None:
        data = {"tag": _tag(call_id), "ttl": 0, "priority": "high"}
        await asyncio.gather(*(self._send(target, {"message": "clear_notification", "data": data}) for target in targets))

    async def _send(self, service: str, data: dict[str, Any]) -> bool:
        try:
            await self._hass.services.async_call("notify", service, data, blocking=True)
        except HomeAssistantError as err:
            _LOGGER.warning("Powiadomienie do %s nie wyszło: %s", service, err)
            return False
        return True
