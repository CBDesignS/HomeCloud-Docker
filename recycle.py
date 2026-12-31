"""Single-worker recycle bin. Metadata lives in config, file data stays on its drive."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import sqlite3
import stat
import time
from uuid import uuid4

from flask import abort, g, request
from werkzeug.exceptions import HTTPException
from browse import anchored, version


def register_bin(api, root, config, directory, validate, permitted, resolve_file, regular, event, body):
    location = config / "recycle.sqlite3"

    def db():
        if "recycle" not in g:
            conn = sqlite3.connect(location, isolation_level=None)
            conn.row_factory = sqlite3.Row
            g.recycle = conn
            conn.execute("""CREATE TABLE IF NOT EXISTS bin(
                id TEXT PRIMARY KEY, base TEXT, name TEXT, digest TEXT, size INTEGER,
                created INTEGER, expires INTEGER, gone INTEGER DEFAULT 0)""")
            conn.execute("CREATE INDEX IF NOT EXISTS excluded ON bin(base,name,digest)")
        return g.recycle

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

    def fingerprint(path, expected=None):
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
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if version(path.lstat()) != version(before):
            abort(409)
        return before, digest

    @api.post("/bin/move")
    def move_to_bin():
        data = body()
        folder = grant(data.get("destination_id"))
        name = data.get("name")
        validate(name, True)
        if not data.get("version"):
            abort(400)
        source = resolve_file(folder, name)
        info, digest = fingerprint(source, data["version"])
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
        event("Moved to recycle bin", name)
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
                event("Restored from recycle bin", name)
            else:
                stored.unlink()
                db().execute("UPDATE bin SET gone=1 WHERE id=?", (row["id"],))
                event("Deleted permanently" if action == "purge" else "Retention expired", name)

    @api.post("/bin/action")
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

    @api.post("/bin/list")
    def list_bin():
        data = body()
        folder = grant(data.get("destination_id"))
        offset = data.get("offset", 0)
        if type(offset) is not int or offset < 0:
            abort(400)
        items = []
        expired = 0
        rows = db().execute("SELECT * FROM bin WHERE base=? AND gone=0 ORDER BY created DESC,id",
                            (g.row["path"],)).fetchall()
        for row in rows:
            if not permitted((folder / row["name"]).parent):
                continue
            if row["expires"] <= time.time() and expired < 10:
                expired += 1
                try:
                    remove(row, folder, "expire")
                    continue
                except (OSError, HTTPException):
                    pass
            items.append({key: row[key] for key in ("id", "name", "size", "created", "expires")})
        return dict(items=items[offset:offset + 25], total=len(items))

    return excluded
