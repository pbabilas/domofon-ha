"""Stałe integracji domofonu."""

from typing import Final

DOMAIN: Final = "knefel"

CONF_KEY: Final = "key"
CONF_CA: Final = "ca"

FLOORS: Final = ("top", "bottom")
SERVICE_PREFIX: Final = "mobile_app_"
# Aplikacja HA na Androida i iPhone'a oraz udawane telefony z próby.
MOBILE_APPS: Final = ("io.homeassistant.", "io.robbiet.", "proba")
VERSION: Final = "0.6.1"

PANEL_PATH: Final = "/knefel"  # sama lekka strona domofonu, bez pulpitu
STATIC_PATH: Final = "/knefel_static"
ACTION_REJECT: Final = "KNEFEL_ODRZUC_"

# Telefon dzwoni, dopóki ktoś nie odbierze, więc powiadomienie jest ponawiane.
WAKE_REPEAT_S: Final = 12
# Po tylu sekundach bez karty na ekranie aplikacja HA jest otwierana od nowa.
WAKE_CHECK_S: Final = 2
# Pierwsze polecenie otwarcia może przepaść, więc jest jeszcze jedna próba.
WAKE_OPEN_MAX: Final = 2
# Tyle po rozmowie ekran na ścianie wraca na pulpit, jeśli to dzwonek go stamtąd zabrał.
WALL_BACK_S: Final = 3
RING_REPEAT_S: Final = 6
# Ekran na ścianie gra melodię alarmu Androida z głośnością alarmu, więc słychać go też przy ściszonych multimediach.
WALL_CHANNEL: Final = "alarm_stream"
RING_MAX_S: Final = 130
MAX_RINGS: Final = 2
MAX_SCREENS: Final = 20

RECONNECT_S: Final = (1, 2, 4, 8, 16, 30)
HELLO_TIMEOUT_S: Final = 10
SET_TIMEOUT_S: Final = 10
