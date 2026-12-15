"""CLI helper to set Hegel volume via the running menu bar app or directly."""
from __future__ import annotations

import asyncio
import json
import locale
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

from hegel_ip_client import COMMANDS, HegelClient

CONFIG_PATH = Path.home() / ".hegel_control.json"
DEFAULT_PORT = 50001
LOCAL_API_PORT = 50002

CLI_MESSAGES = {
    "fr": {
        "invalid_volume": "Volume invalide (entier attendu entre 0 et 99).",
        "no_ip": "Aucune IP configurée dans ~/.hegel_control.json.",
    },
    "en": {
        "invalid_volume": "Invalid volume (expected integer between 0 and 99).",
        "no_ip": "No IP configured in ~/.hegel_control.json.",
    },
    "es": {
        "invalid_volume": "Volumen no válido (se esperaba un entero entre 0 y 99).",
        "no_ip": "No hay ninguna IP configurada en ~/.hegel_control.json.",
    },
    "de": {
        "invalid_volume": "Ungültige Lautstärke (Ganzzahl zwischen 0 und 99 erwartet).",
        "no_ip": "Keine IP in ~/.hegel_control.json konfiguriert.",
    },
    "it": {
        "invalid_volume": "Volume non valido (atteso un intero tra 0 e 99).",
        "no_ip": "Nessun IP configurato in ~/.hegel_control.json.",
    },
    "sv": {
        "invalid_volume": "Ogiltig volym (heltal mellan 0 och 99 förväntades).",
        "no_ip": "Ingen IP konfigurerad i ~/.hegel_control.json.",
    },
    "no": {
        "invalid_volume": "Ugyldig volum (heltall mellom 0 og 99 forventet).",
        "no_ip": "Ingen IP konfigurert i ~/.hegel_control.json.",
    },
    "pl": {
        "invalid_volume": "Nieprawidłowa głośność (oczekiwano liczby całkowitej od 0 do 99).",
        "no_ip": "Brak skonfigurowanego IP w ~/.hegel_control.json.",
    },
    "nl": {
        "invalid_volume": "Ongeldig volume (geheel getal tussen 0 en 99 verwacht).",
        "no_ip": "Geen IP geconfigureerd in ~/.hegel_control.json.",
    },
}

LANGUAGE_PREFIX_MAP = {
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


def _cli_lang(cfg: dict | None = None) -> str:
    if cfg:
        lang = str(cfg.get("language", "") or "").strip().lower()
        if lang in CLI_MESSAGES:
            return lang
    for val in (
        os.environ.get("LC_ALL"),
        os.environ.get("LC_MESSAGES"),
        os.environ.get("LANG"),
        locale.getlocale()[0],
    ):
        if val and val.strip().lower() not in ("c", "posix"):
            prefix = val.strip().lower().split("-")[0].split("_")[0].split(".")[0]
            if prefix in LANGUAGE_PREFIX_MAP:
                return LANGUAGE_PREFIX_MAP[prefix]
    return "en"


async def set_volume_direct(host: str, port: int, level: int) -> None:
    client = HegelClient(host, port)
    await client.start()
    try:
        await client.ensure_connected(timeout=5.0)
        await client.send(COMMANDS["volume_set"](level), timeout=3.0)
    finally:
        await client.stop()


def main() -> int:
    cfg: dict | None = None
    if CONFIG_PATH.exists():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg = loaded
        except (OSError, json.JSONDecodeError):
            pass
    msgs = CLI_MESSAGES[_cli_lang(cfg)]

    if len(sys.argv) < 2:
        print("Usage: set_volume.py <0-99>", file=sys.stderr)
        return 1
    try:
        level = max(0, min(99, int(sys.argv[1].strip())))
    except ValueError:
        print(msgs["invalid_volume"], file=sys.stderr)
        return 1
    url = f"http://127.0.0.1:{LOCAL_API_PORT}/volume?level={level}"
    try:
        with urllib.request.urlopen(url, timeout=1.5) as resp:
            if resp.status == 200:
                return 0
    except urllib.error.URLError:
        pass
    if cfg is None:
        print(msgs["no_ip"], file=sys.stderr)
        return 1
    host = str(cfg.get("host", "") or "").strip()
    port = int(cfg.get("port", DEFAULT_PORT))
    if not host:
        print(msgs["no_ip"], file=sys.stderr)
        return 1
    asyncio.run(set_volume_direct(host, port, level))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
