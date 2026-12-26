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
        self.assertIn(b"Browse", self.submit(code=code).data)

    def test_folder_browser(self):
        self.assertEqual(self.client.get("/folders").status_code, 403)
        self.unlock()
        (self.root / "Existing/Trips & family").mkdir()
        (self.root / "Existing/photo.jpg").touch()
        self.assertEqual(self.client.get("/folders").json["children"], ["Existing"])
        self.assertEqual(self.client.get("/folders?path=Existing").json["children"], ["Trips & family"])
        for path in ["..", "/etc", "Existing/../", "missing", "Existing/photo.jpg"]:
            self.assertEqual(self.client.get("/folders", query_string={"path": path}).status_code, 400)

    def test_setup_and_restart(self):
        self.assertNotIn(b"Existing", self.page.data)
        self.assertEqual(self.submit(code="wrong").status_code, 400)
        self.unlock()
        result = self.submit(**self.credentials, confirm=self.credentials["password"],
                             name="My server", folder="Existing", new="Phone photos")
        self.assertIn(b"Setup complete", result.data)
        self.assertEqual(self.client.get("/folders").status_code, 403)
        self.assertTrue((self.root / "Existing/Phone photos").is_dir())
        self.assertFalse((self.config / "setup-code").exists())
        self.assertNotIn(self.credentials["password"], (self.config / "settings.json").read_text())
        self.assertIn(b"Sign in", self.submit(action="logout").data)
        self.restart()
        self.assertIn(b"Sign in", self.page.data)
        self.assertEqual(self.submit(user="owner", password="incorrect").status_code, 400)
        self.assertIn(b"Existing/Phone photos", self.submit(**self.credentials).data)

    def test_rejects_invalid_input(self):
        self.assertEqual(self.client.post("/").status_code, 400)
        self.unlock()
        for folder, new in [("../", ""), ("/", ""), ("missing", ""), ("", "Existing"),
                            ("Existing", ".."), ("", "a/b")]:
            result = self.submit(**self.credentials, confirm=self.credentials["password"],
                                 name="Home", folder=folder, new=new)
            self.assertEqual(result.status_code, 400)
        self.assertEqual(self.submit(**self.credentials, name="Home", confirm="wrong").status_code, 400)
        self.assertFalse((self.config / "settings.json").exists())
