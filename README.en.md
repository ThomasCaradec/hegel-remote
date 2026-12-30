# Hegel Control

[Français](README.md) | **English**

macOS menu bar application to control a Hegel amplifier on the local network via [`hegel-ip-client`](https://pypi.org/project/hegel-ip-client/) (TCP port `50001`).

**Compatible models:** Hegel **H90**, **H95**, **H190**, **H190V**, and **H390**.

<img src="docs/screenshot.jpg" width="420" alt="Hegel Control in the macOS menu bar" />

## Features

- **macOS menu bar app (`Hegel Control.app`)**:
  - Live volume (`0`–`99`) and mute state (`🔇`) directly in the menu bar.
  - Control via interactive slider, `Volume +` / `Volume -`, direct input (`Set volume…`), and `Mute`.
  - **Automatic volume refresh every 20 seconds** while connected (in addition to amplifier push updates).
  - **Favorite Radios (UPnP/DLNA + Radio Browser directory)**: search stations directly from the online [Radio Browser](https://www.radio-browser.info/) directory (by name, genre, or country code) or add custom stream URLs, remove entries, and cast to the Hegel network renderer (`SetAVTransportURI` / `Play` / `Stop`, including `.m3u` / `.pls` playlist resolution).
  - **Automatic IP discovery**: discovers Hegel amplifiers automatically via SSDP/UPnP (with a local subnet TCP port `50001` probe fallback) on startup when unconfigured, or on demand via `Configure IP → Auto-discover…`.
  - **Multiple amplifiers**: save multiple name / IP address pairs, switch quickly, delete entries, or clear history in `~/.hegel_control.json`.
  - **Multilingual UI**: automatic macOS system language detection plus an in-menu language selector (`Automatic`, Français, English, Español, Deutsch, Italiano, Svenska, Norsk, Polski, Nederlands).
- **Local HTTP API (`127.0.0.1:50002`)**:
  - `GET http://127.0.0.1:50002/volume?level=<0-99>` endpoint for macOS Shortcuts, Spotlight, or shell automation.
- **Command-line helper (`set_volume.py`)**:
  - Uses the running menu bar app's local API when available, or connects directly to the amplifier configured in `~/.hegel_control.json`.

## Project Files

- [`app.py`](app.py) — Menu bar app (`rumps` / AppKit), `HegelBridge` asyncio bridge, and local HTTP server.
- [`set_volume.py`](set_volume.py) — CLI helper to set volume (`set_volume.py <0-99>`).
- [`setup.py`](setup.py) — `py2app` build script for `Hegel Control.app` (`LSUIElement: True`).
- [`requirements.txt`](requirements.txt) — Python dependencies (`hegel-ip-client`, `rumps`).
- [`hegel_menubar.png`](hegel_menubar.png) & [`AppIcon.icns`](AppIcon.icns) — Menu bar template icon and macOS app icon.
- [`.github/workflows/build-macos.yml`](.github/workflows/build-macos.yml) — Automated macOS `.app` build via GitHub Actions.

## Install from GitHub Actions

1. Open the repository's **Actions** tab and select the latest successful **Build macOS App** run.
2. Download and unzip the **`Hegel-Control-macOS`** artifact.
3. Move `Hegel Control.app` into `/Applications`.
4. If macOS Gatekeeper blocks the first launch (ad-hoc signed app), right-click → **Open** or run:
   ```bash
   xattr -cr "/Applications/Hegel Control.app"
   ```

## Local Build (macOS)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install "setuptools<80" wheel py2app
pip install -r requirements.txt
python setup.py py2app
```

The built bundle is created at `dist/Hegel Control.app`.

## CLI & HTTP API Usage

```bash
python3 set_volume.py 35
```

Or via the local HTTP API while the app is running:

```bash
curl "http://127.0.0.1:50002/volume?level=35"
```
