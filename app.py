"""Simple macOS menu bar app to control a Hegel amplifier via hegel-ip-client."""
from __future__ import annotations

import asyncio
import json
import locale
import os
import threading
import time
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
SUPPORTED_LANGUAGES = ("auto", "fr", "en")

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
        "clear_history": "Vider l'historique",
        "language_menu": "Langue",
        "lang_auto": "Automatique ({lang})",
        "lang_fr": "Français",
        "lang_en": "English",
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
        "clear_history": "Clear history",
        "language_menu": "Language",
        "lang_auto": "Automatic ({lang})",
        "lang_fr": "Français",
        "lang_en": "English",
        "quit": "Quit",
        "new_ip_title": "New Hegel Amplifier IP",
        "new_ip_info": "Enter a name and local IP address (port 50001):",
        "connect": "Connect",
        "name_label": "Name:",
        "ip_label": "IP Address:",
    },
}


def detect_system_language() -> str:
    """Return 'fr' if macOS/system locale prefers French, else 'en'."""
    candidates: list[str] = []
    try:
        from Foundation import NSLocale  # type: ignore[import-not-found]

        preferred = NSLocale.preferredLanguages()
        if preferred:
            candidates.append(str(preferred[0]))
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
        if norm and norm not in ("c", "posix"):
            return "fr" if norm.startswith("fr") else "en"
    return "en"


def resolve_language(setting: str | None) -> str:
    if setting in ("fr", "en"):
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

    def connect(self, host: str, port: int = DEFAULT_PORT) -> None:
        host = host.strip()
        if not host:
            return
        asyncio.run_coroutine_threadsafe(self._connect_async(host, port), self._loop)

    async def _connect_async(self, host: str, port: int) -> None:
        if self._client is not None:
            await self._client.stop()
            self._client = None
        with self._lock:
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
        self._rebuild_ip_menu(cfg)
        self._rebuild_language_menu()
        if cfg.get("host"):
            self.bridge.connect(cfg["host"], int(cfg.get("port", DEFAULT_PORT)))
        self._timer = rumps.Timer(self._refresh_ui, 0.5)
        self._timer.start()
        self._volume_timer = rumps.Timer(self._poll_volume, VOLUME_REFRESH_INTERVAL)
        self._volume_timer.start()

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
        choices = (
            ("auto", self._tr("lang_auto", lang=sys_lang)),
            ("fr", self._tr("lang_fr")),
            ("en", self._tr("lang_en")),
        )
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

    def _poll_volume(self, _sender: rumps.Timer) -> None:
        if (time.monotonic() - self._last_slider_ts) <= 1.0:
            return
        self.bridge.refresh_volume()

    def _refresh_ui(self, _sender: rumps.Timer | None) -> None:
        state = self.bridge.snapshot()
        host = state["host"]
        if not host:
            self.title = " --"
            self.status_item.title = self._tr("no_ip")
            self.vol_label_item.title = self._tr("volume_unknown")
            return
        if state["connected"]:
            dragging = (time.monotonic() - self._last_slider_ts) <= 1.0 and self._last_slider_val is not None
            vol = self._last_slider_val if dragging else state["volume"]
            prefix = " 🔇 " if state["mute"] else " "
            self.title = f"{prefix}{vol}" if vol is not None else f"{prefix}…"
            self.vol_label_item.title = (
                self._tr("volume_value", vol=vol) if vol is not None else self._tr("volume_unknown")
            )
            self.status_item.title = self._tr("connected", host=host)
            self.mute_item.state = bool(state["mute"])
            if not dragging and vol is not None and int(round(self.volume_slider.value)) != vol:
                self.volume_slider.value = vol
        else:
            self.title = " ✕"
            self.vol_label_item.title = self._tr("volume_unknown")
            err = state["last_error"]
            self.status_item.title = self._tr("disconnected", host=host) + (
                f" — {err}" if err else ""
            )
            self.mute_item.state = False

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
        self._timer.stop()
        self._volume_timer.stop()
        self.local_api.shutdown()
        self.bridge.stop()
        rumps.quit_application()


if __name__ == "__main__":
    HegelMenuApp().run()
