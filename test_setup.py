import json
import tempfile
import unittest
from pathlib import Path

from app import create_app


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
        app = create_app(self.config, self.root)
        app.config.update(TESTING=True, SERVER_NAME="localhost", PREFERRED_URL_SCHEME="https")
        self.client = app.test_client()
        self.page = self.client.get("/")

    def submit(self, **values):
        with self.client.session_transaction() as session:
            values["csrf"] = session["csrf"]
        return self.client.post("/", data=values, follow_redirects=True)

    def unlock(self):
        code = (self.config / "setup-code").read_text().strip()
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
