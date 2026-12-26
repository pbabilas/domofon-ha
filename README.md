# Domofon dla Home Assistant

Integracja łączy Home Assistant z serwerem domofonu b-code electronics. Działa lokalnie, bez chmury i bez MQTT.

> Sama integracja nie wystarczy. Potrzebny jest serwer domofonu, który nie jest częścią tego repozytorium.

## Co daje

- **Dzwonek na telefonach i tablecie.** Dzwoni u osób przypisanych do piętra, w kolejności ustawionej w domofonie.
- **Rozmowa z obrazem** na karcie w Home Assistant: odbierz, odrzuć, wycisz, rozłącz. Dźwięk idzie wprost w domowej sieci.
- **Otwieranie furtki i bramy** z karty, jeśli zezwolisz na to w ustawieniach domofonu. Poza rozmową wymaga dwóch stuknięć.
- **Ekran na ścianie:** wybrany tablet z Androidem sam się włącza i pokazuje kartę.
- **Kafel na pulpicie:** przycisk z akcją `navigate` i ścieżką `#domofon` otwiera kartę z kamerą.
- **Encje:** dzwonki, stan rozmowy, otwarta obudowa, tryb nocny, światło, głośność.

## Instalacja

1. Marketplace, menu, własne repozytorium: wklej adres tego repozytorium i wybierz „Integracja”.
2. Zainstaluj i uruchom Home Assistant ponownie.
3. W ustawieniach domofonu: Więcej, Home Assistant, Połącz. Skopiuj klucz. Działa raz i przez 10 minut.
4. Ustawienia, Urządzenia i usługi, Dodaj integrację, Domofon. Wklej klucz.

Wymaga Home Assistant 2026.12. Mikrofon działa tylko, gdy Home Assistant jest otwarty przez https.

## Bezpieczeństwo

- W kodzie nie ma haseł ani kluczy. Klucz połączenia powstaje przy parowaniu i zostaje w Twoim Home Assistant.
- Integracja ufa tylko certyfikatowi z klucza, więc podstawiony serwer zostanie odrzucony.
- Kartę widzi osoba zalogowana w Home Assistant i przypisana do piętra. O każdym otwarciu decyduje serwer domofonu.
- Nie wystawiaj serwera domofonu do internetu.

Oprogramowanie jest bez gwarancji. Błąd bezpieczeństwa zgłoś prywatnie, jak opisuje [SECURITY.md](SECURITY.md).
