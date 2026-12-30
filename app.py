"""Simple macOS menu bar app to control a Hegel amplifier via hegel-ip-client."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import locale
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlparse
from xml.sax.saxutils import escape as xml_escape

import objc
import rumps
from AppKit import (
    NSAlert,
    NSApp,
    NSButton,
    NSFont,
    NSMakeRect,
    NSObject,
    NSPopUpButton,
    NSTextAlignmentCenter,
    NSTextAlignmentLeft,
    NSTextField,
    NSView,
    NSWorkspace,
    NSWorkspaceDidWakeNotification,
    NSWorkspaceWillSleepNotification,
)
from hegel_ip_client import COMMANDS, HegelClient, HegelStateUpdate, parse_reply_message

CONFIG_PATH = Path.home() / ".hegel_control.json"
DEFAULT_PORT = 50001
LOCAL_API_PORT = 50002
VOLUME_REFRESH_INTERVAL = 20.0


def _find_icon() -> Path:
    for candidate in (
        Path(__file__).resolve().parent / "hegel_menubar.png",
        Path("hegel_menubar.png"),
    ):
        if candidate.exists():
            return candidate
    return Path("hegel_menubar.png")


ICON_PATH = _find_icon()
DEFAULT_AMP_NAME = "Hegel Amp"
DEFAULT_LANGUAGE = "auto"
LANGUAGE_LABELS: dict[str, str] = {
    "fr": "Français",
    "en": "English",
    "es": "Español",
    "de": "Deutsch",
    "it": "Italiano",
    "sv": "Svenska",
    "no": "Norsk",
    "pl": "Polski",
    "nl": "Nederlands",
}
SUPPORTED_LANGUAGES = ("auto", *LANGUAGE_LABELS.keys())
LANGUAGE_PREFIX_MAP: dict[str, str] = {
    "fr": "fr",
    "en": "en",
    "es": "es",
    "de": "de",
    "it": "it",
    "sv": "sv",
    "no": "no",
    "nb": "no",
    "nn": "no",
    "pl": "pl",
    "nl": "nl",
}

TRANSLATIONS: dict[str, dict[str, str]] = {
    "fr": {
        "not_configured": "Non configuré",
        "no_ip": "Aucune IP configurée",
        "connected": "Connecté ({host})",
        "disconnected": "Déconnecté ({host})",
        "volume_unknown": "Volume : --",
        "volume_value": "Volume : {vol}",
        "volume_up": "Volume +",
        "volume_down": "Volume -",
        "set_volume_menu": "Définir le volume…",
        "set_volume_title": "Définir le volume",
        "set_volume_msg": "Entre le volume souhaité (0 à 99) :",
        "set_volume_ok": "Définir",
        "cancel": "Annuler",
        "mute": "Mute",
        "radios_menu": "Radios favorites",
        "search_radio": "Rechercher une radio en ligne…",
        "searching_radio": "Recherche de radios…",
        "search_radio_title": "Bibliothèque de radios en ligne",
        "search_radio_info": "Recherche une station par nom ou genre (et pays optionnel) :",
        "search_radio_btn": "Rechercher",
        "search_query_label": "Recherche :",
        "search_country_label": "Pays (code) :",
        "pick_radio_info": "Sélectionne une station ({count} résultat(s)) :",
        "add_and_play": "Ajouter et écouter",
        "search_radio_none": "Aucune station trouvée pour cette recherche.",
        "search_radio_error": "Impossible de joindre l'annuaire Radio Browser ({err}).",
        "add_radio": "Ajouter une radio…",
        "stop_radio": "Arrêter la radio",
        "clear_radios": "Vider les radios",
        "add_radio_title": "Ajouter une radio favorite",
        "add_radio_info": "Renseigne le nom et l'URL du flux audio (HTTP/HTTPS) :",
        "add_radio_ok": "Ajouter",
        "radio_url_label": "URL du flux :",
        "radio_error_title": "Erreur de lecture radio",
        "radio_no_host": "Aucune IP d'ampli Hegel configurée.",
        "radio_upnp_unavailable": "Service UPnP/DLNA introuvable sur l'ampli ({host}).",
        "configure_ip": "Configurer l'IP",
        "new_ip": "Nouvelle IP",
        "discover_ip": "Rechercher automatiquement…",
        "discovering": "Recherche d'un ampli Hegel…",
        "discover_title": "Détection automatique Hegel",
        "discover_found": "Amplificateur(s) détecté(s) :\n{devices}",
        "discover_none": "Aucun amplificateur Hegel détecté sur le réseau local.",
        "clear_history": "Vider l'historique",
        "language_menu": "Langue",
        "lang_auto": "Automatique ({lang})",
        "quit": "Quitter",
        "new_ip_title": "Nouvelle IP de l'ampli Hegel",
        "new_ip_info": "Renseigne un nom et l'adresse IP locale (port 50001) :",
        "connect": "Connecter",
        "name_label": "Nom :",
        "ip_label": "Adresse IP :",
    },
    "en": {
        "not_configured": "Not configured",
        "no_ip": "No IP configured",
        "connected": "Connected ({host})",
        "disconnected": "Disconnected ({host})",
        "volume_unknown": "Volume: --",
        "volume_value": "Volume: {vol}",
        "volume_up": "Volume +",
        "volume_down": "Volume -",
        "set_volume_menu": "Set volume…",
        "set_volume_title": "Set volume",
        "set_volume_msg": "Enter the desired volume (0 to 99):",
        "set_volume_ok": "Set",
        "cancel": "Cancel",
        "mute": "Mute",
        "radios_menu": "Favorite Radios",
        "search_radio": "Search online radios…",
        "searching_radio": "Searching radios…",
        "search_radio_title": "Online Radio Directory",
        "search_radio_info": "Search by station name or genre (and optional country):",
        "search_radio_btn": "Search",
        "search_query_label": "Search:",
        "search_country_label": "Country code:",
        "pick_radio_info": "Select a station ({count} result(s)):",
        "add_and_play": "Add & Play",
        "search_radio_none": "No stations found for this search.",
        "search_radio_error": "Unable to reach Radio Browser directory ({err}).",
        "add_radio": "Add radio…",
        "stop_radio": "Stop radio",
        "clear_radios": "Clear radios",
        "add_radio_title": "Add Favorite Radio",
        "add_radio_info": "Enter the station name and audio stream URL (HTTP/HTTPS):",
        "add_radio_ok": "Add",
        "radio_url_label": "Stream URL:",
        "radio_error_title": "Radio Playback Error",
        "radio_no_host": "No Hegel amplifier IP configured.",
        "radio_upnp_unavailable": "UPnP/DLNA service not found on amplifier ({host}).",
        "configure_ip": "Configure IP",
        "new_ip": "New IP",
        "discover_ip": "Auto-discover…",
        "discovering": "Searching for Hegel amp…",
        "discover_title": "Hegel Auto-Discovery",
        "discover_found": "Detected amplifier(s):\n{devices}",
        "discover_none": "No Hegel amplifier detected on the local network.",
        "clear_history": "Clear history",
        "language_menu": "Language",
        "lang_auto": "Automatic ({lang})",
        "quit": "Quit",
        "new_ip_title": "New Hegel Amplifier IP",
        "new_ip_info": "Enter a name and local IP address (port 50001):",
        "connect": "Connect",
        "name_label": "Name:",
        "ip_label": "IP Address:",
    },
    "es": {
        "not_configured": "Sin configurar",
        "no_ip": "Ninguna IP configurada",
        "connected": "Conectado ({host})",
        "disconnected": "Desconectado ({host})",
        "volume_unknown": "Volumen: --",
        "volume_value": "Volumen: {vol}",
        "volume_up": "Volumen +",
        "volume_down": "Volumen -",
        "set_volume_menu": "Ajustar volumen…",
        "set_volume_title": "Ajustar volumen",
        "set_volume_msg": "Introduce el volumen deseado (0 a 99):",
        "set_volume_ok": "Ajustar",
        "cancel": "Cancelar",
        "mute": "Silenciar",
        "radios_menu": "Radios favoritas",
        "search_radio": "Buscar radios en línea…",
        "searching_radio": "Buscando radios…",
        "search_radio_title": "Directorio de radios en línea",
        "search_radio_info": "Busca por nombre o género (y país opcional):",
        "search_radio_btn": "Buscar",
        "search_query_label": "Búsqueda:",
        "search_country_label": "País (código):",
        "pick_radio_info": "Selecciona una emisora ({count} resultado(s)):",
        "add_and_play": "Añadir y escuchar",
        "search_radio_none": "No se encontraron emisoras.",
        "search_radio_error": "No se pudo conectar al directorio Radio Browser ({err}).",
        "add_radio": "Añadir radio…",
        "stop_radio": "Detener radio",
        "clear_radios": "Borrar radios",
        "add_radio_title": "Añadir radio favorita",
        "add_radio_info": "Introduce el nombre y la URL de la emisión (HTTP/HTTPS):",
        "add_radio_ok": "Añadir",
        "radio_url_label": "URL:",
        "radio_error_title": "Error de reproducción",
        "radio_no_host": "No hay ninguna IP de amplificador Hegel configurada.",
        "radio_upnp_unavailable": "Servicio UPnP/DLNA no encontrado en el amplificador ({host}).",
        "configure_ip": "Configurar IP",
        "new_ip": "Nueva IP",
        "discover_ip": "Buscar automáticamente…",
        "discovering": "Buscando amplificador Hegel…",
        "discover_title": "Detección automática Hegel",
        "discover_found": "Amplificador(es) detectado(s):\n{devices}",
        "discover_none": "No se detectó ningún amplificador Hegel en la red local.",
        "clear_history": "Borrar historial",
        "language_menu": "Idioma",
        "lang_auto": "Automático ({lang})",
        "quit": "Salir",
        "new_ip_title": "Nueva IP del amplificador Hegel",
        "new_ip_info": "Introduce un nombre y la dirección IP local (puerto 50001):",
        "connect": "Conectar",
        "name_label": "Nombre:",
        "ip_label": "Dirección IP:",
    },
    "de": {
        "not_configured": "Nicht konfiguriert",
        "no_ip": "Keine IP konfiguriert",
        "connected": "Verbunden ({host})",
        "disconnected": "Getrennt ({host})",
        "volume_unknown": "Lautstärke: --",
        "volume_value": "Lautstärke: {vol}",
        "volume_up": "Lautstärke +",
        "volume_down": "Lautstärke -",
        "set_volume_menu": "Lautstärke festlegen…",
        "set_volume_title": "Lautstärke festlegen",
        "set_volume_msg": "Gewünschte Lautstärke eingeben (0 bis 99):",
        "set_volume_ok": "Festlegen",
        "cancel": "Abbrechen",
        "mute": "Stumm",
        "radios_menu": "Lieblingsradios",
        "search_radio": "Online-Radios suchen…",
        "searching_radio": "Radiosuche läuft…",
        "search_radio_title": "Online-Radioverzeichnis",
        "search_radio_info": "Nach Sendername oder Genre suchen (Land optional):",
        "search_radio_btn": "Suchen",
        "search_query_label": "Suche:",
        "search_country_label": "Ländercode:",
        "pick_radio_info": "Sender auswählen ({count} Ergebnis(se)):",
        "add_and_play": "Hinzufügen & abspielen",
        "search_radio_none": "Keine Sender gefunden.",
        "search_radio_error": "Radio-Browser-Verzeichnis nicht erreichbar ({err}).",
        "add_radio": "Radio hinzufügen…",
        "stop_radio": "Radio stoppen",
        "clear_radios": "Radios löschen",
        "add_radio_title": "Lieblingsradio hinzufügen",
        "add_radio_info": "Name und Stream-URL (HTTP/HTTPS) eingeben:",
        "add_radio_ok": "Hinzufügen",
        "radio_url_label": "Stream-URL:",
        "radio_error_title": "Radiowiedergabe-Fehler",
        "radio_no_host": "Keine IP-Adresse für den Hegel-Verstärker konfiguriert.",
        "radio_upnp_unavailable": "UPnP/DLNA-Dienst auf dem Verstärker ({host}) nicht gefunden.",
        "configure_ip": "IP konfigurieren",
        "new_ip": "Neue IP",
        "discover_ip": "Automatisch suchen…",
        "discovering": "Suche nach Hegel-Verstärker…",
        "discover_title": "Hegel-Erkennung",
        "discover_found": "Gefundene(r) Verstärker:\n{devices}",
        "discover_none": "Kein Hegel-Verstärker im lokalen Netzwerk gefunden.",
        "clear_history": "Verlauf löschen",
        "language_menu": "Sprache",
        "lang_auto": "Automatisch ({lang})",
        "quit": "Beenden",
        "new_ip_title": "Neue IP des Hegel-Verstärkers",
        "new_ip_info": "Namen und lokale IP-Adresse eingeben (Port 50001):",
        "connect": "Verbinden",
        "name_label": "Name:",
        "ip_label": "IP-Adresse:",
    },
    "it": {
        "not_configured": "Non configurato",
        "no_ip": "Nessun IP configurato",
        "connected": "Connesso ({host})",
        "disconnected": "Disconnesso ({host})",
        "volume_unknown": "Volume: --",
        "volume_value": "Volume: {vol}",
        "volume_up": "Volume +",
        "volume_down": "Volume -",
        "set_volume_menu": "Imposta volume…",
        "set_volume_title": "Imposta volume",
        "set_volume_msg": "Inserisci il volume desiderato (da 0 a 99):",
        "set_volume_ok": "Imposta",
        "cancel": "Annulla",
        "mute": "Muto",
        "radios_menu": "Radio preferite",
        "search_radio": "Cerca radio online…",
        "searching_radio": "Ricerca radio…",
        "search_radio_title": "Elenco radio online",
        "search_radio_info": "Cerca per nome o genere (e paese opzionale):",
        "search_radio_btn": "Cerca",
        "search_query_label": "Ricerca:",
        "search_country_label": "Paese (codice):",
        "pick_radio_info": "Seleziona una stazione ({count} risultato/i):",
        "add_and_play": "Aggiungi e ascolta",
        "search_radio_none": "Nessuna stazione trovata.",
        "search_radio_error": "Impossibile contattare Radio Browser ({err}).",
        "add_radio": "Aggiungi radio…",
        "stop_radio": "Ferma radio",
        "clear_radios": "Cancella radio",
        "add_radio_title": "Aggiungi radio preferita",
        "add_radio_info": "Inserisci il nome e l'URL dello stream audio (HTTP/HTTPS):",
        "add_radio_ok": "Aggiungi",
        "radio_url_label": "URL stream:",
        "radio_error_title": "Errore riproduzione radio",
        "radio_no_host": "Nessun IP dell'amplificatore Hegel configurato.",
        "radio_upnp_unavailable": "Servizio UPnP/DLNA non trovato sull'amplificatore ({host}).",
        "configure_ip": "Configura IP",
        "new_ip": "Nuovo IP",
        "discover_ip": "Rileva automaticamente…",
        "discovering": "Ricerca amplificatore Hegel…",
        "discover_title": "Rilevamento automatico Hegel",
        "discover_found": "Amplificatore/i rilevato/i:\n{devices}",
        "discover_none": "Nessun amplificatore Hegel rilevato sulla rete locale.",
        "clear_history": "Cancella cronologia",
        "language_menu": "Lingua",
        "lang_auto": "Automatico ({lang})",
        "quit": "Esci",
        "new_ip_title": "Nuovo IP dell'amplificatore Hegel",
        "new_ip_info": "Inserisci un nome e l'indirizzo IP locale (porta 50001):",
        "connect": "Connetti",
        "name_label": "Nome:",
        "ip_label": "Indirizzo IP:",
    },
    "sv": {
        "not_configured": "Ej konfigurerad",
        "no_ip": "Ingen IP konfigurerad",
        "connected": "Ansluten ({host})",
        "disconnected": "Frånkopplad ({host})",
        "volume_unknown": "Volym: --",
        "volume_value": "Volym: {vol}",
        "volume_up": "Volym +",
        "volume_down": "Volym -",
        "set_volume_menu": "Ställ in volym…",
        "set_volume_title": "Ställ in volym",
        "set_volume_msg": "Ange önskad volym (0 till 99):",
        "set_volume_ok": "Ställ in",
        "cancel": "Avbryt",
        "mute": "Ljud av",
        "radios_menu": "Favoritradio",
        "search_radio": "Sök webbradio…",
        "searching_radio": "Söker radiokanaler…",
        "search_radio_title": "Webbradiokatalog",
        "search_radio_info": "Sök efter kanalnamn eller genre (och valfritt land):",
        "search_radio_btn": "Sök",
        "search_query_label": "Sök:",
        "search_country_label": "Landskod:",
        "pick_radio_info": "Välj en kanal ({count} träff(ar)):",
        "add_and_play": "Lägg till och spela",
        "search_radio_none": "Inga kanaler hittades.",
        "search_radio_error": "Kunde inte nå Radio Browser ({err}).",
        "add_radio": "Lägg till radio…",
        "stop_radio": "Stoppa radio",
        "clear_radios": "Rensa radio",
        "add_radio_title": "Lägg till favoritradio",
        "add_radio_info": "Ange namn och ljudströmmens URL (HTTP/HTTPS):",
        "add_radio_ok": "Lägg till",
        "radio_url_label": "Ström-URL:",
        "radio_error_title": "Fel vid radiouppspelning",
        "radio_no_host": "Ingen IP konfigurerad för Hegel-förstärkaren.",
        "radio_upnp_unavailable": "UPnP/DLNA-tjänst hittades inte på förstärkaren ({host}).",
        "configure_ip": "Konfigurera IP",
        "new_ip": "Ny IP",
        "discover_ip": "Sök automatiskt…",
        "discovering": "Söker efter Hegel-förstärkare…",
        "discover_title": "Automatisk Hegel-sökning",
        "discover_found": "Hittade förstärkare:\n{devices}",
        "discover_none": "Ingen Hegel-förstärkare hittades i det lokala nätverket.",
        "clear_history": "Rensa historik",
        "language_menu": "Språk",
        "lang_auto": "Automatisk ({lang})",
        "quit": "Avsluta",
        "new_ip_title": "Ny IP för Hegel-förstärkaren",
        "new_ip_info": "Ange ett namn och lokal IP-adress (port 50001):",
        "connect": "Anslut",
        "name_label": "Namn:",
        "ip_label": "IP-adress:",
    },
    "no": {
        "not_configured": "Ikke konfigurert",
        "no_ip": "Ingen IP konfigurert",
        "connected": "Tilkoblet ({host})",
        "disconnected": "Frakoblet ({host})",
        "volume_unknown": "Volum: --",
        "volume_value": "Volum: {vol}",
        "volume_up": "Volum +",
        "volume_down": "Volum -",
        "set_volume_menu": "Angi volum…",
        "set_volume_title": "Angi volum",
        "set_volume_msg": "Skriv inn ønsket volum (0 til 99):",
        "set_volume_ok": "Angi",
        "cancel": "Avbryt",
        "mute": "Demp",
        "radios_menu": "Favorittradio",
        "search_radio": "Søk nettradio…",
        "searching_radio": "Søker etter radio…",
        "search_radio_title": "Nettradiokatalog",
        "search_radio_info": "Søk etter kanalnavn eller sjanger (og valgfritt land):",
        "search_radio_btn": "Søk",
        "search_query_label": "Søk:",
        "search_country_label": "Landskode:",
        "pick_radio_info": "Velg en kanal ({count} treff):",
        "add_and_play": "Legg til og spill",
        "search_radio_none": "Ingen kanaler funnet.",
        "search_radio_error": "Kunne ikke nå Radio Browser ({err}).",
        "add_radio": "Legg til radio…",
        "stop_radio": "Stopp radio",
        "clear_radios": "Tøm radioer",
        "add_radio_title": "Legg til favorittradio",
        "add_radio_info": "Skriv inn navn og lydstrømmens URL (HTTP/HTTPS):",
        "add_radio_ok": "Legg til",
        "radio_url_label": "Strøm-URL:",
        "radio_error_title": "Feil ved radioavspilling",
        "radio_no_host": "Ingen IP konfigurert for Hegel-forsterkeren.",
        "radio_upnp_unavailable": "UPnP/DLNA-tjeneste ikke funnet på forsterkeren ({host}).",
        "configure_ip": "Konfigurer IP",
        "new_ip": "Ny IP",
        "discover_ip": "Søk automatisk…",
        "discovering": "Søker etter Hegel-forsterker…",
        "discover_title": "Automatisk Hegel-søk",
        "discover_found": "Funnet forsterker(e):\n{devices}",
        "discover_none": "Ingen Hegel-forsterker funnet på det lokale nettverket.",
        "clear_history": "Tøm historikk",
        "language_menu": "Språk",
        "lang_auto": "Automatisk ({lang})",
        "quit": "Avslutt",
        "new_ip_title": "Ny IP for Hegel-forsterkeren",
        "new_ip_info": "Skriv inn et navn og lokal IP-adresse (port 50001):",
        "connect": "Koble til",
        "name_label": "Navn:",
        "ip_label": "IP-adresse:",
    },
    "pl": {
        "not_configured": "Nie skonfigurowano",
        "no_ip": "Brak skonfigurowanego IP",
        "connected": "Połączono ({host})",
        "disconnected": "Rozłączono ({host})",
        "volume_unknown": "Głośność: --",
        "volume_value": "Głośność: {vol}",
        "volume_up": "Głośność +",
        "volume_down": "Głośność -",
        "set_volume_menu": "Ustaw głośność…",
        "set_volume_title": "Ustaw głośność",
        "set_volume_msg": "Wpisz docelową głośność (od 0 do 99):",
        "set_volume_ok": "Ustaw",
        "cancel": "Anuluj",
        "mute": "Wycisz",
        "radios_menu": "Ulubione stacje",
        "search_radio": "Szukaj radia online…",
        "searching_radio": "Wyszukiwanie stacji…",
        "search_radio_title": "Katalog stacji radiowych",
        "search_radio_info": "Szukaj po nazwie lub gatunku (opcjonalnie kraj):",
        "search_radio_btn": "Szukaj",
        "search_query_label": "Szukaj:",
        "search_country_label": "Kod kraju:",
        "pick_radio_info": "Wybierz stację ({count} wynik(ów)):",
        "add_and_play": "Dodaj i odtwórz",
        "search_radio_none": "Nie znaleziono stacji.",
        "search_radio_error": "Nie można połączyć z katalogiem Radio Browser ({err}).",
        "add_radio": "Dodaj stację…",
        "stop_radio": "Zatrzymaj radio",
        "clear_radios": "Wyczyść stacje",
        "add_radio_title": "Dodaj ulubioną stację",
        "add_radio_info": "Podaj nazwę i adres URL strumienia audio (HTTP/HTTPS):",
        "add_radio_ok": "Dodaj",
        "radio_url_label": "URL strumienia:",
        "radio_error_title": "Błąd odtwarzania radia",
        "radio_no_host": "Brak skonfigurowanego adresu IP wzmacniacza Hegel.",
        "radio_upnp_unavailable": "Nie znaleziono usługi UPnP/DLNA na wzmacniaczu ({host}).",
        "configure_ip": "Konfiguruj IP",
        "new_ip": "Nowe IP",
        "discover_ip": "Wyszukaj automatycznie…",
        "discovering": "Wyszukiwanie wzmacniacza Hegel…",
        "discover_title": "Automatyczne wykrywanie Hegel",
        "discover_found": "Wykryte wzmacniacze:\n{devices}",
        "discover_none": "Nie wykryto wzmacniacza Hegel w sieci lokalnej.",
        "clear_history": "Wyczyść historię",
        "language_menu": "Język",
        "lang_auto": "Automatyczny ({lang})",
        "quit": "Zakończ",
        "new_ip_title": "Nowy adres IP wzmacniacza Hegel",
        "new_ip_info": "Podaj nazwę i lokalny adres IP (port 50001):",
        "connect": "Połącz",
        "name_label": "Nazwa:",
        "ip_label": "Adres IP:",
    },
    "nl": {
        "not_configured": "Niet geconfigureerd",
        "no_ip": "Geen IP geconfigureerd",
        "connected": "Verbonden ({host})",
        "disconnected": "Niet verbonden ({host})",
        "volume_unknown": "Volume: --",
        "volume_value": "Volume: {vol}",
        "volume_up": "Volume +",
        "volume_down": "Volume -",
        "set_volume_menu": "Volume instellen…",
        "set_volume_title": "Volume instellen",
        "set_volume_msg": "Voer het gewenste volume in (0 tot 99):",
        "set_volume_ok": "Instellen",
        "cancel": "Annuleren",
        "mute": "Dempen",
        "radios_menu": "Favoriete radio's",
        "search_radio": "Online radio zoeken…",
        "searching_radio": "Radio's zoeken…",
        "search_radio_title": "Online radiogids",
        "search_radio_info": "Zoek op zendernaam of genre (en optioneel land):",
        "search_radio_btn": "Zoeken",
        "search_query_label": "Zoeken:",
        "search_country_label": "Landcode:",
        "pick_radio_info": "Selecteer een zender ({count} resultaat/resultaten):",
        "add_and_play": "Toevoegen en afspelen",
        "search_radio_none": "Geen zenders gevonden.",
        "search_radio_error": "Kan Radio Browser-gids niet bereiken ({err}).",
        "add_radio": "Radio toevoegen…",
        "stop_radio": "Radio stoppen",
        "clear_radios": "Radio's wissen",
        "add_radio_title": "Favoriete radio toevoegen",
        "add_radio_info": "Vul de naam en stream-URL in (HTTP/HTTPS):",
        "add_radio_ok": "Toevoegen",
        "radio_url_label": "Stream-URL:",
        "radio_error_title": "Fout bij radio afspelen",
        "radio_no_host": "Geen IP-adres voor de Hegel-versterker geconfigureerd.",
        "radio_upnp_unavailable": "UPnP/DLNA-service niet gevonden op versterker ({host}).",
        "configure_ip": "IP configureren",
        "new_ip": "Nieuw IP",
        "discover_ip": "Automatisch zoeken…",
        "discovering": "Zoeken naar Hegel-versterker…",
        "discover_title": "Hegel automatisch detecteren",
        "discover_found": "Gevonden versterker(s):\n{devices}",
        "discover_none": "Geen Hegel-versterker gevonden in het lokale netwerk.",
        "clear_history": "Geschiedenis wissen",
        "language_menu": "Taal",
        "lang_auto": "Automatisch ({lang})",
        "quit": "Afsluiten",
        "new_ip_title": "Nieuw IP van de Hegel-versterker",
        "new_ip_info": "Vul een naam en het lokale IP-adres in (poort 50001):",
        "connect": "Verbinden",
        "name_label": "Naam:",
        "ip_label": "IP-adres:",
    },
}


def detect_system_language() -> str:
    """Detect the best matching supported language from macOS/system locale."""
    candidates: list[str] = []
    try:
        from Foundation import NSLocale  # type: ignore[import-not-found]

        preferred = NSLocale.preferredLanguages()
        if preferred:
            candidates.extend(str(item) for item in preferred)
    except Exception:  # noqa: BLE001
        pass

    for env_var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = os.environ.get(env_var)
        if val:
            candidates.append(val)

    loc = locale.getlocale()[0]
    if loc:
        candidates.append(loc)

    for candidate in candidates:
        norm = candidate.strip().lower()
        if not norm or norm in ("c", "posix"):
            continue
        prefix = norm.split("-")[0].split("_")[0].split(".")[0]
        if prefix in LANGUAGE_PREFIX_MAP:
            return LANGUAGE_PREFIX_MAP[prefix]
    return "en"


def resolve_language(setting: str | None) -> str:
    if setting in LANGUAGE_LABELS:
        return setting
    return detect_system_language()


def _normalize_ip_entries(raw_ips: list, fallback_host: str = "") -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw_ips:
        if isinstance(item, dict):
            ip = str(item.get("ip", "") or "").strip()
            name = str(item.get("name", "") or "").strip() or DEFAULT_AMP_NAME
        else:
            ip = str(item or "").strip()
            name = DEFAULT_AMP_NAME
        if ip and ip not in seen:
            seen.add(ip)
            entries.append({"name": name, "ip": ip})
    if fallback_host and fallback_host not in seen:
        entries.insert(0, {"name": DEFAULT_AMP_NAME, "ip": fallback_host})
    return entries


def _normalize_radio_entries(raw_radios: list) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw_radios:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url", "") or "").strip()
        name = str(item.get("name", "") or "").strip()
        parsed = urlparse(url)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            continue
        if url not in seen:
            seen.add(url)
            entries.append({"name": name or parsed.netloc, "url": url})
    return entries


def load_config() -> dict:
    data: dict = {
        "host": "",
        "port": DEFAULT_PORT,
        "ips": [],
        "language": DEFAULT_LANGUAGE,
        "radios": [],
        "active_radio": "",
    }
    if CONFIG_PATH.exists():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update(loaded)
        except (OSError, json.JSONDecodeError):
            pass
    host = str(data.get("host", "") or "").strip()
    ips = _normalize_ip_entries(data.get("ips") or [], fallback_host=host)
    raw_lang = str(data.get("language", DEFAULT_LANGUAGE) or DEFAULT_LANGUAGE).strip().lower()
    language = raw_lang if raw_lang in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE
    radios = _normalize_radio_entries(data.get("radios") or [])
    active_radio = str(data.get("active_radio", "") or "").strip()
    return {
        "host": host,
        "port": int(data.get("port", DEFAULT_PORT)),
        "ips": ips,
        "language": language,
        "radios": radios,
        "active_radio": active_radio,
    }


def save_config(
    host: str,
    port: int = DEFAULT_PORT,
    ips: list[dict[str, str]] | None = None,
    name: str | None = None,
    language: str | None = None,
    radios: list[dict[str, str]] | None = None,
    active_radio: str | None = None,
) -> None:
    host = host.strip()
    current = load_config()
    base_ips = current["ips"] if ips is None else _normalize_ip_entries(ips)
    if language is None:
        resolved_lang = current["language"]
    else:
        norm_lang = language.strip().lower()
        resolved_lang = norm_lang if norm_lang in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE
    base_radios = current["radios"] if radios is None else _normalize_radio_entries(radios)
    resolved_active_radio = current["active_radio"] if active_radio is None else active_radio.strip()
    if host:
        updated = False
        for entry in base_ips:
            if entry["ip"] == host:
                if name is not None:
                    entry["name"] = name.strip() or DEFAULT_AMP_NAME
                updated = True
                break
        if not updated:
            base_ips.append({"name": (name or "").strip() or DEFAULT_AMP_NAME, "ip": host})
    CONFIG_PATH.write_text(
        json.dumps(
            {
                "host": host,
                "port": port,
                "ips": base_ips,
                "language": resolved_lang,
                "radios": base_radios,
                "active_radio": resolved_active_radio,
            },
            indent=2,
        ),
        encoding="utf-8",
    )


_AVTRANSPORT_CACHE: dict[str, str] = {}
_AVTRANSPORT_CACHE_LOCK = threading.Lock()


def _parse_ssdp_location(raw_packet: bytes) -> str:
    text = raw_packet.decode("utf-8", errors="ignore")
    for line in text.splitlines():
        if ":" in line:
            key, val = line.split(":", 1)
            if key.strip().lower() == "location":
                return val.strip()
    return ""


def _parse_upnp_avtransport_url(root: ET.Element, base_url: str) -> str | None:
    for elem in root.iter():
        if elem.tag.rsplit("}", 1)[-1].lower() != "service":
            continue
        service_type = ""
        control_url = ""
        for child in elem:
            ctag = child.tag.rsplit("}", 1)[-1].lower()
            if ctag == "servicetype" and child.text:
                service_type = child.text.strip()
            elif ctag == "controlurl" and child.text:
                control_url = child.text.strip()
        if "avtransport" in service_type.lower() and control_url:
            return urljoin(base_url, control_url)
    return None


def _fetch_upnp_hegel_device(location: str, peer_ip: str) -> dict[str, str] | None:
    try:
        with urllib.request.urlopen(location, timeout=1.5) as resp:
            xml_bytes = resp.read(65536)
        root = ET.fromstring(xml_bytes)
    except Exception:  # noqa: BLE001
        return None

    fields: dict[str, str] = {}
    for elem in root.iter():
        tag = elem.tag.rsplit("}", 1)[-1].lower()
        if tag in ("manufacturer", "friendlyname", "modelname") and elem.text:
            fields.setdefault(tag, elem.text.strip())

    combined = " ".join(fields.values()).lower()
    if "hegel" not in combined:
        return None

    ip = urlparse(location).hostname or peer_ip
    if not ip:
        return None
    control_url = _parse_upnp_avtransport_url(root, location)
    if control_url:
        with _AVTRANSPORT_CACHE_LOCK:
            _AVTRANSPORT_CACHE[ip] = control_url
    name = fields.get("friendlyname") or fields.get("modelname") or DEFAULT_AMP_NAME
    return {"name": name, "ip": ip}


def _discover_via_ssdp(timeout: float = 2.0) -> list[dict[str, str]]:
    msg = (
        "M-SEARCH * HTTP/1.1\r\n"
        "HOST: 239.255.255.250:1900\r\n"
        'MAN: "ssdp:discover"\r\n'
        "MX: 2\r\n"
        "ST: ssdp:all\r\n"
        "\r\n"
    ).encode("ascii")
    locations: dict[str, str] = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        sock.settimeout(0.3)
        for _ in range(2):
            sock.sendto(msg, ("239.255.255.250", 1900))
            time.sleep(0.05)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                data, addr = sock.recvfrom(4096)
            except TimeoutError:
                continue
            except OSError:
                break
            loc = _parse_ssdp_location(data)
            if loc and loc not in locations:
                locations[loc] = addr[0]
    except OSError:
        return []
    finally:
        sock.close()

    if not locations:
        return []

    results: list[dict[str, str]] = []
    with ThreadPoolExecutor(max_workers=min(8, len(locations))) as pool:
        futures = [pool.submit(_fetch_upnp_hegel_device, loc, peer) for loc, peer in locations.items()]
        for fut in futures:
            item = fut.result()
            if item:
                results.append(item)
    return results


def _get_local_ipv4() -> str | None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("192.0.2.1", 80))
        ip = sock.getsockname()[0]
        return None if ip.startswith("127.") else ip
    except OSError:
        return None
    finally:
        sock.close()


def _probe_hegel_port(ip: str, port: int = DEFAULT_PORT) -> dict[str, str] | None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.4)
    try:
        sock.connect((ip, port))
        sock.sendall((COMMANDS["volume_query"] + "\r").encode("ascii"))
        sock.settimeout(0.6)
        raw = sock.recv(128).decode("ascii", errors="ignore")
    except OSError:
        return None
    finally:
        sock.close()

    for line in raw.replace("\n", "\r").split("\r"):
        cleaned = line.strip()
        if not cleaned:
            continue
        update = parse_reply_message(cleaned)
        if (update and (update.volume is not None or update.mute is not None)) or cleaned.startswith("-v."):
            return {"name": DEFAULT_AMP_NAME, "ip": ip}
    return None


def _scan_hegel_subnet(port: int = DEFAULT_PORT) -> list[dict[str, str]]:
    local_ip = _get_local_ipv4()
    if not local_ip:
        return []
    net = ipaddress.IPv4Network(f"{local_ip}/24", strict=False)
    candidates = [str(host) for host in net.hosts() if str(host) != local_ip]
    found: list[dict[str, str]] = []
    with ThreadPoolExecutor(max_workers=64) as pool:
        for item in pool.map(lambda ip: _probe_hegel_port(ip, port), candidates):
            if item:
                found.append(item)
    return found


def discover_hegel_amplifiers(port: int = DEFAULT_PORT) -> list[dict[str, str]]:
    """Discover Hegel amplifiers via SSDP/UPnP, with TCP port 50001 subnet fallback."""
    discovered = _discover_via_ssdp(timeout=1.8)
    if not discovered:
        discovered = _scan_hegel_subnet(port=port)
    unique: list[dict[str, str]] = []
    seen: set[str] = set()
    for entry in discovered:
        ip = entry["ip"].strip()
        if ip and ip not in seen:
            seen.add(ip)
            unique.append({"name": entry["name"] or DEFAULT_AMP_NAME, "ip": ip})
    return unique


def discover_avtransport_url(host: str, *, force_refresh: bool = False) -> str | None:
    """Find the UPnP AVTransport controlURL for a given Hegel amplifier IP."""
    host = host.strip()
    if not host:
        return None
    if not force_refresh:
        with _AVTRANSPORT_CACHE_LOCK:
            cached = _AVTRANSPORT_CACHE.get(host)
        if cached:
            return cached

    _discover_via_ssdp(timeout=1.6)
    with _AVTRANSPORT_CACHE_LOCK:
        cached = _AVTRANSPORT_CACHE.get(host)
    if cached:
        return cached

    for port in (38400, 49152, 49153, 8080):
        for path in ("/description.xml", "/desc.xml", "/DeviceDescription.xml"):
            location = f"http://{host}:{port}{path}"
            try:
                with urllib.request.urlopen(location, timeout=0.6) as resp:
                    root = ET.fromstring(resp.read(65536))
                control_url = _parse_upnp_avtransport_url(root, location)
                if control_url:
                    with _AVTRANSPORT_CACHE_LOCK:
                        _AVTRANSPORT_CACHE[host] = control_url
                    return control_url
            except Exception:  # noqa: BLE001
                continue
    return None


def _parse_playlist_url(body: str, base_url: str) -> str | None:
    pls_match = re.search(r"(?im)^File\d+\s*=\s*(\S+)", body)
    if pls_match:
        return urljoin(base_url, pls_match.group(1).strip())
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        resolved = urljoin(base_url, line)
        lowered = urlparse(resolved).path.lower()
        if lowered.endswith((".ts", ".m4s")):
            return None  # HLS media segment playlist; keep original playlist URL
        return resolved
    return None


def _resolve_radio_stream(url: str, depth: int = 0) -> tuple[str, str]:
    """Resolve playlists (.pls/.m3u) and HTTP redirects without draining live streams."""
    if depth > 2:
        return url, "audio/mpeg"
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "HegelControl/1.0", "Icy-MetaData": "0"},
        )
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            final_url = resp.geturl() or url
            ctype = (resp.headers.get_content_type() or "").lower()
            path_lower = urlparse(final_url).path.lower()
            is_playlist = (
                ctype in ("audio/x-scpls", "audio/x-mpegurl", "audio/mpegurl", "application/pls+xml", "text/plain")
                or path_lower.endswith((".pls", ".m3u", ".m3u8"))
            )
            if is_playlist:
                body = resp.read(65536).decode("utf-8", errors="ignore")
                extracted = _parse_playlist_url(body, final_url)
                if extracted and extracted != final_url:
                    return _resolve_radio_stream(extracted, depth + 1)
                return final_url, "audio/mpeg"
            if ctype.startswith("audio/") or ctype == "application/ogg":
                return final_url, ctype
            return final_url, "audio/mpeg"
    except Exception:  # noqa: BLE001
        return url, "audio/mpeg"


def _send_upnp_soap(control_url: str, action: str, body_xml: str, timeout: float = 4.0) -> bytes:
    service = "urn:schemas-upnp-org:service:AVTransport:1"
    envelope = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
        "<s:Body>"
        f'<u:{action} xmlns:u="{service}">'
        f"{body_xml}"
        f"</u:{action}>"
        "</s:Body>"
        "</s:Envelope>"
    ).encode("utf-8")
    req = urllib.request.Request(
        control_url,
        data=envelope,
        method="POST",
        headers={
            "Content-Type": 'text/xml; charset="utf-8"',
            "SOAPAction": f'"{service}#{action}"',
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _build_didl_metadata(title: str, stream_url: str, mime_type: str) -> str:
    safe_title = xml_escape(title or "Radio")
    safe_url = xml_escape(stream_url, {'"': "&quot;"})
    safe_mime = xml_escape(mime_type or "audio/mpeg", {'"': "&quot;"})
    return (
        '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">'
        '<item id="0" parentID="-1" restricted="false">'
        f"<dc:title>{safe_title}</dc:title>"
        "<upnp:class>object.item.audioItem.audioBroadcast</upnp:class>"
        f'<res protocolInfo="http-get:*:{safe_mime}:*">{safe_url}</res>'
        "</item>"
        "</DIDL-Lite>"
    )


def play_radio_on_hegel(host: str, name: str, url: str) -> None:
    """Cast a radio stream URL to a Hegel amplifier via UPnP AVTransport."""
    stream_url, mime_type = _resolve_radio_stream(url)
    didl = _build_didl_metadata(name, stream_url, mime_type)
    set_uri_body = (
        "<InstanceID>0</InstanceID>"
        f"<CurrentURI>{xml_escape(stream_url)}</CurrentURI>"
        f"<CurrentURIMetaData>{xml_escape(didl)}</CurrentURIMetaData>"
    )
    play_body = "<InstanceID>0</InstanceID><Speed>1</Speed>"

    for attempt in range(2):
        control_url = discover_avtransport_url(host, force_refresh=(attempt > 0))
        if not control_url:
            raise LookupError(host)
        try:
            try:
                _send_upnp_soap(control_url, "Stop", "<InstanceID>0</InstanceID>", timeout=2.0)
            except Exception:  # noqa: BLE001
                pass
            _send_upnp_soap(control_url, "SetAVTransportURI", set_uri_body)
            _send_upnp_soap(control_url, "Play", play_body)
            return
        except (urllib.error.URLError, OSError):
            with _AVTRANSPORT_CACHE_LOCK:
                _AVTRANSPORT_CACHE.pop(host, None)
            if attempt == 1:
                raise


def stop_radio_on_hegel(host: str) -> None:
    """Stop active UPnP AVTransport playback on the Hegel amplifier."""
    control_url = discover_avtransport_url(host)
    if not control_url:
        raise LookupError(host)
    _send_upnp_soap(control_url, "Stop", "<InstanceID>0</InstanceID>")


RADIO_BROWSER_SERVERS = (
    "de1.api.radio-browser.info",
    "fi1.api.radio-browser.info",
    "at1.api.radio-browser.info",
)


def _fetch_radio_browser_json(params: dict[str, str], timeout: float = 5.0) -> list[dict]:
    qs = urlencode(params)
    last_exc: Exception | None = None
    for server in RADIO_BROWSER_SERVERS:
        url = f"https://{server}/json/stations/search?{qs}"
        req = urllib.request.Request(url, headers={"User-Agent": "HegelControl/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read(524288).decode("utf-8", errors="ignore"))
            if isinstance(data, list):
                return data
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue
    if last_exc is not None:
        raise last_exc
    return []


def search_radio_stations(
    query: str = "", country: str = "", limit: int = 25
) -> list[dict[str, str]]:
    """Search stations from the online Radio Browser directory."""
    query = query.strip()
    country = country.strip().upper()
    base_params: dict[str, str] = {
        "hidebroken": "true",
        "order": "clickcount",
        "reverse": "true",
        "limit": str(limit),
    }
    if len(country) == 2 and country.isalpha():
        base_params["countrycode"] = country

    raw_items: list[dict] = []
    if query:
        raw_items = _fetch_radio_browser_json({**base_params, "name": query})
        if not raw_items:
            raw_items = _fetch_radio_browser_json({**base_params, "tag": query})
    else:
        raw_items = _fetch_radio_browser_json(base_params)

    stations: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    # Prefer direct non-HLS streams for better UPnP/DLNA compatibility on Hegel.
    ordered = sorted(raw_items, key=lambda item: 1 if item.get("hls") == 1 else 0)
    for item in ordered:
        url = str(item.get("url_resolved") or item.get("url") or "").strip()
        parsed = urlparse(url)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            continue
        if url in seen_urls:
            continue
        seen_urls.add(url)
        name = str(item.get("name") or "").strip() or parsed.netloc
        cc = str(item.get("countrycode") or "").strip().upper()
        codec = str(item.get("codec") or "").strip().upper()
        bitrate = int(item.get("bitrate") or 0)
        stations.append(
            {
                "name": name,
                "url": url,
                "country": cc,
                "codec": codec,
                "bitrate": str(bitrate) if bitrate > 0 else "",
            }
        )
    return stations


class HegelBridge:
    """Runs HegelClient on a background asyncio thread."""

    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        self._client: HegelClient | None = None
        self._lock = threading.Lock()
        self._host: str = ""
        self._port: int = DEFAULT_PORT
        self._volume: int | None = None
        self._mute: bool | None = None
        self._last_error: str | None = None
        self._connect_gen: int = 0

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def snapshot(self) -> dict:
        with self._lock:
            connected = self._client is not None and self._client.is_connected()
            return {
                "host": self._host,
                "port": self._port,
                "connected": connected,
                "volume": self._volume,
                "mute": self._mute,
                "last_error": self._last_error,
            }

    def _apply_update(self, update: HegelStateUpdate | None) -> None:
        if not update:
            return
        with self._lock:
            if update.volume is not None:
                self._volume = round(update.volume * 100)
            if update.mute is not None:
                self._mute = update.mute

    def _on_push(self, raw_msg: str) -> None:
        self._apply_update(parse_reply_message(raw_msg))

    def connect(self, host: str, port: int = DEFAULT_PORT, *, delay: float = 0.0) -> None:
        host = host.strip()
        if not host:
            return
        with self._lock:
            self._connect_gen += 1
            gen = self._connect_gen
        asyncio.run_coroutine_threadsafe(
            self._connect_async(host, port, gen, delay=delay), self._loop
        )

    def reconnect(self, *, delay: float = 1.5) -> None:
        """Reconnect to the last configured amplifier after system wake."""
        with self._lock:
            host = self._host
            port = self._port
        if host:
            self.connect(host, port, delay=delay)

    def disconnect(self, *, wait: bool = True) -> None:
        """Close the active TCP connection cleanly (e.g. before system sleep)."""
        with self._lock:
            self._connect_gen += 1
        if not self._loop.is_running():
            return
        fut = asyncio.run_coroutine_threadsafe(self._disconnect_async(), self._loop)
        if wait:
            try:
                fut.result(timeout=2.0)
            except Exception:  # noqa: BLE001
                pass

    async def _disconnect_async(self) -> None:
        if self._client is not None:
            try:
                await self._client.stop()
            finally:
                self._client = None
        with self._lock:
            self._volume = None
            self._mute = None
            self._last_error = None

    async def _connect_async(
        self, host: str, port: int, gen: int, *, delay: float = 0.0
    ) -> None:
        if delay > 0:
            await asyncio.sleep(delay)
        with self._lock:
            if gen != self._connect_gen:
                return
        if self._client is not None:
            await self._client.stop()
            self._client = None
        with self._lock:
            if gen != self._connect_gen:
                return
            self._host = host
            self._port = port
            self._volume = None
            self._mute = None
            self._last_error = None
        client = HegelClient(host, port)
        client.add_push_callback(self._on_push)
        self._client = client
        await client.start()
        try:
            await client.ensure_connected(timeout=5.0)
            vol = await client.send(COMMANDS["volume_query"], timeout=3.0)
            self._apply_update(vol)
            mute = await client.send(COMMANDS["mute_query"], timeout=3.0)
            self._apply_update(mute)
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                self._last_error = str(exc) or exc.__class__.__name__

    def send_command(self, command: str, *, expect_reply: bool = True) -> None:
        asyncio.run_coroutine_threadsafe(
            self._send_async(command, expect_reply=expect_reply), self._loop
        )

    def refresh_volume(self) -> None:
        """Query current amplifier volume if a connection is active."""
        asyncio.run_coroutine_threadsafe(
            self._send_async(COMMANDS["volume_query"], require_connected=True),
            self._loop,
        )

    async def _send_async(
        self,
        command: str,
        *,
        expect_reply: bool = True,
        require_connected: bool = False,
    ) -> None:
        if self._client is None or (require_connected and not self._client.is_connected()):
            return
        try:
            update = await self._client.send(
                command, expect_reply=expect_reply, timeout=3.0
            )
            self._apply_update(update)
            with self._lock:
                self._last_error = None
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                self._last_error = str(exc) or exc.__class__.__name__

    async def _step_volume_async(self, command: str) -> None:
        if self._client is None:
            return
        try:
            await self._client.send(command, expect_reply=False, timeout=3.0)
            await asyncio.sleep(0.08)
            update = await self._client.send(COMMANDS["volume_query"], timeout=3.0)
            self._apply_update(update)
            with self._lock:
                self._last_error = None
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                self._last_error = str(exc) or exc.__class__.__name__

    def volume_up(self) -> None:
        asyncio.run_coroutine_threadsafe(
            self._step_volume_async(COMMANDS["volume_up"]), self._loop
        )

    def volume_down(self) -> None:
        asyncio.run_coroutine_threadsafe(
            self._step_volume_async(COMMANDS["volume_down"]), self._loop
        )

    def set_volume(self, level: int) -> None:
        clamped = max(0, min(99, int(level)))
        self.send_command(COMMANDS["volume_set"](clamped))

    def toggle_mute(self) -> None:
        with self._lock:
            is_muted = bool(self._mute)
        cmd = COMMANDS["mute_off"] if is_muted else COMMANDS["mute_on"]
        self.send_command(cmd)

    def stop(self) -> None:
        async def _shutdown() -> None:
            if self._client is not None:
                await self._client.stop()

        if self._loop.is_running():
            fut = asyncio.run_coroutine_threadsafe(_shutdown(), self._loop)
            try:
                fut.result(timeout=2.0)
            except Exception:  # noqa: BLE001
                pass
            self._loop.call_soon_threadsafe(self._loop.stop)


def start_local_api(bridge: HegelBridge) -> ThreadingHTTPServer:
    """Expose a localhost-only endpoint for Spotlight/Shortcuts integration."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path != "/volume":
                self.send_response(404)
                self.end_headers()
                return
            params = parse_qs(parsed.query)
            raw_level = params.get("level", [None])[0]
            try:
                level = int(raw_level)
            except (TypeError, ValueError):
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b'{"error": "invalid level"}')
                return
            bridge.set_volume(level)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"ok": True, "level": max(0, min(99, level))}).encode())

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", LOCAL_API_PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class _ActionTarget(NSObject):
    """Objective-C target bridge for NSButton callbacks in custom menu rows."""

    def initWithCallback_(self, cb):  # noqa: N802
        self = objc.super(_ActionTarget, self).init()
        if self is None:
            return None
        self._cb = cb
        return self

    @objc.IBAction
    def clicked_(self, _sender) -> None:  # noqa: N802
        if self._cb:
            self._cb()


class _SleepWakeObserver(NSObject):
    """Objective-C observer for macOS sleep and wake notifications."""

    @objc.python_method
    def configure(self, on_sleep, on_wake) -> _SleepWakeObserver:
        self._on_sleep = on_sleep
        self._on_wake = on_wake
        return self

    def onWillSleep_(self, _notification) -> None:  # noqa: N802
        if getattr(self, "_on_sleep", None):
            self._on_sleep()

    def onDidWake_(self, _notification) -> None:  # noqa: N802
        if getattr(self, "_on_wake", None):
            self._on_wake()


class HegelMenuApp(rumps.App):
    """Menu bar UI for Hegel volume control."""

    def __init__(self) -> None:
        icon_path = str(ICON_PATH) if ICON_PATH.exists() else None
        super().__init__("Hegel", title=" --", icon=icon_path, template=True, quit_button=None)
        if self._icon_nsimage is not None:
            self._icon_nsimage.setSize_((40, 16))
        cfg = load_config()
        self._lang_setting: str = cfg.get("language", DEFAULT_LANGUAGE)
        self._lang: str = resolve_language(self._lang_setting)
        self.bridge = HegelBridge()
        self.local_api = start_local_api(self.bridge)
        self.status_item = rumps.MenuItem(self._tr("not_configured"))
        self.status_item.set_callback(None)
        self._last_slider_ts = 0.0
        self._last_slider_val: int | None = None
        self.vol_label_item = rumps.MenuItem(self._tr("volume_unknown"))
        self.vol_label_item.set_callback(None)
        self.volume_slider = rumps.SliderMenuItem(
            value=0,
            min_value=0,
            max_value=99,
            callback=self.on_volume_slider,
            dimensions=(180, 20),
        )
        self.vol_up_item = rumps.MenuItem(self._tr("volume_up"), callback=self.on_volume_up)
        self.vol_down_item = rumps.MenuItem(self._tr("volume_down"), callback=self.on_volume_down)
        self.vol_set_item = rumps.MenuItem(self._tr("set_volume_menu"), callback=self.on_set_volume)
        self.mute_item = rumps.MenuItem(self._tr("mute"), callback=self.on_toggle_mute)
        self.radios_menu = rumps.MenuItem(self._tr("radios_menu"))
        self.config_menu = rumps.MenuItem(self._tr("configure_ip"))
        self.language_menu = rumps.MenuItem(self._tr("language_menu"))
        self.quit_item = rumps.MenuItem(self._tr("quit"), callback=self.on_quit)
        self.menu = [
            self.status_item,
            None,
            self.vol_label_item,
            self.volume_slider,
            self.vol_up_item,
            self.vol_down_item,
            self.vol_set_item,
            self.mute_item,
            None,
            self.radios_menu,
            self.config_menu,
            self.language_menu,
            self.quit_item,
        ]
        self._ip_row_targets: list[_ActionTarget] = []
        self._radio_row_targets: list[_ActionTarget] = []
        self._discovery_lock = threading.Lock()
        self._discovering = False
        self._pending_discovery: tuple[bool, list[dict[str, str]]] | None = None
        self._radio_lock = threading.Lock()
        self._radio_busy = False
        self._radio_searching = False
        self._pending_radio_result: tuple[str, str | None] | None = None
        self._pending_radio_search: tuple[list[dict[str, str]], str | None] | None = None
        self._rebuild_radios_menu(cfg)
        self._rebuild_ip_menu(cfg)
        self._rebuild_language_menu()
        if cfg.get("host"):
            self.bridge.connect(cfg["host"], int(cfg.get("port", DEFAULT_PORT)))
        else:
            self._start_discovery(manual=False)
        self._timer = rumps.Timer(self._refresh_ui, 0.5)
        self._timer.start()
        self._volume_timer = rumps.Timer(self._poll_volume, VOLUME_REFRESH_INTERVAL)
        self._volume_timer.start()
        self._sleeping = False
        self._sleep_observer = _SleepWakeObserver.alloc().init().configure(
            self._on_system_sleep, self._on_system_wake
        )
        nc = NSWorkspace.sharedWorkspace().notificationCenter()
        nc.addObserver_selector_name_object_(
            self._sleep_observer, "onWillSleep:", NSWorkspaceWillSleepNotification, None
        )
        nc.addObserver_selector_name_object_(
            self._sleep_observer, "onDidWake:", NSWorkspaceDidWakeNotification, None
        )

    def _tr(self, key: str, **kwargs: object) -> str:
        table = TRANSLATIONS.get(self._lang, TRANSLATIONS["en"])
        template = table.get(key) or TRANSLATIONS["en"].get(key, key)
        return template.format(**kwargs) if kwargs else template

    def _make_row_item(
        self,
        title: str,
        active: bool,
        on_select,
        on_delete,
        targets: list[_ActionTarget],
    ) -> rumps.MenuItem:
        item = rumps.MenuItem(title)
        row = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, 260, 24))
        label = f"✓ {title}" if active else f"   {title}"
        select_btn = NSButton.alloc().initWithFrame_(NSMakeRect(10, 1, 220, 22))
        select_btn.setTitle_(label)
        select_btn.setBordered_(False)
        select_btn.setAlignment_(NSTextAlignmentLeft)
        select_btn.setFont_(NSFont.menuFontOfSize_(13))

        def _select() -> None:
            menu = item._menuitem.menu()
            if menu is not None:
                menu.cancelTracking()
            on_select()

        select_target = _ActionTarget.alloc().initWithCallback_(_select)
        select_btn.setTarget_(select_target)
        select_btn.setAction_("clicked:")
        del_btn = NSButton.alloc().initWithFrame_(NSMakeRect(232, 2, 22, 20))
        del_btn.setTitle_("✕")
        del_btn.setBordered_(False)
        del_btn.setAlignment_(NSTextAlignmentCenter)
        del_btn.setFont_(NSFont.systemFontOfSize_(11))
        del_target = _ActionTarget.alloc().initWithCallback_(on_delete)
        del_btn.setTarget_(del_target)
        del_btn.setAction_("clicked:")
        targets.extend([select_target, del_target])
        row.addSubview_(select_btn)
        row.addSubview_(del_btn)
        item._menuitem.setView_(row)
        return item

    def _make_ip_row_item(self, entry: dict[str, str], active: bool) -> rumps.MenuItem:
        ip = entry["ip"]
        name = entry.get("name") or DEFAULT_AMP_NAME
        return self._make_row_item(
            f"{name} ({ip})",
            active,
            lambda: self.on_select_ip(ip),
            lambda: self.on_delete_ip(ip),
            self._ip_row_targets,
        )

    def _make_radio_row_item(self, entry: dict[str, str], active: bool) -> rumps.MenuItem:
        url = entry["url"]
        name = entry.get("name") or url
        return self._make_row_item(
            name,
            active,
            lambda: self.on_play_radio(entry),
            lambda: self.on_delete_radio(url),
            self._radio_row_targets,
        )

    def _rebuild_radios_menu(self, cfg: dict | None = None) -> None:
        if cfg is None:
            cfg = load_config()
        active_radio = cfg.get("active_radio", "")
        radios = cfg.get("radios", [])
        self._radio_row_targets.clear()
        if self.radios_menu._menu is not None:
            self.radios_menu.clear()
        self.radios_menu.add(rumps.MenuItem(self._tr("search_radio"), callback=self.on_search_radio))
        self.radios_menu.add(rumps.MenuItem(self._tr("add_radio"), callback=self.on_add_radio))
        self.radios_menu.add(rumps.MenuItem(self._tr("stop_radio"), callback=self.on_stop_radio))
        if radios:
            self.radios_menu.add(None)
            for entry in radios:
                self.radios_menu.add(
                    self._make_radio_row_item(entry, entry["url"] == active_radio)
                )
            self.radios_menu.add(None)
            self.radios_menu.add(
                rumps.MenuItem(self._tr("clear_radios"), callback=self.on_clear_radios)
            )

    def _rebuild_ip_menu(self, cfg: dict | None = None) -> None:
        if cfg is None:
            cfg = load_config()
        active_host = cfg.get("host", "")
        ips = cfg.get("ips", [])
        self._ip_row_targets.clear()
        if self.config_menu._menu is not None:
            self.config_menu.clear()
        self.config_menu.add(rumps.MenuItem(self._tr("new_ip"), callback=self.on_new_ip))
        self.config_menu.add(rumps.MenuItem(self._tr("discover_ip"), callback=self.on_discover_ip))
        if ips:
            self.config_menu.add(None)
            for entry in ips:
                self.config_menu.add(
                    self._make_ip_row_item(entry, entry["ip"] == active_host)
                )
            self.config_menu.add(None)
            self.config_menu.add(
                rumps.MenuItem(self._tr("clear_history"), callback=self.on_clear_history)
            )

    def _rebuild_language_menu(self) -> None:
        if self.language_menu._menu is not None:
            self.language_menu.clear()
        sys_lang = detect_system_language().upper()
        choices = [("auto", self._tr("lang_auto", lang=sys_lang)), *LANGUAGE_LABELS.items()]
        for code, label in choices:
            item = rumps.MenuItem(
                label,
                callback=lambda _sender, lang_code=code: self.on_select_language(lang_code),
            )
            item.state = self._lang_setting == code
            self.language_menu.add(item)

    def on_select_language(self, language: str) -> None:
        if language not in SUPPORTED_LANGUAGES:
            return
        cfg = load_config()
        save_config(
            cfg.get("host", ""),
            int(cfg.get("port", DEFAULT_PORT)),
            cfg.get("ips"),
            language=language,
        )
        self._lang_setting = language
        self._lang = resolve_language(language)
        self.vol_up_item.title = self._tr("volume_up")
        self.vol_down_item.title = self._tr("volume_down")
        self.vol_set_item.title = self._tr("set_volume_menu")
        self.mute_item.title = self._tr("mute")
        self.radios_menu.title = self._tr("radios_menu")
        self.config_menu.title = self._tr("configure_ip")
        self.language_menu.title = self._tr("language_menu")
        self.quit_item.title = self._tr("quit")
        self._rebuild_radios_menu(cfg)
        self._rebuild_ip_menu(cfg)
        self._rebuild_language_menu()
        self._refresh_ui(None)

    def _start_discovery(self, *, manual: bool) -> None:
        with self._discovery_lock:
            if self._discovering:
                return
            self._discovering = True

        def _worker() -> None:
            found = discover_hegel_amplifiers(DEFAULT_PORT)
            with self._discovery_lock:
                self._discovering = False
                self._pending_discovery = (manual, found)

        threading.Thread(target=_worker, daemon=True).start()

    def _consume_discovery_result(self) -> None:
        with self._discovery_lock:
            pending = self._pending_discovery
            self._pending_discovery = None
        if pending is None:
            return
        manual, found = pending
        if found:
            cfg = load_config()
            existing_ips = list(cfg.get("ips", []))
            known = {entry["ip"] for entry in existing_ips}
            for entry in found:
                if entry["ip"] not in known:
                    existing_ips.append(entry)
                    known.add(entry["ip"])
            current_host = cfg.get("host", "")
            port = int(cfg.get("port", DEFAULT_PORT))
            target_host = current_host
            should_connect = False
            if not current_host:
                target_host = found[0]["ip"]
                should_connect = True
            elif manual and not self.bridge.snapshot()["connected"]:
                target_host = found[0]["ip"]
                should_connect = True
            save_config(target_host, port, existing_ips)
            self._rebuild_ip_menu()
            if should_connect:
                self.bridge.connect(target_host, port)
        if manual:
            self._show_discovery_alert(found)

    def _show_discovery_alert(self, found: list[dict[str, str]]) -> None:
        alert = NSAlert.alloc().init()
        alert.setMessageText_(self._tr("discover_title"))
        if found:
            devices = "\n".join(f"• {d['name']} ({d['ip']})" for d in found)
            alert.setInformativeText_(self._tr("discover_found", devices=devices))
        else:
            alert.setInformativeText_(self._tr("discover_none"))
        alert.addButtonWithTitle_("OK")
        NSApp.activateIgnoringOtherApps_(True)
        alert.runModal()

    def on_discover_ip(self, _sender: rumps.MenuItem) -> None:
        self._start_discovery(manual=True)

    def _consume_radio_result(self) -> None:
        with self._radio_lock:
            result = self._pending_radio_result
            self._pending_radio_result = None
        if result is None:
            return
        active_url, error_msg = result
        cfg = load_config()
        save_config(
            cfg.get("host", ""),
            int(cfg.get("port", DEFAULT_PORT)),
            cfg.get("ips"),
            active_radio=active_url,
        )
        self._rebuild_radios_menu()
        if error_msg:
            alert = NSAlert.alloc().init()
            alert.setMessageText_(self._tr("radio_error_title"))
            alert.setInformativeText_(error_msg)
            alert.addButtonWithTitle_("OK")
            NSApp.activateIgnoringOtherApps_(True)
            alert.runModal()

    def on_play_radio(self, entry: dict[str, str]) -> None:
        host = self.bridge.snapshot()["host"] or load_config().get("host", "")
        if not host:
            alert = NSAlert.alloc().init()
            alert.setMessageText_(self._tr("radio_error_title"))
            alert.setInformativeText_(self._tr("radio_no_host"))
            alert.addButtonWithTitle_("OK")
            NSApp.activateIgnoringOtherApps_(True)
            alert.runModal()
            return
        with self._radio_lock:
            if self._radio_busy:
                return
            self._radio_busy = True

        self.bridge.send_command("-p.1", expect_reply=False)
        url = entry["url"]
        name = entry.get("name") or url

        def _worker() -> None:
            err: str | None = None
            active_url = url
            try:
                play_radio_on_hegel(host, name, url)
            except LookupError:
                active_url = ""
                err = self._tr("radio_upnp_unavailable", host=host)
            except Exception as exc:  # noqa: BLE001
                active_url = ""
                err = str(exc) or exc.__class__.__name__
            with self._radio_lock:
                self._radio_busy = False
                self._pending_radio_result = (active_url, err)

        threading.Thread(target=_worker, daemon=True).start()

    def on_stop_radio(self, _sender: rumps.MenuItem) -> None:
        host = self.bridge.snapshot()["host"] or load_config().get("host", "")
        if not host:
            return
        with self._radio_lock:
            if self._radio_busy:
                return
            self._radio_busy = True

        def _worker() -> None:
            err: str | None = None
            try:
                stop_radio_on_hegel(host)
            except LookupError:
                err = self._tr("radio_upnp_unavailable", host=host)
            except Exception as exc:  # noqa: BLE001
                err = str(exc) or exc.__class__.__name__
            with self._radio_lock:
                self._radio_busy = False
                self._pending_radio_result = ("", err)

        threading.Thread(target=_worker, daemon=True).start()

    def _save_radio_favorite(self, name: str, url: str) -> dict[str, str] | None:
        url = url.strip()
        name = name.strip()
        parsed = urlparse(url)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return None
        cfg = load_config()
        radios = list(cfg.get("radios", []))
        saved_entry = {"name": name or parsed.netloc, "url": url}
        updated = False
        for entry in radios:
            if entry["url"] == url:
                if name:
                    entry["name"] = name
                saved_entry = entry
                updated = True
                break
        if not updated:
            radios.append(saved_entry)
        save_config(
            cfg.get("host", ""),
            int(cfg.get("port", DEFAULT_PORT)),
            cfg.get("ips"),
            radios=radios,
        )
        self._rebuild_radios_menu()
        return saved_entry

    def _consume_radio_search(self) -> None:
        with self._radio_lock:
            pending = self._pending_radio_search
            self._pending_radio_search = None
        if pending is None:
            return
        stations, error_msg = pending
        if error_msg:
            alert = NSAlert.alloc().init()
            alert.setMessageText_(self._tr("search_radio_title"))
            alert.setInformativeText_(self._tr("search_radio_error", err=error_msg))
            alert.addButtonWithTitle_("OK")
            NSApp.activateIgnoringOtherApps_(True)
            alert.runModal()
            return
        if not stations:
            alert = NSAlert.alloc().init()
            alert.setMessageText_(self._tr("search_radio_title"))
            alert.setInformativeText_(self._tr("search_radio_none"))
            alert.addButtonWithTitle_("OK")
            NSApp.activateIgnoringOtherApps_(True)
            alert.runModal()
            return
        self._show_radio_search_results(stations)

    def _show_radio_search_results(self, stations: list[dict[str, str]]) -> None:
        alert = NSAlert.alloc().init()
        alert.setMessageText_(self._tr("search_radio_title"))
        alert.setInformativeText_(self._tr("pick_radio_info", count=len(stations)))
        alert.addButtonWithTitle_(self._tr("add_and_play"))
        alert.addButtonWithTitle_(self._tr("add_radio_ok"))
        alert.addButtonWithTitle_(self._tr("cancel"))
        popup = NSPopUpButton.alloc().initWithFrame_pullsDown_(NSMakeRect(0, 0, 380, 26), False)
        for st in stations:
            meta_parts = [p for p in (st.get("country"), st.get("codec")) if p]
            if st.get("bitrate"):
                meta_parts.append(f"{st['bitrate']} kbps")
            suffix = f" ({' · '.join(meta_parts)})" if meta_parts else ""
            popup.addItemWithTitle_(f"{st['name']}{suffix}")
        alert.setAccessoryView_(popup)
        NSApp.activateIgnoringOtherApps_(True)
        resp = alert.runModal()
        if resp in (1000, 1001):
            idx = int(popup.indexOfSelectedItem())
            if 0 <= idx < len(stations):
                chosen = stations[idx]
                saved = self._save_radio_favorite(chosen["name"], chosen["url"])
                if saved and resp == 1000:
                    self.on_play_radio(saved)

    def on_search_radio(self, _sender: rumps.MenuItem) -> None:
        with self._radio_lock:
            if self._radio_searching:
                return
        alert = NSAlert.alloc().init()
        alert.setMessageText_(self._tr("search_radio_title"))
        alert.setInformativeText_(self._tr("search_radio_info"))
        alert.addButtonWithTitle_(self._tr("search_radio_btn"))
        alert.addButtonWithTitle_(self._tr("cancel"))
        accessory = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, 320, 62))
        query_label = NSTextField.labelWithString_(self._tr("search_query_label"))
        query_label.setFrame_(NSMakeRect(0, 36, 100, 20))
        query_field = NSTextField.alloc().initWithFrame_(NSMakeRect(104, 34, 216, 24))
        query_field.setPlaceholderString_("FIP, Jazz, France Inter…")
        country_label = NSTextField.labelWithString_(self._tr("search_country_label"))
        country_label.setFrame_(NSMakeRect(0, 6, 100, 20))
        country_field = NSTextField.alloc().initWithFrame_(NSMakeRect(104, 4, 216, 24))
        country_field.setPlaceholderString_("FR, GB, US…")
        accessory.addSubview_(query_label)
        accessory.addSubview_(query_field)
        accessory.addSubview_(country_label)
        accessory.addSubview_(country_field)
        alert.setAccessoryView_(accessory)
        alert.window().setInitialFirstResponder_(query_field)
        NSApp.activateIgnoringOtherApps_(True)
        if alert.runModal() == 1000:  # NSAlertFirstButtonReturn
            query = query_field.stringValue().strip()
            country = country_field.stringValue().strip()
            with self._radio_lock:
                self._radio_searching = True

            def _worker() -> None:
                stations: list[dict[str, str]] = []
                err: str | None = None
                try:
                    stations = search_radio_stations(query=query, country=country)
                except Exception as exc:  # noqa: BLE001
                    err = str(exc) or exc.__class__.__name__
                with self._radio_lock:
                    self._radio_searching = False
                    self._pending_radio_search = (stations, err)

            threading.Thread(target=_worker, daemon=True).start()

    def on_add_radio(self, _sender: rumps.MenuItem) -> None:
        alert = NSAlert.alloc().init()
        alert.setMessageText_(self._tr("add_radio_title"))
        alert.setInformativeText_(self._tr("add_radio_info"))
        alert.addButtonWithTitle_(self._tr("add_radio_ok"))
        alert.addButtonWithTitle_(self._tr("cancel"))
        accessory = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, 320, 62))
        name_label = NSTextField.labelWithString_(self._tr("name_label"))
        name_label.setFrame_(NSMakeRect(0, 36, 90, 20))
        name_field = NSTextField.alloc().initWithFrame_(NSMakeRect(94, 34, 226, 24))
        name_field.setPlaceholderString_("FIP")
        url_label = NSTextField.labelWithString_(self._tr("radio_url_label"))
        url_label.setFrame_(NSMakeRect(0, 6, 90, 20))
        url_field = NSTextField.alloc().initWithFrame_(NSMakeRect(94, 4, 226, 24))
        url_field.setPlaceholderString_("https://icecast.radiofrance.fr/fip-hifi.aac")
        accessory.addSubview_(name_label)
        accessory.addSubview_(name_field)
        accessory.addSubview_(url_label)
        accessory.addSubview_(url_field)
        alert.setAccessoryView_(accessory)
        alert.window().setInitialFirstResponder_(name_field)
        NSApp.activateIgnoringOtherApps_(True)
        if alert.runModal() == 1000:  # NSAlertFirstButtonReturn
            self._save_radio_favorite(name_field.stringValue(), url_field.stringValue())

    def on_delete_radio(self, url: str) -> None:
        cfg = load_config()
        radios = [item for item in cfg.get("radios", []) if item["url"] != url]
        active_radio = "" if cfg.get("active_radio", "") == url else cfg.get("active_radio", "")
        save_config(
            cfg.get("host", ""),
            int(cfg.get("port", DEFAULT_PORT)),
            cfg.get("ips"),
            radios=radios,
            active_radio=active_radio,
        )
        self._rebuild_radios_menu()

    def on_clear_radios(self, _sender: rumps.MenuItem) -> None:
        cfg = load_config()
        save_config(
            cfg.get("host", ""),
            int(cfg.get("port", DEFAULT_PORT)),
            cfg.get("ips"),
            radios=[],
            active_radio="",
        )
        self._rebuild_radios_menu()

    def _on_system_sleep(self) -> None:
        if self._sleeping:
            return
        self._sleeping = True
        self._timer.stop()
        self._volume_timer.stop()
        self.bridge.disconnect(wait=True)

    def _on_system_wake(self) -> None:
        if not self._sleeping:
            return
        self._sleeping = False
        self._timer.start()
        self._volume_timer.start()
        self.bridge.reconnect(delay=1.5)

    def _poll_volume(self, _sender: rumps.Timer) -> None:
        if self._sleeping or (time.monotonic() - self._last_slider_ts) <= 1.0:
            return
        self.bridge.refresh_volume()

    def _refresh_ui(self, _sender: rumps.Timer | None) -> None:
        self._consume_discovery_result()
        self._consume_radio_result()
        self._consume_radio_search()
        with self._discovery_lock:
            discovering = self._discovering
        with self._radio_lock:
            searching_radio = self._radio_searching
        state = self.bridge.snapshot()
        host = state["host"]
        new_slider_val: int | None = None
        new_mute: bool | None = None
        if not host:
            new_title = " --"
            new_status = (
                self._tr("discovering")
                if discovering
                else (self._tr("searching_radio") if searching_radio else self._tr("no_ip"))
            )
            new_vol_label = self._tr("volume_unknown")
        elif state["connected"]:
            dragging = (time.monotonic() - self._last_slider_ts) <= 1.0 and self._last_slider_val is not None
            vol = self._last_slider_val if dragging else state["volume"]
            prefix = " 🔇 " if state["mute"] else " "
            new_title = f"{prefix}{vol}" if vol is not None else f"{prefix}…"
            new_vol_label = (
                self._tr("volume_value", vol=vol) if vol is not None else self._tr("volume_unknown")
            )
            new_status = (
                self._tr("discovering")
                if discovering
                else (
                    self._tr("searching_radio")
                    if searching_radio
                    else self._tr("connected", host=host)
                )
            )
            new_mute = bool(state["mute"])
            if not dragging and vol is not None:
                new_slider_val = vol
        else:
            new_title = " ✕"
            new_vol_label = self._tr("volume_unknown")
            err = state["last_error"]
            new_status = (
                self._tr("discovering")
                if discovering
                else (
                    self._tr("searching_radio")
                    if searching_radio
                    else self._tr("disconnected", host=host) + (f" — {err}" if err else "")
                )
            )
            new_mute = False

        if self.title != new_title:
            self.title = new_title
        if self.vol_label_item.title != new_vol_label:
            self.vol_label_item.title = new_vol_label
        if self.status_item.title != new_status:
            self.status_item.title = new_status
        if new_mute is not None and bool(self.mute_item.state) != new_mute:
            self.mute_item.state = new_mute
        if new_slider_val is not None and int(round(self.volume_slider.value)) != new_slider_val:
            self.volume_slider.value = new_slider_val

    def on_volume_slider(self, sender: rumps.SliderMenuItem) -> None:
        level = max(0, min(99, int(round(sender.value))))
        now = time.monotonic()
        if level == self._last_slider_val and (now - self._last_slider_ts) < 0.5:
            return
        self._last_slider_val = level
        self._last_slider_ts = now
        state = self.bridge.snapshot()
        prefix = " 🔇 " if state["mute"] else " "
        self.title = f"{prefix}{level}"
        self.vol_label_item.title = self._tr("volume_value", vol=level)
        self.bridge.set_volume(level)

    def on_volume_up(self, _sender: rumps.MenuItem) -> None:
        self.bridge.volume_up()

    def on_volume_down(self, _sender: rumps.MenuItem) -> None:
        self.bridge.volume_down()

    def on_set_volume(self, _sender: rumps.MenuItem) -> None:
        state = self.bridge.snapshot()
        current = "" if state["volume"] is None else str(state["volume"])
        window = rumps.Window(
            title=self._tr("set_volume_title"),
            message=self._tr("set_volume_msg"),
            default_text=current,
            ok=self._tr("set_volume_ok"),
            cancel=self._tr("cancel"),
            dimensions=(160, 24),
        )
        response = window.run()
        if response.clicked:
            try:
                level = int(response.text.strip())
            except ValueError:
                return
            self.bridge.set_volume(level)

    def on_toggle_mute(self, _sender: rumps.MenuItem) -> None:
        self.bridge.toggle_mute()

    def on_select_ip(self, host: str) -> None:
        host = host.strip()
        if not host:
            return
        save_config(host, DEFAULT_PORT)
        self._rebuild_ip_menu()
        self.bridge.connect(host, DEFAULT_PORT)

    def on_delete_ip(self, ip: str) -> None:
        cfg = load_config()
        ips = [item for item in cfg.get("ips", []) if item["ip"] != ip]
        active_host = cfg.get("host", "")
        if active_host == ip:
            active_host = ""
        save_config(active_host, int(cfg.get("port", DEFAULT_PORT)), ips)
        self._rebuild_ip_menu()

    def on_clear_history(self, _sender: rumps.MenuItem) -> None:
        cfg = load_config()
        save_config("", int(cfg.get("port", DEFAULT_PORT)), [])
        self._rebuild_ip_menu()

    def on_new_ip(self, _sender: rumps.MenuItem) -> None:
        cfg = load_config()
        alert = NSAlert.alloc().init()
        alert.setMessageText_(self._tr("new_ip_title"))
        alert.setInformativeText_(self._tr("new_ip_info"))
        alert.addButtonWithTitle_(self._tr("connect"))
        alert.addButtonWithTitle_(self._tr("cancel"))
        accessory = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, 280, 62))
        name_label = NSTextField.labelWithString_(self._tr("name_label"))
        name_label.setFrame_(NSMakeRect(0, 36, 80, 20))
        name_field = NSTextField.alloc().initWithFrame_(NSMakeRect(84, 34, 196, 24))
        name_field.setStringValue_(DEFAULT_AMP_NAME)
        ip_label = NSTextField.labelWithString_(self._tr("ip_label"))
        ip_label.setFrame_(NSMakeRect(0, 6, 80, 20))
        ip_field = NSTextField.alloc().initWithFrame_(NSMakeRect(84, 4, 196, 24))
        ip_field.setPlaceholderString_("192.168.1.50")
        accessory.addSubview_(name_label)
        accessory.addSubview_(name_field)
        accessory.addSubview_(ip_label)
        accessory.addSubview_(ip_field)
        alert.setAccessoryView_(accessory)
        alert.window().setInitialFirstResponder_(ip_field)
        NSApp.activateIgnoringOtherApps_(True)
        if alert.runModal() == 1000:  # NSAlertFirstButtonReturn
            host = ip_field.stringValue().strip()
            name = name_field.stringValue().strip() or DEFAULT_AMP_NAME
            if host:
                save_config(host, DEFAULT_PORT, cfg.get("ips"), name=name)
                self._rebuild_ip_menu()
                self.bridge.connect(host, DEFAULT_PORT)

    def on_quit(self, _sender: rumps.MenuItem) -> None:
        NSWorkspace.sharedWorkspace().notificationCenter().removeObserver_(
            self._sleep_observer
        )
        self._timer.stop()
        self._volume_timer.stop()
        self.local_api.shutdown()
        self.bridge.stop()
        rumps.quit_application()


if __name__ == "__main__":
    HegelMenuApp().run()
