"""Loopback-only HTTP host for the original WebView client."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import queue
import re
import threading
from urllib.parse import parse_qs, unquote, urlsplit
from urllib.request import (Request as UrlRequest, HTTPRedirectHandler, build_opener)
from urllib.error import HTTPError as UrlHTTPError

if __package__:
    from .bridge import Bridge, CommandError
else:
    from bridge import Bridge, CommandError

HERE = Path(__file__).resolve().parent
MIME = {".js": "application/javascript", ".css": "text/css", ".json": "application/json",
        ".webp": "image/webp", ".woff2": "font/woff2", ".svg": "image/svg+xml",
        ".mp4": "video/mp4", ".png": "image/png", ".wasm": "application/wasm"}
MEDIA = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg", ".mp4", ".webm",
         ".mp3", ".ogg", ".wav", ".woff", ".woff2", ".ttf", ".otf", ".css", ".json"}


def webroot_path(value=None):
    if value:
        roots = [Path(value)]
    else:
        roots = []
        configured = os.environ.get("HAJIMI_WEBROOT")
        launcher = os.environ.get("HAJIMI_LAUNCHER_ROOT")
        if configured:
            roots.append(Path(configured))
        if launcher:
            roots.append(Path(launcher)/"WebRoot")
        roots.extend((Path.home()/"HajimiDeck/WebRoot",
                      Path("D:/HajimiMod/Launcher/App/WebRoot")))
    for root in roots:
        if (root/"index.html").is_file():
            return root.resolve()
    raise FileNotFoundError("未找到 WebRoot/index.html，请指定 --webroot")


def inject(html):
    def policy(match):
        tag = match[0]
        if "content-security-policy" not in tag.lower():
            return tag

        def rewrite(attr):
            rules = [r.strip() for r in attr[2].split(";") if r.strip()]
            if not any(r.lower().startswith("connect-src ") for r in rules):
                rules.append("connect-src")
            for i, rule in enumerate(rules):
                name, *sources = rule.split()
                if name.lower() in ("default-src", "script-src", "style-src", "img-src",
                                    "media-src", "font-src", "connect-src"):
                    sources = [s for s in sources if s != "'none'"]
                    sources.append("'self'")
                    if name.lower() == "connect-src":
                        sources.append("http://127.0.0.1:*")
                    rules[i] = " ".join([name, *dict.fromkeys(sources)])
            return 'content="' + "; ".join(rules) + '"'
        return re.sub(r"""\bcontent\s*=\s*(["'])(.*?)\1""", rewrite, tag, flags=re.I | re.S)

    html = re.sub(r"<meta\b[^>]*>", policy, html, flags=re.I)
    html = re.sub(r"<head\b[^>]*>", r'\g<0><script src="/__deck__/deck-bridge.js"></script>',
                  html, count=1, flags=re.I)
    tail = ('<link rel="stylesheet" href="/__deck__/deck-override.css">'
            '<script src="/__deck__/deck-keyboard.js"></script>'
            '<script src="/__deck__/deck-gamepad.js"></script>')
    return re.sub("</body\\s*>", tail + "</body>", html, count=1, flags=re.I)


def encode(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode()


class Events:
    def __init__(self):
        self.clients = set()
        self.lock = threading.Lock()
        self.stopped = False

    def publish(self, event, data):
        self.broadcast(b"data: " + encode(dict(event=event, data=data)) + b"\n\n")

    def broadcast(self, frame):
        with self.lock:
            if frame is None:
                self.stopped = True
            for client in self.clients:
                if client.full():
                    try:
                        client.get_nowait()
                    except queue.Empty:
                        pass
                client.put_nowait(frame)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32

    def __init__(self, webroot=None, host="127.0.0.1", port=0, preview=False,
                 on_close=None, static=HERE/"static"):
        if host not in ("localhost", "127.0.0.1"):
            raise ValueError("仅允许监听本机回环地址")
        self.webroot = webroot_path(webroot)
        self.static = Path(static)
        self.events = Events()
        self.bridge = Bridge(self.webroot, preview, self.events.publish, on_close or self.shutdown)
        super().__init__(("127.0.0.1", port), Handler)
        self.url = f"http://127.0.0.1:{self.server_port}/"

    def announce(self):
        print(json.dumps(dict(url=self.url, port=self.server_port)), flush=True)

    def server_close(self):
        self.events.broadcast(None)
        self.bridge.worker.stop()
        self.bridge.skin_worker.stop()
        super().server_close()


PROXY_HOSTS = {"hajiminr.fun", "cn.hajiminr.fun", "lobby.hajiminr.fun", "cn.lobby.hajiminr.fun", "dl.hajiminr.fun"}
PROXY_PORTS = {None, 443, 58024}
PROXY_MAX_RESPONSE = 16 * 1024 * 1024


class _ProxyResponseTooLarge(Exception):
    pass


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise UrlHTTPError(req.full_url, code, "redirect disabled", headers, fp)


PROXY_OPENER = build_opener(_NoRedirectHandler())


def _read_limited(stream, limit=PROXY_MAX_RESPONSE):
    data = stream.read(limit + 1)
    if len(data) > limit:
        raise _ProxyResponseTooLarge
    return data


def allowed_proxy_url(raw):
    if not isinstance(raw, str) or len(raw) > 2048:
        return None
    parts = urlsplit(raw)
    if parts.scheme != "https":
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if (parts.hostname or "").lower() not in PROXY_HOSTS:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    if port not in PROXY_PORTS:
        return None
    return raw


class Handler(BaseHTTPRequestHandler):
    # Close each request to avoid retaining idle workers and unread request bodies.
    timeout = 15

    def log_message(self, *args):
        pass  # Never log query strings, RPC payloads or upstream exception details.

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        super().end_headers()

    def allowed(self):
        host = self.headers.get("Host")
        return (host in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}")
                and self.headers.get("Origin") in (None, "http://" + host)
                and self.headers.get("Sec-Fetch-Site") in (None, "none", "same-origin"))

    def reply(self, body, mime="application/json", status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def proxy_request(self):
        qs = parse_qs(urlsplit(self.path).query)
        target = allowed_proxy_url((qs.get("url") or [""])[0])
        if not target:
            return self.send_error(403)
        body = None
        if self.command in ("POST", "PUT", "PATCH"):
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return self.send_error(400)
            if length < 0 or length > 8 * 1024 * 1024:
                return self.send_error(413)
            body = self.rfile.read(length) if length > 0 else b""
        fwd_headers = {"User-Agent": "NightreignModLauncher/1.2.9"}
        for key in ("Content-Type", "Accept", "Authorization", "Accept-Language"):
            val = self.headers.get(key)
            if val:
                fwd_headers[key] = val
        for key, val in self.headers.items():
            if key.lower().startswith("x-"):
                fwd_headers[key] = val
        req = UrlRequest(target, data=body, headers=fwd_headers, method=self.command)
        try:
            with PROXY_OPENER.open(req, timeout=20) as resp:
                content_length = resp.headers.get("Content-Length")
                if content_length is not None:
                    try:
                        if int(content_length) > PROXY_MAX_RESPONSE:
                            return self.send_error(413)
                    except ValueError:
                        return self.send_error(502)
                data = _read_limited(resp)
                ctype = resp.headers.get("Content-Type", "application/octet-stream")
                return self.reply(data, ctype, resp.status)
        except UrlHTTPError as exc:
            try:
                data = _read_limited(exc)
            except _ProxyResponseTooLarge:
                return self.send_error(413)
            ctype = exc.headers.get("Content-Type", "application/json") if exc.headers else "application/json"
            return self.reply(data, ctype, exc.code)
        except _ProxyResponseTooLarge:
            return self.send_error(413)
        except Exception:
            return self.reply(encode(dict(error="UPSTREAM_UNREACHABLE")), "application/json", 502)

    def do_POST(self):
        if not self.allowed():
            return self.send_error(403)
        route_path = self.path.partition("?")[0]
        if route_path == "/__deck__/proxy":
            return self.proxy_request()
        if self.command != "POST" or route_path != "/__deck__/rpc":
            return self.send_error(404)
        rid = None
        try:
            if self.headers.get_content_type() != "application/json" or "Transfer-Encoding" in self.headers:
                raise CommandError("BAD_REQUEST", "仅接受 JSON 请求")
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8*1024*1024:
                raise ValueError
            req = json.loads(self.rfile.read(length))
            if not isinstance(req, dict) or not isinstance(req.get("id"), (str, int)):
                raise ValueError
            rid = req["id"]
            cmd, payload = req.get("command"), req.get("payload", {})
            if req.get("version", 1) != 1 or not isinstance(cmd, str) or not isinstance(payload, dict):
                raise ValueError
            data = self.server.bridge.handle_command(cmd, payload)
            body = encode(dict(id=rid, ok=True, data=data))
        except CommandError as exc:
            body = encode(dict(id=rid, ok=False, error=dict(code=exc.code, message=str(exc))))
        except (ValueError, TypeError, RecursionError):
            body = encode(dict(id=rid, ok=False, error=dict(code="BAD_REQUEST", message="请求格式无效")))
        except Exception:
            body = encode(dict(id=rid, ok=False, error=dict(code="COMMAND_FAILED", message="操作未完成，请检查掌机配置")))
        self.reply(body)

    def stream(self):
        bus = self.server.events
        client = queue.Queue(128)
        with bus.lock:
            if bus.stopped:
                return self.send_error(503)
            bus.clients.add(client)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            if self.command == "HEAD":
                return
            self.wfile.write(b": connected\n\n")
            while True:
                try:
                    frame = client.get(timeout=10)
                except queue.Empty:
                    frame = b": heartbeat\n\n"
                if frame is None:
                    return
                self.wfile.write(frame)
                self.wfile.flush()
        finally:
            with bus.lock:
                bus.clients.discard(client)

    def do_GET(self):
        try:
            self.route()
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        except (OSError, ValueError, RuntimeError):
            self.send_error(404)

    do_HEAD = do_GET
    do_PUT = do_POST
    do_DELETE = do_POST

    def route(self):
        if not self.allowed():
            return self.send_error(403)
        server = self.server
        path = unquote(urlsplit(self.path).path, errors="strict")
        if path in ("/", "/index.html"):
            html = inject((server.webroot/"index.html").read_text("utf-8-sig"))
            return self.reply(html.encode(), "text/html; charset=utf-8")
        if path == "/__deck__/health":
            mode = "windows-preview" if server.bridge.preview else "steamdeck"
            return self.reply(encode(dict(ok=True, mode=mode, webroot=str(server.webroot))))
        if path == "/__deck__/events":
            return self.stream()
        if path == "/__deck__/proxy":
            return self.proxy_request()
        for prefix, root in {"/assets/": server.webroot/"assets", "/__deck__/": server.static,
                             "/__theme__/": server.bridge.themes, "/__skinshow__/": None}.items():
            if path.startswith(prefix):
                if root is None:
                    root = server.bridge.skinshow
                name = path[len(prefix):]
                if (any(c in name for c in "\\:\0") or
                        any(p in ("", ".", "..") or p.endswith((" ", ".")) for p in name.split("/"))):
                    return self.send_error(403)
                if root.is_symlink():
                    return self.send_error(403)
                base = root.resolve(strict=True)
                file = (base/name).resolve(strict=True)
                if not file.is_relative_to(base) or not file.is_file():
                    return self.send_error(403)
                ext = file.suffix.lower()
                if prefix in ("/__theme__/", "/__skinshow__/") and ext not in MEDIA:
                    return self.send_error(403)
                lang = server.bridge.language
                if path == "/__deck__/deck-bridge.js" and lang != "zh":
                    dictionary = server.webroot/f"assets/i18n/{lang}.json"
                    prefix = (b"window.__ELDENNR_LANG__="+encode(lang)+
                              b";window.__ELDENNR_DICT__="+encode(json.loads(dictionary.read_bytes()))+b";\n")
                    return self.reply(prefix+file.read_bytes(), MIME[ext])
                return self.send_file(file, MIME.get(ext) or mimetypes.guess_type(name)[0] or "application/octet-stream")
        self.send_error(404)

    def send_file(self, file, mime):
        size = file.stat().st_size
        start, end = 0, size-1
        part = self.headers.get("Range")
        if part:
            match = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", part)
            if not match or not any(match.groups()):
                return self.send_error(416)
            if match[1]:
                start = int(match[1])
                if match[2]:
                    end = min(end, int(match[2]))
            else:
                start = max(0, size-int(match[2]))
            if start > end:
                return self.send_error(416)
        with file.open("rb") as stream:
            stream.seek(start)
            self.send_response(206 if part else 200)
            if part:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Type", mime)
            remaining = end-start+1
            self.send_header("Content-Length", str(remaining))
            self.end_headers()
            while remaining and self.command != "HEAD":
                block = stream.read(min(remaining, 256*1024))
                if not block:
                    break
                self.wfile.write(block)
                remaining -= len(block)


def parser():
    p = argparse.ArgumentParser()
    p.add_argument("--webroot")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--preview", action="store_true")
    return p


def main():
    with Server(**vars(parser().parse_args())) as server:
        server.announce()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
