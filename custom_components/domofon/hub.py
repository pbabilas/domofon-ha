"""Stan domofonu w Home Assistant."""

from __future__ import annotations

import logging
import ssl
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_TOKEN,
    CONF_URL,
    EVENT_SERVICE_REGISTERED,
    EVENT_SERVICE_REMOVED,
)
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .client import (
    CannotConnectError,
    DomofonClient,
    DomofonError,
    UnauthorizedError,
    ssl_context,
)
from .const import ACTION_REJECT, CONF_CA, DOMAIN, MAX_SCREENS, SERVICE_PREFIX, VERSION
from .notifier import Notifier, list_people
from .relay import PersonRelay, Sink

_LOGGER = logging.getLogger(__name__)

type DomofonConfigEntry = ConfigEntry[DomofonHub]


class DomofonHub:
    """Łączy klienta z encjami, powiadomieniami i kartą."""

    def __init__(self, hass: HomeAssistant, entry: DomofonConfigEntry) -> None:
        """Przygotuj stan bez połączenia."""
        self.hass = hass
        self.entry = entry
        self.state: dict[str, Any] = {}
        self.connected = False
        self.signal_update = f"{DOMAIN}_{entry.entry_id}_update"
        self.signal_ring = f"{DOMAIN}_{entry.entry_id}_ring"
        self.notifier = Notifier(hass, self._async_notify_failed, self._is_talking, self._has_screen)
        self._client: DomofonClient | None = None
        self._context: ssl.SSLContext | None = None
        self._screens: dict[str, dict[str, Sink]] = {}  # konto: otwarte ekrany
        self._relays: dict[str, PersonRelay] = {}

    async def async_start(self) -> None:
        """Zacznij łączyć się w tle. HA startuje także wtedy, gdy domofon nie działa."""
        data = self.entry.data
        self._context = await self.hass.async_add_executor_job(ssl_context, data[CONF_CA])
        self._client = DomofonClient(
            async_get_clientsession(self.hass),
            data[CONF_URL],
            data[CONF_TOKEN],
            self._context,
            lambda: {"version": VERSION, "people": list_people(self.hass)},
            {"ha.state": self._on_state, "ha.ring": self._on_ring, "ha.notify": self.notifier.handle},
            self._on_connection,
        )
        self.entry.async_create_background_task(self.hass, self._async_run(), "domofon połączenie")
        bus = self.hass.bus
        for event in (EVENT_SERVICE_REGISTERED, EVENT_SERVICE_REMOVED):
            self.entry.async_on_unload(bus.async_listen(event, self._async_services_changed))
        self.entry.async_on_unload(bus.async_listen("mobile_app_notification_action", self._async_action))
        self.entry.async_on_unload(self.notifier.stop_all)

    async def async_stop(self) -> None:
        """Zamknij rozmowy przy wyłączaniu integracji."""
        for user in list(self._relays):
            await self._relays.pop(user).close()

    async def _async_run(self) -> None:
        assert self._client is not None
        try:
            await self._client.run()
        except UnauthorizedError:
            _LOGGER.warning("Domofon cofnął dostęp, potrzebny jest nowy klucz")
            self.entry.async_start_reauth(self.hass)

    @callback
    def _on_connection(self, connected: bool) -> None:
        if self.connected and not connected:
            self.notifier.stop_all()
        if self.connected != connected:
            self.connected = connected
            async_dispatcher_send(self.hass, self.signal_update)

    @callback
    def _on_state(self, state: dict[str, Any]) -> None:
        before = self.state.get("assigned")
        self.state = state
        self.connected = True
        async_dispatcher_send(self.hass, self.signal_update)
        if before != state.get("assigned"):
            self.hass.async_create_task(self._async_match_relays())

    @callback
    def _on_ring(self, ring: dict[str, Any]) -> None:
        async_dispatcher_send(self.hass, self.signal_ring, ring)

    # --- ekrany osób ---

    def _assigned(self, user: str) -> bool:
        return user in (self.state.get("assigned") or {})

    @callback
    def async_attach(self, user: str, client: str, sink: Sink) -> CALLBACK_TYPE:
        """Zapamiętaj otwarty ekran. Zwraca funkcję, która go zamyka."""
        screens = self._screens.setdefault(user, {})
        if client not in screens and len(screens) >= MAX_SCREENS:
            raise ValueError("za dużo otwartych ekranów")
        screens[client] = sink

        @callback
        def detach() -> None:
            screens = self._screens.get(user, {})
            if screens.get(client) is not sink:
                return  # ten sam ekran połączył się już od nowa
            del screens[client]
            if relay := self._relays.get(user):
                self.hass.async_create_task(self._async_detach(user, relay, client))

        return detach

    @callback
    def async_welcome(self, user: str, client: str) -> None:
        """Pokaż ekranowi stan albo to, że osoba nie ma piętra."""
        sink = self._screens.get(user, {}).get(client)
        if sink is None:
            return
        if self._assigned(user):
            self._relay(user).attach(client, sink)
        else:
            sink({"type": "status", "data": {"assigned": False, "online": self.connected}})

    def _has_screen(self, user: str) -> bool:
        return bool(self._screens.get(user))

    def _is_talking(self, user: str) -> bool:
        relay = self._relays.get(user)
        return relay is not None and relay.talking

    def _relay(self, user: str) -> PersonRelay:
        if user not in self._relays:
            assert self._context is not None
            data = self.entry.data
            session = async_get_clientsession(self.hass)
            self._relays[user] = PersonRelay(session, data[CONF_URL], data[CONF_TOKEN], self._context, user)
        return self._relays[user]

    async def _async_detach(self, user: str, relay: PersonRelay, client: str) -> None:
        if client in self._screens.get(user, {}):
            return
        await relay.detach(client)
        if relay.idle and self._relays.get(user) is relay:
            del self._relays[user]

    async def _async_match_relays(self) -> None:
        """Ktoś dostał albo stracił piętro, a ma otwarty ekran."""
        for user in [u for u in self._relays if not self._assigned(u)]:
            await self._relays.pop(user).close()
        for user, screens in self._screens.items():
            if user not in self._relays:
                for client in list(screens):
                    self.async_welcome(user, client)

    async def async_relay(self, user: str, client: str, typ: str, data: dict[str, Any]) -> str:
        """Wyślij wiadomość w imieniu zalogowanej osoby."""
        if (relay := self._relays.get(user)) is None:
            raise ConnectionError("nie masz przypisanego piętra")
        return await relay.send(client, typ, data)

    # --- wiadomości do domofonu ---

    async def _async_services_changed(self, event: Event) -> None:
        if event.data["domain"] == "notify" and event.data["service"].startswith(SERVICE_PREFIX):
            await self._async_try_send("ha.people", {"people": list_people(self.hass)})

    async def _async_action(self, event: Event) -> None:
        action = str(event.data.get("action", ""))
        if action.startswith(ACTION_REJECT):
            call_id, _, user = action.removeprefix(ACTION_REJECT).rpartition("_")
            if event.context.user_id != user:
                return  # odrzucić może tylko telefon tej samej osoby
            await self._async_try_send("ha.reject", {"call_id": call_id, "user": user})

    async def _async_notify_failed(self, call_id: str, user: str) -> None:
        await self._async_try_send("ha.notify_failed", {"call_id": call_id, "user": user})

    async def _async_try_send(self, typ: str, data: dict[str, Any]) -> None:
        if self._client is None:
            return
        try:
            await self._client.send(typ, data)
        except CannotConnectError:
            _LOGGER.debug("Domofon rozłączony, pominięte: %s", typ)

    async def async_set(self, key: str, **value: Any) -> None:
        """Zmień ustawienie domofonu. Stan w HA zmieni się dopiero po jego potwierdzeniu."""
        if self._client is None:
            raise HomeAssistantError("Domofon nie jest połączony")
        try:
            await self._client.set(key, **value)
        except DomofonError as err:
            raise HomeAssistantError(f"Domofon: {err}") from err
