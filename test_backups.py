import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import create_app
from devices import digest


class BackupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = Path(temp.name)
        self.media = self.config / "media"
        self.media.mkdir()
        (self.config / "settings.json").write_text(json.dumps(dict(
            name="Test", user="admin", password_hash="disabled",
            destinations=[dict(id="photos", label="Photos", path=".")])))
        self.phones = {k: dict(name=k, token_hash=digest(k), allowed=["photos"])
                       for k in ("one", "two")}
        self.save()
        self.restart()

    def save(self):
        (self.config / "devices.json").write_text(json.dumps(self.phones))

    def restart(self):
        app = create_app(self.config, self.media)
        app.config["PREFERRED_URL_SCHEME"] = "https"
        self.client = app.test_client()

    def call(self, path, phone="one", method="POST", **kwargs):
        return self.client.open("/api/v1/" + path, method=method,
                                headers={"Authorization": "Bearer " + phone}, **kwargs)

    def check(self, name="a.jpg", rule="camera", through=100):
        files = [dict(name=name, size=3)] if name else []
        return self.call("files/check", json=dict(destination_id="photos", files=files,
                                                  rule_id=rule, through_ms=through))

    def upload(self, batch):
        return self.call("files/upload", method="PUT", data=b"new",
                         content_type="application/octet-stream",
                         query_string=dict(batch_id=batch, name="a.jpg"))

    def finish(self, batch, phone="one"):
        return self.call("backup/complete", phone, json=dict(batch_id=batch))

    def verified(self, payload=b"new", name="a.jpg"):
        row = dict(name=name, size=len(payload), sha256=hashlib.sha256(payload).hexdigest())
        return self.call("files/check", json=dict(destination_id="photos", rule_id="camera",
                         through_ms=100, integrity="sha256", files=[row]))

    def test_keep_both_and_repeat(self):
        original = self.media / "a.jpg"
        for contents in (b"old", b"longer"):
            original.write_bytes(contents)
            batch = self.verified().json
            self.assertEqual(batch["conflicts"], ["a.jpg"])
            if contents == b"old":
                self.assertEqual(self.upload(batch["batch_id"]).status_code, 201)
            else:
                self.assertEqual(batch["files"]["a.jpg"], "exists")
            self.assertEqual(self.finish(batch["batch_id"]).json["integrity"], "sha256")
            self.assertEqual(original.read_bytes(), contents)
            copies = list(self.media.glob("*HomeCloud*"))
            self.assertEqual(len(copies), 1)
            self.assertEqual(copies[0].read_bytes(), b"new")
        copies[0].write_bytes(b"bad")
        self.assertEqual(self.verified().status_code, 409)
        self.assertEqual(copies[0].read_bytes(), b"bad")

    def test_integrity_does_not_confirm_changes(self):
        batch = self.verified(b"abc").json["batch_id"]
        self.assertEqual(self.upload(batch).status_code, 422)
        self.assertFalse(list(self.media.iterdir()))
        self.assertEqual(self.finish(batch).status_code, 409)
        batch = self.verified().json["batch_id"]
        target = self.media / "a.jpg"
        target.write_bytes(b"old")
        self.assertEqual(self.upload(batch).status_code, 409)
        self.assertEqual(self.finish(batch).status_code, 409)
        target.write_bytes(b"new")
        batch = self.verified().json
        self.assertEqual(batch["files"]["a.jpg"], "exists")
        target.write_bytes(b"replaced")
        self.assertEqual(self.finish(batch["batch_id"]).status_code, 409)
        self.assertEqual(self.call("device", method="GET").json["rules"], {})

    def test_integrity_requires_hash(self):
        response = self.call("files/check", json=dict(destination_id="photos", rule_id="camera",
            through_ms=100, integrity="sha256", files=[dict(name="a.jpg", size=3)]))
        self.assertEqual(response.status_code, 400)

    def test_read_only_health(self):
        batch = self.check(None).json["batch_id"]
        data = dict(mode="size", destination_id="photos",
                    files=[dict(name="a.jpg", size=3, sha256=hashlib.sha256(b"new").hexdigest())])
        state = self.config / "activity.json"
        before = state.read_bytes()
        def verify():
            return self.call("files/verify", json=data).json["results"]
        self.assertEqual(verify(), ["missing"])
        original = self.media / "a.jpg"
        original.write_bytes(b"old")
        self.assertEqual(verify(), ["size"])
        data["mode"] = "sha256"
        self.assertEqual(verify(), ["different"])
        original.write_bytes(b"new")
        self.assertEqual(verify(), ["verified"])
        self.assertEqual(state.read_bytes(), before)
        self.assertEqual(self.finish(batch).status_code, 200)
        data["destination_id"] = "other"
        self.assertEqual(self.call("files/verify", json=data).status_code, 403)

    def test_repair_preserves_history(self):
        self.finish(self.check(None, through=300).json["batch_id"])
        before = self.call("device", method="GET").json
        target = self.media / "a.jpg"
        target.write_bytes(b"old")
        data = dict(destination_id="photos", integrity="sha256", rule_id="camera", through_ms=1,
                    files=[dict(name="a.jpg", size=3, sha256=hashlib.sha256(b"new").hexdigest())])
        batch = self.call("files/repair", json=data).json["batch_id"]
        self.assertEqual(self.upload(batch).status_code, 201)
        self.assertEqual(self.finish(batch).status_code, 200)
        self.assertEqual(target.read_bytes(), b"old")
        data["mode"] = "sha256"
        with patch("backups.hashlib.file_digest", wraps=hashlib.file_digest) as hashing:
            self.assertEqual(self.call("files/verify", json=data).json["results"], ["alternate"])
            self.assertEqual(hashing.call_count, 1)
        # Never trust the short digest embedded in a filename.
        copy = next(self.media.glob("*HomeCloud*"))
        copy.write_bytes(b"bad")
        self.assertEqual(self.call("files/verify", json=data).json["results"], ["blocked"])
        target.write_bytes(b"new")
        self.assertEqual(self.call("files/verify", json=data).json["results"], ["verified"])
        after = self.call("device", method="GET").json
        for key in ("rules", "last_backup"):
            self.assertEqual(before[key], after[key])

    def test_verify_bounds(self):
        row = dict(name="a.jpg", size=3)
        for rows in ([], [row] * 501, [dict(name="../a", size=3)], [dict(name="a", size=0)]):
            self.assertEqual(self.call("files/verify", json=dict(mode="size", destination_id="photos",
                                                               files=rows)).status_code, 400)
        self.assertEqual(self.call("files/verify", json=dict(mode="sha256", destination_id="photos",
                                                            files=[row])).status_code, 400)

    def test_isolation_and_restart(self):
        batch = self.check(None).json["batch_id"]
        self.assertEqual(self.finish(batch, "two").status_code, 409)
        self.assertEqual(self.finish(batch).status_code, 200)
        self.finish(self.check(None, "videos", 80).json["batch_id"])
        self.restart()
        self.assertEqual(self.call("device", method="GET").json["rules"], {"camera": 100, "videos": 80})
        self.assertEqual(self.call("device", "two", "GET").json["rules"], {})
        self.assertEqual(self.check(through=99).status_code, 409)

    def test_racing_file(self):
        batch = self.check().json["batch_id"]
        self.assertEqual(self.finish(batch).status_code, 409)
        target = self.media / "a.jpg"
        target.write_bytes(b"original")
        self.assertEqual(self.upload(batch).json["status"], "exists")
        self.assertEqual(target.read_bytes(), b"original")
        self.assertEqual(self.finish(batch).json["skipped"], 1)

    def test_access(self):
        self.assertEqual(self.call("device", "bad", "GET").status_code, 401)
        for name in ("../a.jpg", "a/b", ".hidden", "C:bad"):
            self.assertEqual(self.check(name).status_code, 400)
        batch = self.check().json["batch_id"]
        self.phones["one"]["allowed"] = []
        self.save()
        self.assertEqual(self.upload(batch).status_code, 403)
        self.assertFalse(list(self.media.iterdir()))

    def test_disk_full(self):
        batch = self.check().json["batch_id"]
        with patch("backups.shutil.disk_usage") as usage:
            usage.return_value.free = 0
            self.assertEqual(self.upload(batch).status_code, 507)
        self.assertEqual(self.finish(batch).status_code, 409)
        self.assertFalse(list(self.media.iterdir()))

    def test_browser(self):
        from PIL import Image
        from io import BytesIO
        args = dict(destination_id="photos")
        def browse(endpoint="files", **params):
            return self.call(endpoint, method="GET", query_string={**args, **params})
        self.assertEqual(browse().json["total"], 0)
        Image.new("RGB", (700, 500)).save(self.media / "café + 1.jpg")
        (self.media / "a.mp4").write_bytes(b"0123456789")
        (self.media / ".hidden").touch()
        (self.media / "nested").mkdir()
        (self.media / "nested" / "private.jpg").touch()
        listing = browse(sort="name").json
        self.assertEqual(listing["total"], 2)
        movie, image = listing["files"]
        self.assertEqual(movie["name"], "a.mp4")
        photo = dict(name=image["name"], version=image["version"])
        preview = browse("files/preview", **photo)
        self.assertEqual(Image.open(BytesIO(preview.data)).width, 320)
        self.assertEqual(Image.open(BytesIO(browse("files/preview", size="large", **photo).data)).width, 700)
        clip = dict(name=movie["name"], version=movie["version"])
        def read_video():
            return self.client.get("/api/v1/files/video", query_string={**args, **clip},
                                   headers={"Authorization": "Bearer one", "Range": "bytes=2-6"})
        self.assertEqual(read_video().status_code, 206)
        self.assertEqual(read_video().data, b"23456")
        self.assertEqual(browse("files/video", **clip).status_code, 416)
        self.assertEqual(browse(destination_id="other").status_code, 403)
        self.assertEqual(self.call("files", "bad", "GET", query_string=args).status_code, 401)
        self.assertEqual(self.call("files", method="DELETE", query_string=args).status_code, 405)
        for name in ("../a.jpg", "nested/private.jpg", ".hidden.jpg", "C:bad.jpg"):
            self.assertEqual(browse("files/preview", name=name).status_code, 400)
        (self.media / image["name"]).write_bytes(b"changed")
        self.assertEqual(browse("files/preview", **photo).status_code, 409)
        self.phones["one"]["allowed"] = []
        self.save()
        self.assertEqual(browse().status_code, 403)
        self.assertEqual(browse("files/preview", **photo).status_code, 403)
        self.assertEqual(read_video().status_code, 403)

    def test_original(self):
        name = "Café + film & notes.dat"
        target = self.media / name
        target.write_bytes(b"0123456789")
        args = dict(destination_id="photos")
        def metadata():
            return self.call("files", method="GET", query_string=args).json["files"][0]
        def get(span="bytes=0-3", token="one", **overrides):
            headers = {"Authorization": "Bearer " + token}
            if span:
                headers["Range"] = span
            return self.client.get("/api/v1/files/original", headers=headers,
                                   query_string={**args, **overrides})
        args.update(name=name, version=metadata()["version"])
        self.assertEqual(get().headers["Content-Range"], "bytes 0-3/10")
        self.assertEqual(get().data + get("bytes=4-9").data, target.read_bytes())
        self.assertEqual(get(token="unknown").status_code, 401)
        self.assertEqual(get(destination_id="other").status_code, 403)
        self.assertEqual(get(name="../settings.json").status_code, 400)
        self.assertEqual(get("bytes=11-12").status_code, 416)
        self.assertEqual(get(None).status_code, 416)
        target.write_bytes(b"")
        self.assertEqual(get().status_code, 409)
        args["version"] = metadata()["version"]
        self.assertEqual(get(None).status_code, 200)
        self.assertEqual(get(None).data, b"")
        target.write_bytes(b"a" * (4194304 + 1))
        args["version"] = metadata()["version"]
        self.assertEqual(get("bytes=0-4194304").status_code, 416)
        self.phones["one"]["allowed"] = []
        self.save()
        self.assertEqual(get().status_code, 403)

    def test_mobile_folder_storage(self):
        import os
        mobile = self.media / "Mobile Files"
        mobile.mkdir()
        (mobile / "sample.txt").write_bytes(b"test")
        settings = self.config / "settings.json"
        data = json.loads(settings.read_text())
        data["destinations"] = [dict(id="mobile", label="Mobile Files", path="Mobile Files")]
        settings.write_text(json.dumps(data))
        self.phones["one"]["allowed"] = ["mobile"]
        self.save()
        self.restart()

        def listing(phone="one"):
            return self.call("files", phone, "GET", query_string={"destination_id": "mobile"})

        result = listing().json
        self.assertGreater(result["capacity_bytes"], 0)
        self.assertTrue(0 <= result["available_bytes"] <= result["capacity_bytes"])
        denied = listing("two")
        self.assertIn(denied.status_code, (403, 404))
        self.assertNotIn(b"capacity_bytes", denied.data)
        with patch("browse.os.fstatvfs" if os.name == "posix" else "browse.shutil.disk_usage",
                   side_effect=OSError("statistics unavailable")):
            fallback = listing().json
        self.assertNotIn("capacity_bytes", fallback)
        self.assertNotIn("available_bytes", fallback)
        self.assertEqual(fallback["bytes"], 4)
        self.assertEqual(fallback["files"], result["files"])

    def test_browser_pages(self):
        for i in range(103):
            (self.media / f"{i:03d}.txt").write_bytes(b"abc")
        def page(offset):
            return self.call("files", method="GET", query_string=dict(
                destination_id="photos", offset=offset, sort="name")).json
        self.assertEqual(len(page(0)["files"]), 100)
        self.assertEqual(page(100)["files"][0]["name"], "100.txt")
        self.assertEqual(page(100)["bytes"], 309)

    def mobile_usage_fixture(self):
        mobile = self.media / "Mobile Files"
        mobile.mkdir()
        config = self.config / "settings.json"
        saved = json.loads(config.read_text())
        saved["destinations"][0].update(path=mobile.name, label=mobile.name)
        saved["destinations"].append(dict(id="private", path="Mobile Files/Private", label="Separate"))
        config.write_text(json.dumps(saved))
        (mobile / "Private").mkdir()
        with self.client.session_transaction() as session:
            session.update(admin=True, csrf="fixture")
        return mobile

    def test_usage_attribution(self):
        self.mobile_usage_fixture()
        batch = self.check().json["batch_id"]
        self.assertEqual(self.upload(batch).status_code, 201)
        self.assertEqual(self.upload(batch).status_code, 200)
        self.finish(batch)
        path = "destinations?access=1&storage=1"
        data = self.call(path, method="GET").json["destinations"]
        self.assertEqual(len(data), 1)
        usage = data[0]["storage"]["uploads"]
        self.assertEqual((usage["size"], usage["files"]), (3, 1))
        other = self.call(path, "two", method="GET").json["destinations"][0]
        self.assertIsNone(other["storage"]["uploads"])
        self.assertNotIn("uploads", self.call("device", method="GET").json)
        self.assertIn(b"1 file ", self.client.get("/devices").data)

    def test_usage_pause_and_resume(self):
        self.mobile_usage_fixture()
        path = "destinations?access=1&storage=1"
        def change(action):
            return self.client.post("/devices", data=dict(csrf="fixture", device="one", action=action))
        self.assertEqual(change("pause").status_code, 303)
        self.assertEqual(self.call(path, method="GET").status_code, 423)
        self.assertEqual(self.call(path, "two", method="GET").status_code, 200)
        self.assertEqual(change("resume").status_code, 303)
        self.assertEqual(self.call(path, method="GET").status_code, 200)

    def test_usage_measure(self):
        from types import SimpleNamespace
        mobile = self.mobile_usage_fixture()
        (mobile / "Private" / "excluded").write_bytes(b"hidden")
        (mobile / ".hidden").write_bytes(b"hidden")
        (mobile / "Group").mkdir()
        (mobile / "Group" / "test").write_bytes(b"1234")
        (mobile / "sample").write_bytes(b"12")
        self.assertEqual(self.client.post("/storage/measure", data=dict(folder="photos")).status_code, 400)
        with patch("browse.shutil.disk_usage", return_value=SimpleNamespace(total=100, free=10)):
            page = self.client.post("/storage/measure", data=dict(folder="photos", csrf="fixture"))
            self.assertEqual(page.status_code, 200)
            self.assertIn(b"2 files", page.data)
            self.assertIn(b"6 Bytes", page.data)
            self.assertIn(b"Low space", page.data)
        with patch("time.monotonic", side_effect=[0, 5]):
            from browse import measure_folder
            self.assertTrue(measure_folder(self.media, mobile, set())["partial"])

    def test_usage_inactivity(self):
        self.mobile_usage_fixture()
        stats = dict(contact="2000-01-01 00:00:00 UTC", rules={},
                     uploads=dict(photos=dict(size=5, files=1)))
        (self.config / "activity.json").write_text(json.dumps(dict(phones=dict(one=stats), history=[])))
        page = self.client.get("/devices").data
        self.assertIn(b"Inactive for", page)
        self.assertIn(b"1 file ", page)
        self.assertIn(b"No backup contact yet", page)
        self.assertEqual(self.call("device", method="GET").status_code, 200)
        self.assertIn(b"Active within 24 hours", self.client.get("/devices").data)

    def bin_fixture(self):
        mobile = self.mobile_usage_fixture()
        self.phones["one"].update(manage=["photos"], subfolders=["photos"])
        self.save()
        file = mobile / "a.jpg"
        file.write_bytes(b"new")
        rows = self.call("files?destination_id=photos", method="GET").json["files"]
        self.move = dict(name="a.jpg", destination_id="photos", version=rows[0]["version"])
        return file

    def bin_action(self, key, action="restore", **extra):
        return self.call("bin/action", json=dict(destination_id="photos", id=key, action=action, **extra))

    def test_bin_guards(self):
        file = self.bin_fixture()
        self.assertEqual(self.call("bin/move", "two", json=self.move).status_code, 403)
        self.assertEqual(self.call("bin/move", json={**self.move, "name": "../a.jpg"}).status_code, 400)
        self.assertEqual(self.call("bin/move", json={**self.move, "name": "Private/a.jpg"}).status_code, 403)
        self.assertEqual(self.call("bin/move", json={**self.move, "name": ".homecloud-bin/a"}).status_code, 400)
        file.write_bytes(b"changed")
        self.assertEqual(self.call("bin/move", json=self.move).status_code, 409)
        self.assertEqual(file.read_bytes(), b"changed")

    def test_bin_conflict(self):
        file = self.bin_fixture()
        key = self.call("bin/move", json=self.move).json["id"]
        self.assertFalse(file.exists())
        file.write_bytes(b"replacement")
        self.assertEqual(self.bin_action(key).status_code, 409)
        self.assertEqual(file.read_bytes(), b"replacement")
        self.assertEqual(self.bin_action(key, "purge", confirm="DELETE").status_code, 403)
        self.phones["one"]["manage"] = []
        self.save()
        self.assertEqual(self.bin_action(key).status_code, 403)
        self.assertEqual(self.call("bin/list", json=dict(destination_id="photos")).status_code, 403)

    def test_bin_purge_and_suppression(self):
        file = self.bin_fixture()
        self.phones["one"]["purge"] = ["photos"]
        self.save()
        key = self.call("bin/move", json=self.move).json["id"]
        self.assertEqual(self.bin_action(key, "purge").status_code, 403)
        self.assertEqual(self.bin_action(key, "purge", confirm="DELETE").status_code, 200)
        self.assertEqual(list((file.parent / ".homecloud-bin").iterdir()), [])
        self.restart()
        payload = dict(destination_id="photos", rule_id="first", through_ms=2, bin_aware=True,
                       integrity="sha256", files=[dict(name="a.jpg", size=3, sha256=hashlib.sha256(b"new").hexdigest())])
        batch = self.call("files/check", json=payload).json
        self.assertEqual(batch["files"]["a.jpg"], "excluded")
        self.assertEqual(self.upload(batch["batch_id"]).status_code, 409)
        self.assertEqual(self.finish(batch["batch_id"]).json["skipped"], 1)
        self.assertFalse(file.exists())
        payload["files"][0]["sha256"] = hashlib.sha256(b"abc").hexdigest()
        self.assertEqual(self.call("files/check", json=payload).json["files"]["a.jpg"], "upload")
        history = json.loads((self.config / "activity.json").read_text())["history"]
        self.assertTrue(any(item["action"] == "Deleted permanently" and item["device"] == "one" for item in history))

    def test_bin_expiry(self):
        file = self.bin_fixture()
        moved = self.call("bin/move", json=self.move).json
        with patch("recycle.time.time", return_value=moved["expires"] + 1):
            page = self.call("bin/list", json=dict(destination_id="photos")).json
        self.assertEqual(page["total"], 0)
        self.assertFalse(file.exists())
        self.assertEqual(list((file.parent / ".homecloud-bin").iterdir()), [])

    def test_bin_settings(self):
        self.bin_fixture()
        response = self.client.post("/devices", data=dict(device="two", name="Test",
            action="edit", csrf="fixture", allowed="photos", manage="photos", purge="photos"), follow_redirects=True)
        self.assertIn(b"Move to bin and restore", response.data)
        settings = self.client.post("/storage", data=dict(action="save", csrf="fixture", retention="14",
            label="Mobile Files", path="Mobile Files", destination_id="photos"))
        self.assertEqual(settings.status_code, 303)
        grant = self.call("destinations?access=1", "two", method="GET").json["destinations"][0]["bin"]
        self.assertEqual(grant, dict(days=14, purge=True))

    @unittest.skipUnless(__import__("os").name == "posix", "Linux container")
    def test_bin_linux(self):
        file = self.bin_fixture()
        batch = self.verified().json["batch_id"]
        key = self.call("bin/move", json=self.move).json["id"]
        vault = file.parent / ".homecloud-bin"
        self.assertEqual(vault.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.upload(batch).status_code, 409)
        self.assertEqual(self.check().status_code, 409)
        self.assertEqual(self.finish(batch).status_code, 409)
        self.assertEqual(self.bin_action(key).status_code, 200)
        self.assertEqual(file.read_bytes(), b"new")
        self.assertFalse(list(vault.iterdir()))
        vault.rmdir()
        vault.symlink_to(file.parent / "Private", target_is_directory=True)
        self.move["version"] = self.call("files?destination_id=photos", method="GET").json["files"][0]["version"]
        self.assertEqual(self.call("bin/move", json=self.move).status_code, 409)
        self.assertEqual(file.read_bytes(), b"new")
        self.assertEqual(list((file.parent / "Private").iterdir()), [])

    def recovery_fixture(self):
        file = self.bin_fixture()
        ident = self.call("bin/move", json=self.move).json["id"]
        return file, ident

    def recovery_list(self, view="bin"):
        return self.call("bin/list", json=dict(destination_id="photos", view=view)).json

    def manage_bin(self, action, **data):
        return self.call("bin/manage", json=dict(destination_id="photos", action=action, **data))

    def test_recovery_empty_and_allow(self):
        file, ident = self.recovery_fixture()
        summary = self.recovery_list()
        self.assertEqual(summary["bytes"], 3)
        self.assertIn(b"1 entries", self.client.get("/").data)
        preview = summary["snapshot"]
        self.assertEqual(self.manage_bin("empty", snapshot=preview, confirm="EMPTY").status_code, 403)
        self.phones["one"]["purge"] = ["photos"]
        self.save()
        self.assertEqual(self.manage_bin("empty", snapshot=preview).status_code, 403)
        self.assertEqual(self.manage_bin("empty", snapshot="stale", confirm="EMPTY").status_code, 409)
        self.assertEqual(self.manage_bin("allow", id=ident, confirm="ALLOW").status_code, 409)
        result = self.manage_bin("empty", snapshot=preview, confirm="EMPTY").json
        self.assertEqual(result, dict(completed=1, failed=0, remaining=0))
        self.assertFalse(file.exists())
        self.assertEqual(self.recovery_list("exclusions")["items"][0]["id"], ident)
        self.assertEqual(self.manage_bin("allow", id=ident, confirm="ALLOW").status_code, 200)
        self.assertEqual(self.recovery_list("exclusions")["total"], 0)
        self.assertEqual(self.verified().json["files"]["a.jpg"], "upload")

    def test_recovery_mixed_restore(self):
        file, first = self.recovery_fixture()
        file.write_bytes(b"other")
        row = self.call("files?destination_id=photos", method="GET").json["files"][0]
        second = self.call("bin/move", json={**self.move, "version": row["version"]}).json["id"]
        self.assertEqual(self.manage_bin("restore", ids=[first, "bad"]).status_code, 409)
        result = self.manage_bin("restore", ids=[first, second]).json
        self.assertEqual(result, dict(completed=1, failed=1, remaining=1))
        self.assertEqual(self.recovery_list()["total"], 1)
        self.assertIn(file.read_bytes(), [b"new", b"other"])

    def test_recovery_scheduled(self):
        file, ident = self.recovery_fixture()
        sweep = self.client.application.extensions["recycle_sweep"]
        self.assertEqual(sweep(), 0)
        expiry = self.recovery_list()["items"][0]["expires"]
        with patch("recycle.time.time", return_value=expiry + 1):
            self.assertEqual(sweep(), 1)
            self.assertEqual(sweep(), 0)
        self.assertEqual(self.recovery_list("history")["items"][0]["actor"], "Scheduled cleanup")
        self.assertEqual(self.recovery_list("exclusions")["total"], 1)
        self.assertFalse(file.exists())

    def test_recovery_changed_data(self):
        file, ident = self.recovery_fixture()
        stored = file.parent / ".homecloud-bin" / ident
        stored.write_bytes(b"altered")
        expiry = self.recovery_list()["items"][0]["expires"]
        with patch("recycle.time.time", return_value=expiry + 1):
            self.assertEqual(self.client.application.extensions["recycle_sweep"](), 0)
        self.assertEqual(stored.read_bytes(), b"altered")

    def test_recovery_changed_scope(self):
        file, first = self.recovery_fixture()
        child = file.parent / "Subfolder"
        child.mkdir()
        (child / "extra.txt").write_bytes(b"extra")
        listing = self.call("files?destination_id=photos&folder=Subfolder", method="GET").json
        version = listing["files"][0]["version"]
        second = self.call("bin/move", json=dict(destination_id="photos", name="Subfolder/extra.txt",
                                                version=version)).json["id"]
        original = self.recovery_list()
        self.assertEqual(original["total"], 2)
        self.phones["one"].update(subfolders=[], purge=["photos"])
        self.save()
        limited = self.recovery_list()
        self.assertEqual(limited["total"], 1)
        self.assertEqual(limited["bytes"], 3)
        self.assertEqual(self.recovery_list("history")["total"], 1)
        self.assertEqual(self.manage_bin("restore", ids=[first, second]).status_code, 409)
        self.assertEqual(self.manage_bin("empty", snapshot=original["snapshot"], confirm="EMPTY").status_code, 409)
        self.assertEqual(self.manage_bin("empty", snapshot=limited["snapshot"], confirm="EMPTY").json["completed"], 1)
        self.assertEqual((child / ".homecloud-bin" / second).read_bytes(), b"extra")

    def test_gallery_digest_permissions(self):
        mobile = self.mobile_usage_fixture()
        file = mobile / "Clip.mp4"
        file.write_bytes(b"disposable video")
        row = self.call("files?destination_id=photos", method="GET").json["files"][0]
        query = dict(destination_id="photos", name=file.name, version=row["version"])
        def checksum(**args):
            return self.call("files/digest", method="GET", query_string={**query, **args})
        self.assertEqual(checksum().json["sha256"], hashlib.sha256(file.read_bytes()).hexdigest())
        self.assertEqual(checksum(folder="Private").status_code, 403)
        self.assertEqual(checksum(name="../Clip.mp4").status_code, 400)
        self.assertEqual(checksum(destination_id="private").status_code, 403)
        file.write_bytes(b"updated")
        self.assertEqual(checksum().status_code, 409)
        self.assertEqual(file.read_bytes(), b"updated")

    def test_gallery_invalid_location(self):
        from PIL import Image
        import io
        mobile = self.mobile_usage_fixture()
        tags = Image.Exif()
        tags[34853] = {1: "N", 2: (95, 10, 10), 3: "E", 4: (3, 0, 0)}
        tags[42033] = "private-serial"
        image = mobile / "BadGPS.jpg"
        Image.new("RGB", (30, 30)).save(image, exif=tags)
        original = image.read_bytes()
        row = self.call("files?destination_id=photos", method="GET").json["files"][0]
        query = dict(destination_id="photos", name=image.name, version=row["version"], location="1")
        result = self.call("files/details", method="GET", query_string=query)
        self.assertEqual(result.status_code, 200)
        self.assertNotIn("latitude", result.json)
        self.assertNotIn(b"private-serial", result.data)
        thumb = self.call("files/preview", method="GET", query_string=query)
        self.assertFalse(Image.open(io.BytesIO(thumb.data)).getexif())
        self.assertEqual(image.read_bytes(), original)

    def test_incremental_verify_cache(self):
        mobile = self.mobile_usage_fixture()
        sample = mobile / "Clip.mp4"
        original = b"A" * (16 * 1024 * 1024)
        sample.write_bytes(original)
        row = dict(name=sample.name, size=len(original), sha256=hashlib.sha256(original).hexdigest())
        def verify(fast):
            return self.call("files/verify", json=dict(destination_id="photos", files=[row],
                                                       mode="sha256", incremental=fast)).json
        self.assertEqual(verify(True)["cached"], 0)
        with patch("browse.hashlib.file_digest", side_effect=AssertionError("Unneeded read")):
            self.assertEqual(verify(True), dict(results=["verified"], cached=1, mode="sha256"))
        with patch("browse.hashlib.file_digest", wraps=hashlib.file_digest) as digest:
            self.assertEqual(verify(False)["results"], ["verified"])
            self.assertEqual(digest.call_count, 1)
        sample.write_bytes(b"x")
        self.assertEqual(verify(True)["results"], ["different"])
        sample.unlink()
        self.assertEqual(verify(True)["results"], ["missing"])

    def test_incremental_shared_digest(self):
        mobile = self.mobile_usage_fixture()
        file = mobile / "Snap.jpg"
        file.write_bytes(b"sample")
        def get_digest():
            row = self.call("files?destination_id=photos", method="GET").json["files"][0]
            return self.call("files/digest", method="GET", query_string=dict(
                destination_id="photos", name=file.name, version=row["version"])).json
        first = get_digest()
        self.assertFalse(first["cached"])
        self.assertTrue(get_digest()["cached"])
        row = dict(name=file.name, size=6, sha256=first["sha256"])
        result = self.call("files/verify", json=dict(destination_id="photos", mode="sha256",
                                                      files=[row], incremental=True)).json
        self.assertEqual(result["cached"], 1)
        with patch("backups.hashlib.file_digest", wraps=hashlib.file_digest) as strict:
            self.assertEqual(self.verified(b"sample", file.name).json["files"][file.name], "exists")
            self.assertEqual(strict.call_count, 1)
        file.write_bytes(b"edited")
        import os
        os.utime(file, (1700000000, 1700000000))
        changed = get_digest()
        self.assertNotEqual(changed["sha256"], first["sha256"])
        self.assertFalse(changed["cached"])
        self.phones["one"]["allowed"] = []
        self.save()
        self.assertEqual(self.call("files/digest?destination_id=photos", method="GET").status_code, 403)

    def test_incremental_eviction(self):
        from browse import DigestCache
        mobile = self.mobile_usage_fixture()
        cache = DigestCache(limit=1, lifetime=60)
        def read(name):
            path = mobile / name
            if not path.exists():
                path.write_bytes(b"sample")
            with path.open("rb") as stream:
                return cache.read(stream, True)[1]
        self.assertFalse(read("a"))
        self.assertFalse(read("b"))
        self.assertFalse(read("a"))
        self.assertTrue(read("a"))
        with patch("browse.time.monotonic", return_value=10**12):
            self.assertFalse(read("a"))

    def test_dashboard_totals(self):
        file, ident = self.recovery_fixture()
        url = "destinations?access=1&storage=1"
        def folder(phone="one", extra="&overview=1"):
            rows = self.call(url + extra, phone, method="GET").json["destinations"]
            return next(row for row in rows if row["id"] == "photos")
        self.assertNotIn("files", folder(extra="")["bin"])
        self.assertNotIn("bin", folder("two"))
        summary = folder()["bin"]
        self.assertEqual((summary["files"], summary["bytes"]), (1, 3))
        self.assertFalse(file.exists())
        self.assertEqual(self.recovery_list()["bytes"], 3)

    def test_dashboard_subfolder_scope(self):
        folder = self.bin_fixture().parent / "Subfolder"
        folder.mkdir()
        (folder / "sample.jpg").write_bytes(b"sample")
        listing = self.call("files?destination_id=photos&folder=Subfolder", method="GET").json
        moved = self.call("bin/move", json=dict(destination_id="photos", name="Subfolder/sample.jpg",
                                               version=listing["files"][0]["version"]))
        self.assertIn("id", moved.json)
        def visible_bytes():
            url = "destinations?access=1&storage=1&overview=1"
            rows = self.call(url, method="GET").json["destinations"]
            return next(row["bin"]["bytes"] for row in rows if row["id"] == "photos")
        self.assertEqual(visible_bytes(), 6)
        self.phones["one"]["subfolders"] = []
        self.save()
        self.assertEqual(visible_bytes(), 0)

    def copy_fixture(self):
        from browse import version
        one = self.bin_fixture()
        two = one.parent / "Private" / "another.bin"
        two.write_bytes(one.read_bytes())
        self.phones["one"]["allowed"].append("private")
        self.save()
        def row(file, root):
            return dict(name=file.name, version=version(file.stat()), destination_id=root, size=file.stat().st_size)
        return one, two, row(one, "photos"), row(two, "private")

    def test_copies_scoped_cache(self):
        one, two, source, keep = self.copy_fixture()
        def hashes(*rows, key="one"):
            return self.call("files/copies", key, json=dict(files=rows))
        results = hashes(source, keep).json["files"]
        self.assertEqual(results[0]["sha256"], results[1]["sha256"])
        self.assertTrue(all(row["cached"] for row in hashes(source, keep).json["files"]))
        self.assertEqual(hashes(keep, key="two").status_code, 403)
        self.assertEqual(hashes(dict(keep, destination_id="photos", name="Private/another.bin")).status_code, 403)
        self.assertEqual(hashes(*([source]*65)).status_code, 400)
        two.write_bytes(b"changed")
        self.assertEqual(hashes(keep).status_code, 409)

    def test_copies_protected_move(self):
        one, two, source, keep = self.copy_fixture()
        def move(row, retained):
            return self.call("bin/duplicate", json=dict(row, keep=retained))
        self.assertEqual(move(source, source).status_code, 409)
        self.assertEqual(move(keep, source).status_code, 403)
        self.assertEqual(self.call("bin/duplicate", json=source).status_code, 400)
        self.assertEqual(move(source, dict(keep, version="old")).status_code, 409)
        self.assertTrue(one.exists())
        result = move(source, keep)
        self.assertIn("id", result.json)
        self.assertFalse(one.exists())
        self.assertEqual(two.read_bytes(), b"new")
        self.assertEqual(self.recovery_list()["bytes"], 3)
        self.assertEqual(self.bin_action(result.json["id"]).status_code, 200)
        self.assertEqual(one.read_bytes(), two.read_bytes())

    def test_copies_different_content(self):
        from browse import version
        one, two, source, keep = self.copy_fixture()
        two.write_bytes(b"old")
        keep["version"] = version(two.stat())
        result = self.call("bin/duplicate", json=dict(source, keep=keep))
        self.assertEqual(result.status_code, 409)
        self.assertEqual(one.read_bytes(), b"new")
        self.assertEqual(two.read_bytes(), b"old")
