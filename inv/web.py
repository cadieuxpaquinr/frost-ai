"""Minimal FROST HTTP connectivity check, independent of inventory workers."""

import os
import ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = b"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FROST</title>
<style>
body { margin:0; min-height:100svh; display:grid; place-items:center;
       font:1rem system-ui,sans-serif; color:#ecfaff; background:#092336 }
main { padding:1.5rem }
strong { letter-spacing:.24em; color:#77e0fc }
h1 { font-size:clamp(2.25rem,9vw,5rem); margin:.3em 0 }
p { color:#bdd6e3 }
</style>
</head>
<body><main><strong>FROST</strong><h1>Hello, world!</h1>
<p>Your device reached the FROST server.</p></main></body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(10)
        super().setup()

    def do_HEAD(self):
        if self.path.partition("?")[0] != "/":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(PAGE)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(PAGE)

    do_GET = do_HEAD


def main():
    host = os.getenv("FROST_WEB_HOST", "127.0.0.1")
    port = int(os.getenv("FROST_WEB_PORT", "8765"))
    cert = os.getenv("FROST_WEB_CERT")
    key = os.getenv("FROST_WEB_KEY")
    if bool(cert) != bool(key):
        raise ValueError("Set both FROST_WEB_CERT and FROST_WEB_KEY for HTTPS")
    scheme = "https" if cert else "http"
    with ThreadingHTTPServer((host, port), Handler) as server:
        if cert:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
            # Defer negotiation to request threads so idle clients cannot block accept.
            server.socket = context.wrap_socket(
                server.socket, server_side=True, do_handshake_on_connect=False
            )
        print(f"FROST listening on {scheme}://{host}:{server.server_port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
