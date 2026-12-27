"""
Restricted Local Multi-Profile Companion Bridge between F.R.I.D.A.Y. and Chrome MV3.

Security model:
  - Binds strictly to 127.0.0.1 on an ephemeral localhost port (zero LAN exposure).
  - Writes a per-user secret token + port descriptor to
    %LOCALAPPDATA%\\DIMISI\\F.R.I.D.A.Y.\\bridge_info.json (or ~/.friday/bridge_info.json).
  - Every message from the Native Messaging host must present the exact session token.
  - Supports MULTIPLE concurrent browser profiles (Work, Personal, Edge, etc.) keyed
    by `profile_id` — NEVER silently overwrites an earlier connected profile!
  - Exposes ONLY narrow, typed tab/session/Meet-audio actions — NEVER shell commands
    or arbitrary JS execution.
  - Does NOT persist tab titles or URLs to disk or logs.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import socket
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable


def get_bridge_info_path() -> Path:
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "DIMISI" / "F.R.I.D.A.Y." / "bridge_info.json"
    return Path.home() / ".friday" / "bridge_info.json"


_ALLOWED_CMDS = {
    "previous_tab", "previous_tab_left", "focus_tab", "new_tab",
    "reopen_closed_tab", "restore_session", "list_tabs",
    "request_meet_capture", "stop_meet_capture",
    "meet_get_state", "meet_send_chat", "meet_set_mic",
    "meet_admit_waiting", "meet_click_join", "meet_set_host_mode",
}


@dataclass
class _BridgeClient:
    profile_id: str
    sock: socket.socket
    last_heartbeat: float = field(default_factory=time.monotonic)
    tabs: list[dict[str, Any]] = field(default_factory=list)
    mru: list[int] = field(default_factory=list)
    seq_seen: int = -1


class ChromeBridgeServer:
    """Thread-safe localhost NDJSON bridge supporting multiple browser profiles."""

    def __init__(
        self,
        on_meet_pcm: Callable[[bytes, dict[str, Any]], None] | None = None,
        on_meet_dom: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._on_meet_pcm = on_meet_pcm
        self._on_meet_dom = on_meet_dom
        self._token = secrets.token_hex(24)
        self._srv: socket.socket | None = None
        self._port: int = 0
        self._running = False
        self._clients: dict[str, _BridgeClient] = {}
        self._pending: dict[str, tuple[threading.Event, dict[str, Any]]] = {}
        self._active_meet_meta: dict[str, Any] = {}
        self._meet_dom_state: dict[str, Any] = {}

    def start(self) -> int:
        if self._running:
            return self._port
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(8)
        srv.settimeout(0.5)
        self._srv = srv
        self._port = int(srv.getsockname()[1])
        self._running = True

        info_path = get_bridge_info_path()
        info_path.parent.mkdir(parents=True, exist_ok=True)
        info_path.write_text(
            json.dumps({"host": "127.0.0.1", "port": self._port, "token": self._token}),
            encoding="utf-8",
        )
        threading.Thread(target=self._accept_loop, daemon=True, name="FridayChromeBridge").start()
        return self._port

    def stop(self) -> None:
        self._running = False
        with self._lock:
            self._active_meet_meta.clear()
            for cl in list(self._clients.values()):
                try:
                    cl.sock.close()
                except OSError:
                    pass
            self._clients.clear()
        if self._srv:
            try:
                self._srv.close()
            except OSError:
                pass
            self._srv = None
        try:
            get_bridge_info_path().unlink(missing_ok=True)
        except OSError:
            pass

    def _live_clients(self) -> list[_BridgeClient]:
        now = time.monotonic()
        with self._lock:
            live = [c for c in self._clients.values() if (now - c.last_heartbeat) < 25.0]
            return sorted(live, key=lambda c: c.last_heartbeat, reverse=True)

    def connected_profiles(self) -> list[str]:
        return [c.profile_id for c in self._live_clients()]

    def is_connected(self) -> bool:
        return bool(self._live_clients())

    def get_active_meet_meta(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._active_meet_meta)

    def set_meet_pcm_callback(self, cb: Callable[[bytes, dict[str, Any]], None] | None) -> None:
        with self._lock:
            self._on_meet_pcm = cb

    def set_meet_dom_callback(self, cb: Callable[[dict[str, Any]], None] | None) -> None:
        with self._lock:
            self._on_meet_dom = cb

    def get_meet_dom_state(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._meet_dom_state)

    def _accept_loop(self) -> None:
        while self._running and self._srv is not None:
            try:
                conn, _addr = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle_client, args=(conn,), daemon=True).start()

    def _handle_client(self, conn: socket.socket) -> None:
        buf = b""
        authed = False
        client_obj: _BridgeClient | None = None
        try:
            conn.settimeout(1.0)
            while self._running:
                try:
                    chunk = conn.recv(65536)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if not line:
                        continue
                    try:
                        msg = json.loads(line.decode("utf-8"))
                    except ValueError:
                        continue
                    if not authed:
                        if msg.get("token") != self._token:
                            return
                        authed = True
                        pid = str(msg.get("profile_id") or f"profile-{secrets.token_hex(3)}")
                        client_obj = _BridgeClient(profile_id=pid, sock=conn)
                        with self._lock:
                            self._clients[pid] = client_obj
                        continue
                    if client_obj is not None:
                        self._dispatch_incoming(client_obj, msg)
        finally:
            try:
                conn.close()
            except OSError:
                pass
            if client_obj is not None:
                with self._lock:
                    cur = self._clients.get(client_obj.profile_id)
                    if cur is client_obj:
                        self._clients.pop(client_obj.profile_id, None)
                    if self._active_meet_meta.get("profile_id") == client_obj.profile_id:
                        self._active_meet_meta.clear()

    def _dispatch_incoming(self, client: _BridgeClient, msg: dict[str, Any]) -> None:
        mtype = str(msg.get("type") or "")
        with self._lock:
            client.last_heartbeat = time.monotonic()

        if mtype == "ping":
            new_pid = str(msg.get("profile_id") or "").strip()
            if new_pid and new_pid != client.profile_id:
                with self._lock:
                    self._clients.pop(client.profile_id, None)
                    client.profile_id = new_pid
                    self._clients[new_pid] = client
            return
        if mtype == "profile_state":
            with self._lock:
                client.tabs = list(msg.get("tabs") or [])
                client.mru = list(msg.get("mru") or [])
            return
        if mtype == "meet_capture_state":
            with self._lock:
                if msg.get("active"):
                    self._active_meet_meta = {
                        "tab_id": msg.get("tab_id"),
                        "profile_id": client.profile_id,
                        "origin": msg.get("origin", ""),
                        "meeting_code": msg.get("meeting_code", ""),
                        "started_ts": time.monotonic(),
                    }
                    client.seq_seen = -1
                elif self._active_meet_meta.get("profile_id") == client.profile_id:
                    self._active_meet_meta.clear()
            return
        if mtype == "meet_pcm":
            seq = int(msg.get("seq", -1))
            with self._lock:
                if seq >= 0 and seq <= client.seq_seen:
                    return
                client.seq_seen = seq
                cb = self._on_meet_pcm
                meta = dict(self._active_meet_meta)
            if cb and msg.get("pcm_b64"):
                try:
                    raw = base64.b64decode(msg["pcm_b64"])
                    cb(raw, meta)
                except Exception:
                    pass
            return
        if mtype == "meet_dom_state":
            with self._lock:
                self._meet_dom_state = dict(msg)
                dom_cb = self._on_meet_dom
            if dom_cb:
                try:
                    dom_cb(msg)
                except Exception:
                    pass
            return
        if mtype == "reply":
            cid = str(msg.get("id") or "")
            with self._lock:
                pair = self._pending.pop(cid, None)
            if pair:
                ev, box = pair
                box.update(msg.get("payload") or {})
                ev.set()

    def _select_client(self, profile_hint: str = "") -> tuple[_BridgeClient | None, list[str]]:
        live = self._live_clients()
        if not live:
            return None, []
        hint = (profile_hint or "").strip().casefold()
        if hint:
            matched = [c for c in live if hint in c.profile_id.casefold()]
            if len(matched) == 1:
                return matched[0], []
            if len(matched) > 1:
                return None, [c.profile_id for c in matched]
            return None, [c.profile_id for c in live]
        # Default to most recently active profile client
        return live[0], []

    def send_command(
        self,
        action: str,
        query: str = "",
        profile_hint: str = "",
        timeout_sec: float = 3.5,
    ) -> dict[str, Any]:
        if action not in _ALLOWED_CMDS:
            return {"ok": False, "status": "UNAVAILABLE", "message": f"Unsupported browser command: {action}"}
        client, ambig = self._select_client(profile_hint)
        if ambig:
            return {
                "ok": False,
                "status": "AMBIGUOUS",
                "message": "Multiple browser profiles are connected; specify one.",
                "candidates": [{"title": pid} for pid in ambig],
            }
        if client is None:
            return {"ok": False, "status": "CONNECTOR_REQUIRED", "message": "Chrome companion extension not connected."}

        cid = secrets.token_hex(6)
        ev = threading.Event()
        box: dict[str, Any] = {}
        payload = {
            "type": "command",
            "id": cid,
            "action": action,
            "query": query,
            "profile_hint": profile_hint,
        }
        with self._lock:
            self._pending[cid] = (ev, box)
        try:
            client.sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        except OSError as e:
            with self._lock:
                self._pending.pop(cid, None)
            return {"ok": False, "status": "CONNECTOR_REQUIRED", "message": f"Bridge send failed: {e}"}

        if not ev.wait(timeout=timeout_sec):
            with self._lock:
                self._pending.pop(cid, None)
            return {"ok": False, "status": "UNAVAILABLE", "message": "Chrome companion timed out."}
        return box


_GLOBAL_BRIDGE: ChromeBridgeServer | None = None


def get_chrome_bridge() -> ChromeBridgeServer:
    global _GLOBAL_BRIDGE
    if _GLOBAL_BRIDGE is None:
        _GLOBAL_BRIDGE = ChromeBridgeServer()
    return _GLOBAL_BRIDGE
