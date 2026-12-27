"""
Chrome Native Messaging Host for the F.R.I.D.A.Y. Companion MV3 Extension.

Protocol:
  - Chrome ↔ Host: 4-byte little-endian length-prefixed UTF-8 JSON on stdin/stdout.
  - Host ↔ F.R.I.D.A.Y. Desktop: localhost NDJSON on 127.0.0.1:<port> authenticated with
    the per-user session token from %LOCALAPPDATA%\\DIMISI\\F.R.I.D.A.Y.\\bridge_info.json.
  - Restricted strictly to narrow tab/session/Meet-audio messages. Zero shell access.
"""

from __future__ import annotations

import json
import os
import socket
import struct
import sys
import threading
from pathlib import Path


def _bridge_info_path() -> Path:
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "DIMISI" / "F.R.I.D.A.Y." / "bridge_info.json"
    return Path.home() / ".friday" / "bridge_info.json"


def _read_native_msg() -> dict | None:
    raw_len = sys.stdin.buffer.read(4)
    if len(raw_len) < 4:
        return None
    length = struct.unpack("<I", raw_len)[0]
    if length <= 0 or length > 4 * 1024 * 1024:
        return None
    data = sys.stdin.buffer.read(length)
    if len(data) < length:
        return None
    return json.loads(data.decode("utf-8"))


_stdout_lock = threading.Lock()


def _write_native_msg(obj: dict) -> None:
    encoded = json.dumps(obj).encode("utf-8")
    with _stdout_lock:
        sys.stdout.buffer.write(struct.pack("<I", len(encoded)))
        sys.stdout.buffer.write(encoded)
        sys.stdout.buffer.flush()


def main() -> int:
    info_path = _bridge_info_path()
    if not info_path.is_file():
        _write_native_msg({"type": "error", "message": "F.R.I.D.A.Y. desktop app is not running."})
        return 1

    info = json.loads(info_path.read_text(encoding="utf-8"))
    sock = socket.create_connection((info["host"], int(info["port"])), timeout=5.0)
    sock.settimeout(None)
    sock.sendall((json.dumps({"token": info["token"]}) + "\n").encode("utf-8"))

    stop_ev = threading.Event()

    def _from_desktop():
        buf = b""
        try:
            while not stop_ev.is_set():
                chunk = sock.recv(65536)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if not line:
                        continue
                    try:
                        _write_native_msg(json.loads(line.decode("utf-8")))
                    except Exception:
                        pass
        finally:
            stop_ev.set()

    threading.Thread(target=_from_desktop, daemon=True).start()

    try:
        while not stop_ev.is_set():
            msg = _read_native_msg()
            if msg is None:
                break
            sock.sendall((json.dumps(msg) + "\n").encode("utf-8"))
    finally:
        stop_ev.set()
        try:
            sock.close()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
