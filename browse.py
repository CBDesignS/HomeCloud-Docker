"""Read-only media browser. All requests pass through the device API's HTTPS and token checks."""
from contextlib import contextmanager
from io import BytesIO
import json
import hashlib
import math
import time
import os
from collections import OrderedDict
from pathlib import Path
import stat
import shutil

from flask import Response, abort, request, stream_with_context
from PIL import Image, ImageOps


def kind(name):
    suffix = Path(name).suffix.lower()
    if suffix in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp"):
        return "image"
    if suffix in (".mp4", ".m4v", ".webm", ".mov", ".mkv", ".3gp"):
        return "video"
    return "file"


@contextmanager
def anchored(root, path, create=False):
    # Linux container: walk each component without following links, including
    # a directory replaced between the settings check and opening the file.
    if os.name != "posix":
        for folder in reversed([path, *path.parents]):
            if root not in folder.parents:
                continue
            if folder.is_symlink() or getattr(folder, "is_junction", lambda: False)():
                abort(409)
            if create:
                folder.mkdir(exist_ok=True)
            if not folder.is_dir():
                raise FileNotFoundError
        yield path
        return
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root, flags)
    try:
        for part in path.relative_to(root).parts:
            if create:
                try:
                    os.mkdir(part, 0o750, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def coordinates(tags):
    # Only decimal coordinates, only when requested. Reject malformed GPS records.
    try:
        gps = tags.get_ifd(34853)

        def axis(key, positive, negative, limit):
            ref = gps[key]
            if isinstance(ref, bytes):
                ref = ref.decode("ascii")
            deg, minutes, seconds = map(float, gps[key + 1])
            if ref not in (positive, negative) or not (deg >= 0 and 0 <= minutes < 60 and 0 <= seconds < 60):
                raise ValueError
            value = deg + minutes / 60 + seconds / 3600
            if not math.isfinite(value) or value > limit:
                raise ValueError
            return round(value if ref == positive else -value, 6)

        return dict(latitude=axis(1, "N", "S", 90), longitude=axis(3, "E", "W", 180))
    except (KeyError, TypeError, ValueError, ArithmeticError, OSError, SyntaxError, AttributeError):
        return {}


def version(info):
    # Windows fstat and lstat can report different creation/change times after linking.
    base = f"{info.st_mtime_ns:x}-{info.st_size:x}-{info.st_ino:x}"
    return base + (f"-{info.st_ctime_ns:x}" if os.name == "posix" else "")


class DigestCache:
    """Per-worker, bounded metadata hints. Never used for writes or repairs."""
    def __init__(self, limit=25000, lifetime=86400):
        self.entries = OrderedDict()
        self.limit = limit
        self.lifetime = lifetime

    @staticmethod
    def key(info):
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    def read(self, stream, reuse):
        before = os.fstat(stream.fileno())
        key = self.key(before)
        now = time.monotonic()
        saved = self.entries.get(key) if reuse and before.st_ino else None
        hit = saved is not None and 0 <= now - saved[0] < self.lifetime
        digest = saved[1] if hit else hashlib.file_digest(stream, "sha256").hexdigest()
        after = os.fstat(stream.fileno())
        if self.key(after) != key or after.st_nlink != 1:
            abort(409, "File changed while checking.")
        if before.st_ino:
            if not hit:
                self.entries[key] = (now, digest)
            self.entries.move_to_end(key)
            if len(self.entries) > self.limit:
                self.entries.popitem(last=False)
        return digest, hit


def register_browser(api, root, directory, safe_name, validate, permitted, digests=None):
    digests = digests or DigestCache()
    def selected():
        folder = directory(request.args.get("destination_id"))
        relative = request.args.get("folder", "")
        if relative:
            validate(relative + "/x", True)
            folder = folder / relative
            if not permitted(folder):
                abort(403)
        return folder

    def visible(name):
        return safe_name(name) and not name.startswith(".") and len(name.encode("utf8")) <= 255

    @contextmanager
    def opened(expected):
        folder = selected()
        name = request.args.get("name", "")
        if not visible(name) or (expected is not None and kind(name) != expected):
            abort(400)
        with anchored(root, folder) as parent:
            try:
                if isinstance(parent, int):
                    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
                else:
                    path = parent / name
                    if path.is_symlink() or not path.is_file():
                        abort(404)
                    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
            except OSError:
                abort(404)
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    abort(404)
                if request.args.get("version") != version(info):
                    abort(409, "File changed. Refresh the list.")
                with os.fdopen(fd, "rb", closefd=False) as stream:
                    yield stream, info.st_size
            finally:
                os.close(fd)


    @api.get("/files")
    def list_files():
        folder = selected()
        offset = request.args.get("offset", 0, type=int)
        order = request.args.get("sort", "date")
        if offset < 0 or order not in ("date", "name"):
            abort(400)
        rows = []
        folders = []
        with anchored(root, folder) as parent, os.scandir(parent) as entries:
            # Measure the authorised destination's volume, not the container root.
            # Storage statistics are optional so unavailable metrics never block browsing.
            storage = {}
            if offset == 0:
                try:
                    if isinstance(parent, int):
                        fs = os.fstatvfs(parent)
                        total, free = fs.f_blocks * fs.f_frsize, fs.f_bavail * fs.f_frsize
                    else:
                        total, _, free = shutil.disk_usage(parent)
                    if 0 <= free <= total and total > 0:
                        storage = dict(capacity_bytes=total, available_bytes=free)
                except OSError:
                    pass
            for item in entries:
                if not visible(item.name):
                    continue
                try:
                    info = item.stat(follow_symlinks=False) if isinstance(parent, int) else os.lstat(item.path)
                except FileNotFoundError:
                    continue
                if (stat.S_ISDIR(info.st_mode) and offset == 0 and request.args.get("paths") == "1"
                        and permitted(folder / item.name)
                        and len((request.args.get("folder", "") + "/" + item.name).lstrip("/").encode()) <= 1024
                        and len(request.args.get("folder", "").split("/")) <= 16):
                    folders.append(item.name)
                if stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                    rows.append(dict(name=item.name, size=info.st_size, kind=kind(item.name),
                                     modified_ms=info.st_mtime_ns // 1000000, version=version(info)))
        rows.sort(key=lambda row: (-row["modified_ms"] if order == "date" else 0,
                                   row["name"].casefold(), row["name"]))
        if request.args.get("paths") == "1":
            storage.update(folder=request.args.get("folder", ""), folders=sorted(folders, key=str.casefold))
        return {**storage, "total": len(rows), "bytes": sum(row["size"] for row in rows),
                "files": rows[offset:offset + 100]}

    @api.get("/files/index")
    def media_index():
        # One pass over directory metadata. Never decode images or read file contents here.
        start = selected()
        prefix = request.args.get("folder", "")

        def lines():
            pending = [(start, prefix)]
            count = folders = 0
            chunk = bytearray()
            while pending:
                folder, relative = pending.pop()
                try:
                    with anchored(root, folder) as parent, os.scandir(parent) as entries:
                        for item in entries:
                            if not visible(item.name) or not item.name.strip():
                                continue
                            info = item.stat(follow_symlinks=False) if isinstance(parent, int) else os.lstat(item.path)
                            if stat.S_ISDIR(info.st_mode):
                                child = folder / item.name
                                path = f"{relative}/{item.name}" if relative else item.name
                                if (permitted(child) and path.count("/") < 16 and len(path.encode()) <= 1024
                                        and not getattr(item, "is_junction", lambda: False)()):
                                    folders += 1
                                    if folders > 5000:
                                        yield b'{"error":"limit"}\n'
                                        return
                                    pending.append((child, path))
                            elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                                count += 1
                                if count > 25000:
                                    yield b'{"error":"limit"}\n'
                                    return
                                row = dict(folder=relative, name=item.name, size=info.st_size, kind=kind(item.name),
                                           modified_ms=info.st_mtime_ns // 1000000, version=version(info))
                                chunk.extend(json.dumps(row, separators=(",", ":")).encode() + b"\n")
                                if len(chunk) >= 32768:
                                    yield bytes(chunk)
                                    chunk.clear()
                except OSError:
                    yield b'{"error":"unavailable"}\n'
                    return
            if chunk:
                yield bytes(chunk)
            yield (json.dumps(dict(total=count, folders=folders)) + "\n").encode()

        return Response(stream_with_context(lines()), mimetype="application/x-ndjson",
                        headers={"Cache-Control": "no-store"})

    @api.get("/files/digest")
    def media_digest():
        with opened(None) as (stream, _):
            if kind(request.args["name"]) not in ("image", "video"):
                abort(400)
            digest, hit = digests.read(stream, reuse=True)
            if version(os.fstat(stream.fileno())) != request.args["version"]:
                abort(409)
            return dict(version=request.args["version"], sha256=digest, cached=hit)

    @api.get("/files/details")
    def image_details():
        with opened("image") as (stream, _):
            try:
                with Image.open(stream, formats=["JPEG", "PNG", "GIF", "WEBP", "BMP", "AVIF"]) as image:
                    result = dict(width=image.width, height=image.height, format=image.format)
                    # Never return raw EXIF or device serial numbers.
                    try:
                        tags = image.getexif()
                        if request.args.get("location") == "1" and 34853 in tags:
                            result.update(coordinates(tags))
                        extra = tags.get_ifd(34665) if 34665 in tags else {}
                        if tags.get(274) in (5, 6, 7, 8):
                            result.update(width=image.height, height=image.width)
                        for key, tag in (("make", 271), ("model", 272), ("taken", 36867),
                                         ("lens", 42036), ("iso", 34855), ("exposure", 33434),
                                         ("aperture", 33437), ("focal", 37386)):
                            value = extra.get(tag, tags.get(tag))
                            if isinstance(value, str):
                                value = value.strip()[:120]
                                if value and value.isprintable():
                                    result[key] = value
                            elif value is not None and key in ("iso", "exposure", "aperture", "focal"):
                                number = float(value)
                                if 0 < number < 10000000:
                                    result[key] = number
                    except (OSError, ValueError, TypeError, SyntaxError, ArithmeticError):
                        pass
            except (OSError, ValueError, Image.DecompressionBombError):
                abort(415)
            if version(os.fstat(stream.fileno())) != request.args["version"]:
                abort(409)
            return result

    # One worker, bounded in-memory JPEG cache. Always authorise and open before lookup.
    thumbs = OrderedDict()
    thumb_bytes = 0

    @api.get("/files/preview")
    def preview():
        nonlocal thumb_bytes
        edge = 2048 if request.args.get("size") == "large" else 320
        with opened("image") as (stream, _):
            info = os.fstat(stream.fileno())
            key = (info.st_dev, info.st_ino, info.st_ctime_ns, version(info))
            if edge == 320 and key in thumbs:
                thumbs.move_to_end(key)
                return Response(thumbs[key], mimetype="image/jpeg", headers={"X-Content-Type-Options": "nosniff"})
            try:
                with Image.open(stream, formats=["JPEG", "PNG", "GIF", "WEBP", "BMP", "AVIF"]) as image:
                    if image.width * image.height > 55000000:
                        abort(413)
                    image.draft("RGB", (edge, edge))
                    image.thumbnail((edge, edge))
                    output = BytesIO()
                    frame = ImageOps.exif_transpose(image).convert("RGB")
                    frame.info.clear()
                    frame.save(output, "JPEG", quality=88)
            except (OSError, ValueError, Image.DecompressionBombError):
                abort(415, "No preview available.")
            if version(os.fstat(stream.fileno())) != request.args["version"]:
                abort(409)
            jpeg = output.getvalue()
            if edge == 320:
                thumbs[key] = jpeg
                thumb_bytes += len(jpeg)
                while thumb_bytes > 8 * 1024 * 1024 or len(thumbs) > 512:
                    thumb_bytes -= len(thumbs.popitem(last=False)[1])
        return Response(jpeg, mimetype="image/jpeg", headers={"X-Content-Type-Options": "nosniff"})

    @api.get("/files/video")
    def video():
        return read_range("video", 1024 * 1024)

    @api.get("/files/original")
    def original():
        return read_range(None, 4 * 1024 * 1024)

    def read_range(expected, limit):
        with opened(expected) as (stream, size):
            if size == 0 and expected is None and "Range" not in request.headers:
                return Response(b"", mimetype="application/octet-stream",
                                headers={"X-Content-Type-Options": "nosniff"})
            requested = request.range
            span = requested.range_for_length(size) if requested else None
            if not span or span[1] - span[0] > limit:
                abort(416)
            start, stop = span
            stream.seek(start)
            chunk = stream.read(stop - start)
            if len(chunk) != stop - start or version(os.fstat(stream.fileno())) != request.args["version"]:
                abort(409)
        return Response(chunk, status=206, mimetype="application/octet-stream", headers={
            "Content-Range": f"bytes {start}-{stop - 1}/{size}", "Accept-Ranges": "bytes",
            "X-Content-Type-Options": "nosniff"})


def storage_access(root, path, probe=False):
    """Only an explicit administrator probe creates files."""
    import tempfile
    from werkzeug.exceptions import Conflict

    result = dict(readable=False, writable=False, free_bytes=None)
    try:
        with anchored(root, path) as handle:
            folder = Path("/proc/self/fd") / str(handle) if isinstance(handle, int) else handle
            with os.scandir(handle) as entries:
                next(entries, None)
            result["readable"] = os.access(folder, os.R_OK | os.X_OK)
            result["writable"] = os.access(folder, os.W_OK | os.X_OK)
            try:
                usage = shutil.disk_usage(folder)
                result["free_bytes"] = usage.free
                result["capacity_bytes"] = usage.total
                result["low"] = usage.total > 0 and usage.free * 10 <= usage.total
            except OSError:
                pass
            if probe and result["readable"] and result["writable"]:
                stream = tempfile.NamedTemporaryFile(dir=folder, prefix=".hc-check-", delete=False)
                source = Path(stream.name)
                try:
                    with stream:
                        stream.write(b"HomeCloud")
                    link = source.with_suffix(".link")
                    os.link(source, link)
                    try:
                        if not source.samefile(link):
                            raise OSError
                        result["verified"] = True
                    finally:
                        link.unlink()
                finally:
                    source.unlink()
    except (OSError, Conflict):
        result["verified"] = False
    return result


def measure_folder(root, start, boundaries):
    """Count visible regular files without crossing another configured root."""
    import time
    from werkzeug.exceptions import Conflict

    deadline = time.monotonic() + 3
    pending = [start]
    result = dict(files=0, size=0, partial=False)
    remaining = 50000
    while pending:
        folder = pending.pop()
        try:
            with anchored(root, folder) as handle, os.scandir(handle) as entries:
                for entry in entries:
                    remaining -= 1
                    if remaining < 0 or time.monotonic() >= deadline:
                        result["partial"] = True
                        return result
                    if entry.name.startswith(".") or entry.is_symlink():
                        continue
                    child = folder / entry.name
                    if child in boundaries or getattr(child, "is_junction", lambda: False)():
                        continue
                    info = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(child)
                    elif stat.S_ISREG(info.st_mode):
                        result["files"] += 1
                        result["size"] += info.st_size
        except (OSError, Conflict):
            result["partial"] = True
    return result
