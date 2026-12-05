#!/usr/bin/env python3
"""统一网关适配器：把 fnOS 网关的 Unix Socket 请求转给本机控制台端口。

飞牛统一网关（developer.fnnas.com/docs/core-concepts/gateway-registration）：
  * `app/ui/config` 声明 gatewayPrefix / gatewaySocket
  * 应用监听 `${TRIM_APPDEST}/<gatewaySocket>`
  * 用户打开 `/app/Hindsight` → 飞牛校验 NAS 登录态 → 转发到该 socket，
    并附带 `X-Trim-Userid` / `X-Trim-Isadmin` / `X-Trim-Username`

控制台是从上游源码用 `NEXT_PUBLIC_BASE_PATH=/app/Hindsight` 构建的，**自带前缀**，
所以这里只做透明转发：路径原样交给上游，不改写任何内容。若哪天控制台退回无前缀
构建，把 HINDSIGHT_GATEWAY_STRIP 设为 1 即可剥掉前缀（改写场景见
gateway_proxy_rewrite.bak.py，实测深层路由会白屏，不推荐）。

环境变量：
  HINDSIGHT_GATEWAY_SOCKET   Unix Socket 路径，默认 ${TRIM_APPDEST}/hindsight.sock
  HINDSIGHT_GATEWAY_TCP      调试用：改成 "127.0.0.1:19996" 则监听 TCP
  HINDSIGHT_UI_PORT          上游控制台端口，默认 9999
  HINDSIGHT_GATEWAY_UPSTREAM 上游地址，默认 127.0.0.1
  HINDSIGHT_GATEWAY_PREFIX   网关前缀，默认 /app/Hindsight
  HINDSIGHT_GATEWAY_STRIP    设为 1 时剥掉前缀（仅用于无前缀构建）
"""
from __future__ import annotations

import asyncio
import os
import signal
import stat
import sys

SOCKET = os.environ.get(
    "HINDSIGHT_GATEWAY_SOCKET",
    os.path.join(os.environ.get("TRIM_APPDEST", ""), "hindsight.sock"),
)
TCP = os.environ.get("HINDSIGHT_GATEWAY_TCP", "")
PREFIX = os.environ.get("HINDSIGHT_GATEWAY_PREFIX", "/app/Hindsight").rstrip("/")
STRIP = os.environ.get("HINDSIGHT_GATEWAY_STRIP", "0") == "1"
UPSTREAM = os.environ.get("HINDSIGHT_GATEWAY_UPSTREAM", "127.0.0.1")
UI_PORT = int(os.environ.get("HINDSIGHT_UI_PORT", "9999"))
MAX_HEAD = 256 * 1024
HOP = {"connection", "keep-alive", "proxy-connection", "proxy-authenticate",
       "proxy-authorization", "te", "trailer"}


def log(msg: str) -> None:
    sys.stderr.write("gateway: %s\n" % msg)
    sys.stderr.flush()


async def _read_head(reader: asyncio.StreamReader):
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = await reader.read(8192)
        if not chunk:
            return None
        buf += chunk
        if len(buf) > MAX_HEAD:
            return None
    head, rest = buf.split(b"\r\n\r\n", 1)
    lines = head.split(b"\r\n")
    try:
        request_line = lines[0].decode("latin-1")
    except UnicodeDecodeError:
        return None
    headers = []
    for line in lines[1:]:
        if b":" not in line:
            continue
        k, v = line.split(b":", 1)
        headers.append((k.decode("latin-1").strip(), v.decode("latin-1").strip()))
    return request_line, headers, rest


async def _simple(writer: asyncio.StreamWriter, code: int, body: bytes, ctype="text/plain; charset=utf-8"):
    reason = {400: "Bad Request", 404: "Not Found", 502: "Bad Gateway"}.get(code, "Error")
    head = ("HTTP/1.1 %d %s\r\nContent-Type: %s\r\nContent-Length: %d\r\n"
            "Cache-Control: no-store\r\nConnection: close\r\n\r\n" % (code, reason, ctype, len(body)))
    writer.write(head.encode() + body)
    await writer.drain()


async def _pump(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            chunk = await reader.read(65536)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def handle(cr: asyncio.StreamReader, cw: asyncio.StreamWriter) -> None:
    try:
        parsed = await _read_head(cr)
        if parsed is None:
            return
        request_line, headers, rest = parsed
        parts = request_line.split(" ")
        if len(parts) != 3:
            await _simple(cw, 400, b"bad request line")
            return
        method, path, proto = parts

        if not path.startswith(PREFIX):
            await _simple(cw, 404, ("Hindsight: use %s/\n" % PREFIX).encode())
            return
        if STRIP:
            path = path[len(PREFIX):] or "/"

        hmap = {k.lower(): v for k, v in headers}
        is_ws = "websocket" in hmap.get("upgrade", "").lower()

        head_lines = ["%s %s %s" % (method, path, proto)]
        for k, v in headers:
            lk = k.lower()
            if lk in HOP:
                continue
            head_lines.append("%s: %s" % (k, v))
        head_lines.append("X-Forwarded-Prefix: %s" % PREFIX)
        if "x-forwarded-proto" not in hmap:
            head_lines.append("X-Forwarded-Proto: http")
        head_lines.append("Connection: %s" % ("Upgrade" if is_ws else "close"))

        try:
            ur, uw = await asyncio.open_connection(UPSTREAM, UI_PORT)
        except OSError as exc:
            await _simple(cw, 502, ("Hindsight 控制台未就绪（%s:%d）：%s\n"
                                    "请在应用中心把本应用停止再启动。\n"
                                    % (UPSTREAM, UI_PORT, exc)).encode())
            return

        uw.write(("\r\n".join(head_lines) + "\r\n\r\n").encode("latin-1"))
        if rest:
            uw.write(rest)
        length = hmap.get("content-length")
        if length and length.isdigit():
            remaining = int(length) - len(rest)
            while remaining > 0:
                chunk = await cr.read(min(65536, remaining))
                if not chunk:
                    break
                uw.write(chunk)
                remaining -= len(chunk)
        elif hmap.get("transfer-encoding", "").lower() == "chunked":
            while True:
                chunk = await cr.read(65536)
                if not chunk:
                    break
                uw.write(chunk)
        await uw.drain()

        if is_ws:
            await asyncio.gather(_pump(cr, uw), _pump(ur, cw))
            return

        await _pump(ur, cw)
        uw.close()
    except Exception as exc:  # noqa: BLE001 - 单请求异常不能拖垮适配器
        log("request failed: %r" % (exc,))
    finally:
        try:
            cw.close()
        except Exception:
            pass


async def main() -> int:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass

    if TCP:
        host, _, port = TCP.rpartition(":")
        server = await asyncio.start_server(handle, host=host or "127.0.0.1",
                                            port=int(port), backlog=128)
        log("调试模式：监听 %s → %s:%d（前缀 %s，strip=%s）" % (TCP, UPSTREAM, UI_PORT, PREFIX, STRIP))
        async with server:
            await stop.wait()
        return 0

    if not SOCKET:
        log("未设置 HINDSIGHT_GATEWAY_SOCKET / TRIM_APPDEST")
        return 1
    os.makedirs(os.path.dirname(SOCKET), exist_ok=True)
    try:
        if os.path.exists(SOCKET):
            os.unlink(SOCKET)
    except OSError:
        pass
    server = await asyncio.start_unix_server(handle, path=SOCKET, backlog=128)
    os.chmod(SOCKET, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IWGRP)
    log("网关就绪 %s → %s:%d（前缀 %s，strip=%s）" % (SOCKET, UPSTREAM, UI_PORT, PREFIX, STRIP))
    async with server:
        await stop.wait()
    try:
        os.unlink(SOCKET)
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
