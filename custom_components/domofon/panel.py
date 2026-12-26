"""Karta domofonu w HA i jej połączenie z domofonem."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN, PANEL_PATH, STATIC_PATH
from .hub import DomofonHub

_FILES = Path(__file__).parent / "frontend"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


async def async_setup_panel(hass: HomeAssistant) -> None:
    """Zarejestruj stronę, moduł działający na każdym ekranie HA i polecenia WebSocket. Raz na start HA."""
    # Skrót treści w adresie: serwer pośredniczący i przeglądarka nie podadzą starej karty z pamięci.
    version = await hass.async_add_executor_job(_digest, _FILES / "domofon.js")
    url = f"{STATIC_PATH}/domofon.js?v={version}"
    await hass.http.async_register_static_paths([StaticPathConfig(STATIC_PATH, str(_FILES), False)])
    # Ten sam plik ładuje się wszędzie, żeby dzwonek wyskoczył też na pulpicie otwartym na tablecie.
    frontend.add_extra_js_url(hass, url)
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_PATH.strip("/"),
        webcomponent_name="domofon-panel",
        sidebar_title="Domofon",
        sidebar_icon="mdi:doorbell-video",
        module_url=url,
        embed_iframe=False,
        require_admin=False,
    )
    websocket_api.async_register_command(hass, ws_connect)
    websocket_api.async_register_command(hass, ws_send)
    websocket_api.async_register_command(hass, ws_shown)
    websocket_api.async_register_command(hass, ws_silence)


def _hub(hass: HomeAssistant) -> DomofonHub | None:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    return entries[0].runtime_data if entries else None


@websocket_api.websocket_command(
    {vol.Required("type"): "domofon/connect", vol.Required("client"): vol.All(str, vol.Length(min=8, max=64))}
)
@websocket_api.async_response
async def ws_connect(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Podłącz ekran zalogowanej osoby. Kto to jest, mówi HA, a nie karta."""
    if (hub := _hub(hass)) is None:
        connection.send_error(msg["id"], "not_ready", "Domofon nie jest dodany")
        return

    @callback
    def forward(event: dict[str, Any]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], event))

    try:
        connection.subscriptions[msg["id"]] = hub.async_attach(connection.user.id, msg["client"], forward)
    except ValueError as err:
        connection.send_error(msg["id"], "too_many", str(err))
        return
    connection.send_result(msg["id"])
    hub.async_welcome(connection.user.id, msg["client"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): "domofon/send",
        vol.Required("client"): vol.All(str, vol.Length(min=8, max=64)),
        vol.Required("message"): str,
        vol.Required("data"): dict,
    }
)
@websocket_api.async_response
async def ws_send(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Przekaż wiadomość z karty do domofonu."""
    hub = _hub(hass)
    try:
        if hub is None:
            raise ConnectionError("Domofon nie jest dodany")
        ref = await hub.async_relay(connection.user.id, msg["client"], msg["message"], msg["data"])
    except (ValueError, ConnectionError) as err:
        connection.send_error(msg["id"], "failed", str(err))
        return
    connection.send_result(msg["id"], {"ref": ref})


@websocket_api.websocket_command({vol.Required("type"): "domofon/shown"})
@websocket_api.async_response
async def ws_shown(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Karta widzi dzwonek na włączonym ekranie, więc nie trzeba otwierać aplikacji od nowa."""
    rings = False
    if hub := _hub(hass):
        hub.notifier.shown(connection.user.id)
        rings = await hub.notifier.app_rings(connection.user.id)
    connection.send_result(msg["id"], {"app_rings": rings})


@websocket_api.websocket_command({vol.Required("type"): "domofon/silence"})
@callback
def ws_silence(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Ucisz melodię na telefonach i ekranie tej osoby."""
    if hub := _hub(hass):
        hub.notifier.silence(connection.user.id)
    connection.send_result(msg["id"])
