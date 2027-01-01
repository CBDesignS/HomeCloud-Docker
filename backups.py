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
from recycle import register_bin
from browse import DigestCache, storage_access, anchored, register_browser
from contextlib import ExitStack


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

    @app.template_filter("contact_label")
    def contact_label(contact):
        if not contact:
            return "No backup contact yet"
        try:
            last = datetime.strptime(contact, "%Y-%m-%d %H:%M:%S UTC").replace(tzinfo=timezone.utc)
        except ValueError:
            return "Contact unknown"
        days = max(0, (datetime.now(timezone.utc) - last).days)
        if days >= 7:
            return f"Inactive for {days} days"
        return "Active within 24 hours" if not days else f"Last active {days}d ago"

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
        settings = load()
        g.configured = settings["destinations"]
        g.retention = settings.get("retention", 30)
        g.options = {row["id"]: row for row in g.configured
                     if row["id"] in g.phone["allowed"]}
        if request.endpoint == "backup.destinations" and request.args.get("access") == "1":
            return
        if request.endpoint in ("backup.copy_hashes", "backup.media_digest", "backup.media_index", "backup.image_details", "backup.folders", "backup.verify", "backup.list_files", "backup.preview", "backup.video", "backup.original"):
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
        items = []
        detailed = request.args.get("access") == "1" and request.args.get("storage") == "1"
        uploads = read()["phones"].get(g.key, {}).get("uploads", {}) if detailed else {}
        for key, row in g.options.items():
            item = {"id": key, "label": row["label"]}
            if request.args.get("access") == "1":
                info = storage_access(root, root / row["path"])
                summary = uploads.get(key)
                if detailed and (summary or info["free_bytes"] is not None):
                    item["storage"] = dict(free=info["free_bytes"], total=info.get("capacity_bytes"),
                                           low=info.get("low", False), uploads=summary)
                if key in g.phone.get("manage", []):
                    item["bin"] = dict(days=g.retention, purge=key in g.phone.get("purge", []))
                    if detailed and request.args.get("overview") == "1" and info["readable"]:
                        g.row = row
                        try:
                            item["bin"].update(bin_totals())
                        except Exception:
                            app.logger.exception("Recycle bin totals unavailable")
                item["access"] = dict(readable=info["readable"], writable=info["writable"],
                                      subfolders=key in g.phone.get("subfolders", []))
            items.append(item)
        return {"destinations": items}

    @api.get("/device")
    def device():
        return {"paths": True, "subfolders": [key for key in g.options if key in g.phone.get("subfolders", [])],
                "device_id": g.key, "name": g.phone["name"],
                **{k: v for k, v in g.stats.items() if k != "uploads"}}

    def directory(identifier):
        if not isinstance(identifier, str) or identifier not in g.options:
            abort(403)
        g.row = g.options[identifier]
        path = g.row["path"]
        try:
            return existing_folder(root, "" if path == "." else path)
        except ValueError:
            abort(409, "Destination unavailable.")

    def permitted(path):
        base = root / g.row["path"]
        if path != base and g.row["id"] not in g.phone.get("subfolders", []):
            return False
        for row in g.configured:
            boundary = root / row["path"]
            if base in boundary.parents and (boundary == path or boundary in path.parents):
                return False
        return True

    def validate(name, nested):
        if not isinstance(name, str):
            abort(400)
        parts = name.split("/")
        if (len(parts) > (17 if nested else 1) or len(name.encode(errors="replace")) > 1280
                or len(name.rpartition("/")[0].encode(errors="replace")) > 1024
                or any(not safe_name(part) or part.startswith(".") or len(part.encode(errors="replace")) > 255
                       for part in parts)):
            abort(400, "Invalid relative path.")

    @api.teardown_request
    def close_handles(error):
        if "handles" in g:
            g.handles.close()

    def resolve_file(folder, name, create=False):
        parent = (folder / name).parent
        if not permitted(parent):
            abort(403)
        if "handles" not in g:
            g.handles = ExitStack()
            g.parents = {}
        if parent not in g.parents:
            try:
                handle = g.handles.enter_context(anchored(root, parent, create))
            except FileNotFoundError:
                if not create:
                    return None
                abort(409)
            except OSError:
                abort(409, "Folder unavailable or unsafe.")
            # Keep the directory descriptor pinned until this request finishes on Linux.
            g.parents[parent] = Path("/proc/self/fd") / str(handle) if isinstance(handle, int) else handle
        return g.parents[parent] / name.split("/")[-1]

    def body():
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400)
        return data

    @api.route("/folders", methods=["GET", "POST"])
    def folders():
        request.max_content_length = 16 * 1024
        creating = request.method == "POST"
        data = body() if creating else request.args
        base = directory(data.get("destination_id"))
        relative = data.get("folder", "")
        if not isinstance(relative, str):
            abort(400)
        if relative:
            validate(relative + "/x", True)
        parent = base / relative
        if not permitted(parent):
            abort(403)
        granted = g.row["id"] in g.phone.get("subfolders", [])
        if not granted:
            if creating:
                abort(403)
            return dict(folder="", children=[], allowed=False, total=0)
        try:
            with anchored(root, parent) as handle:
                if creating:
                    name = data.get("name")
                    validate(name, False)
                    if name != name.strip() or name.endswith(".") or any(c in name for c in '<>"|?*'):
                        abort(400)
                    child = f"{relative}/{name}" if relative else name
                    validate(child + "/x", True)
                    if not permitted(base / child):
                        abort(403)
                    if isinstance(handle, int):
                        os.mkdir(name, mode=0o750, dir_fd=handle)
                    else:
                        (handle / name).mkdir()
                    return dict(folder=child), 201

                offset = request.args.get("offset", 0, type=int)
                if offset < 0:
                    abort(400)
                children = []
                with os.scandir(handle) as entries:
                    for item in entries:
                        name = item.name
                        path = f"{relative}/{name}" if relative else name
                        if (not safe_name(name) or name.startswith(".") or not name.strip()
                                or len(name.encode()) > 255 or len(path.encode()) > 1024
                                or path.count("/") >= 16 or not permitted(parent / name)):
                            continue
                        if item.is_dir(follow_symlinks=False) and not getattr(item, "is_junction", lambda: False)():
                            children.append(name)
                children.sort(key=lambda name: (name.casefold(), name))
                return dict(folder=relative, allowed=True, total=len(children),
                            children=children[offset:offset + 100])
        except (FileExistsError, FileNotFoundError, NotADirectoryError):
            abort(409, "Name taken or parent unavailable.")

    def regular(path):
        if path is None:
            return False
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
            abort(409, "Filename conflicts with a folder or link.")
        return path.is_file()

    def stamp(path):
        info = path.stat(follow_symlinks=False)
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    digests = DigestCache()

    def identical(path, entry, verification=False, incremental=False):
        before = stamp(path)
        if before[2] != entry["size"]:
            return False
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            current = os.fstat(stream.fileno())
            if current.st_nlink != 1 or (current.st_dev, current.st_ino) != before[:2]:
                abort(409)
            if verification:
                actual, hit = digests.read(stream, reuse=incremental)
                if hit:
                    g.hash_hits += 1
            else:
                actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if stamp(path) != before:
            abort(409, "File changed during verification.")
        if actual != entry["sha256"]:
            return False
        entry["verified"] = before
        return True

    def alternate(name, digest):
        prefix, sep, name = name.rpartition("/")
        stem, ext = os.path.splitext(name)
        if len(ext.encode()) > 32:
            stem, ext = name, ""
        suffix = f" (HomeCloud {digest[:16]}){ext}"
        return prefix + sep + stem.encode()[:255 - len(suffix.encode())].decode(errors="ignore") + suffix

    @api.post("/files/verify")
    def verify():
        # Never create or replace a pending upload, checkpoint or activity record.
        request.max_content_length = 3 * 1024 * 1024
        data = body()
        folder = directory(data.get("destination_id"))
        rows, mode = data.get("files"), data.get("mode")
        if mode not in ("size", "sha256") or not isinstance(rows, list) or not 1 <= len(rows) <= 500:
            abort(400)
        incremental = mode == "sha256" and data.get("incremental") is True
        g.hash_hits = 0
        results = []
        for row in rows:
            if not isinstance(row, dict):
                abort(400)
            name, size = row.get("name"), row.get("size")
            validate(name, data.get("paths") is True)
            if type(size) is not int or not 0 < size <= 64 * 1024**3:
                abort(400)
            path = resolve_file(folder, name)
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
                other = resolve_file(folder, alternate(name, digest))
                candidate = other is not None and not other.is_symlink() and other.exists() and other.stat().st_nlink == 1 and other.is_file()
                if candidate and identical(other, entry, True, incremental):
                    status = "alternate"
                elif exists and identical(path, entry, True, incremental):
                    status = "verified"
                elif excluded(alternate(name, digest) if exists else name, digest, repair=True):
                    status = "blocked"
                elif exists and (candidate or other.is_symlink() or other.exists()):
                    status = "blocked"
            results.append(status)
        reply = {"mode": mode, "results": results}
        if incremental:
            reply["cached"] = g.hash_hits
        return reply

    @api.post("/files/repair")
    def repair():
        return check(repairing=True)

    @api.post("/files/check")
    def check(repairing=False):
        request.max_content_length = 3 * 1024 * 1024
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
            validate(name, data.get("paths") is True and mode == "sha256")
            if name in entries:
                abort(400, "Invalid or repeated filename.")
            if type(size) is not int or not 0 < size <= 64 * 1024**3:
                abort(400, "Invalid file size.")
            if modified is not None and (type(modified) is not int or not 0 <= modified <= 9223372036854):
                abort(400, "Invalid modification time.")
            entry = dict(size=size, modified=modified, target=name)
            path = resolve_file(folder, name)
            exists = regular(path)
            if mode:
                digest = item.get("sha256")
                if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
                    abort(400, "Expected a SHA-256 digest.")
                entry["sha256"] = digest
                if exists and not identical(path, entry):
                    entry["target"] = alternate(name, digest)
                    other = resolve_file(folder, entry["target"])
                    exists = regular(other)
                    if exists and not identical(other, entry):
                        abort(409, "Conflict copy name already occupied.")
            if entry["target"] in targets:
                abort(409, "Two files resolve to the same name.")
            targets.add(entry["target"])
            if not exists and excluded(entry["target"], entry.get("sha256"), repairing):
                if not mode or repairing or data.get("bin_aware") is not True:
                    abort(409, "File protected by recycle bin.")
                entry["status"] = "excluded"
            else:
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
        if entry["status"] == "excluded" or excluded(entry["target"], entry.get("sha256"), job["repairing"]):
            abort(409, "File protected by recycle bin.")
        target = resolve_file(job["folder"], entry["target"], create=True)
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
        if shutil.disk_usage(target.parent).free < size:
            return {"error": "Insufficient free space."}, 507
        stage = None
        try:
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".homecloud-",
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
            summary = g.stats.setdefault("uploads", {}).setdefault(
                g.row["id"], dict(files=0, size=0, since=utc()))
            summary["files"] += 1
            summary["size"] += size
            event("Uploaded", entry["target"])
            return {"status": "uploaded"}, 201
        finally:
            if stage:
                os.unlink(stage)

    @api.post("/backup/complete")
    def complete():
        job = get_batch(body().get("batch_id"))
        for name, item in job["entries"].items():
            if item["status"] == "excluded":
                if not excluded(item["target"], item["sha256"]):
                    abort(409)
                continue
            path = resolve_file(job["folder"], item["target"])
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

    excluded, bin_totals = register_bin(app, load, api, root, config, directory, validate, permitted, resolve_file, regular, event, body, digests)
    register_browser(api, root, directory, safe_name, validate, permitted, digests)
    app.register_blueprint(api)
