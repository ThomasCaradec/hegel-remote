"""CLI helper to set Hegel volume via the running menu bar app or directly."""
from __future__ import annotations

import asyncio
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

from hegel_ip_client import COMMANDS, HegelClient

CONFIG_PATH = Path.home() / ".hegel_control.json"
DEFAULT_PORT = 50001
LOCAL_API_PORT = 50002


async def set_volume_direct(host: str, port: int, level: int) -> None:
    client = HegelClient(host, port)
    await client.start()
    try:
        await client.ensure_connected(timeout=5.0)
        await client.send(COMMANDS["volume_set"](level), timeout=3.0)
    finally:
        await client.stop()


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: set_volume.py <0-99>", file=sys.stderr)
        return 1
    try:
        level = max(0, min(99, int(sys.argv[1].strip())))
    except ValueError:
        print("Volume invalide (entier attendu entre 0 et 99).", file=sys.stderr)
        return 1
    url = f"http://127.0.0.1:{LOCAL_API_PORT}/volume?level={level}"
    try:
        with urllib.request.urlopen(url, timeout=1.5) as resp:
            if resp.status == 200:
                return 0
    except urllib.error.URLError:
        pass
    if not CONFIG_PATH.exists():
        print("Aucune IP configurée dans ~/.hegel_control.json.", file=sys.stderr)
        return 1
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    host = cfg.get("host", "").strip()
    port = int(cfg.get("port", DEFAULT_PORT))
    if not host:
        print("Aucune IP configurée dans ~/.hegel_control.json.", file=sys.stderr)
        return 1
    asyncio.run(set_volume_direct(host, port, level))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
