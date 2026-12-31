import json
import re
import shutil
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from app import create_app
from bootstrap import SetupWindow


class SetupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name)
        self.root = self.config / "storage"
        self.root.mkdir()
        (self.root / "Existing").mkdir()
        self.restart()
        self.credentials = dict(user="owner", password="a private passphrase")

    def restart(self):
        self.logs = []
        self.now = 0
        def window(path):
            self.window = SetupWindow(path, self.logs.append, lambda: self.now)
            if self.window.timer:
                self.addCleanup(self.window.timer.cancel)
            return self.window
        with patch("app.SetupWindow", window):
            app = create_app(self.config, self.root)
        app.config.update(TESTING=True, SERVER_NAME="localhost", PREFERRED_URL_SCHEME="https")
        self.client = app.test_client()
        self.page = self.client.get("/")

    def submit(self, **values):
        with self.client.session_transaction() as session:
            values["csrf"] = session["csrf"]
        return self.client.post("/", data=values, follow_redirects=True)

    def unlock(self):
        code = self.window.code.lower().replace("-", "")
        page = self.submit(code=code).data
        self.assertIn(b"Server name", page)
        self.assertNotIn(b"Backup folder", page)

    def login(self):
        self.unlock()
        result = self.submit(**self.credentials, confirm=self.credentials["password"], name="Home")
        self.assertIn(b"Set up storage", result.data)

    def post(self, url, **values):
        with self.client.session_transaction() as session:
            values["csrf"] = session["csrf"]
        return self.client.post(url, data=values, follow_redirects=True)

    def test_browser_headers(self):
        for response in (self.page, self.client.get("/api/v1/status"), self.client.get("/missing")):
            headers = response.headers
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(headers["X-Frame-Options"], "DENY")
            self.assertIn("object-src 'none'", headers["Content-Security-Policy"])
            self.assertIn("camera=()", headers["Permissions-Policy"])

    def test_restore_mobile_files(self):
        self.login()
        folder = self.root / "Mobile Files"
        folder.mkdir()
        sample = folder / "sample.bin"
        sample.write_bytes(bytes(range(256)))
        self.post("/storage", action="save", label="Mobile Files", path=folder.name,
                  destination_id="")
        saved = json.loads((self.config / "settings.json").read_text())
        key = saved["destinations"][0]["id"]
        self.post("/devices", action="generate", name="Fixture", allowed=key)
        with patch("devices.qr_image", side_effect=lambda text: text), \
             patch("devices.ssl.PEM_cert_to_DER_cert", return_value=b"test"):
            (self.config / "cert.pem").write_text("demo")
            code = json.loads(self.client.get("/devices/qr").data)["code"]
        phone = self.client.post("/api/v1/pair", json={"code": code}).json
        with tempfile.TemporaryDirectory() as tmp:
            config = shutil.copytree(self.config, Path(tmp) / "config",
                                     ignore=shutil.ignore_patterns("storage"))
            storage = shutil.copytree(self.root, Path(tmp) / "storage")
            server = create_app(config, storage)
            server.config.update(TESTING=True, PREFERRED_URL_SCHEME="https")
            restored = server.test_client()
            self.assertEqual(restored.get("/devices").status_code, 403)
            self.assertEqual(restored.post("/api/v1/pair", json={"code": code}).status_code, 403)
            reply = restored.get("/api/v1/destinations", headers={
                "Authorization": "Bearer " + phone["token"]})
            self.assertEqual(reply.status_code, 200)
            self.assertEqual(reply.json["destinations"], [{"id": key, "label": "Mobile Files"}])
            self.assertEqual((storage / folder.name / sample.name).read_bytes(), sample.read_bytes())

    def test_access(self):
        for url in ["/storage", "/folders"]:
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.submit(code="wrong").status_code, 400)
        self.unlock()
        self.assertEqual(self.submit(**self.credentials, name="Home", confirm="wrong").status_code, 400)
        self.assertFalse((self.config / "settings.json").exists())

    def test_folder_browser(self):
        self.login()
        self.assertEqual(self.client.post("/folders").status_code, 400)
        for path, new in [("..", "bad"), ("/", "bad"), ("missing", "bad"), ("", "Existing"),
                          ("Existing", ".."), ("", "a/b"), ("", "")]:
            self.assertEqual(self.post("/folders", path=path, new=new).status_code, 400)
        self.assertEqual(self.post("/folders", path="Existing", new="Family trips").status_code, 201)
        self.assertEqual(self.client.get("/folders?path=Existing").json["children"], ["Family trips"])

    def test_settings(self):
        self.login()
        self.assertEqual(self.post("/storage", action="save", label="X", path="../", destination_id="").status_code, 400)
        self.assertEqual(self.post("/storage", action="save", label=["X","x"], path=[".","."], destination_id=["",""]).status_code, 400)
        result = self.post("/storage", action="save", label=["Photos","Videos"], path=["Existing"]*2, destination_id=["",""])
        self.assertEqual(result.history[0].status_code, 303)
        self.assertEqual(result.request.path, "/")
        self.assertIn(b"Storage settings saved.", result.data)
        self.assertIn(b"Manage destinations", result.data)
        self.assertNotIn(b"Storage settings saved.", self.client.get("/").data)
        self.assertIn(b"Sign in", self.submit(action="logout").data)
        self.restart()
        self.assertIn(b"Videos", self.submit(**self.credentials).data)
        self.post("/storage", action="save")
        self.assertNotIn(b"Videos", self.client.get("/").data)
        self.assertTrue((self.root / "Existing").is_dir())

    def test_failed_save_stays_on_storage(self):
        self.login()
        result = self.post("/storage", action="save", label="Camera", path="missing", destination_id="")
        self.assertEqual(result.status_code, 400)
        self.assertEqual(result.request.path, "/storage")
        self.assertIn(b'value="Camera"', result.data)
        self.assertNotIn(b"Storage settings saved.", result.data)

    def test_destination_identity(self):
        self.login()
        settings = self.config / "settings.json"

        def ids():
            return [row["id"] for row in json.loads(settings.read_text())["destinations"]]

        def update(labels, paths, keys):
            return self.post("/storage", action="save", label=labels, path=paths, destination_id=keys)

        update(["Photos", "Videos"], [".", "."], ["", ""])
        a, b = ids()
        self.assertNotEqual(a, b)
        self.assertIn(a.encode(), self.client.get("/storage").data)
        update(["Movies", "Camera"], ["Existing", "."], [b, a])
        self.assertEqual(ids(), [b, a])
        for keys in [[a, a], [b, "forged"]]:
            self.assertEqual(update(["X", "Y"], [".", "."], keys).status_code, 400)
        self.assertEqual(ids(), [b, a])
        update(["Camera"], ["."], [a])
        update(["Camera", "Movies"], [".", "Existing"], [a, ""])
        self.assertEqual(ids()[0], a)
        self.assertNotEqual(ids()[1], b)
        before = ids()
        self.restart()
        self.assertEqual(ids(), before)

    def test_legacy_settings(self):
        settings = self.config / "settings.json"
        for old in [{"folder": "Existing"}, {"destinations": [{"label":"Photos","path":"Existing"}]}]:
            settings.write_text(json.dumps(old))
            self.restart()
            migrated = json.loads(settings.read_text())["destinations"][0]
            self.assertTrue(migrated["id"])
            self.assertEqual(migrated["path"], "Existing")
            self.restart()
            self.assertEqual(json.loads(settings.read_text())["destinations"][0], migrated)

    def test_devices(self):
        self.assertEqual(self.client.get("/devices").status_code, 403)
        self.assertEqual(self.client.get("/devices/qr").status_code, 403)
        self.login()
        self.post("/storage", action="save", label=["Photos", "Music"],
                  path=["Existing", "."], destination_id=["", ""])
        a, b = [r["id"] for r in json.loads((self.config/"settings.json").read_text())["destinations"]]
        page = self.client.get("/devices").data
        selected = re.findall(rb'<input\b[^>]*\schecked\b[^>]*>', page)
        self.assertEqual(len(selected), 2)
        for key in (a, b):
            self.assertTrue(any(f'name="allowed" value="{key}"'.encode() in tag for tag in selected))
        self.assertEqual(page.count(b'name="subfolders"'), 2)
        self.assertIn(b"PNG", self.client.get("/devices/qr?test=1").data[:8])
        self.assertEqual(self.post("/devices", action="generate", name="Test", allowed="bad").status_code, 400)

        def invite(name, allowed):
            self.post("/devices", action="generate", name=name, allowed=allowed)
            with patch("devices.qr_image", side_effect=lambda text: text), \
                 patch("devices.ssl.PEM_cert_to_DER_cert", return_value=b"test"):
                (self.config/"cert.pem").write_text("demo")
                return json.loads(self.client.get("/devices/qr").data)["code"]

        def pair(code):
            return self.client.post("/api/v1/pair", json={"code":code})

        def allowed(phone):
            return self.client.get("/api/v1/destinations",
                                   headers={"Authorization":"Bearer " + phone["token"]})

        old = invite("First", [a])
        current = invite("First", [a])
        self.assertNotEqual(old, current)
        self.assertEqual(pair(old).status_code, 403)
        one = pair(current).json
        self.assertEqual(pair(current).status_code, 403)
        two = pair(invite("Second", [a,b])).json
        self.assertNotEqual(one["token"], two["token"])
        self.assertNotIn(one["token"], (self.config/"devices.json").read_text())
        self.assertEqual(allowed(one).json["destinations"], [{"id":a,"label":"Photos"}])
        self.assertEqual(len(allowed(two).json["destinations"]), 2)
        self.post("/devices", action="edit", device=one["device_id"], name="First", allowed=b)
        self.assertEqual(allowed(one).json["destinations"][0]["id"], b)
        self.post("/devices", action="revoke", device=one["device_id"])
        self.assertEqual(allowed(one).status_code, 401)
        cancelled = invite("Third", [a])
        self.post("/devices", action="cancel")
        self.assertEqual(pair(cancelled).status_code, 403)
        expired = invite("Fourth", [a])
        with patch("devices.time.monotonic", return_value=float("inf")):
            self.assertEqual(pair(expired).status_code, 403)
        self.restart()
        self.assertEqual(allowed(two).status_code, 200)

    def test_setup_rotation(self):
        self.assertFalse((self.config / "setup-code").exists())
        first = self.window.code
        self.assertIn(first, self.logs[0])
        self.assertRegex(first, r"^[A-Z2-9]{4}(-[A-Z2-9]{4}){2}$")
        self.now = 120
        self.assertEqual(self.submit(code=first).status_code, 400)
        self.window.timer.cancel()
        self.window.rotate()
        self.addCleanup(self.window.timer.cancel)
        self.assertNotEqual(first, self.window.code)
        self.assertEqual(self.submit(code=first).status_code, 400)
        second = self.window.code
        self.unlock()
        self.assertIsNone(self.window.claim(second))
        self.now = 241
        response = self.submit(name="Home", **self.credentials, confirm=self.credentials["password"])
        self.assertEqual(response.status_code, 400)
        self.assertFalse((self.config / "settings.json").exists())

    def test_setup_stops(self):
        code = self.window.code
        self.login()
        self.window.rotate()
        self.assertEqual(len(self.logs), 1)
        self.assertNotIn(code, (self.config / "settings.json").read_text())
        self.restart()
        self.assertEqual(self.logs, [])

    def test_setup_qr_link(self):
        self.assertEqual(self.client.get("/setup/qr.png").status_code, 410)
        link = "/setup/qr/" + self.window.link
        self.assertIn(link, self.logs[0])
        self.assertNotIn("██", self.logs[0])
        self.assertEqual(self.client.get(link+"bad").status_code, 410)
        page = self.client.get(link)
        self.assertIn(b"/setup/qr.png", page.data)
        self.assertNotIn(self.window.code.encode(), page.data)
        self.assertEqual(self.client.get("/setup/qr.png").mimetype, "image/png")
        self.now = 121
        self.window.timer.cancel()
        self.window.rotate()
        self.addCleanup(self.window.timer.cancel)
        self.assertEqual(self.client.get(link).status_code, 410)
        self.assertEqual(self.client.get("/setup/qr").status_code, 200)
        self.now = 240
        self.assertEqual(self.client.get("/setup/qr.png").status_code, 410)
        self.assertEqual(self.client.get("/setup/qr/"+self.window.link).status_code, 200)
        self.unlock()
        self.assertEqual(self.client.get("/setup/qr.png").status_code, 410)

    def test_guided_setup(self):
        self.login()
        folder = self.root / "Mobile Files"
        folder.mkdir()
        self.assertIn(b"Choose NAS folders", self.client.get("/storage?guide=1").data)
        self.assertIn(b"at least one", self.post("/storage", action="save", guide="1").data)
        status = self.client.get("/folders", query_string={"path": folder.name}).json["access"]
        self.assertTrue(status["writable"] and status["readable"])
        self.assertTrue(self.post("/storage/check", path=folder.name).json["verified"])
        self.assertEqual(list(folder.iterdir()), [])
        result = self.post("/storage", action="save", guide="1", label=[folder.name, "Other"],
                           path=[folder.name, "Existing"], destination_id=["", ""])
        self.assertIn(b"Pair your phone", result.data)
        self.assertNotRegex(result.data, rb'name="allowed"[^>]*checked')
        saved = json.loads((self.config / "settings.json").read_text())
        key = saved["destinations"][0]["id"]
        self.post("/devices", action="generate", name="Fixture", allowed=key)
        with patch("devices.qr_image", side_effect=lambda text: text), \
             patch("devices.ssl.PEM_cert_to_DER_cert", return_value=b"test"):
            (self.config / "cert.pem").write_text("demo")
            code = json.loads(self.client.get("/devices/qr").data)["code"]
        phone = self.client.post("/api/v1/pair", json={"code": code}).json

        url = "/api/v1/destinations?access=1"
        headers = {"Authorization": "Bearer " + phone["token"]}
        data = self.client.get(url, headers=headers).json
        self.assertEqual(data["destinations"], [dict(id=key, label=folder.name,
                         access=dict(readable=True, writable=True, subfolders=False))])
        folder.rename(self.root / "Moved")
        info = self.client.get(url, headers=headers).json["destinations"][0]["access"]
        self.assertFalse(info["readable"] or info["writable"])
        self.assertFalse(folder.exists())

    def test_guided_probe_denied(self):
        self.assertEqual(self.post("/storage/check", path="").status_code, 403)
        self.login()
        folder = self.root / "Mobile Files"
        folder.mkdir()
        self.assertEqual(self.client.post("/storage/check", data={"path": folder.name}).status_code, 400)
        self.assertEqual(self.post("/storage/check", path="../").status_code, 400)
        with patch("browse.os.link", side_effect=OSError):
            self.assertFalse(self.post("/storage/check", path=folder.name).json["verified"])
        self.assertEqual(list(folder.iterdir()), [])
