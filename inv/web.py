"""Independent Linux HTTP listeners for the inventory and development GUIs."""

import json
import os
import sqlite3
from contextlib import ExitStack, closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from inv.nodes.store import db, latest, remove_unit

WWW = Path(__file__).with_name("www")
ASSETS = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/app.css": ("app.css", "text/css"),
    "/food.svg": ("food.svg", "image/svg+xml"),
}


def inventory(con):
    data = latest(con)
    names = dict(con.execute("select id,name from names"))
    items = []
    for x in data["inventory"]:
        if x["state"] not in ("present", "unknown_present"):
            continue
        brand, name, quantity = (x.get("sku_meta") or ["", "", ""])[:3]
        items.append(
            dict(
                id=x["id"],
                name=names.get(x["id"]) or name or x.get("category") or "Unknown item",
                brand=brand or "",
                quantity=quantity or "",
            )
        )
    return dict(session=data.get("session"), items=items)


def handler(root, dev):
    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def respond(self, body, mime="application/json", status=200):
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
            )
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self):
            path = self.path.partition("?")[0]
            if dev and path == "/":
                return self.respond(
                    b'<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><title>FROST Dev</title><h1>FROST Development</h1><p>Hello, world!</p>',
                    "text/html",
                )
            if not dev:
                if path in ASSETS:
                    file, mime = ASSETS[path]
                    return self.respond((WWW / file).read_bytes(), mime)
                if path == "/api/inventory":
                    return self.query()
            self.send_error(404)

        do_HEAD = do_GET

        def do_POST(self):
            if dev or self.path != "/api/remove":
                return self.send_error(404)
            if (
                self.headers.get("Origin") != "http://" + self.headers.get("Host", "")
                or self.headers.get_content_type() != "application/json"
            ):
                return self.send_error(403)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 2048:
                    raise ValueError
                payload = json.loads(self.rfile.read(size))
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
                    if payload and not remove_unit(
                        con, payload["session"], payload["id"]
                    ):
                        return self.respond({"error": "Inventory changed"}, status=409)
                    self.respond(inventory(con))
            except sqlite3.Error:
                self.send_error(503)

    return Handler


def listeners():
    ports = {}
    for dev, prefix, default in [
        (False, "FROST_WEB", 22330),
        (True, "FROST_DEV_WEB", 22331),
    ]:
        enabled = os.getenv(prefix + "_ENABLED", "true").strip().lower()
        if enabled not in ("0", "1", "true", "false"):
            raise ValueError(f"{prefix}_ENABLED must be true, false, 1 or 0")
        if enabled in ("true", "1"):
            port = int(os.getenv(prefix + "_PORT", str(default)))
            if port in ports or not 1 <= port <= 65535:
                raise ValueError(
                    "Enabled web ports must be distinct and between 1 and 65535"
                )
            ports[port] = dev
    return ports


def main():
    host = os.getenv("FROST_WEB_HOST", "127.0.0.1")
    root = Path(os.getenv("FROST_STATE", "state")) / os.getenv(
        "FROST_STORAGE", "fridge"
    )
    with ExitStack() as stack:
        servers = []
        for port, dev in listeners().items():
            if not dev:
                root.mkdir(parents=True, exist_ok=True)
                db(root).close()
            server = stack.enter_context(
                ThreadingHTTPServer((host, port), handler(root, dev))
            )
            servers.append(server)
            print(
                f"FROST {'development' if dev else 'inventory'} http://{host}:{port}/",
                flush=True,
            )
        if servers:
            for server in servers[1:]:
                Thread(target=server.serve_forever, daemon=True).start()
                stack.callback(server.shutdown)
            servers[0].serve_forever()


if __name__ == "__main__":
    main()
