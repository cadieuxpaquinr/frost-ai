import os, tempfile, unittest, json
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from inv.web import handler, listeners, ThreadingHTTPServer
from inv.nodes.store import db, commit


class Web(unittest.TestCase):
    def test_listeners(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(listeners(), {22330: False, 22331: True})
            os.environ.update(FROST_WEB_PORT="5432", FROST_DEV_WEB_PORT="5432")
            with self.assertRaises(ValueError):
                listeners()
            os.environ["FROST_WEB_ENABLED"] = "0"
            self.assertEqual(listeners(), {5432: True})
            os.environ["FROST_DEV_WEB_ENABLED"] = "false"
            self.assertEqual(listeners(), {})

    def test_inventory_boundary(self):
        with tempfile.TemporaryDirectory() as t:
            con = db(Path(t))
            commit(
                con,
                "s",
                True,
                dict(
                    session="s",
                    inventory=[
                        dict(id="a", state="unknown_present", category="apple"),
                        dict(
                            id="b", state="present", sku_meta=["Farm", "Cream", "1 L"]
                        ),
                        dict(id="c", state="pending_addition"),
                    ],
                ),
            )
            con.execute("insert into names values('a','Fruit')")
            con.commit()
            con.close()
            for dev in [True, False]:
                with ThreadingHTTPServer(
                    ("127.0.0.1", 0), handler(Path(t), dev, require_login=False)
                ) as server:
                    Thread(target=server.serve_forever, daemon=True).start()
                    try:

                        def request(path, payload=None, origin=True):
                            client = HTTPConnection(*server.server_address)
                            headers = {"Content-Type": "application/json"}
                            if origin:
                                headers["Origin"] = "http://127.0.0.1:" + str(
                                    server.server_port
                                )
                            client.request(
                                "POST" if payload else "GET",
                                path,
                                json.dumps(payload) if payload else None,
                                headers,
                            )
                            r = client.getresponse()
                            data = r.read()
                            client.close()
                            return r.status, data

                        self.assertEqual(request("/inventory.sqlite")[0], 404)
                        status, data = request("/api/inventory")
                        removal = dict(session="s", id="b")
                        if dev:
                            self.assertEqual(status, 404)
                            self.assertEqual(request("/api/remove", removal)[0], 404)
                            continue
                        self.assertEqual(
                            [x["name"] for x in json.loads(data)["items"]],
                            ["Fruit", "Cream"],
                        )
                        self.assertEqual(request("/api/remove", removal, False)[0], 403)
                        self.assertEqual(request("/api/remove", removal)[0], 200)
                        self.assertEqual(request("/api/remove", removal)[0], 409)
                        self.assertEqual(
                            len(json.loads(request("/api/inventory")[1])["items"]), 1
                        )
                    finally:
                        server.shutdown()


class PhotosAndNames(unittest.TestCase):
    def test_search_and_scope(self):
        from inv.web import inventory, picture
        from inv.products import search
        from inv.nodes.store import identify

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            con = db(root)
            self.addCleanup(con.close)
            commit(
                con,
                "s",
                True,
                dict(
                    session="s",
                    inventory=[
                        dict(id="u", state="unknown_present", category="bag"),
                        dict(
                            id="a",
                            state="present",
                            sku="0123456789012",
                            sku_meta=["B", "Rosée", "1 L"],
                            photo=dict(session="s", file="a.jpg"),
                        ),
                    ],
                ),
            )
            photo = root / "evidence" / "s" / "a.jpg"
            photo.parent.mkdir(parents=True)
            photo.write_bytes(b"jpeg")
            self.assertEqual(picture(root, con, "/api/photo/s/a/item"), b"jpeg")
            with self.assertRaises(ValueError):
                picture(root, con, "/api/photo/old/a/item")
            self.assertEqual(inventory(con)["items"][0]["id"], "a")
            with patch("inv.products.Path.is_file", return_value=False):
                result = search(con, root, "name", "rosee")
                self.assertEqual(result, search(con, root, "code", "123456789012"))
                self.assertEqual(len(result), 1)
            identify(con, "s", "a", 0, name="Pasta")
            item = inventory(con)["items"][1]
            self.assertEqual(
                (item["name"], item["sku"], item["brand"]), ("Pasta", None, "")
            )
