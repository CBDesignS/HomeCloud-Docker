"""One folder per page. All requests pass through the device API's HTTPS and token checks."""
from contextlib import contextmanager
from io import BytesIO
import os
from pathlib import Path
import stat
import shutil

from flask import Response, abort, request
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


def register_browser(api, root, directory, safe_name, validate, permitted):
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

    def version(info):
        return f"{info.st_mtime_ns:x}-{info.st_size:x}-{info.st_ino:x}"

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

    @api.get("/files/preview")
    def preview():
        edge = 2048 if request.args.get("size") == "large" else 320
        with opened("image") as (stream, _):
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
        return Response(output.getvalue(), mimetype="image/jpeg", headers={"X-Content-Type-Options": "nosniff"})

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
