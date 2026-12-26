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
        self.assertEqual(self.post("/storage", action="save", label="X", path="../").status_code, 400)
        self.assertEqual(self.post("/storage", action="save", label=["X","x"], path=[".","."]).status_code, 400)
        result = self.post("/storage", action="save", label=["Photos","Videos"], path=["Existing"]*2)
        self.assertIn(b"Changes saved", result.data)
        self.assertIn(b"Sign in", self.submit(action="logout").data)
        self.restart()
        self.assertIn(b"Videos", self.submit(**self.credentials).data)
        self.post("/storage", action="save")
        self.assertNotIn(b"Videos", self.client.get("/").data)
        self.assertTrue((self.root / "Existing").is_dir())
