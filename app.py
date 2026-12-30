"""Simple macOS menu bar app to control a Hegel amplifier via hegel-ip-client."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import locale
import os
import socket
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import objc
import rumps
from AppKit import (
    NSAlert,
    NSApp,
    NSButton,
    NSFont,
    NSMakeRect,
    NSObject,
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


def load_config() -> dict:
    data: dict = {"host": "", "port": DEFAULT_PORT, "ips": [], "language": DEFAULT_LANGUAGE}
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
    return {
        "host": host,
        "port": int(data.get("port", DEFAULT_PORT)),
        "ips": ips,
        "language": language,
    }


def save_config(
    host: str,
    port: int = DEFAULT_PORT,
    ips: list[dict[str, str]] | None = None,
    name: str | None = None,
    language: str | None = None,
) -> None:
    host = host.strip()
    current = load_config()
    base_ips = current["ips"] if ips is None else _normalize_ip_entries(ips)
    if language is None:
        resolved_lang = current["language"]
    else:
        norm_lang = language.strip().lower()
        resolved_lang = norm_lang if norm_lang in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE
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
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def _parse_ssdp_location(raw_packet: bytes) -> str:
    text = raw_packet.decode("utf-8", errors="ignore")
    for line in text.splitlines():
        if ":" in line:
            key, val = line.split(":", 1)
            if key.strip().lower() == "location":
                return val.strip()
    return ""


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
            self.config_menu,
            self.language_menu,
            self.quit_item,
        ]
        self._ip_row_targets: list[_ActionTarget] = []
        self._discovery_lock = threading.Lock()
        self._discovering = False
        self._pending_discovery: tuple[bool, list[dict[str, str]]] | None = None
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

    def _make_ip_row_item(self, entry: dict[str, str], active: bool) -> rumps.MenuItem:
        ip = entry["ip"]
        name = entry.get("name") or DEFAULT_AMP_NAME
        item = rumps.MenuItem(f"{name} ({ip})")
        row = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, 260, 24))
        label = f"✓ {name} ({ip})" if active else f"   {name} ({ip})"
        ip_btn = NSButton.alloc().initWithFrame_(NSMakeRect(10, 1, 220, 22))
        ip_btn.setTitle_(label)
        ip_btn.setBordered_(False)
        ip_btn.setAlignment_(NSTextAlignmentLeft)
        ip_btn.setFont_(NSFont.menuFontOfSize_(13))

        def _select() -> None:
            menu = item._menuitem.menu()
            if menu is not None:
                menu.cancelTracking()
            self.on_select_ip(ip)

        ip_target = _ActionTarget.alloc().initWithCallback_(_select)
        ip_btn.setTarget_(ip_target)
        ip_btn.setAction_("clicked:")
        del_btn = NSButton.alloc().initWithFrame_(NSMakeRect(232, 2, 22, 20))
        del_btn.setTitle_("✕")
        del_btn.setBordered_(False)
        del_btn.setAlignment_(NSTextAlignmentCenter)
        del_btn.setFont_(NSFont.systemFontOfSize_(11))
        del_target = _ActionTarget.alloc().initWithCallback_(lambda: self.on_delete_ip(ip))
        del_btn.setTarget_(del_target)
        del_btn.setAction_("clicked:")
        self._ip_row_targets.extend([ip_target, del_target])
        row.addSubview_(ip_btn)
        row.addSubview_(del_btn)
        item._menuitem.setView_(row)
        return item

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
        self.config_menu.title = self._tr("configure_ip")
        self.language_menu.title = self._tr("language_menu")
        self.quit_item.title = self._tr("quit")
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
        with self._discovery_lock:
            discovering = self._discovering
        state = self.bridge.snapshot()
        host = state["host"]
        new_slider_val: int | None = None
        new_mute: bool | None = None
        if not host:
            new_title = " --"
            new_status = self._tr("discovering") if discovering else self._tr("no_ip")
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
                self._tr("discovering") if discovering else self._tr("connected", host=host)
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
                else self._tr("disconnected", host=host) + (f" — {err}" if err else "")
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
