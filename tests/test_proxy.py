"""flatprice.proxy: PROXY_URL handling and the credential-free local front."""

from __future__ import annotations

import base64
import socket
import socketserver
import threading

from flatprice.proxy import ProxyForwarder, browser_proxy, local_front, proxy_url

AUTH = "Proxy-Authorization: Basic " + base64.b64encode(b"user-country-ch:s3cr:et").decode()


def _serve(handler):
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class Echo(socketserver.BaseRequestHandler):
    def handle(self):
        while data := self.request.recv(4096):
            self.request.sendall(b"echo:" + data)


def _upstream(seen: list):
    """Fake proxy: 407 without our credentials; CONNECT -> tunnel; plain HTTP -> canned reply."""

    class Upstream(socketserver.BaseRequestHandler):
        def handle(self):
            buf = b""
            while b"\r\n\r\n" not in buf:
                buf += self.request.recv(4096)
            head = buf.split(b"\r\n\r\n")[0].decode()
            seen.append(head)
            if AUTH not in head.split("\r\n"):
                self.request.sendall(b"HTTP/1.1 407 Proxy Authentication Required\r\n\r\n")
                return
            first = head.split("\r\n")[0]
            if first.startswith("CONNECT "):
                host, port = first.split()[1].rsplit(":", 1)
                target = socket.create_connection((host, int(port)))
                self.request.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                data = self.request.recv(4096)
                target.sendall(data)
                self.request.sendall(target.recv(4096))
                target.close()
            else:
                self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")

    return Upstream


def _ask(url: str, payload: bytes) -> bytes:
    host, port = url.removeprefix("http://").split(":")
    s = socket.create_connection((host, int(port)), timeout=5)
    s.sendall(payload)
    out = b""
    try:
        while chunk := s.recv(4096):
            out += chunk
            if out.endswith(b"echo:hello") or out.endswith(b"ok") or b" 407 " in out:
                break
    finally:
        s.close()
    return out


def test_connect_tunnel_gets_credentials_added():
    echo = _serve(Echo)
    seen: list = []
    up = _serve(_upstream(seen))
    target = f"127.0.0.1:{echo.server_address[1]}"
    with ProxyForwarder("127.0.0.1", up.server_address[1], "user-country-ch", "s3cr:et") as url:
        assert url.startswith("http://127.0.0.1:")
        out = _ask(url, f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode() + b"hello")
    assert b"200 Connection Established" in out and out.endswith(b"echo:hello")
    assert seen[0].startswith(f"CONNECT {target} HTTP/1.1") and AUTH in seen[0].split("\r\n")


def test_plain_http_and_client_credentials_replaced():
    seen: list = []
    up = _serve(_upstream(seen))
    with ProxyForwarder("127.0.0.1", up.server_address[1], "user-country-ch", "s3cr:et") as url:
        out = _ask(url, b"GET http://example.test/ HTTP/1.1\r\nHost: example.test\r\nProxy-Authorization: Basic Zm9vOmJhcg==\r\n\r\n")
    assert out.endswith(b"ok")
    lines = seen[0].split("\r\n")
    assert AUTH in lines and "Proxy-Authorization: Basic Zm9vOmJhcg==" not in lines


def test_browser_uses_the_forwarder_only_for_http_proxies_with_credentials():
    from contextlib import ExitStack

    with ExitStack() as stack:
        local = local_front({"server": "http://via.example:10000", "username": "u", "password": "p"}, stack)
        assert local["server"].startswith("http://127.0.0.1:") and "username" not in local
    no_auth = {"server": "http://via.example:9000"}
    assert local_front(no_auth, ExitStack()) is no_auth
    socks = {"server": "socks5://via.example:11000", "username": "u", "password": "p"}
    assert local_front(socks, ExitStack()) is socks
    assert local_front(None, ExitStack()) is None


def test_proxy_url_session_placeholder():
    a = proxy_url("http://u-session-{session}-lifetime-30:p@h:1")
    b = proxy_url("http://u-session-{session}-lifetime-30:p@h:1")
    assert "{session}" not in a and a != b
    assert proxy_url("") is None and proxy_url("http://h:1") == "http://h:1"


def test_browser_proxy_reads_the_environment(monkeypatch):
    from contextlib import ExitStack

    monkeypatch.delenv("PROXY_URL", raising=False)
    assert browser_proxy(ExitStack()) is None
    monkeypatch.setenv("PROXY_URL", "http://u-session-{session}:p@via.example:10000")
    with ExitStack() as stack:
        assert browser_proxy(stack)["server"].startswith("http://127.0.0.1:")
