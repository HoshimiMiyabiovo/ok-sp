"""零新增依赖的 HTTP + RFC 6455 WebSocket 实时导航服务端（PC + 手机无线副屏）。

特性：
- 仅使用 Python 3.12 标准库 ``asyncio``，不依赖 aiohttp/fastapi/websockets；
- 默认只监听 ``127.0.0.1``（回环直通）；显式开启 ``enable_lan=True`` 才监听 ``0.0.0.0``
  并对非回环来源强制校验 Cookie / Bearer Token / 6 位配对码；
- 支持 REST API（state/markers/progress/mark/unmark/batch/undo/import/export/pair/command）
  与 ``/ws`` 双向实时广播（pose / progress / auto_mark / nearby / status）；
- 后台线程运行事件循环，支持 ``port=0`` 动态分配端口与干净 ``stop()``。
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import http.cookies
import json
from pathlib import Path
import struct
import threading
import time
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, unquote, urlparse

from tasks.nav.auto_mark import AutoMarkEvent, ChestMarker, nearby_uncollected
from tasks.nav.lan_auth import (
    LanAuthManager,
    detect_lan_ipv4_candidates,
    is_loopback_ip,
    render_pair_card_svg,
    render_qr_svg,
)
from tasks.nav.progress_store import ProgressStore, ProgressValidationError

STATIC_DIR = Path(__file__).parent / "static"
COOKIE_NAME = "sp_nav_token"
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0C5B11AB"
MAX_HTTP_HEADER_BYTES = 32 * 1024
MAX_HTTP_BODY_BYTES = 4 * 1024 * 1024

MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".png": "image/png",
}

PAIR_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>白银之城 · 无线副屏配对</title>
<style>
body{margin:0;background:#101217;color:#ece7d5;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;display:flex;min-height:100vh;align-items:center;justify-content:center}
.card{background:#181b24;border:1px solid #d4af3766;border-radius:14px;padding:24px;width:min(92vw,340px);box-shadow:0 10px 30px #0008;text-align:center}
h1{font-size:18px;margin:0 0 8px;color:#f5d97e}
p{font-size:13px;color:#a1a1aa;margin:0 0 16px}
input{width:100%;box-sizing:border-box;padding:12px;border-radius:8px;border:1px solid #3f3f46;background:#0f1116;color:#f5d97e;font-size:20px;text-align:center;letter-spacing:6px;margin-bottom:12px}
button{width:100%;padding:12px;border:none;border-radius:8px;background:#d4af37;color:#111;font-weight:700;font-size:15px;cursor:pointer}
.msg{margin-top:12px;font-size:13px;color:#f87171;min-height:18px}
</style>
</head>
<body>
<div class="card">
<h1>白银之城 · 无线副屏配对</h1>
<p>请输入电脑端显示的 6 位配对码</p>
<input id="code" type="text" inputmode="numeric" maxlength="32" placeholder="000000" autofocus/>
<button id="btn">连接副屏</button>
<div class="msg" id="msg"></div>
</div>
<script>
const btn=document.getElementById('btn'),inp=document.getElementById('code'),msg=document.getElementById('msg');
async function submit(){
  msg.textContent='';
  const r=await fetch('/api/pair',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code:inp.value.trim()})});
  const d=await r.json().catch(()=>({}));
  if(r.ok&&d.ok){location.href='/';}else{msg.textContent=d.error||'配对失败';}
}
btn.onclick=submit;
inp.addEventListener('keydown',e=>{if(e.key==='Enter')submit();});
</script>
</body>
</html>
"""


def _ws_accept_key(sec_key: str) -> str:
    digest = hashlib.sha1((sec_key.strip() + WS_GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def _build_ws_frame(payload: bytes, opcode: int = 0x1) -> bytes:
    header = bytearray([0x80 | (opcode & 0x0F)])
    length = len(payload)
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", length))
    return bytes(header) + payload


async def _read_ws_frame(reader: asyncio.StreamReader) -> Optional[tuple[int, bytes]]:
    try:
        head = await reader.readexactly(2)
    except (asyncio.IncompleteReadError, ConnectionError, OSError):
        return None
    b1, b2 = head[0], head[1]
    opcode = b1 & 0x0F
    masked = bool(b2 & 0x80)
    length = b2 & 0x7F
    try:
        if length == 126:
            length = struct.unpack("!H", await reader.readexactly(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", await reader.readexactly(8))[0]
        if length > 2 * 1024 * 1024:
            return None
        mask_key = await reader.readexactly(4) if masked else b""
        data = await reader.readexactly(length) if length > 0 else b""
    except (asyncio.IncompleteReadError, ConnectionError, OSError):
        return None
    if masked:
        data = bytes(b ^ mask_key[i % 4] for i, b in enumerate(data))
    return opcode, data


class _WsClient:
    def __init__(self, writer: asyncio.StreamWriter, is_lan: bool) -> None:
        self.writer = writer
        self.is_lan = is_lan
        self.closed = False

    async def send_json(self, message: dict[str, Any]) -> bool:
        if self.closed:
            return False
        try:
            payload = json.dumps(message, ensure_ascii=False).encode("utf-8")
            self.writer.write(_build_ws_frame(payload, 0x1))
            await self.writer.drain()
            return True
        except (ConnectionError, OSError):
            self.closed = True
            return False

    async def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self.writer.write(_build_ws_frame(b"", 0x8))
            await self.writer.drain()
        except Exception:
            pass
        try:
            self.writer.close()
        except Exception:
            pass


class NavCompanionServer:
    """电脑与手机无线副屏 HTTP + WebSocket 服务端。"""

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 18765,
        enable_lan: bool = False,
        lan_token: str = "",
        pair_code: Optional[str] = None,
        progress_store: Optional[ProgressStore] = None,
        markers: Optional[list[ChestMarker]] = None,
        command_handler: Optional[Callable[[str, dict[str, Any]], dict[str, Any]]] = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.enable_lan = bool(enable_lan)
        self.host = "0.0.0.0" if self.enable_lan else (host or "127.0.0.1")
        self.requested_port = int(port)
        self.actual_port: int = 0
        self.auth = LanAuthManager(lan_token, pair_code=pair_code, clock=clock)
        self.progress = progress_store or ProgressStore()
        self._markers: list[ChestMarker] = list(markers or ())
        self._command_handler = command_handler
        self._lock = threading.Lock()
        self._latest_pose: dict[str, Any] = {
            "state": "idle",
            "map_x": None,
            "map_y": None,
            "heading_deg": None,
            "confidence": 0.0,
            "timestamp": 0.0,
            "lost_frames": 0,
        }
        self._latest_nearby: list[dict[str, Any]] = []
        self._pending_confirm: Optional[dict[str, Any]] = None
        self._ws_clients: set[_WsClient] = set()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._server: Optional[asyncio.AbstractServer] = None
        self._thread: Optional[threading.Thread] = None
        self._started = threading.Event()
        self._start_error: Optional[BaseException] = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and self._server is not None

    @property
    def local_url(self) -> str:
        port = self.actual_port or self.requested_port
        return f"http://127.0.0.1:{port}/"

    @property
    def lan_urls(self) -> list[str]:
        if not self.enable_lan:
            return []
        port = self.actual_port or self.requested_port
        return [f"http://{ip}:{port}/pair" for ip in detect_lan_ipv4_candidates()]

    def set_markers(self, markers: list[ChestMarker]) -> None:
        with self._lock:
            self._markers = list(markers)

    def start(self, timeout: float = 5.0) -> None:
        if self.is_running:
            return
        self._started.clear()
        self._start_error = None
        self._thread = threading.Thread(target=self._run_loop, name="nav-companion-server", daemon=True)
        self._thread.start()
        if not self._started.wait(timeout=timeout):
            raise TimeoutError("实时导航服务端启动超时")
        if self._start_error is not None:
            raise self._start_error

    def stop(self, timeout: float = 3.0) -> None:
        loop = self._loop
        if loop is not None and loop.is_running():
            fut = asyncio.run_coroutine_threadsafe(self._shutdown(), loop)
            try:
                fut.result(timeout=timeout)
            except Exception:
                pass
            loop.call_soon_threadsafe(loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=timeout)
        self._thread = None
        self._loop = None
        self._server = None

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            server = loop.run_until_complete(
                asyncio.start_server(self._handle_connection, self.host, self.requested_port)
            )
            self._server = server
            if server.sockets:
                self.actual_port = int(server.sockets[0].getsockname()[1])
            self._started.set()
            loop.run_forever()
        except BaseException as exc:
            self._start_error = exc
            self._started.set()
        finally:
            try:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.run_until_complete(loop.shutdown_asyncgens())
            except Exception:
                pass
            loop.close()

    async def _shutdown(self) -> None:
        clients = list(self._ws_clients)
        self._ws_clients.clear()
        for client in clients:
            await client.close()
        if self._server is not None:
            self._server.close()
            try:
                await self._server.wait_closed()
            except Exception:
                pass

    # ---------------- 状态更新与广播 ----------------

    def _broadcast_threadsafe(self, message: dict[str, Any]) -> None:
        loop = self._loop
        if loop is None or not loop.is_running():
            return
        asyncio.run_coroutine_threadsafe(self._broadcast(message), loop)

    async def _broadcast(self, message: dict[str, Any]) -> None:
        dead = []
        for client in list(self._ws_clients):
            ok = await client.send_json(message)
            if not ok:
                dead.append(client)
        for client in dead:
            self._ws_clients.discard(client)

    def publish_pose(self, pose_dict: dict[str, Any]) -> None:
        with self._lock:
            self._latest_pose = dict(pose_dict)
            markers = list(self._markers)
        collected = self.progress.collected_ids()
        nearby: list[dict[str, Any]] = []
        if (
            pose_dict.get("state") == "tracking"
            and pose_dict.get("map_x") is not None
            and pose_dict.get("map_y") is not None
        ):
            nearby = nearby_uncollected(
                float(pose_dict["map_x"]),
                float(pose_dict["map_y"]),
                markers,
                collected,
                limit=5,
            )
        with self._lock:
            self._latest_nearby = nearby
        self._broadcast_threadsafe({"type": "pose", "pose": pose_dict, "nearby": nearby})

    def publish_auto_mark(self, event: AutoMarkEvent) -> dict[str, Any]:
        payload = event.to_dict()
        if event.mode == "auto":
            entry = self.progress.mark(event.marker_id, source="auto")
            payload["undo_entry_id"] = entry.entry_id
            self._broadcast_threadsafe({"type": "auto_mark", "event": payload})
            self._broadcast_progress()
        else:
            with self._lock:
                self._pending_confirm = payload
            self._broadcast_threadsafe({"type": "auto_mark_confirm", "event": payload})
        return payload

    def _broadcast_progress(self) -> None:
        self._broadcast_threadsafe(
            {
                "type": "progress",
                "collected": sorted(self.progress.collected_ids()),
                "history": self.progress.history(),
            }
        )

    def _snapshot(self) -> dict[str, Any]:
        with self._lock:
            pose = dict(self._latest_pose)
            nearby = list(self._latest_nearby)
            pending = dict(self._pending_confirm) if self._pending_confirm else None
            markers_count = len(self._markers)
        return {
            "pose": pose,
            "nearby": nearby,
            "pending_confirm": pending,
            "collected_count": len(self.progress.collected_ids()),
            "markers_count": markers_count,
            "lan_enabled": self.enable_lan,
            "lan_urls": self.lan_urls,
            "pair_code": self.auth.pair_code if self.enable_lan else "",
            "clients": len(self._ws_clients),
            "timestamp": round(time.time(), 3),
        }

    # ---------------- 鉴权辅助 ----------------

    def _extract_token(self, headers: dict[str, str], query: dict[str, list[str]]) -> str:
        auth_header = headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            return auth_header[7:].strip()
        cookie_header = headers.get("cookie", "")
        if cookie_header:
            jar = http.cookies.SimpleCookie()
            try:
                jar.load(cookie_header)
                if COOKIE_NAME in jar:
                    return jar[COOKIE_NAME].value
            except http.cookies.CookieError:
                pass
        tokens = query.get("token")
        if tokens:
            return str(tokens[0]).strip()
        return ""

    def _is_authorized(self, remote_ip: str, headers: dict[str, str], query: dict[str, list[str]]) -> bool:
        if is_loopback_ip(remote_ip):
            return True
        if not self.enable_lan:
            return False
        token = self._extract_token(headers, query)
        return self.auth.verify_token(token)

    # ---------------- HTTP 响应辅助 ----------------

    async def _send_http(
        self,
        writer: asyncio.StreamWriter,
        status: int,
        reason: str,
        body: bytes,
        content_type: str = "text/plain; charset=utf-8",
        extra_headers: Optional[dict[str, str]] = None,
    ) -> None:
        lines = [
            f"HTTP/1.1 {status} {reason}",
            f"Content-Type: {content_type}",
            f"Content-Length: {len(body)}",
            "Connection: close",
            "Cache-Control: no-store",
        ]
        for key, value in (extra_headers or {}).items():
            lines.append(f"{key}: {value}")
        raw = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii") + body
        writer.write(raw)
        await writer.drain()

    async def _send_json(
        self,
        writer: asyncio.StreamWriter,
        data: Any,
        status: int = 200,
        reason: str = "OK",
        extra_headers: Optional[dict[str, str]] = None,
    ) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        await self._send_http(writer, status, reason, body, "application/json; charset=utf-8", extra_headers)

    async def _read_http_request(self, reader: asyncio.StreamReader):
        try:
            header_bytes = await reader.readuntil(b"\r\n\r\n")
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError, OSError):
            return None
        if len(header_bytes) > MAX_HTTP_HEADER_BYTES:
            return None
        lines = header_bytes.decode("latin-1", errors="replace").split("\r\n")
        if not lines or not lines[0]:
            return None
        parts = lines[0].split()
        if len(parts) < 2:
            return None
        method, target = parts[0].upper(), parts[1]
        headers: dict[str, str] = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        try:
            content_length = int(headers.get("content-length", "0") or "0")
        except ValueError:
            content_length = 0
        if content_length < 0 or content_length > MAX_HTTP_BODY_BYTES:
            return None
        body = b""
        if content_length > 0:
            try:
                body = await reader.readexactly(content_length)
            except (asyncio.IncompleteReadError, ConnectionError, OSError):
                return None
        return method, target, headers, body

    # ---------------- 连接分发 ----------------

    async def _handle_connection(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        remote_ip = str(peer[0]) if isinstance(peer, tuple) and peer else "unknown"
        req = await self._read_http_request(reader)
        if req is None:
            writer.close()
            return
        method, target, headers, body = req
        parsed = urlparse(target)
        path = unquote(parsed.path or "/")
        query = parse_qs(parsed.query)

        # WebSocket upgrade
        if path == "/ws" and headers.get("upgrade", "").lower() == "websocket":
            if not self._is_authorized(remote_ip, headers, query):
                await self._send_json(writer, {"error": "未授权，请先配对"}, 401, "Unauthorized")
                writer.close()
                return
            await self._handle_ws(reader, writer, headers, is_lan=not is_loopback_ip(remote_ip))
            return

        try:
            await self._route_http(method, path, headers, query, body, remote_ip, writer)
        except Exception as exc:
            await self._send_json(writer, {"error": f"内部错误: {exc}"}, 500, "Internal Server Error")
        finally:
            try:
                writer.close()
            except Exception:
                pass

    async def _handle_ws(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        headers: dict[str, str],
        *,
        is_lan: bool,
    ) -> None:
        sec_key = headers.get("sec-websocket-key")
        if not sec_key:
            await self._send_http(writer, 400, "Bad Request", b"Missing Sec-WebSocket-Key")
            writer.close()
            return
        accept = _ws_accept_key(sec_key)
        handshake = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
        ).encode("ascii")
        writer.write(handshake)
        await writer.drain()

        client = _WsClient(writer, is_lan=is_lan)
        self._ws_clients.add(client)
        try:
            await client.send_json({"type": "snapshot", "snapshot": self._snapshot()})
            await client.send_json(
                {
                    "type": "progress",
                    "collected": sorted(self.progress.collected_ids()),
                    "history": self.progress.history(),
                }
            )
            while not client.closed:
                frame = await _read_ws_frame(reader)
                if frame is None:
                    break
                opcode, payload = frame
                if opcode == 0x8:  # close
                    break
                if opcode == 0x9:  # ping
                    writer.write(_build_ws_frame(payload, 0xA))
                    await writer.drain()
                    continue
                if opcode == 0x1:  # text
                    await self._handle_ws_message(client, payload.decode("utf-8", errors="replace"))
        finally:
            self._ws_clients.discard(client)
            await client.close()

    async def _handle_ws_message(self, client: _WsClient, raw_text: str) -> None:
        try:
            msg = json.loads(raw_text)
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        kind = str(msg.get("type") or "")
        if kind == "ping":
            await client.send_json({"type": "pong", "ts": round(time.time(), 3)})
            return
        if kind == "mark" and msg.get("marker_id"):
            try:
                self.progress.mark(str(msg["marker_id"]), source="manual")
            except ProgressValidationError:
                return
            self._broadcast_progress()
            return
        if kind == "unmark" and msg.get("marker_id"):
            try:
                self.progress.unmark(str(msg["marker_id"]), source="manual")
            except ProgressValidationError:
                return
            self._broadcast_progress()
            return
        if kind == "undo":
            res = self.progress.undo(msg.get("entry_id"))
            await client.send_json({"type": "undo_result", "result": res})
            self._broadcast_progress()
            return
        if kind == "confirm_mark" and msg.get("marker_id"):
            self.progress.mark(str(msg["marker_id"]), source="manual")
            with self._lock:
                self._pending_confirm = None
            self._broadcast_progress()
            return
        if kind == "dismiss_mark":
            with self._lock:
                self._pending_confirm = None
            return
        if kind == "command" and self._command_handler is not None:
            cmd = str(msg.get("command") or "")
            res = self._command_handler(cmd, msg)
            await client.send_json({"type": "command_result", "command": cmd, "result": res})

    async def _route_http(
        self,
        method: str,
        path: str,
        headers: dict[str, str],
        query: dict[str, list[str]],
        body: bytes,
        remote_ip: str,
        writer: asyncio.StreamWriter,
    ) -> None:
        # 公开配对入口
        if path == "/pair" and method == "GET":
            await self._send_http(writer, 200, "OK", PAIR_HTML.encode("utf-8"), "text/html; charset=utf-8")
            return
        if path == "/api/pair" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except ValueError:
                await self._send_json(writer, {"ok": False, "error": "无效 JSON"}, 400, "Bad Request")
                return
            ok, status, msg = self.auth.attempt_pair(payload.get("code"), remote_ip)
            if not ok:
                await self._send_json(writer, {"ok": False, "error": msg}, status, "Forbidden" if status == 403 else "Too Many Requests")
                return
            cookie = f"{COOKIE_NAME}={self.auth.lan_token}; Path=/; HttpOnly; SameSite=Lax"
            await self._send_json(
                writer,
                {"ok": True, "token": self.auth.lan_token, "message": msg},
                200,
                "OK",
                extra_headers={"Set-Cookie": cookie},
            )
            return

        # 其余接口与页面鉴权
        if not self._is_authorized(remote_ip, headers, query):
            if path.startswith("/api/"):
                await self._send_json(writer, {"error": "未授权，请先配对"}, 401, "Unauthorized")
            else:
                await self._send_http(
                    writer,
                    302,
                    "Found",
                    b"",
                    "text/plain; charset=utf-8",
                    extra_headers={"Location": "/pair"},
                )
            return

        if path == "/qr.svg" and method == "GET":
            urls = self.lan_urls
            target_url = urls[0] if urls else self.local_url
            if query.get("card", ["0"])[0] == "1":
                svg = render_pair_card_svg(target_url, self.auth.pair_code)
            else:
                svg = render_qr_svg(target_url)
            await self._send_http(writer, 200, "OK", svg.encode("utf-8"), "image/svg+xml; charset=utf-8")
            return

        if path == "/api/state" and method == "GET":
            await self._send_json(writer, self._snapshot())
            return

        if path == "/api/markers" and method == "GET":
            with self._lock:
                markers = [m.to_dict() for m in self._markers]
            await self._send_json(writer, {"markers": markers})
            return

        if path == "/api/progress" and method == "GET":
            await self._send_json(
                writer,
                {
                    "collected": sorted(self.progress.collected_ids()),
                    "history": self.progress.history(),
                },
            )
            return

        if path == "/api/progress/export" and method == "GET":
            await self._send_json(
                writer,
                self.progress.export_gucia_json(),
                extra_headers={"Content-Disposition": 'attachment; filename="nav-progress.json"'},
            )
            return

        if path in ("/api/progress/mark", "/api/progress/unmark") and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
                mid = str(payload.get("marker_id") or "")
                entry = (
                    self.progress.mark(mid, source="manual")
                    if path.endswith("/mark")
                    else self.progress.unmark(mid, source="manual")
                )
            except (ValueError, ProgressValidationError) as exc:
                await self._send_json(writer, {"ok": False, "error": str(exc)}, 400, "Bad Request")
                return
            self._broadcast_progress()
            await self._send_json(writer, {"ok": True, "entry": entry.to_dict(), "collected": sorted(self.progress.collected_ids())})
            return

        if path == "/api/progress/batch" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
                ids = payload.get("marker_ids") or []
                collected = bool(payload.get("collected", True))
                entry = self.progress.batch_mark(ids, collected=collected, source="manual")
            except (ValueError, ProgressValidationError) as exc:
                await self._send_json(writer, {"ok": False, "error": str(exc)}, 400, "Bad Request")
                return
            self._broadcast_progress()
            await self._send_json(writer, {"ok": True, "entry": entry.to_dict(), "collected": sorted(self.progress.collected_ids())})
            return

        if path == "/api/progress/undo" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except ValueError:
                payload = {}
            res = self.progress.undo(payload.get("entry_id"))
            self._broadcast_progress()
            await self._send_json(writer, res)
            return

        if path == "/api/progress/import" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
                count = self.progress.import_gucia_json(payload)
            except (ValueError, ProgressValidationError) as exc:
                await self._send_json(writer, {"ok": False, "error": str(exc)}, 400, "Bad Request")
                return
            self._broadcast_progress()
            await self._send_json(writer, {"ok": True, "collected_count": count})
            return

        if path == "/api/command" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except ValueError:
                await self._send_json(writer, {"ok": False, "error": "无效 JSON"}, 400, "Bad Request")
                return
            cmd = str(payload.get("command") or "")
            if self._command_handler is None:
                await self._send_json(writer, {"ok": False, "error": "未绑定命令处理器"})
                return
            res = self._command_handler(cmd, payload)
            await self._send_json(writer, {"ok": True, "command": cmd, "result": res})
            return

        # 静态资源
        rel = "index.html" if path in ("/", "/index.html") else path.lstrip("/")
        if ".." in rel or "\\" in rel:
            await self._send_http(writer, 403, "Forbidden", b"Forbidden")
            return
        file_path = (STATIC_DIR / rel).resolve()
        try:
            file_path.relative_to(STATIC_DIR.resolve())
        except ValueError:
            await self._send_http(writer, 403, "Forbidden", b"Forbidden")
            return
        if not file_path.is_file():
            await self._send_http(writer, 404, "Not Found", b"Not Found")
            return
        ctype = MIME_TYPES.get(file_path.suffix.lower(), "application/octet-stream")
        await self._send_http(writer, 200, "OK", file_path.read_bytes(), ctype)
