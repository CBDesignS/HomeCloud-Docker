"""Single-worker backup API. Only completed checkpoints survive a restart."""
import hashlib
from pathlib import Path
import json
import os
import re
import shutil
import tempfile
import time
from datetime import datetime, timezone
from uuid import uuid4

from flask import Blueprint, abort, g, request
from werkzeug.exceptions import HTTPException
from browse import register_browser


def utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def register_backups(app, root, config, load, authenticate, existing_folder, safe_name):
    api = Blueprint("backup", __name__, url_prefix="/api/v1")
    pending = {}
    state = config / "activity.json"

    def read():
        if state.exists():
            return json.loads(state.read_text("utf-8"))
        return {"phones": {}, "history": []}

    def persist():
        temp = config / "activity.tmp"
        temp.write_text(json.dumps(g.activity), encoding="utf-8")
        temp.replace(state)

    def event(action, filename="", count=0):
        g.activity["history"].insert(0, dict(time=utc(), device=g.phone["name"], action=action,
                                             filename=filename, count=count, folder=g.row["label"]))
        del g.activity["history"][100:]
        persist()

    @app.context_processor
    def activity():
        return {"activity": read()} if request.endpoint in ("home", "devices") and state.exists() else {
            "activity": {"phones": {}, "history": []}}

    @api.errorhandler(HTTPException)
    def error(exc):
        return {"error": exc.description}, exc.code

    @api.errorhandler(OSError)
    def unavailable(exc):
        return {"error": "Storage unavailable. Check free space and permissions."}, 507

    @api.before_request
    def identify():
        if not request.is_secure:
            abort(403)
        if request.endpoint == "backup.status":
            return
        g.key, g.phone = authenticate()
        g.options = {row["id"]: row for row in load()["destinations"]
                     if row["id"] in g.phone["allowed"]}
        if request.endpoint in ("backup.verify", "backup.list_files", "backup.preview", "backup.video", "backup.original"):
            return
        g.activity = read()
        g.stats = g.activity["phones"].setdefault(g.key, {"rules": {}})
        g.stats["contact"] = utc()
        persist()

    @api.get("/status")
    def status():
        return {"api": 1, "service": "HomeCloud"}

    @api.get("/destinations")
    def destinations():
        return {"destinations": [{"id": key, "label": row["label"]}
                                 for key, row in g.options.items()]}

    @api.get("/device")
    def device():
        return {"device_id": g.key, "name": g.phone["name"], **g.stats}

    def directory(identifier):
        if not isinstance(identifier, str) or identifier not in g.options:
            abort(403)
        g.row = g.options[identifier]
        path = g.row["path"]
        try:
            return existing_folder(root, "" if path == "." else path)
        except ValueError:
            abort(409, "Destination unavailable.")

    def body():
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400)
        return data

    def regular(path):
        if path.is_symlink() or (path.exists() and not path.is_file()):
            abort(409, "Filename conflicts with a folder or link.")
        return path.is_file()

    def stamp(path):
        info = path.stat(follow_symlinks=False)
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    def identical(path, entry):
        before = stamp(path)
        if before[2] != entry["size"]:
            return False
        with path.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if stamp(path) != before:
            abort(409, "File changed during verification.")
        if actual != entry["sha256"]:
            return False
        entry["verified"] = before
        return True

    def alternate(name, digest):
        stem, ext = os.path.splitext(name)
        if len(ext.encode()) > 32:
            stem, ext = name, ""
        suffix = f" (HomeCloud {digest[:16]}){ext}"
        return stem.encode()[:255 - len(suffix.encode())].decode(errors="ignore") + suffix

    @api.post("/files/verify")
    def verify():
        # Never create or replace a pending upload, checkpoint or activity record.
        request.max_content_length = 512 * 1024
        data = body()
        folder = directory(data.get("destination_id"))
        rows, mode = data.get("files"), data.get("mode")
        if mode not in ("size", "sha256") or not isinstance(rows, list) or not 1 <= len(rows) <= 500:
            abort(400)
        results = []
        for row in rows:
            if not isinstance(row, dict):
                abort(400)
            name, size = row.get("name"), row.get("size")
            if (not isinstance(name, str) or not safe_name(name) or name.startswith(".")
                    or len(name.encode("utf-8", errors="replace")) > 255
                    or type(size) is not int or not 0 < size <= 64 * 1024**3):
                abort(400)
            path = folder / name
            exists = regular(path)
            status = "different" if exists else "missing"
            if mode == "size":
                if exists and stamp(path)[2] == size:
                    status = "size"
            else:
                digest = row.get("sha256")
                if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
                    abort(400)
                entry = dict(size=size, sha256=digest)
                # A matching suffix is a lookup hint only. Verify all 256 bits.
                # Avoid reading two entire videos for a known conflict copy.
                other = folder / alternate(name, digest)
                candidate = not other.is_symlink() and other.is_file()
                if candidate and identical(other, entry):
                    status = "alternate"
                elif exists and identical(path, entry):
                    status = "verified"
                elif exists and (candidate or other.is_symlink() or other.exists()):
                    status = "blocked"
            results.append(status)
        return {"mode": mode, "results": results}

    @api.post("/files/repair")
    def repair():
        return check(repairing=True)

    @api.post("/files/check")
    def check(repairing=False):
        request.max_content_length = 512 * 1024
        data = body()
        folder = directory(data.get("destination_id"))
        rule, cutoff, files = data.get("rule_id"), data.get("through_ms"), data.get("files")
        if not isinstance(rule, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", rule):
            abort(400, "Invalid rule ID.")
        if type(cutoff) is not int or not 0 < cutoff < 2**53:
            abort(400, "Expected a positive capture cutoff in milliseconds.")
        previous = g.stats["rules"].get(rule, 0)
        if not repairing and cutoff < previous:
            abort(409, "Checkpoint cannot move backwards.")
        if not isinstance(files, list) or len(files) > 500:
            abort(400, "Send up to 500 files per batch.")
        mode = data.get("integrity")
        if mode not in (None, "sha256") or (repairing and mode != "sha256"):
            abort(400, "Unsupported integrity mode.")
        entries = {}
        targets = set()
        for item in files:
            if not isinstance(item, dict):
                abort(400)
            name, size, modified = item.get("name"), item.get("size"), item.get("modified_ms")
            if (not isinstance(name, str) or not safe_name(name) or name.startswith(".")
                    or len(name.encode("utf-8", errors="replace")) > 255 or name in entries):
                abort(400, "Invalid or repeated filename.")
            if type(size) is not int or not 0 < size <= 64 * 1024**3:
                abort(400, "Invalid file size.")
            if modified is not None and (type(modified) is not int or not 0 <= modified <= 9223372036854):
                abort(400, "Invalid modification time.")
            entry = dict(size=size, modified=modified, target=name)
            exists = regular(folder / name)
            if mode:
                digest = item.get("sha256")
                if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
                    abort(400, "Expected a SHA-256 digest.")
                entry["sha256"] = digest
                if exists and not identical(folder / name, entry):
                    entry["target"] = alternate(name, digest)
                    other = folder / entry["target"]
                    exists = regular(other)
                    if exists and not identical(other, entry):
                        abort(409, "Conflict copy name already occupied.")
            if entry["target"] in targets:
                abort(409, "Two files resolve to the same name.")
            targets.add(entry["target"])
            entry["status"] = "exists" if exists else "upload"
            entries[name] = entry
        batch = uuid4().hex
        pending[g.key] = dict(id=batch, rule=rule, cutoff=cutoff, destination=g.row["id"],
                              folder=folder, entries=entries, integrity=mode, repairing=repairing, started=time.monotonic())
        reply = {"batch_id": batch, "files": {k: v["status"] for k, v in entries.items()}}
        if mode:
            reply.update(integrity=mode, conflicts=[k for k, v in entries.items() if v["target"] != k])
        return reply

    def get_batch(identifier):
        job = pending.get(g.key)
        if not job or job["id"] != identifier or time.monotonic() - job["started"] > 86400:
            abort(409, "Check filenames again to start a new batch.")
        if directory(job["destination"]) != job["folder"]:
            abort(409, "Destination changed. Check filenames again.")
        return job

    @api.put("/files/upload")
    def upload():
        job = get_batch(request.args.get("batch_id"))
        name = request.args.get("name")
        entry = job["entries"].get(name)
        if not entry:
            abort(400, "File not in batch.")
        target = job["folder"] / entry["target"]
        if regular(target):
            if job["integrity"] and not identical(target, entry):
                abort(409, "Destination changed. Check again.")
            if entry["status"] == "upload":
                entry["status"] = "exists"
            return {"status": "exists"}
        if request.mimetype != "application/octet-stream":
            abort(415)
        size = entry["size"]
        if request.content_length != size:
            abort(400, "Content-Length must match the declared size.")
        request.max_content_length = size
        if shutil.disk_usage(job["folder"]).free < size:
            return {"error": "Insufficient free space."}, 507
        stage = None
        try:
            with tempfile.NamedTemporaryFile(dir=job["folder"], prefix=".homecloud-",
                                             suffix=".part", delete=False) as output:
                stage = output.name
                checksum = hashlib.sha256() if job["integrity"] else None
                remaining = size
                while remaining:
                    block = request.stream.read(min(remaining, 256 * 1024))
                    if not block:
                        abort(400, "Incomplete upload.")
                    if checksum:
                        checksum.update(block)
                    output.write(block)
                    remaining -= len(block)
                if checksum and checksum.hexdigest() != entry["sha256"]:
                    abort(422, "Upload differs from the scanned file.")
                output.flush()
                os.fsync(output.fileno())
            if entry["modified"] is not None:
                ns = entry["modified"] * 1000000
                os.utime(stage, ns=(ns, ns))
            if os.name == "posix":
                os.chmod(stage, 0o640)
            # Atomic create-if-absent. Never replace a file another writer just added.
            try:
                staged = stamp(Path(stage))
                os.link(stage, target)
            except FileExistsError:
                if not regular(target) or (job["integrity"] and not identical(target, entry)):
                    abort(409)
                entry["status"] = "exists"
                return {"status": "exists"}
            os.unlink(stage)
            stage = None
            if job["integrity"]:
                linked = stamp(target)
                if linked[:4] != staged[:4]:
                    abort(409, "File changed during publication.")
                entry["verified"] = linked
            entry["status"] = "uploaded"
            event("Uploaded", entry["target"])
            return {"status": "uploaded"}, 201
        finally:
            if stage:
                os.unlink(stage)

    @api.post("/backup/complete")
    def complete():
        job = get_batch(body().get("batch_id"))
        for name, item in job["entries"].items():
            path = job["folder"] / item["target"]
            if (item["status"] == "upload" or not regular(path)
                    or (job["integrity"] and stamp(path) != item.get("verified"))):
                abort(409, "Some files are unconfirmed. Retry before completing.")
        count = sum(i["status"] == "uploaded" for i in job["entries"].values())
        if job["repairing"]:
            event("Repair complete", count=count)
        else:
            g.stats["rules"][job["rule"]] = job["cutoff"]
            g.stats["last_backup"] = utc()
            event("Backup complete", count=count)
        del pending[g.key]
        reply = {"through_ms": job["cutoff"], "uploaded": count, "skipped": len(job["entries"]) - count}
        if job["integrity"]:
            reply["integrity"] = job["integrity"]
        return reply

    register_browser(api, root, directory, safe_name)
    app.register_blueprint(api)
