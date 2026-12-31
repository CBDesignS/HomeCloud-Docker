"""Nested paths and device permissions, isolated from production storage."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from app import create_app
from devices import digest


class Subfolders(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        config = Path(temp.name)
        storage = config / "storage"
        self.mobile = storage / "Mobile Files"
        (self.mobile / "Music" / "Album").mkdir(parents=True)
        (self.mobile / "Private").mkdir()
        settings = dict(name="Test", user="test", password_hash="disabled", destinations=[
            dict(id="mobile", label="Mobile Files", path="Mobile Files"),
            dict(id="secret", label="Private", path="Mobile Files/Private")])
        (config / "settings.json").write_text(json.dumps(settings))
        (config / "devices.json").write_text(json.dumps({
            "phone": dict(name="Pixel", allowed=["mobile"], token_hash=digest("one"))}))
        app = create_app(config, storage)
        app.config["PREFERRED_URL_SCHEME"] = "https"
        self.client = app.test_client()
        self.client.environ_base["HTTP_AUTHORIZATION"] = "Bearer one"
        with self.client.session_transaction() as session:
            session.update(admin=True, csrf="session")

    def permission(self, enabled):
        data = dict(action="edit", device="phone", allowed="mobile", csrf="session", name="Pixel")
        if enabled:
            data["subfolders"] = "mobile"
        response = self.client.post("/devices", data=data, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Allow subfolders", response.data)

    def listing(self, folder=""):
        return self.client.get("/api/v1/files", query_string=dict(destination_id="mobile", paths=1, folder=folder))

    def check(self, name):
        row = dict(name=name, size=3, modified_ms=500, sha256=hashlib.sha256(b"new").hexdigest())
        return self.client.post("/api/v1/files/check", json=dict(rule_id="sample", through_ms=1000,
                                destination_id="mobile", files=[row], integrity="sha256", paths=True))

    def put(self, name, batch):
        return self.client.put("/api/v1/files/upload", query_string=dict(name=name, batch_id=batch),
                               data=b"new", content_type="application/octet-stream")

    def test_grant_and_revoke_mid_batch(self):
        name = "Music/New/one.bin"
        self.assertEqual(self.listing().json["folders"], [])
        self.assertEqual(self.listing("Music").status_code, 403)
        self.assertEqual(self.check(name).status_code, 403)
        self.permission(True)
        self.assertEqual(self.listing().json["folders"], ["Music"])
        batch = self.check(name).json["batch_id"]
        self.assertFalse((self.mobile / "Music/New").exists())
        self.permission(False)
        self.assertEqual(self.put(name, batch).status_code, 403)
        self.assertFalse((self.mobile / "Music/New").exists())

    def test_boundaries(self):
        self.permission(True)
        for path in ("../x", "/abs", ".hidden", "a//b", "a/..", "a/.", "x:" , "a/" * 16 + "b"):
            self.assertEqual(self.listing(path).status_code, 400, path)
            self.assertEqual(self.check(path + "/file").status_code, 400, path)
        self.assertEqual(self.listing("Private").status_code, 403)
        self.assertEqual(self.check("Private/secret.txt").status_code, 403)

    def test_conflict_within_album(self):
        self.permission(True)
        name = "Music/Album/01.mp3"
        original = self.mobile / name
        original.write_bytes(b"old")
        response = self.check(name).json
        self.assertEqual(response["conflicts"], [name])
        self.assertEqual(self.put(name, response["batch_id"]).status_code, 201)
        self.assertEqual(original.read_bytes(), b"old")
        self.assertEqual(next(original.parent.glob("01 (HomeCloud *).mp3")).read_bytes(), b"new")

    def test_redirected_parent(self):
        self.permission(True)
        name = "Music/Redirect/file"
        batch = self.check(name).json["batch_id"]
        try:
            (self.mobile / "Music/Redirect").symlink_to(self.mobile / "Private", target_is_directory=True)
        except OSError:
            if not hasattr(Path, "is_junction"):
                self.skipTest("Symlinks unavailable on this host")
            import _winapi
            _winapi.CreateJunction(str(self.mobile / "Private"), str(self.mobile / "Music/Redirect"))
        self.assertIn(self.put(name, batch).status_code, [403, 409])
        self.assertFalse((self.mobile / "Private/file").exists())

    def picker(self, folder="", offset=0):
        return self.client.get("/api/v1/folders", query_string=dict(
            destination_id="mobile", folder=folder, offset=offset))

    def create(self, parent, name):
        return self.client.post("/api/v1/folders", json=dict(destination_id="mobile", folder=parent, name=name))

    def test_picker_permissions(self):
        self.assertFalse(self.picker().json["allowed"])
        self.assertEqual(self.create("", "Screenshots").status_code, 403)
        self.assertEqual(self.picker("Music").status_code, 403)
        self.permission(True)
        self.assertEqual(self.picker().json["children"], ["Music"])
        self.assertEqual(self.create("Private", "Hidden").status_code, 403)
        self.assertEqual(self.picker("Private").status_code, 403)
        self.assertEqual(self.client.get("/api/v1/folders?destination_id=secret").status_code, 403)
        self.assertEqual(self.create("Music", "Screenshots").status_code, 201)
        self.assertTrue((self.mobile / "Music/Screenshots").is_dir())
        self.permission(False)
        self.assertEqual(self.create("Music/Screenshots", "New").status_code, 403)
        self.assertFalse((self.mobile / "Music/Screenshots/New").exists())

    def test_picker_boundaries_and_collisions(self):
        self.permission(True)
        for bad in ["../escape", "X/Y", ".secret", "", "x:", "?", "a.", "a" * 256, None]:
            self.assertEqual(self.create("Music", bad).status_code, 400, bad)
        for parent in ["../Music", "/Music", "Music/../Private", "Music//Album", ".hidden"]:
            self.assertEqual(self.create(parent, "x").status_code, 400, parent)
        self.assertEqual(self.create("Missing", "New").status_code, 409)
        self.assertFalse((self.mobile / "Missing").exists())
        original = self.mobile / "Music/Screenshots"
        original.write_bytes(b"do not replace")
        self.assertEqual(self.create("Music", "Screenshots").status_code, 409)
        self.assertEqual(original.read_bytes(), b"do not replace")
        self.assertEqual(self.picker("Music").json["children"], ["Album"])

    def test_picker_pagination(self):
        self.permission(True)
        for i in range(101):
            (self.mobile / "Music" / f"Folder {i:03}").mkdir()
        page = self.picker("Music").json
        self.assertEqual(page["total"], 102)
        self.assertEqual(len(page["children"]), 100)
        self.assertEqual(self.picker("Music", 100).json["children"], ["Folder 099", "Folder 100"])

    def test_picker_redirection(self):
        self.permission(True)
        source = self.mobile / "Music/Shortcut"
        target = self.mobile / "Private"
        try:
            source.symlink_to(target, target_is_directory=True)
        except OSError:
            import _winapi
            _winapi.CreateJunction(str(target), str(source))
        self.assertNotIn("Shortcut", self.picker("Music").json["children"])
        self.assertNotEqual(self.create("Music/Shortcut", "New").status_code, 201)
        self.assertFalse((target / "New").exists())

    def media(self, route, **fields):
        return self.client.get("/api/v1/files/" + route, query_string=dict(destination_id="mobile", **fields))

    def test_media_index_visibility(self):
        from unittest.mock import patch
        (self.mobile / "Private/secret.jpg").write_bytes(b"private")
        (self.mobile / "Music/.hidden").mkdir()
        (self.mobile / "Music/.hidden/file").write_bytes(b"x")
        (self.mobile / "Music/Album/file.jpg").write_bytes(b"data")
        (self.mobile / "root.txt").write_bytes(b"root")
        def rows():
            response = self.media("index")
            self.assertEqual(response.status_code, 200)
            return [json.loads(line) for line in response.data.splitlines()]
        self.assertEqual(rows()[-1], dict(total=1, folders=0))
        self.assertEqual(self.media("index", folder="Music").status_code, 403)
        self.permission(True)
        with patch("browse.Image.open", side_effect=AssertionError("Index decoded an image")):
            listing = rows()
        self.assertEqual(listing[-1], dict(total=2, folders=2))
        self.assertEqual({row["name"] for row in listing[:-1]}, {"file.jpg", "root.txt"})
        self.assertEqual(self.media("index", folder="Private").status_code, 403)
        self.assertEqual(self.media("index", folder="../").status_code, 400)

    def test_media_details_and_thumbnail_permissions(self):
        from PIL import Image
        from unittest.mock import patch
        self.permission(True)
        path = self.mobile / "Music/portrait.jpg"
        exif = Image.Exif()
        exif[274] = 6
        exif[271] = "Demo"
        exif[42033] = "private serial"
        Image.new("RGB", (480, 640), "red").save(path, exif=exif)
        original = path.read_bytes()
        row = self.listing("Music").json["files"][0]
        args = dict(folder="Music", name=path.name, version=row["version"])
        details = self.media("details", **args)
        self.assertEqual(details.json, dict(width=640, height=480, format="JPEG", make="Demo"))
        first = self.media("preview", **args)
        self.assertEqual(first.status_code, 200)
        with patch("browse.Image.open", side_effect=AssertionError("Cache miss")):
            self.assertEqual(self.media("preview", **args).data, first.data)
        self.assertEqual(path.read_bytes(), original)
        self.permission(False)
        for route in ("details", "preview"):
            self.assertEqual(self.media(route, **args).status_code, 403)
        self.permission(True)
        Image.new("RGB", (320, 100), "blue").save(path)
        for route in ("details", "preview"):
            self.assertEqual(self.media(route, **args).status_code, 409)
        args["version"] = self.listing("Music").json["files"][0]["version"]
        self.assertNotEqual(self.media("preview", **args).data, first.data)

    def test_media_large_directory(self):
        self.permission(True)
        for i in range(4100):
            (self.mobile / "Music" / f"IMG-{i:05}.jpg").touch()
        response = self.media("index", folder="Music")
        lines = response.data.splitlines()
        self.assertEqual(len(lines), 4101)
        self.assertEqual(json.loads(lines[-1]), dict(total=4100, folders=1))
        self.assertEqual(len({json.loads(line)["name"] for line in lines[:-1]}), 4100)
