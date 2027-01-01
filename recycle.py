"""Single-worker recycle bin. Metadata lives in config, file data stays on its drive."""
from contextlib import closing, contextmanager
import hashlib
from functools import wraps
import threading
import os
from pathlib import Path
import sqlite3
import stat
import time
from uuid import uuid4

from flask import abort, g, request
from werkzeug.exceptions import HTTPException
from browse import anchored, version


def register_bin(app, load, api, root, config, directory, validate, permitted, resolve_file, regular, event, body, digests):
    location = config / "recycle.sqlite3"

    lock = threading.RLock()

    def serialized(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            with lock:
                return fn(*args, **kwargs)
        return wrapped

    def db():
        if "recycle" not in g:
            conn = sqlite3.connect(location, isolation_level=None)
            conn.row_factory = sqlite3.Row
            g.recycle = conn
            conn.execute("""CREATE TABLE IF NOT EXISTS bin(
                id TEXT PRIMARY KEY, base TEXT, name TEXT, digest TEXT, size INTEGER,
                created INTEGER, expires INTEGER, gone INTEGER DEFAULT 0)""")
            conn.execute("CREATE INDEX IF NOT EXISTS excluded ON bin(base,name,digest)")
            conn.execute("""CREATE TABLE IF NOT EXISTS bin_history(
                seq INTEGER PRIMARY KEY, base TEXT, name TEXT, size INTEGER,
                actor TEXT, action TEXT, happened INTEGER)""")
        return g.recycle

    def audit(name, size, action, scheduled=False):
        actor = "Scheduled cleanup" if scheduled else g.phone["name"]
        db().execute("INSERT INTO bin_history(base,name,size,actor,action,happened) VALUES(?,?,?,?,?,?)",
                     (g.row["path"], name, size, actor, action, int(time.time())))
        db().execute("DELETE FROM bin_history WHERE seq <= (SELECT max(seq)-2000 FROM bin_history)")
        if not scheduled:
            event(action, name)

    @api.teardown_request
    def close(error):
        if "recycle" in g:
            g.recycle.close()

    def excluded(name, digest, repair=False):
        if not location.exists():
            return False
        if digest is None:
            return db().execute("SELECT 1 FROM bin WHERE base=? AND name=? LIMIT 1",
                                (g.row["path"], name)).fetchone() is not None
        row = db().execute("SELECT min(gone) FROM bin WHERE base=? AND name=? AND digest=?",
                           (g.row["path"], name, digest)).fetchone()[0]
        return row is not None and not (repair and row == 1)

    def grant(key):
        folder = directory(key)
        if key not in g.phone.get("manage", []):
            abort(403)
        return folder

    @contextmanager
    def slot(folder, name, identifier, create=False):
        parent = (folder / name).parent
        if not permitted(parent):
            abort(403)
        with anchored(root, parent) as handle:
            base = Path("/proc/self/fd") / str(handle) if isinstance(handle, int) else handle
            vault = base / ".homecloud-bin"
            if create:
                vault.mkdir(mode=0o700, exist_ok=True)
            if vault.is_symlink() or getattr(vault, "is_junction", lambda: False)():
                abort(409)
            if os.name == "posix":
                fd = os.open(vault, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
                try:
                    info = os.fstat(fd)
                    if info.st_uid != os.geteuid() or info.st_mode & 0o077:
                        abort(409, "Bin must be private.")
                    yield Path("/proc/self/fd") / str(fd) / identifier
                finally:
                    os.close(fd)
            else:
                yield vault / identifier

    def fingerprint(path, expected=None, scan=False):
        if not regular(path):
            abort(409)
        before = path.lstat()
        if expected != version(before) and expected is not None:
            abort(409)
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or version(info) != version(before):
                abort(409)
            if scan:
                digest = digests.read(stream, reuse=True)
            else:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if version(path.lstat()) != version(before):
            abort(409)
        return before, digest

    def reference(row):
        if not isinstance(row, dict) or not isinstance(row.get("version"), str) or not row["version"]:
            abort(400)
        folder = directory(row.get("destination_id"))
        validate(row.get("name"), True)
        return resolve_file(folder, row["name"])

    @api.post("/files/copies")
    def copy_hashes():
        request.max_content_length = 256 * 1024
        rows = body().get("files")
        if not isinstance(rows, list) or not 1 <= len(rows) <= 64:
            abort(400)
        results = []
        for row in rows:
            path = reference(row)
            info, (digest, cached) = fingerprint(path, row["version"], scan=True)
            results.append(dict(version=version(info), sha256=digest, cached=cached))
        return dict(files=results)

    @api.post("/bin/duplicate")
    @serialized
    def recycle_duplicate():
        return move_to_bin(duplicate=True)

    @api.post("/bin/move")
    @serialized
    def move_to_bin(duplicate=False):
        data = body()
        folder = grant(data.get("destination_id"))
        name = data.get("name")
        validate(name, True)
        if not data.get("version"):
            abort(400)
        source = resolve_file(folder, name)
        info, digest = fingerprint(source, data["version"])
        if duplicate:
            # Never rely on a cached hash or on the phone's comparison for a move.
            keep = data.get("keep")
            keeper = reference(keep)
            other, exact = fingerprint(keeper, keep["version"])
            if os.path.samestat(info, other) or digest != exact or info.st_size != other.st_size:
                abort(409, "Choose two distinct identical files.")
            # Restore the source scope for permissions, history and exclusions.
            grant(data["destination_id"])
            if version(keeper.lstat()) != keep["version"]:
                abort(409)
        ident = uuid4().hex
        now = int(time.time())
        expires = now + g.retention * 86400
        with slot(folder, name, ident, True) as target:
            # Record the original name before detaching it. Never replace an existing file.
            db().execute("INSERT INTO bin VALUES(?,?,?,?,?,?,?,0)",
                         (ident, g.row["path"], name, digest, info.st_size, now, expires))
            try:
                if version(source.lstat()) != data["version"]:
                    abort(409)
                os.link(source, target, follow_symlinks=False)
            except (OSError, HTTPException):
                db().execute("DELETE FROM bin WHERE id=?", (ident,))
                raise
            try:
                linked = target.lstat()
                if (not os.path.samestat(info, linked) or linked.st_size != info.st_size
                        or linked.st_mtime_ns != info.st_mtime_ns or linked.st_nlink != 2
                        or not os.path.samestat(linked, source.lstat())):
                    abort(409)
                source.unlink()
            except (OSError, HTTPException):
                if source.exists() and os.path.samestat(source.lstat(), target.lstat()):
                    target.unlink()
                    db().execute("DELETE FROM bin WHERE id=?", (ident,))
                raise
        audit(name, info.st_size, "Moved to recycle bin")
        return dict(id=ident, expires=expires)

    def remove(row, folder, action):
        name = row["name"]
        with slot(folder, name, row["id"]) as stored:
            info, digest = fingerprint(stored)
            if digest != row["digest"] or version(stored.lstat()) != version(info):
                abort(409)
            if action == "restore":
                target = resolve_file(folder, name)
                try:
                    os.link(stored, target, follow_symlinks=False)
                except FileExistsError:
                    abort(409, "Restore would replace a file.")
                stored.unlink()
                db().execute("DELETE FROM bin WHERE id=?", (row["id"],))
                audit(name, row["size"], "Restored from recycle bin")
            else:
                stored.unlink()
                db().execute("UPDATE bin SET gone=1 WHERE id=?", (row["id"],))
                audit(name, row["size"], "Deleted permanently" if action == "purge" else "Retention expired",
                      scheduled=action == "expire")

    @api.post("/bin/action")
    @serialized
    def bin_action():
        data = body()
        folder = grant(data.get("destination_id"))
        action = data.get("action")
        if action not in ("restore", "purge") or not isinstance(data.get("id"), str):
            abort(400)
        if action == "purge" and (g.row["id"] not in g.phone.get("purge", [])
                                  or data.get("confirm") != "DELETE"):
            abort(403)
        row = db().execute("SELECT * FROM bin WHERE id=? AND base=? AND gone=0",
                           (data["id"], g.row["path"])).fetchone()
        if not row:
            abort(409)
        remove(row, folder, action)
        return dict(ok=True)

    def visible(folder, gone=0):
        rows = db().execute("SELECT * FROM bin WHERE base=? AND gone=? ORDER BY created DESC,id",
                            (g.row["path"], gone))
        return [row for row in rows if permitted((folder / row["name"]).parent)]

    def snapshot(rows):
        return hashlib.sha256("".join(row["id"] for row in rows).encode()).hexdigest()

    @api.post("/bin/manage")
    @serialized
    def manage():
        data = body()
        folder = grant(data.get("destination_id"))
        action = data.get("action")
        if action == "allow":
            if data.get("confirm") != "ALLOW" or not isinstance(data.get("id"), str):
                abort(400)
            row = db().execute("SELECT * FROM bin WHERE base=? AND id=? AND gone=1",
                               (g.row["path"], data["id"])).fetchone()
            if not row or not permitted((folder / row["name"]).parent):
                abort(409)
            db().execute("DELETE FROM bin WHERE base=? AND name=? AND digest=? AND gone=1",
                         (row["base"], row["name"], row["digest"]))
            audit(row["name"], row["size"], "Backup allowed again")
            return dict(ok=True)
        if action not in ("restore", "empty"):
            abort(400)
        rows = visible(folder)
        if action == "empty":
            if g.row["id"] not in g.phone.get("purge", []) or data.get("confirm") != "EMPTY":
                abort(403)
            if not rows or snapshot(rows) != data.get("snapshot"):
                abort(409)
        else:
            ids = data.get("ids")
            if (not isinstance(ids, list) or not 1 <= len(ids) <= 25
                    or not all(isinstance(i, str) for i in ids) or len(set(ids)) != len(ids)):
                abort(400)
            rows = [row for row in rows if row["id"] in ids]
            if len(rows) != len(ids):
                abort(409)
        failed = []
        completed = 0
        # Bound request duration on large bins. More items require a fresh preview.
        deadline = time.monotonic() + 90
        for row in rows:
            if time.monotonic() >= deadline:
                break
            try:
                remove(row, folder, "restore" if action == "restore" else "purge")
                completed += 1
            except (OSError, HTTPException):
                failed.append(row["id"])
        return dict(completed=completed, remaining=len(rows)-completed, failed=len(failed))

    @api.post("/bin/list")
    @serialized
    def list_bin():
        data = body()
        folder = grant(data.get("destination_id"))
        offset = data.get("offset", 0)
        if type(offset) is not int or offset < 0:
            abort(400)
        view = data.get("view", "bin")
        if view == "history":
            entries = db().execute("SELECT * FROM bin_history WHERE base=? ORDER BY seq DESC", (g.row["path"],))
            items = [dict(id=str(r["seq"]), name=r["name"], size=r["size"], actor=r["actor"],
                          action=r["action"], created=r["happened"]) for r in entries
                     if permitted((folder / r["name"]).parent)]
        elif view in ("bin", "exclusions"):
            items = []
            expired = 0
            for row in visible(folder, int(view == "exclusions")):
                if "view" not in data and row["expires"] <= time.time() and expired < 10:
                    expired += 1
                    try:
                        remove(row, folder, "expire")
                        continue
                    except (OSError, HTTPException):
                        pass
                items.append({key: row[key] for key in ("id", "name", "size", "created", "expires")})
        else:
            abort(400)
        return dict(items=items[offset:offset + 25], total=len(items), management=True,
                    bytes=sum(r["size"] for r in items), snapshot=snapshot(items))

    def sweep():
        if not location.exists():
            return 0
        with app.app_context():
            try:
                g.configured = load()["destinations"]
                g.phone = {"subfolders": [row["id"] for row in g.configured]}
                cleaned = 0
                # Only configured roots are eligible. No directory tree scan.
                rows = db().execute("SELECT * FROM bin WHERE gone=0 AND expires<=? ORDER BY expires",
                                    (int(time.time()),)).fetchall()
                for row in rows:
                    if cleaned >= 50:
                        break
                    with lock:
                        g.configured = load()["destinations"]
                        match = next((r for r in g.configured if r["path"] == row["base"]), None)
                        if not match or not db().execute("SELECT 1 FROM bin WHERE id=? AND gone=0",
                                                        (row["id"],)).fetchone():
                            continue
                        g.row = match
                        try:
                            validate(row["name"], True)
                            remove(row, root / row["base"], "expire")
                            cleaned += 1
                        except (OSError, HTTPException):
                            app.logger.warning("Expired bin entry could not be removed")
                return cleaned
            finally:
                close(None)

    @app.context_processor
    def bin_totals():
        from flask import session
        if (not session.get("admin") or request.endpoint not in ("home", "measure")
                or not location.exists()):
            return {"bin_totals": {}}
        try:
            with closing(sqlite3.connect(location)) as conn:
                rows = conn.execute("SELECT base,count(*),sum(size) FROM bin WHERE gone=0 GROUP BY base")
                return {"bin_totals": {path: (count, size) for path, count, size in rows}}
        except sqlite3.Error:
            return {"bin_totals": {}}

    app.extensions["recycle_sweep"] = sweep
    if os.getenv("HC_BIN_SCHEDULE") == "1":
        def hourly():
            while True:
                time.sleep(3600)
                try:
                    sweep()
                except Exception:
                    app.logger.exception("Recycle bin cleanup deferred")
        threading.Thread(target=hourly, name="bin-expiry", daemon=True).start()
    def totals():
        folder = root / g.row["path"]
        files = size = 0
        if location.exists():
            with lock:
                rows = db().execute("SELECT name,size FROM bin WHERE base=? AND gone=0", (g.row["path"],))
                for row in rows:
                    if permitted((folder / row["name"]).parent):
                        files += 1
                        size += row["size"]
        return dict(files=files, bytes=size)

    return excluded, totals
