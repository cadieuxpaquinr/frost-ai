"""Independent Linux HTTP listeners for the inventory and development GUIs."""

import json
import zlib
import yaml
from inv import access, admin, http_policy
import secrets
import fcntl
import sqlite3
import subprocess
from contextlib import ExitStack, closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer as HTTPServer
from pathlib import Path
from threading import BoundedSemaphore, Thread

from inv.log import DEBUG, DEV, RELEASE, configure, log
from inv.master import web_options
from inv.nodes.store import db, latest, remove_unit, identify
from inv.products import search
from urllib.parse import parse_qs, urlsplit

WWW = Path(__file__).with_name("www")
ASSETS = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/app.css": ("app.css", "text/css"),
    "/food.svg": ("food.svg", "image/svg+xml"),
}


class ThreadingHTTPServer(HTTPServer):
    """Bound connection threads per listener, including idle keep-alives."""

    def __init__(self, *args, **kwargs):
        self.connections = BoundedSemaphore(48)
        self.viewers = BoundedSemaphore(16)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self.connections.acquire(False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.connections.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.connections.release()


def inventory(con):
    data = latest(con)
    names = dict(con.execute("select id,name from names"))
    scene = data.get("scene") or {}
    stamps = {}
    items = []
    for x in data["inventory"]:
        if x["state"] not in ("present", "unknown_present"):
            continue
        brand, name, quantity = (x.get("sku_meta") or ["", "", ""])[:3]
        photo = x.get("photo") or {}
        current = scene.get("session") == data.get("session") and bool(scene)
        same_camera = scene.get("camera") == x.get("camera")
        box = x.get("bbox") if current and same_camera else None
        visible = x.get("visibility") in ("visible", "partially_occluded") and x.get(
            "last_seen_session"
        ) == scene.get("session")
        if current:
            for view in x.get("views", []):
                if view.get("time") == scene["time"] and (
                    visible or not x.get("camera")
                ):
                    box = [
                        p / n
                        for p, n in zip(
                            view["box"], [scene["width"], scene["height"]] * 2
                        )
                    ]
                    visible = True
                    break
        seen = x.get("last_seen_session")
        if seen and seen not in stamps:
            row = con.execute(
                "select stamp from sessions where id=?", (seen,)
            ).fetchone()
            stamps[seen] = row[0] if row else None
        location = "visible" if visible else "unobserved"
        if (
            x.get("visibility") in ("occluded", "partially_occluded")
            or x.get("evidence", {}).get("corroboration") == "visible_strip"
        ):
            location = "occluded"
        items.append(
            dict(
                id=x["id"],
                sku=x.get("sku"),
                revision=x.get("revision", 0),
                photo=photo.get("stamp"),
                partial=photo.get("partial", False),
                scene=scene.get("stamp"),
                box=box,
                location=location,
                last_seen=stamps.get(seen),
                name=names.get(x["id"]) or name or x.get("category") or "Unknown item",
                brand=brand or "",
                quantity=quantity or "",
            )
        )
    items.sort(key=lambda item: not bool(item["sku"]))
    return dict(session=data.get("session"), items=items)


def picture(root, con, path):
    _, _, _, session, unit, kind = path.split("/")
    data = latest(con)
    if data.get("session") != session or kind not in ("item", "scene"):
        raise ValueError
    x = next(
        (
            x
            for x in data["inventory"]
            if x["id"] == unit and x["state"] in ("present", "unknown_present")
        ),
        None,
    )
    if not x:
        raise ValueError
    ref = data.get("scene") if kind == "scene" else x.get("photo")
    if not ref:
        raise ValueError
    name = "scene.jpg" if kind == "scene" else ref["file"]
    folder = (root / "evidence").resolve()
    file = (folder / ref["session"] / name).resolve()
    if not file.is_relative_to(folder) or file.suffix != ".jpg":
        raise ValueError
    return file.read_bytes()


DEV_ASSETS = {
    "/": ("dev.html", "text/html"),
    "/settings": ("settings.html", "text/html"),
    "/settings.js": ("settings.js", "text/javascript"),
    "/admin.js": ("admin.js", "text/javascript"),
    "/benchmarks": ("benchmarks.html", "text/html"),
    "/benchmarks.js": ("benchmarks.js", "text/javascript"),
    "/desktop.js": ("desktop.js", "text/javascript"),
    "/desktop.css": ("desktop.css", "text/css"),
    "/dev.js": ("dev.js", "text/javascript"),
    "/dev.css": ("dev.css", "text/css"),
}


def handler(
    root,
    dev,
    dashboard=None,
    service=None,
    control=False,
    gallery=None,
    restart=None,
    require_login=True,
):
    role = "control" if control else "dev-web" if dev else "web"
    console = admin.Control(dashboard, service, restart) if dev and dashboard else None

    hub = None
    if console:
        from inv.eventhub import EventHub

        hub = EventHub(dashboard, console)

    def products(con, mode, query):
        directory = Path(gallery or root / "index")
        mode_name = (
            service.cfg["settings"].get("precision", "auto") if service else "auto"
        )
        files = [directory / f"L-{p}.npz" for p in (mode_name, "fp16", "fp32", "int8")]
        return search(
            con, next((p for p in files if p.is_file()), files[0]), mode, query
        )

    class Handler(BaseHTTPRequestHandler):
        timeout = 10
        disable_nagle_algorithm = True
        protocol_version = "HTTP/1.1" if dev else "HTTP/1.0"

        def parse_request(self):
            if not super().parse_request():
                return False
            try:
                self.size = http_policy.content_length(self.headers, self.command)
            except ValueError:
                self.send_error(400)
                return False
            try:
                host = access.authority(self.headers["Host"], self.server.server_port)
            except ValueError:
                self.send_error(400)
                return False
            origin = self.headers.get("Origin")
            if origin is not None and origin != "http://" + self.headers["Host"]:
                self.send_error(403)
                return False
            if self.path.startswith("/api/") and self.headers.get("Sec-Fetch-Site") in (
                "cross-site",
                "same-site",
            ):
                self.send_error(403)
                return False
            self.direct_loopback = all(
                access.local(value)
                for value in (
                    host,
                    self.client_address[0],
                    self.server.server_address[0],
                )
            )
            if require_login or not self.direct_loopback:
                try:
                    expected = access.basic(access.key(role))
                except (OSError, ValueError):
                    self.send_error(503)
                    return False
                header = self.headers.get("Authorization", "")
                if not header.isascii() or not secrets.compare_digest(header, expected):
                    self.close_connection = True
                    self.send_response(401)
                    self.send_header("WWW-Authenticate", f'Basic realm="FROST {role}"')
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Connection", "close")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return False
            return True

        def end_headers(self):
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            super().end_headers()

        def log_message(self, format, *args):
            # BaseHTTPRequestHandler may include raw request lines here.
            # log_request records the response without headers or query strings.
            pass

        def log_request(self, code="-", size="-"):
            path = getattr(self, "path", "").partition("?")[0]
            if path.startswith("/api/image/"):
                path = "/api/image"
            elif path.startswith("/api/sessions/"):
                path = "/api/sessions"
            elif (
                path not in ASSETS
                and path not in DEV_ASSETS
                and path
                not in (
                    "/api/inventory",
                    "/api/status",
                    "/api/health",
                    "/api/door/open",
                    "/api/door/close",
                    "/api/videos",
                    "/api/run",
                    "/api/upload",
                    "/api/remove",
                    "/api/identify",
                )
            ):
                path = "<unknown>"
            level = DEBUG
            if isinstance(code, int) and code >= 500:
                level = RELEASE
            elif self.command == "POST" or isinstance(code, int) and code >= 400:
                level = DEV
            method = (
                self.command if self.command in ("HEAD", "GET", "POST") else "OTHER"
            )
            log(level, f"HTTP {method} {path} status={code}")

        def respond(self, body, mime="application/json", status=200):
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            if dev and self.close_connection:
                self.send_header("Connection", "close")
            self.send_header(
                "Cache-Control",
                "private, max-age=300, immutable"
                if dev and mime == "image/jpeg"
                else "no-store",
            )
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
            )
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def updates(self, source, timeline):
            from inv.dashboard import Updates

            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Accel-Buffering", "no")
            compressor = None
            if "gzip" in self.headers.get("Accept-Encoding", "").split(", "):
                compressor = zlib.compressobj(level=1, wbits=31)
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Connection", "close")
            self.end_headers()
            if self.command == "HEAD":
                return
            stream = Updates()
            revision = 0
            self.connection.settimeout(10)
            try:
                while True:
                    revision, status = hub.wait(revision, source)
                    if status is None:
                        payload = b": alive\n\n"
                    else:
                        payload = stream.encode(
                            status,
                            dashboard.image,
                            dashboard.trace_data if timeline else None,
                        )
                        if not payload:
                            continue
                    if compressor:
                        payload = compressor.compress(payload) + compressor.flush(
                            zlib.Z_SYNC_FLUSH
                        )
                    self.wfile.write(payload)
            except (ConnectionError, TimeoutError):
                return

        def do_GET(self):
            path = self.path.partition("?")[0]
            if service and not dev:
                if path == "/api/health":
                    return self.respond({"ready": service.status()["ready"]})
                if path == "/api/status":
                    return self.respond(service.status())
                if path.startswith("/api/sessions/"):
                    try:
                        return self.respond(service.lookup(path.split("/")[-1]))
                    except FileNotFoundError:
                        return self.respond({"error": "Unknown session"}, status=404)
                if control and path != "/api/inventory":
                    return self.send_error(404)
            if not dev and (path.startswith("/api/photo/") or path == "/api/products"):
                try:
                    with closing(
                        sqlite3.connect(root / "inventory.sqlite", timeout=4)
                    ) as con:
                        if path == "/api/products":
                            args = parse_qs(urlsplit(self.path).query)
                            return self.respond(
                                products(con, args["mode"][0], args["q"][0])
                            )
                        return self.respond(picture(root, con, path), "image/jpeg")
                except (KeyError, ValueError, OSError):
                    return self.respond(
                        {"error": "Unavailable"},
                        status=400 if path == "/api/products" else 404,
                    )
            assets = DEV_ASSETS if dev else ASSETS
            if path in assets:
                file, mime = assets[path]
                return self.respond((WWW / file).read_bytes(), mime)
            if not dev and path == "/api/inventory":
                return self.query()
            if dev and dashboard:
                if path == "/api/benchmarks":
                    from inv.benchmarks import history

                    return self.respond(history(dashboard.root))
                if path == "/api/server":
                    return self.respond(console.status())
                if path in ("/api/status", "/api/updates"):
                    args = parse_qs(urlsplit(self.path).query)
                    source = args.get("source", ["auto"])[0]
                    if path == "/api/updates":
                        if not self.server.viewers.acquire(False):
                            return self.respond(
                                {"error": "Too many viewers"}, status=503
                            )
                        try:
                            return self.updates(source, args.get("timeline") == ["1"])
                        finally:
                            self.server.viewers.release()
                    return self.respond(dashboard.status(source))
                if path == "/api/trace":
                    args = parse_qs(urlsplit(self.path).query)
                    try:
                        data = dashboard.trace_data(
                            args["run"][0],
                            max(0, int(args.get("offset", ["0"])[0])),
                            args.get("image", [None])[0],
                            args.get("generation", [None])[0],
                        )
                        if data is not None:
                            return self.respond(data)
                    except (ValueError, KeyError, OSError, sqlite3.Error):
                        pass
                    return self.respond({"error": "Trace unavailable"}, status=404)
                if path == "/api/videos":
                    return self.respond(list(dashboard.videos()))
                if path.startswith("/api/image/"):
                    data = dashboard.image(path.removeprefix("/api/image/"))
                    if data:
                        return self.respond(data, "image/jpeg")
            self.send_error(404)

        do_HEAD = do_GET

        def do_POST(self):
            # Validation can reject a body before consuming it.
            self.close_connection = True
            if control and service and self.path.startswith("/api/segments/"):
                from inv.segments import accept
                from inv.release import Conflict

                try:
                    if self.headers.get("Origin") or not 0 <= self.size <= 64 * 1024**2:
                        raise ValueError("Invalid body")
                    key, i = self.path.removeprefix("/api/segments/").split("/")
                    job = accept(
                        service,
                        key,
                        int(i),
                        self.headers.get("X-SHA256"),
                        self.rfile.read(self.size),
                    )
                    return self.respond({"id": job}, status=202)
                except Conflict:
                    return self.send_error(409)
                except ValueError:
                    return self.send_error(400)
            if console and self.path == "/api/admin":
                if not self.direct_loopback:
                    return self.respond(
                        {
                            "error": "Administration requires a loopback listener and local connection.",
                            "local_only": True,
                        },
                        status=403,
                    )
                if not admin.allowed(self):
                    return self.respond({"error": "Developer key required"}, status=403)
                try:
                    size = self.size
                    if (
                        self.headers.get_content_type() != "application/json"
                        or not 0 < size <= 262144
                    ):
                        raise ValueError("Expected a JSON request")
                    data = http_policy.read_object(self.rfile, size, 262144)
                    return self.respond(console.handle(data))
                except (
                    ValueError,
                    OSError,
                    TypeError,
                    AttributeError,
                    KeyError,
                    yaml.YAMLError,
                ) as exc:
                    return self.respond({"error": str(exc)}, status=400)

            if (
                service
                and not dev
                and (
                    self.path == "/api/upload"
                    or (control and self.path in ("/api/door/open", "/api/door/close"))
                )
            ):
                from inv.release import Conflict

                origin = self.headers.get("Origin")
                if (origin or not control) and origin != "http://" + self.headers.get(
                    "Host", ""
                ):
                    return self.send_error(403)
                try:
                    mime = self.headers.get_content_type()
                    if self.path == "/api/upload":
                        if mime != "application/octet-stream":
                            return self.send_error(415)
                        data = service.upload(
                            self.headers.get("X-Frost-Filename", ""),
                            self.size,
                            self.rfile,
                        )
                    else:
                        if mime != "application/json":
                            return self.send_error(415)
                        if self.size and http_policy.read_object(
                            self.rfile, self.size, 2048
                        ):
                            raise ValueError("Door requests accept an empty object")
                        data = service.door(self.path.split("/")[-1])
                    return self.respond(data, status=202)
                except Conflict as exc:
                    return self.respond({"error": str(exc)}, status=409)
                except ValueError as exc:
                    return self.respond({"error": str(exc)}, status=400)
                except (OSError, subprocess.TimeoutExpired):
                    return self.respond({"error": "Input unavailable"}, status=503)
            if control:
                return self.send_error(404)
            if dev and dashboard and self.path in ("/api/run", "/api/upload"):
                if self.headers.get("Origin") != "http://" + self.headers.get(
                    "Host", ""
                ):
                    return self.send_error(403)
                try:
                    size = self.size
                    if self.path == "/api/upload":
                        if (
                            self.headers.get_content_type()
                            != "application/octet-stream"
                        ):
                            return self.send_error(415)
                        name = dashboard.upload(
                            self.headers.get("X-Frost-Filename", ""), size, self.rfile
                        )
                        return self.respond({"video": name}, status=201)
                    if (
                        self.headers.get_content_type() != "application/json"
                        or not 0 < size <= 2048
                    ):
                        return self.send_error(400)
                    data = http_policy.read_object(self.rfile, size, 2048)
                    if (
                        not isinstance(data, dict)
                        or "video" not in data
                        or not isinstance(data["video"], (str, type(None)))
                    ):
                        return self.send_error(400)
                    with console.guard:
                        if console.restarting:
                            raise ValueError("Restart in progress.")
                        dashboard.start(data["video"])
                    return self.respond({"started": True}, status=202)
                except BlockingIOError:
                    return self.respond(
                        {"error": "An upload or run is already in progress."},
                        status=409,
                    )
                except ValueError as exc:
                    return self.respond({"error": str(exc)}, status=400)
                except (OSError, subprocess.TimeoutExpired):
                    return self.respond(
                        {
                            "error": "Video or run unavailable. Check disk space and FFmpeg."
                        },
                        status=503,
                    )
            if dev or self.path not in ("/api/remove", "/api/identify"):
                return self.send_error(404)
            if (
                self.headers.get("Origin") != "http://" + self.headers.get("Host", "")
                or self.headers.get_content_type() != "application/json"
            ):
                return self.send_error(403)
            try:
                size = self.size
                if not 0 < size <= 2048:
                    raise ValueError
                payload = http_policy.read_object(self.rfile, size, 2048)
                if type(payload.get("revision", 0)) is not int:
                    raise ValueError
                if not all(isinstance(payload[k], str) for k in ("session", "id")):
                    raise ValueError
            except (KeyError, ValueError, TypeError):
                return self.send_error(400)
            self.query(payload)

        def query(self, payload=None):
            try:
                with closing(
                    sqlite3.connect(root / "inventory.sqlite", timeout=4)
                ) as con:
                    if payload and self.path == "/api/identify":
                        rev = payload.get("revision")
                        if type(rev) is not int:
                            raise ValueError
                        mode = payload.get("mode")
                        if mode == "custom":
                            name = payload.get("name")
                            if (
                                not isinstance(name, str)
                                or not 0 < len(name.strip()) <= 120
                            ):
                                raise ValueError
                            fields = {"name": name.strip()}
                        elif mode == "catalog":
                            result = products(con, "code", payload.get("sku"))
                            if not result:
                                raise ValueError
                            fields = result[0]
                        else:
                            raise ValueError
                        if not identify(
                            con, payload["session"], payload["id"], rev, **fields
                        ):
                            return self.respond(
                                {"error": "Inventory changed"}, status=409
                            )
                    elif payload and not remove_unit(
                        con,
                        payload["session"],
                        payload["id"],
                        payload.get("revision", 0),
                    ):
                        return self.respond({"error": "Inventory changed"}, status=409)
                    data = inventory(con)
                    if service:
                        data["input"] = service.opts.input
                        data["needs_review"] = bool(latest(con).get("needs_review"))
                        data["last_session"] = service.last
                    self.respond(data)
            except ValueError:
                self.respond({"error": "Invalid identity"}, status=400)
            except sqlite3.Error:
                self.send_error(503)

    Handler.hub = hub
    return Handler


def listeners(options=None):
    if options is None:
        options = web_options()
    ports = {}
    for dev, prefix, default in [
        (False, "FROST_WEB", 22330),
        (True, "FROST_DEV_WEB", 22331),
    ]:
        enabled = options.get(prefix + "_ENABLED", "true").strip().lower()
        if enabled not in ("0", "1", "true", "false"):
            raise ValueError(f"{prefix}_ENABLED must be true, false, 1 or 0")
        if enabled in ("true", "1"):
            port = int(options.get(prefix + "_PORT", str(default)))
            if port in ports or not 1 <= port <= 65535:
                raise ValueError(
                    "Enabled web ports must be distinct and between 1 and 65535"
                )
            ports[port] = dev
    return ports


@contextmanager
def serve_release(service, options):
    o = service.opts
    host = options.get("FROST_WEB_HOST", "127.0.0.1")
    with ExitStack() as stack:
        handlers = [
            (
                o.control_host,
                o.control_port,
                handler(
                    service.root,
                    False,
                    service=service,
                    control=True,
                    require_login=access.require_local(options),
                ),
            )
        ]
        for port, dev in listeners(options).items():
            dashboard = None
            if dev:
                from inv.dashboard import Dashboard

                dashboard = Dashboard(
                    Path(options.get("FROST_DEV_STATE", "state/development")), options
                )
                flag = stack.enter_context(
                    (dashboard.root / "dashboard.lock").open("a")
                )
                fcntl.flock(flag, fcntl.LOCK_SH)
            handlers.append(
                (
                    host,
                    port,
                    handler(
                        service.root,
                        dev,
                        dashboard,
                        service,
                        require_login=access.require_local(options),
                        restart=service.request_restart,
                        gallery=service.cfg["settings"].get("gallery"),
                    ),
                )
            )
        for addr, port, request in handlers:
            if request.hub:
                stack.callback(request.hub.close)
            server = stack.enter_context(ThreadingHTTPServer((addr, port), request))
            if service.opts.input == "segments" and port == service.opts.control_port:
                import ssl

                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ctx.load_cert_chain("/tls/tls.crt", "/tls/tls.key")
                server.socket = ctx.wrap_socket(server.socket, server_side=True)
            Thread(target=server.serve_forever, daemon=True).start()
            stack.callback(server.shutdown)
        yield


def main():
    options = web_options()
    configure(options.get("FROST_LOG_LEVEL", DEV))
    host = options.get("FROST_WEB_HOST", "127.0.0.1")
    root = Path(options.get("FROST_STATE", "state")) / options.get(
        "FROST_STORAGE", "fridge"
    )
    if options.get("FROST_WEB_INVENTORY"):
        from inv.dev_run import inventory_file

        root = inventory_file(options["FROST_WEB_INVENTORY"]).parent
    with ExitStack() as stack:
        servers = []
        for port, dev in listeners(options).items():
            dashboard = None
            if dev:
                from inv.dashboard import Dashboard

                dashboard = Dashboard(
                    Path(options.get("FROST_DEV_STATE", "state/development")), options
                )
            else:
                root.mkdir(parents=True, exist_ok=True)
                db(root).close()
            server = stack.enter_context(
                ThreadingHTTPServer(
                    (host, port),
                    handler(
                        root,
                        dev,
                        dashboard,
                        gallery=options.get(
                            "FROST_WEB_GALLERY", options.get("FROST_GALLERY")
                        ),
                        require_login=access.require_local(options),
                        restart=lambda: servers[0].shutdown(),
                    ),
                )
            )
            if dashboard:
                stack.callback(server.RequestHandlerClass.hub.close)
                flag = stack.enter_context(
                    (dashboard.root / "dashboard.lock").open("a")
                )
                fcntl.flock(flag, fcntl.LOCK_SH)
            servers.append(server)
            log(
                DEV,
                f"FROST {'development' if dev else 'inventory'} http://{host}:{port}/",
            )
        if servers:
            for server in servers[1:]:
                Thread(target=server.serve_forever, daemon=True).start()
                stack.callback(server.shutdown)
            servers[0].serve_forever()
    if servers:
        admin.reexec()


if __name__ == "__main__":
    from inv.privileges import harden

    harden()
    main()
