"""The browser's proxy: PROXY_URL, and a local credential-free front for it.

PROXY_URL is `[scheme://][user:pass@]host:port`; every "{session}" in it is
replaced by a new random id each time the browser starts, so a provider that
keeps an IP per session (e.g. user-session-{session}-lifetime-30) gives each
run its own IP.

Playwright implements proxy credentials by intercepting the browser's
requests, and request interception turns Chrome's HTTP cache off: every page
then downloads homegate's ~830 kB script bundle again through a proxy billed
per GB. So the browser talks to this forwarder on 127.0.0.1 without
credentials, and the forwarder adds `Proxy-Authorization` on its way to the
real proxy. Only localhost can connect.

Handles CONNECT tunnels (HTTPS, everything homegate uses) and plain HTTP
requests (absolute-URI form). Bytes are relayed unchanged.
"""

from __future__ import annotations

import base64
import os
import secrets
import select
import socket
import socketserver
import sys
import threading
from contextlib import ExitStack
from typing import Optional
from urllib.parse import unquote, urlparse

HEAD_LIMIT = 64 * 1024
TIMEOUT_S = 60.0


def _read_head(sock: socket.socket) -> tuple[bytes, bytes]:
    """(request / response head incl. the blank line, bytes read past it)."""
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf += chunk
        if len(buf) > HEAD_LIMIT:
            raise ValueError("header too large")
    head, sep, rest = buf.partition(b"\r\n\r\n")
    return head + sep, rest


def _pipe(a: socket.socket, b: socket.socket) -> None:
    """Relay bytes both ways until either side closes."""
    socks = [a, b]
    while True:
        readable, _, errored = select.select(socks, [], socks, TIMEOUT_S)
        if errored or not readable:
            return
        for s in readable:
            data = s.recv(65536)
            if not data:
                return
            (b if s is a else a).sendall(data)


class _Handler(socketserver.BaseRequestHandler):
    server: "_Server"

    def handle(self) -> None:
        client = self.request
        client.settimeout(TIMEOUT_S)
        try:
            head, rest = _read_head(client)
            if not head:
                return
            first, _, headers = head.partition(b"\r\n")
            method = first.split(b" ", 1)[0].upper()
            upstream = socket.create_connection(self.server.upstream, timeout=TIMEOUT_S)
        except (OSError, ValueError) as exc:
            print(f"[proxy-forward] {type(exc).__name__}: {exc}", file=sys.stderr)
            return
        auth = self.server.auth_header
        try:
            # drop any client-sent proxy credentials, add ours
            kept = [h for h in headers.split(b"\r\n") if h and not h.lower().startswith(b"proxy-authorization:")]
            head = b"\r\n".join([first, *kept, auth]) + b"\r\n\r\n"
            if method == b"CONNECT":
                # tunnel data that arrived early is sent only once the tunnel is open
                upstream.sendall(head)
                resp, extra = _read_head(upstream)
                client.sendall(resp + extra)
                if b" 200" not in resp.split(b"\r\n", 1)[0]:
                    return
                if rest:
                    upstream.sendall(rest)
            else:
                upstream.sendall(head + rest)
            _pipe(client, upstream)
        except OSError:
            pass
        finally:
            upstream.close()


class _Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True
    upstream: tuple[str, int]
    auth_header: bytes


class ProxyForwarder:
    """`with ProxyForwarder(host, port, user, password) as url:` -> "http://127.0.0.1:<port>"."""

    def __init__(self, host: str, port: int, username: str, password: Optional[str] = None):
        token = base64.b64encode(f"{username}:{password or ''}".encode()).decode()
        self._server = _Server(("127.0.0.1", 0), _Handler)
        self._server.upstream = (host, int(port))
        self._server.auth_header = f"Proxy-Authorization: Basic {token}".encode()
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def __enter__(self) -> str:
        self._thread.start()
        return self.url

    def __exit__(self, *exc) -> None:
        self._server.shutdown()
        self._server.server_close()


def proxy_url(raw: Optional[str] = None) -> Optional[str]:
    """PROXY_URL (or `raw`) with every "{session}" replaced by a random id; None if unset."""
    url = os.environ.get("PROXY_URL") if raw is None else raw
    if url and "{session}" in url:
        url = url.replace("{session}", secrets.token_hex(4))
    return url or None


def parse_proxy(url: Optional[str]) -> Optional[dict]:
    """Turn `[scheme://][user:pass@]host:port` into a Playwright proxy dict."""
    if not url:
        return None
    if "://" not in url:
        url = "http://" + url
    parts = urlparse(url)
    if not parts.hostname:
        raise ValueError(f"invalid PROXY_URL: {url!r}")
    server = f"{parts.scheme}://{parts.hostname}"
    if parts.port:
        server += f":{parts.port}"
    proxy: dict = {"server": server}
    if parts.username:
        proxy["username"] = unquote(parts.username)
    if parts.password:
        proxy["password"] = unquote(parts.password)
    return proxy


def local_front(proxy: Optional[dict], stack: ExitStack) -> Optional[dict]:
    """`proxy` as the browser should use it: an HTTP proxy with credentials goes
    through a ProxyForwarder that lives as long as `stack`; any other is unchanged."""
    if not proxy or not proxy.get("username"):
        return proxy
    up = urlparse(proxy["server"])
    if up.scheme not in ("http", "https"):
        print(f"[proxy] {up.scheme} proxy with credentials: no local forwarder, "
              "the browser's HTTP cache will be off", file=sys.stderr)
        return proxy
    return {"server": stack.enter_context(ProxyForwarder(up.hostname, up.port or 80, proxy["username"], proxy.get("password")))}


def browser_proxy(stack: ExitStack, raw: Optional[str] = None) -> Optional[dict]:
    """Playwright proxy setting for a browser that lives as long as `stack` (None: direct)."""
    return local_front(parse_proxy(proxy_url(raw)), stack)
