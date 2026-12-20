"""
AU2's graphical interface.

The GUI is a small web app served on this computer only (127.0.0.1) by Python's standard library, and shown in the
default web browser. It deliberately has no dependencies beyond AU2's own, and no build step: the page is plain
HTML/CSS/JavaScript in the `static` folder. That keeps it working on Windows, macOS and Linux, through the existing
installer and release zip, for as long as Python and web browsers exist.

Run it with `au2_gui`, `python -m AU2.frontends.gui`, or the au2_gui launcher made by the installer.

Security: the server only listens on the loopback interface; every API request must carry a random per-launch token
(in a custom header, which also stops other web pages from calling the API); and requests whose Host header isn't
this server are refused (preventing DNS rebinding).
"""
import argparse
import json
import mimetypes
import os
import secrets
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlsplit

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
STATIC_FILES = {"index.html", "app.js", "app.css"}
MAX_BODY = 32 * 1024 * 1024
LONG_POLL_SECONDS = 15.0


def _version() -> str:
    try:
        from importlib.metadata import version
        return version("Auto-Umpire 2")
    except Exception:
        return ""


class GuiServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, session, token: str):
        super().__init__(address, GuiRequestHandler)
        self.session = session
        self.token = token
        host, port = self.server_address[:2]
        self.allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/#token={self.token}"


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class GuiRequestHandler(BaseHTTPRequestHandler):
    server: GuiServer
    server_version = "AU2-GUI"
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass  # keep the terminal for plugin output, not request noise

    # ---------------------------------------------------------------- helpers
    def _send(self, status: int, body: bytes, content_type: str, extra: Optional[Dict[str, str]] = None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, obj: Any):
        self._send(status, json.dumps(obj, default=str).encode("utf-8"), "application/json; charset=utf-8")

    def _host_ok(self) -> bool:
        return self.headers.get("Host", "") in self.server.allowed_hosts

    # ----------------------------------------------------------------- routes
    def do_GET(self):
        if not self._host_ok():
            return self._send(HTTPStatus.FORBIDDEN, b"Forbidden", "text/plain")
        path = urlsplit(self.path).path
        name = "index.html" if path in ("/", "/index.html") else path.removeprefix("/static/")
        if name not in STATIC_FILES:
            return self._send(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")
        with open(os.path.join(STATIC_DIR, name), "rb") as f:
            body = f.read()
        content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or name.endswith(".js"):
            content_type += "; charset=utf-8"
        self._send(HTTPStatus.OK, body, content_type, {
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; "
                                       "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'",
        })

    def do_POST(self):
        try:
            if not self._host_ok():
                raise ApiError(HTTPStatus.FORBIDDEN, "Forbidden")
            if not secrets.compare_digest(self.headers.get("X-AU2-Token", ""), self.server.token):
                raise ApiError(HTTPStatus.FORBIDDEN, "This page is from an old AU2 session. Open the link printed "
                                                     "by the AU2 window you are using.")
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                raise ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Request too large")
            body = json.loads(self.rfile.read(length) or b"{}") if length else {}
            op = urlsplit(self.path).path.removeprefix("/api/")
            handler = API.get(op)
            if handler is None:
                raise ApiError(HTTPStatus.NOT_FOUND, f"Unknown operation {op}")
            self._json(HTTPStatus.OK, handler(self.server, body))
        except ApiError as e:
            self._json(e.status, {"error": e.message})
        except Exception as e:  # report, but keep the server alive
            self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"{type(e).__name__}: {e}"})


def _job_response(job) -> dict:
    # wait briefly so quick jobs finish in a single round trip
    return job.snapshot(wait=0.5) if job.status == "running" else job.snapshot()


def _start(fn: Callable[[], Any]) -> dict:
    from AU2.frontends.gui.session import Busy
    try:
        return _job_response(fn())
    except Busy as e:
        raise ApiError(HTTPStatus.CONFLICT, str(e))
    except KeyError as e:
        raise ApiError(HTTPStatus.NOT_FOUND, e.args[0] if e.args else "Not found")


def api_info(server: GuiServer, body: dict) -> dict:
    from AU2 import BASE_WRITE_LOCATION
    current = server.session.runner.current
    # a reloaded page uses current_job to reattach to work that is still running (e.g. waiting on a prompt)
    return {"version": _version(), "database": BASE_WRITE_LOCATION, "current_job": current.id if current else None}


def api_menu(server: GuiServer, body: dict) -> dict:
    return _start(server.session.menu)


def api_open(server: GuiServer, body: dict) -> dict:
    return _start(lambda: server.session.open(int(body["index"]), str(body["name"])))


def api_submit(server: GuiServer, body: dict) -> dict:
    return _start(lambda: server.session.submit(str(body["flow"]), dict(body.get("values") or {})))


def api_back(server: GuiServer, body: dict) -> dict:
    return _start(lambda: server.session.back(str(body["flow"])))


def api_close(server: GuiServer, body: dict) -> dict:
    server.session.close(str(body.get("flow")))
    return {}


def api_job(server: GuiServer, body: dict) -> dict:
    job = server.session.runner.get(str(body.get("job")))
    if job is None:
        raise ApiError(HTTPStatus.NOT_FOUND, "Unknown job")
    wait = min(float(body.get("wait", LONG_POLL_SECONDS)), LONG_POLL_SECONDS)
    return job.snapshot(since=int(body.get("since", 0)), wait=wait)


def api_prompt(server: GuiServer, body: dict) -> dict:
    job = server.session.runner.get(str(body.get("job")))
    if job is None:
        raise ApiError(HTTPStatus.NOT_FOUND, "Unknown job")
    value = None if body.get("cancelled") else body.get("value")
    if not job.answer(str(body.get("prompt")), value):
        raise ApiError(HTTPStatus.CONFLICT, "That question has already been answered.")
    return _job_response(job)


def api_quit(server: GuiServer, body: dict) -> dict:
    if server.session.runner.current is not None:
        raise ApiError(HTTPStatus.CONFLICT, "AU2 is busy; wait for it to finish before quitting.")
    threading.Thread(target=server.shutdown, daemon=True).start()
    return {}


API: Dict[str, Callable[[GuiServer, dict], dict]] = {
    "info": api_info, "menu": api_menu, "open": api_open, "submit": api_submit, "back": api_back,
    "close": api_close, "job": api_job, "prompt": api_prompt, "quit": api_quit,
}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(prog="au2_gui", description="Run AU2's graphical interface in your browser.")
    parser.add_argument("--port", type=int, default=0, help="Port to listen on (default: any free port)")
    parser.add_argument("--no-browser", action="store_true", help="Don't open a browser automatically")
    return parser.parse_args(argv)


def create_server(port: int = 0) -> GuiServer:
    from AU2.frontends.gui.session import GuiSession, JobRunner

    def crash_reporter(e: BaseException) -> Optional[str]:
        from AU2.coredump import write_coredump
        return write_coredump(e)

    runner = JobRunner(crash_reporter=crash_reporter)
    runner.install()
    return GuiServer(("127.0.0.1", port), GuiSession(runner), secrets.token_urlsafe(24))


def main(argv=None):
    if sys.version_info < (3, 11):
        print("Error: AU2 requires Python 3.11 or above.")
        time.sleep(100)
        return
    args = parse_args(argv)
    server = create_server(args.port)
    url = server.url
    print("AU2 is running. If your browser doesn't open by itself, open this link in it:")
    print(f"    {url}")
    print("Keep this window open while you use AU2. Close it (or press Ctrl+C) to stop AU2.")
    if not args.no_browser:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        print("AU2 has stopped. Have a good day!")


if __name__ == "__main__":
    main()
