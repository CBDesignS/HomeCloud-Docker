"""Single-worker backup API. Only completed checkpoints survive a restart."""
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
        if request.endpoint in ("backup.list_files", "backup.preview", "backup.video", "backup.original"):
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

    @api.post("/files/check")
    def check():
        request.max_content_length = 512 * 1024
        data = body()
        folder = directory(data.get("destination_id"))
        rule, cutoff, files = data.get("rule_id"), data.get("through_ms"), data.get("files")
        if not isinstance(rule, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", rule):
            abort(400, "Invalid rule ID.")
        if type(cutoff) is not int or not 0 < cutoff < 2**53:
            abort(400, "Expected a positive capture cutoff in milliseconds.")
        previous = g.stats["rules"].get(rule, 0)
        if cutoff < previous:
            abort(409, "Checkpoint cannot move backwards.")
        if not isinstance(files, list) or len(files) > 500:
            abort(400, "Send up to 500 files per batch.")
        entries = {}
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
            entries[name] = dict(size=size, modified=modified,
                                 status="exists" if regular(folder / name) else "upload")
        batch = uuid4().hex
        pending[g.key] = dict(id=batch, rule=rule, cutoff=cutoff, destination=g.row["id"],
                              folder=folder, entries=entries, started=time.monotonic())
        return {"batch_id": batch, "files": {k: v["status"] for k, v in entries.items()}}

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
        target = job["folder"] / name
        if regular(target):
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
                remaining = size
                while remaining:
                    block = request.stream.read(min(remaining, 256 * 1024))
                    if not block:
                        abort(400, "Incomplete upload.")
                    output.write(block)
                    remaining -= len(block)
                output.flush()
                os.fsync(output.fileno())
            if entry["modified"] is not None:
                ns = entry["modified"] * 1000000
                os.utime(stage, ns=(ns, ns))
            if os.name == "posix":
                os.chmod(stage, 0o640)
            # Atomic create-if-absent. Never replace a file another writer just added.
            try:
                os.link(stage, target)
            except FileExistsError:
                if not regular(target):
                    abort(409)
                entry["status"] = "exists"
                return {"status": "exists"}
            entry["status"] = "uploaded"
            event("Uploaded", name)
            return {"status": "uploaded"}, 201
        finally:
            if stage:
                os.unlink(stage)

    @api.post("/backup/complete")
    def complete():
        job = get_batch(body().get("batch_id"))
        for name, item in job["entries"].items():
            if item["status"] == "upload" or not regular(job["folder"] / name):
                abort(409, "Some files are unconfirmed. Retry before completing.")
        count = sum(i["status"] == "uploaded" for i in job["entries"].values())
        g.stats["rules"][job["rule"]] = job["cutoff"]
        g.stats["last_backup"] = utc()
        event("Backup complete", count=count)
        del pending[g.key]
        return {"through_ms": job["cutoff"], "uploaded": count, "skipped": len(job["entries"]) - count}

    register_browser(api, root, directory, safe_name)
    app.register_blueprint(api)
