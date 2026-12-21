"""Minimal FROST HTTP connectivity check, independent of inventory workers."""

import os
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
    with ThreadingHTTPServer((host, port), Handler) as server:
        print(f"FROST listening on http://{host}:{server.server_port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
