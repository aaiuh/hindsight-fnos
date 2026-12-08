#!/usr/bin/env python3
"""统一网关适配器：把 fnOS 网关的 Unix Socket 请求转给本机控制台端口。

飞牛统一网关（developer.fnnas.com/docs/core-concepts/gateway-registration）：
  * `app/ui/config` 声明 gatewayPrefix / gatewaySocket
  * 应用监听 `${TRIM_APPDEST}/<gatewaySocket>`
  * 用户打开 `/app/Hindsight` → 飞牛校验 NAS 登录态 → 转发到该 socket，
    并附带 `X-Trim-Userid` / `X-Trim-Isadmin` / `X-Trim-Username`

控制台是从上游源码用 `NEXT_PUBLIC_BASE_PATH=/app/Hindsight` 构建的，**自带前缀**，
所以这里只做透明转发：路径原样交给上游，不改写任何内容。若哪天控制台退回无前缀
构建，把 HINDSIGHT_GATEWAY_STRIP 设为 1 即可剥掉前缀。

鉴权与安全（按网关文档「鉴权和安全」一节落地，本适配器是唯一入口边界）：
  * 只信任**网关转发**的身份 Header：客户端自带的 `X-Trim-*` 全部丢弃，
    再按网关给的值重新注入；同名的多个取值只认最后一个（网关在客户端 Header 之后追加）。
  * 缺失 `X-Trim-Userid` 直接 401 —— 说明请求不是经统一网关进来的。
  * 非 GET/HEAD/OPTIONS（写操作、高风险操作）要求 `X-Trim-Isadmin: true`，否则 403 只读。
    网关只校验「是否已登录」，不负责业务权限，这一层由本适配器补。
  * 路径标准化后校验：拒绝 `..` 段、反斜杠、NUL、编码后的穿越（%2e%2e），
    并要求落在 gatewayPrefix 边界内（`/app/Hindsight` 或 `/app/Hindsight/...`）。
  * WebSocket（upgrade）走同一套身份校验，建立时把 uid 记进日志以便审计。

环境变量：
  HINDSIGHT_GATEWAY_SOCKET   Unix Socket 路径，默认 ${TRIM_APPDEST}/hindsight.sock
  HINDSIGHT_GATEWAY_TCP      调试用：改成 "127.0.0.1:19996" 则监听 TCP
  HINDSIGHT_UI_PORT          上游控制台端口，默认 9999
  HINDSIGHT_GATEWAY_UPSTREAM 上游地址，默认 127.0.0.1
  HINDSIGHT_GATEWAY_PREFIX   网关前缀，默认 /app/Hindsight
  HINDSIGHT_GATEWAY_STRIP    设为 1 时剥掉前缀（仅用于无前缀构建）
  HINDSIGHT_GATEWAY_WRITE    写操作门槛：admin（默认，非管理员只读）| any（放行所有已登录用户）
  HINDSIGHT_GATEWAY_LOG_ALL  设为 1 时记录每个请求（默认只记写操作与拒绝）
"""
from __future__ import annotations

import asyncio
import os
import signal
import stat
import sys
from urllib.parse import unquote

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
MAX_BODY = 2 * 1024 * 1024 * 1024  # 2 GB，够知识库文件上传；超过就停止转发
# 客户端自带的这些头会和我们注入的重复，统一剥掉（否则上游读到的可能是伪造值）
SPOOFABLE = ("x-forwarded-prefix", "x-forwarded-for", "x-forwarded-proto", "x-forwarded-host")
HOP = {"connection", "keep-alive", "proxy-connection", "proxy-authenticate",
       "proxy-authorization", "te", "trailer"}
# 网关下发的身份 Header（大小写不敏感）；客户端自带的同名值一律丢弃
TRIM_HEADERS = ("x-trim-userid", "x-trim-isadmin", "x-trim-username")
READ_METHODS = {"GET", "HEAD", "OPTIONS"}
# 写操作门槛：admin = 只有管理员能写（默认）；any = 任何已登录用户都能写
WRITE_MODE = os.environ.get("HINDSIGHT_GATEWAY_WRITE", "admin").strip().lower()
LOG_ALL = os.environ.get("HINDSIGHT_GATEWAY_LOG_ALL", "0") == "1"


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


async def _simple(writer: asyncio.StreamWriter, code: int, body: bytes, ctype="text/plain; charset=utf-8", extra: str = ""):
    reason = {400: "Bad Request", 401: "Unauthorized", 403: "Forbidden",
              404: "Not Found", 502: "Bad Gateway"}.get(code, "Error")
    head = ("HTTP/1.1 %d %s\r\nContent-Type: %s\r\nContent-Length: %d\r\n"
            "Cache-Control: no-store\r\nConnection: close\r\n%s\r\n"
            % (code, reason, ctype, len(body), extra))
    writer.write(head.encode() + body)
    await writer.drain()


def _clean_path(raw: str):
    """标准化请求路径；返回 (原始路径, 用于校验的规范路径) 或 None 表示拒绝。

    网关转发的是 origin-form（`/app/Hindsight/...`）。校验用 percent-decode 后的
    结果，转发仍用客户端原始字节，避免改动上游语义。
    """
    if not raw.startswith("/"):
        return None
    path, query = raw, ""
    if "?" in raw:
        path, query = raw.split("?", 1)
    for probe in (path, unquote(path)):
        if "\x00" in probe or "\\" in probe:
            return None
    decoded = unquote(path)
    segs = []
    for seg in decoded.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            return None
        segs.append(seg)
    return raw, "/" + "/".join(segs), query


def _under_prefix(norm: str) -> bool:
    return norm == PREFIX or norm.startswith(PREFIX + "/")


def _identity(headers):
    """取网关下发的身份。

    * 同名 Header 出现多次且取值冲突 → 视为身份不明确（可能是客户端伪造 +
      网关追加），直接拒绝，避免"取哪个都可能是攻击者写的"。
    * 取值一致的重复项（网关/代理重复追加）无害，按一个处理。
    """
    seen = {}
    ambiguous = False
    for k, v in headers:
        lk = k.lower()
        if lk not in TRIM_HEADERS:
            continue
        v = v.strip()
        if lk in seen and seen[lk] != v:
            ambiguous = True
        seen[lk] = v
    if ambiguous:
        return None, True
    uid = seen.get("x-trim-userid", "")
    # isdigit() 也认全角/阿拉伯-印度数字，网关给的一定是 ASCII
    if not (uid.isascii() and uid.isdigit()):
        return None, False
    return {
        "uid": uid,
        "is_admin": seen.get("x-trim-isadmin", "").lower() == "true",
        "username": seen.get("x-trim-username", "")[:64],
    }, False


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


async def _pump_chunked(cr: asyncio.StreamReader, uw: asyncio.StreamWriter, buf: bytes = b"") -> None:
    """转发 chunked 请求体：按 chunk 长度读，读到终止块就停。

    `buf` 是随请求头一起读到的那部分字节（已包含正文开头），必须从它开始解析。
    不能像以前那样「读到客户端关连接」——浏览器分块上传走长连接，会一直挂到超时。
    """

    async def need() -> bool:
        nonlocal buf
        more = await cr.read(65536)
        if not more:
            return False
        buf += more
        return True

    total = 0
    while True:
        while b"\r\n" not in buf:
            if not await need():
                return
        line, buf = buf.split(b"\r\n", 1)
        uw.write(line + b"\r\n")
        try:
            size = int(line.split(b";", 1)[0].strip() or b"0", 16)
        except ValueError:
            return
        if size == 0:
            # 可能有 trailer，读到空行为止
            while True:
                while b"\r\n" not in buf:
                    if not await need():
                        if buf:
                            uw.write(buf)
                        return
                trailer, buf = buf.split(b"\r\n", 1)
                uw.write(trailer + b"\r\n")
                if trailer == b"":
                    return
        need_bytes = size + 2  # chunk 数据 + 结尾 CRLF
        while len(buf) < need_bytes:
            if not await need():
                uw.write(buf)
                return
        uw.write(buf[:need_bytes])
        buf = buf[need_bytes:]
        total += size
        if total > MAX_BODY:
            log("请求体超过 %d 字节，停止转发" % MAX_BODY)
            return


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
        method = method.upper() if method.isalpha() else method

        # 1) 路径标准化：拒绝目录穿越 / 反斜杠 / NUL，且必须落在 gatewayPrefix 内
        cleaned = _clean_path(path)
        if cleaned is None:
            log("拒绝可疑路径 method=%s path=%r" % (method, path[:200]))
            await _simple(cw, 400, b"Hindsight: invalid request path\n")
            return
        path, norm, _query = cleaned
        if not _under_prefix(norm):
            await _simple(cw, 404, ("Hindsight: use %s/\n" % PREFIX).encode())
            return
        if STRIP:
            path = path[len(PREFIX):] or "/"
            norm = norm[len(PREFIX):] or "/"

        # 2) 身份只认网关转发的 Header；没有 uid 说明不是经网关进来的
        ident, ambiguous = _identity(headers)
        if ambiguous:
            log("拒绝身份冲突请求 method=%s path=%s" % (method, path[:200]))
            await _simple(cw, 400, b"Hindsight: ambiguous gateway identity\n")
            return
        if ident is None:
            log("拒绝无网关身份请求 method=%s path=%s" % (method, path[:200]))
            await _simple(cw, 401, b"Hindsight: gateway identity missing\n")
            return

        # 3) 业务权限：网关只管「登录」，写操作/高风险操作要管理员
        if WRITE_MODE == "admin" and method not in READ_METHODS and not ident["is_admin"]:
            log("拒绝非管理员写操作 uid=%s method=%s path=%s"
                % (ident["uid"], method, path[:200]))
            await _simple(cw, 403,
                          "Hindsight: 只读。写操作需要管理员账号。\n".encode(),
                          extra="X-Trim-Authz: readonly\r\n")
            return

        hmap = {k.lower(): v for k, v in headers}
        is_ws = "websocket" in hmap.get("upgrade", "").lower()
        if is_ws:
            log("ws upgrade uid=%s admin=%s path=%s"
                % (ident["uid"], ident["is_admin"], path[:200]))
        elif LOG_ALL or method not in READ_METHODS:
            log("%s %s uid=%s admin=%s"
                % (method, path[:200], ident["uid"], ident["is_admin"]))

        # 4) 转发头重建：客户端自带的 x-trim-* 全丢，只注入网关身份
        head_lines = ["%s %s %s" % (method, path, proto)]
        for k, v in headers:
            lk = k.lower()
            if lk in HOP or lk in TRIM_HEADERS or lk in SPOOFABLE:
                continue
            head_lines.append("%s: %s" % (k, v))
        head_lines.append("X-Trim-Userid: %s" % ident["uid"])
        head_lines.append("X-Trim-Isadmin: %s" % ("true" if ident["is_admin"] else "false"))
        if ident["username"]:
            head_lines.append("X-Trim-Username: %s" % ident["username"])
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
        length = hmap.get("content-length")
        chunked = hmap.get("transfer-encoding", "").lower() == "chunked"
        if chunked:
            # 正文开头可能已经随请求头读进 rest，交给解析器当真首字节
            await _pump_chunked(cr, uw, rest)
        else:
            if rest:
                uw.write(rest)
            if length and length.isdigit():
                remaining = int(length) - len(rest)
                while remaining > 0:
                    chunk = await cr.read(min(65536, remaining))
                    if not chunk:
                        break
                    uw.write(chunk)
                    remaining -= len(chunk)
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
