"""The demo's web server: the page, its API, the mock systems, and the LittleHorse dashboard passed through."""

import contextlib
import http.client
import json
import mimetypes
import re
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import grpc

from . import config, engine, how, steps
from .demo import Demo

DEMO: Demo  # created by serve(), before the first request
PAGES = {"/": "index.html", "/before": "before.html", "/how": "how.html"}
ORIGINS = {f"http://{host}:{config.PORT}" for host in ("localhost", "127.0.0.1")}


class BadRequest(Exception):
    """The caller's mistake: reported as a 400."""


def act(name: str) -> str:
    d = DEMO
    actions = {
        "submit": d.submit,
        "sign": d.sign,
        "approve": lambda: d.decide("approve"),
        "approve-with-deposit": lambda: d.decide("approve-with-deposit"),
        "reject": lambda: d.decide("reject"),
        "confirm": lambda: d.decide("confirm"),
        "load": d.load_rules,
        "revert": d.revert_rules,
        "crash": d.crash,
        "restart": d.restart,
        "fail": d.toggle_deposit,
        "reset": d.reset,
        "prepare": d.prepare,
    }
    if name not in actions:
        raise BadRequest(f"unknown action: {name}")
    return actions[name]()


class Handler(BaseHTTPRequestHandler):
    def send(self, code: int, body: object, ctype: str = "application/json") -> None:
        data = (
            body
            if isinstance(body, bytes)
            else (body if isinstance(body, str) else json.dumps(body)).encode()
        )
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header(
            "Cache-Control", "no-store"
        )  # a plain reload always gets the current page
        self.end_headers()
        with contextlib.suppress(
            ConnectionError
        ):  # the browser left before the answer was ready
            self.wfile.write(data)

    def allowed(self) -> bool:
        """Only the demo's own pages (and tools like curl, which send no Origin) may use this server. Without
        this, any website open in the same browser could press the demo's buttons."""
        origin = self.headers.get("Origin")
        if f"http://{self.headers.get('Host')}" in ORIGINS and (
            origin is None or origin in ORIGINS
        ):
            return True
        self.send(403, {"error": "requests must come from the demo page"})
        return False

    def body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError as e:
            raise BadRequest("body must be JSON") from e
        if not isinstance(body, dict):
            raise BadRequest("body must be a JSON object")
        return body

    def fail(self, e: Exception) -> None:
        """Errors go to the page, in plain words, instead of failing silently."""
        if isinstance(e, BadRequest):
            return self.send(400, {"error": str(e)})
        if isinstance(e, grpc.RpcError):
            message = f"LittleHorse said: {e.details()}"
        else:
            message = f"{type(e).__name__}: {e}"
        traceback.print_exc(file=sys.stderr)
        self.send(500, {"error": message})

    # ---- routes ----------------------------------------------------------------------
    def do_GET(self) -> None:
        if not self.allowed():
            return
        path = self.path.split("?")[0]
        try:
            if path in PAGES:
                return self.send(
                    200,
                    (config.STATIC / PAGES[path]).read_bytes(),
                    "text/html; charset=utf-8",
                )
            if path.startswith("/app/"):
                file = config.STATIC / path.removeprefix("/app/")
                if file.is_file() and file.parent == config.STATIC:
                    return self.send(
                        200,
                        file.read_bytes(),
                        mimetypes.guess_type(file.name)[0] or "text/plain",
                    )
                return self.send(404, {"error": "not found"})
            if path == "/api/state":
                return self.send(200, DEMO.state())
            if path == "/api/how":
                return self.send(200, how.page())
            if path == "/api/flags":
                return self.send(200, {"fail_deposit": DEMO.fail_deposit})
        except Exception as e:
            return self.fail(e)
        self.proxy()  # including other /api/ paths: the dashboard has some of its own

    def do_POST(self) -> None:
        if not self.allowed():
            return
        path = self.path.split("?")[0]
        if not path.startswith("/api/"):
            return self.proxy()
        try:
            if path == "/api/sys/notify-account-executive":
                return self.send(200, DEMO.notify(self.body()["order"]))
            if path.startswith("/api/sys/"):
                return self.send(
                    200,
                    DEMO.systems.call(
                        path.removeprefix("/api/sys/"), self.body()["order"]
                    ),
                )
            if path == "/api/chat":
                text = str(self.body().get("text", "")).strip()
                if text:
                    DEMO.send_chat(text)
                return self.send(200, {"msg": ""})
            if path == "/api/webhook/deal-closed":
                return self.deal_closed()
            if path.startswith("/api/act/"):
                return self.send(200, {"msg": act(path.removeprefix("/api/act/"))})
            self.send(404, {"error": "not found"})
        except Exception as e:
            self.fail(e)

    def do_PUT(self) -> None:
        if self.allowed():
            self.proxy()

    do_DELETE = do_PATCH = do_PUT

    def deal_closed(self) -> None:
        """What a CRM would send when a deal closes. The order number is the process ID."""
        body = self.body()
        order = body.get("order_id", DEMO.order)
        if not isinstance(order, str) or not re.fullmatch(r"SO-[0-9]+", order):
            raise BadRequest("order_id must match SO-<digits>")
        if engine.start_order(order, engine.order_inputs(order)):
            return self.send(201, {"order": order, "result": "process started"})
        self.send(
            409, {"order": order, "result": "already received, nothing new started"}
        )

    def proxy(self) -> None:
        """Pass everything else to the LittleHorse dashboard. Serving it from this page's own address lets
        the page pan and zoom the diagram to the active step."""
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        # Keep the browser's Host header: the dashboard's server actions refuse calls whose Origin and Host differ.
        headers = {
            k: v for k, v in self.headers.items() if k.lower() != "accept-encoding"
        }
        conn = http.client.HTTPConnection(*config.DASHBOARD, timeout=30)
        try:
            conn.request(self.command, self.path, body=body, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
        except (OSError, http.client.HTTPException):
            return self.send(
                502,
                "The LittleHorse dashboard on localhost:8080 is not answering.",
                "text/plain",
            )
        finally:
            conn.close()
        self.send_response(resp.status)
        for k, v in resp.getheaders():
            if k.lower() not in (
                "transfer-encoding",
                "connection",
                "content-length",
                "content-encoding",
            ):
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        with contextlib.suppress(ConnectionError):
            self.wfile.write(data)

    def log_message(self, format: str, *args: Any) -> None:  # quiet
        pass


def serve() -> None:
    global DEMO
    target_problem = engine.check_local_server_target()
    if target_problem:
        sys.exit(target_problem)
    problem = engine.check_server()
    if problem:
        sys.exit(problem)
    engine.register_definitions(steps.STEPS)
    version = engine.register_process()
    DEMO = Demo()
    server = ThreadingHTTPServer(
        ("localhost", config.PORT), Handler
    )  # bind first: the workers call it
    DEMO.start_workers()
    threading.Thread(target=DEMO.supervise, daemon=True).start()
    print(
        f"Cascade demo running at http://localhost:{config.PORT}  (process version {version}, next order {DEMO.order})",
        flush=True,
    )
    print(f"The 'before' page:      http://localhost:{config.PORT}/before", flush=True)
    print(f"How it's built:         http://localhost:{config.PORT}/how", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        DEMO.stop_workers()
