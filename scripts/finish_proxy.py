#!/usr/bin/env python3
"""A plain-HTTP front for a proxy that only speaks CONNECT (finish loop F3).

    finish_proxy.py <port> <upstream proxy URL> [<CA bundle>]

Some proxies carry https and refuse `GET http://…` (405). Debian's images
fetch packages over http, so apt in an image build fails behind one. This
listens on the loopback, passes CONNECT through to the upstream proxy, and
turns `GET http://host/…` into the same request over https through it. What is
allowed stays the upstream proxy's decision. Only the finish loop's bring-up
(scripts/finish_up.sh) starts it; the product knows only FETCH_PROXY.
"""

import socket
import ssl
import sys
import threading
from http.client import HTTPResponse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

UPSTREAM = ("127.0.0.1", 0)
TLS = ssl.create_default_context()


def tunnel(target: str) -> tuple[socket.socket | None, str]:
    """A CONNECT tunnel to host:port, or None and the proxy's status line."""
    sock = socket.create_connection(UPSTREAM, timeout=60)
    sock.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
    head = b""
    while b"\r\n\r\n" not in head:
        data = sock.recv(1)  # not one byte of the tunnel itself
        if not data:
            break
        head += data
    status = head.split(b"\r\n", 1)[0].decode(errors="replace")
    if " 200" not in status[:13]:
        sock.close()
        return None, status or "no answer from the upstream proxy"
    sock.settimeout(300)
    return sock, status


def pipe(src: socket.socket, dst: socket.socket) -> None:
    try:
        while data := src.recv(65536):
            dst.sendall(data)
        dst.shutdown(socket.SHUT_WR)
    except OSError:
        pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:
        pass

    def refuse(self, why: str) -> None:
        self.close_connection = True
        self.send_error(502, "upstream proxy: " + why[:200].encode("ascii", "replace").decode())

    def do_CONNECT(self) -> None:
        sock, status = tunnel(self.path)
        if sock is None:
            return self.refuse(status)
        self.close_connection = True
        self.connection.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        back = threading.Thread(target=pipe, args=(sock, self.connection), daemon=True)
        back.start()
        pipe(self.connection, sock)
        back.join()
        sock.close()

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        if url.scheme != "http" or not url.hostname or url.port not in (None, 80):
            return self.refuse(f"only http://host/ is carried here, not {self.path}")
        raw, status = tunnel(f"{url.hostname}:443")
        if raw is None:
            return self.refuse(status)
        with TLS.wrap_socket(raw, server_hostname=url.hostname) as sock:
            path = (url.path or "/") + (f"?{url.query}" if url.query else "")
            keep = {k: v for k, v in self.headers.items()
                    if k.lower() not in ("host", "connection", "proxy-connection")}  # fmt: skip
            lines = [
                f"{self.command} {path} HTTP/1.1",
                f"Host: {url.hostname}",
                "Connection: close",
            ]
            lines += [f"{k}: {v}" for k, v in keep.items()]
            sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))
            answer = HTTPResponse(sock, method=self.command)
            answer.begin()
            self.close_connection = True
            self.send_response_only(answer.status, answer.reason)
            for k, v in answer.getheaders():
                if k.lower() not in ("connection", "transfer-encoding"):
                    self.send_header(k, v)
            self.send_header("Connection", "close")
            self.end_headers()
            while data := answer.read(65536):
                self.wfile.write(data)

    do_HEAD = do_GET


def main() -> int:
    global UPSTREAM
    if len(sys.argv) not in (3, 4):
        print(__doc__, file=sys.stderr)
        return 2
    proxy = urlsplit(sys.argv[2])
    UPSTREAM = (proxy.hostname or "", proxy.port or 80)
    if len(sys.argv) == 4:
        TLS.load_verify_locations(sys.argv[3])
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
