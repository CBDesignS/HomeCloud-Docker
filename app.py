from browse import measure_folder, storage_access
from backups import register_backups
from bootstrap import SetupWindow
from discovery import configured
from devices import register_devices, qr_image
import json
import os
import secrets
import shutil
from pathlib import Path
from uuid import uuid4

from flask import Flask, abort, flash, redirect, render_template, request, session
from werkzeug.security import check_password_hash, generate_password_hash


def existing_folder(root, relative):
    target = root
    for part in relative.split("/") if relative else []:
        if not safe_name(part):
            raise ValueError("Choose a relative folder inside storage.")
        target = target / part
        if target.is_symlink() or getattr(target, "is_junction", lambda: False)() or not target.is_dir():
            raise ValueError("Choose an existing folder. Links are not supported.")
    return target


def destination(root, relative, new_folder):
    target = existing_folder(root, relative)
    if new_folder:
        if not safe_name(new_folder):
            raise ValueError("Enter a single new folder name without slashes.")
        target = target / new_folder
        try:
            target.mkdir(mode=0o750)
        except FileExistsError:
            raise ValueError("That name already exists. Select the folder instead.") from None
    if not os.access(target, os.R_OK | os.W_OK | os.X_OK):
        raise ValueError("The container needs read and write access to this folder.")
    return target.relative_to(root).as_posix()


def safe_name(name):
    return (name.casefold() != ".homecloud-bin" and name not in ("", ".", "..") and len(name) <= 255
            and name.isprintable() and not any(c in name for c in "/\\:"))


def create_app(config_dir="/config", storage_dir="/storage"):
    app = Flask(__name__)
    app.config.update(SESSION_COOKIE_NAME=os.getenv("HOMECLOUD_COOKIE", "session"),
                      SECRET_KEY=secrets.token_hex(32), SESSION_COOKIE_SECURE=True,
                      SESSION_COOKIE_SAMESITE="Strict", MAX_CONTENT_LENGTH=16384)
    config, root = Path(config_dir), Path(storage_dir)
    settings = config / "settings.json"
    setup = SetupWindow(settings)
    discovery = configured()
    if not settings.exists():
        discovery.update("setup", "HomeCloud Setup")

    @app.after_request
    def protect(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'; object-src 'none'")
        return response

    def save(record):
        temp = config / "settings.tmp"
        temp.write_text(json.dumps(record), encoding="utf-8")
        temp.replace(settings)

    @app.before_request
    def check_session():
        if request.endpoint == "pair_phone" or request.blueprint == "backup":
            return
        if request.method == "POST" and (
                not session.get("csrf") or request.form.get("csrf") != session["csrf"]):
            abort(400)
        if request.endpoint in ("folders", "storage", "check_storage", "measure") and not session.get("admin"):
            abort(403)

    @app.get("/setup/qr/<token>")
    def open_qr(token):
        viewer = setup.open_viewer(token)
        if not viewer:
            return render_template("setup_qr.html", seconds=0), 410
        session["setup_viewer"] = viewer
        return setup_qr()

    @app.get("/setup/qr")
    def setup_qr():
        image = setup.image(session.get("setup_viewer"))
        if not image:
            return render_template("setup_qr.html", seconds=0), 410
        return render_template("setup_qr.html", seconds=int(image[1]) + 1)

    @app.get("/setup/qr.png")
    def setup_png():
        image = setup.image(session.get("setup_viewer"))
        if not image:
            abort(410)
        return qr_image(image[0])

    @app.post("/storage/check")
    def check_storage():
        try:
            target = existing_folder(root, request.form["path"])
        except (OSError, ValueError):
            return {"verified": False}, 400
        result = storage_access(root, target, probe=True)
        return {"verified": result.get("verified", False)}

    @app.route("/folders", methods=["GET", "POST"])
    def folders():
        try:
            if request.method == "POST":
                name = request.form.get("new", "").strip()
                if not name:
                    raise ValueError("Enter a folder name.")
                return {"path": destination(root, request.form["path"], name)}, 201
            current = existing_folder(root, request.args.get("path", ""))
            children = sorted((p.name for p in current.iterdir()
                               if safe_name(p.name) and not p.is_symlink() and p.is_dir()),
                              key=str.casefold)
            return {"children": children, "access": storage_access(root, current)}
        except ValueError as exc:
            return {"error": str(exc)}, 400
        except OSError:
            return {"error": "Cannot access this folder. Check permissions."}, 400

    def load():
        record = json.loads(settings.read_text("utf-8"))
        if "folder" in record:
            record["destinations"] = [{"label": "Photos", "path": record.pop("folder")}]
        return record

    # Upgrade older settings once before serving the first request.
    if settings.exists():
        previous = load()
        missing = [row for row in previous["destinations"] if not row.get("id")]
        if missing:
            for row in missing:
                row["id"] = str(uuid4())
            save(previous)

    @app.post("/storage/measure")
    def measure():
        record = load()
        paths = {row["id"]: root / row["path"] for row in record["destinations"]}
        key = request.form.get("folder")
        if key not in paths:
            abort(404)
        report = measure_folder(root, paths[key], set(paths.values()))
        return dashboard(record, measurements={key: report})

    def dashboard(record, editing=False, error=None, measurements=None):
        free = None
        try:
            free = round(shutil.disk_usage(root).free / 2**30, 1)
        except OSError:
            error = error or "Storage is unavailable. Check the mount and permissions."
        volumes = {} if editing else {
            row["id"]: storage_access(root, root / row["path"]) for row in record["destinations"]
        }
        return render_template("dashboard.html", saved=record, editing=editing,
                               volumes=volumes, measurements=measurements or {},
                               free=free, error=error, csrf=session["csrf"]), 400 if error else 200

    @app.route("/storage", methods=["GET", "POST"])
    def storage():
        record = load()
        if request.method == "GET":
            return dashboard(record, True)
        labels = request.form.getlist("label")
        paths = request.form.getlist("path")
        ids = request.form.getlist("destination_id")
        if not len(labels) == len(paths) == len(ids) or request.form.get("action") != "save":
            abort(400)
        available = {row["id"] for row in record["destinations"]}
        rows = []
        for label, path, identifier in zip(labels, paths, ids):
            if identifier:
                if identifier not in available:
                    abort(400)
                available.remove(identifier)
            rows.append({"label": label.strip(), "path": path, "id": identifier})
        record["destinations"] = rows
        try:
            if not rows and request.form.get("guide"):
                raise ValueError("Choose at least one NAS folder before pairing.")
            if "retention" in request.form:
                days = request.form.get("retention", type=int)
                if days is None or not 1 <= days <= 365:
                    raise ValueError("Choose a bin retention of 1 to 365 days.")
                record["retention"] = days
            seen = set()
            for row in rows:
                label, path = row["label"], row["path"]
                if not label or len(label) > 64 or label.casefold() in seen:
                    raise ValueError("Give each destination a unique name of up to 64 characters.")
                seen.add(label.casefold())
                if not path:
                    raise ValueError("Choose a folder for each destination.")
                destination(root, "" if path == "." else path, "")
            for row in rows:
                if not row["id"]:
                    row["id"] = str(uuid4())
            save(record)
        except ValueError as exc:
            return dashboard(record, True, str(exc))
        except OSError:
            return dashboard(record, True, "Cannot save changes. Check storage and settings permissions.")
        flash("Storage settings saved.")
        return redirect("/devices?guide=1" if request.form.get("guide") else "/", code=303)

    @app.route("/", methods=["GET", "POST"])
    def home():
        csrf = session.setdefault("csrf", secrets.token_hex(24))
        form = request.form
        if request.method == "POST" and form.get("action") == "logout":
            session.clear()
            return redirect("/")
        saved = load() if settings.exists() else None
        unlocked = not saved and setup.remaining(session.get("setup_ticket"))
        error = None
        if request.method == "POST":
            user = form.get("user", "").strip()
            password = form.get("password", "")
            try:
                if saved is None and not unlocked:
                    ticket = setup.claim(form.get("code", "").strip())
                    if not ticket:
                        raise ValueError("Invalid, expired or used code. Check the latest HomeCloud logs.")
                    session["setup_ticket"] = ticket
                    return redirect("/")
                if saved is None:
                    name = form.get("name", "").strip()
                    if not (0 < len(name) <= 64 and 0 < len(user) <= 64):
                        raise ValueError("Enter a server name and administrator username.")
                    if len(password) < 12 or password != form.get("confirm"):
                        raise ValueError("Use at least 12 characters and match both passwords.")
                    record = dict(name=name, user=user, destinations=[],
                                  password_hash=generate_password_hash(password))
                    setup.finish(session.get("setup_ticket"), lambda: save(record))
                    discovery.update()
                elif not check_password_hash(saved["password_hash"], password) or user != saved["user"]:
                    raise ValueError("Incorrect username or password.")
                session.clear()
                session.update(admin=True, csrf=secrets.token_hex(24))
                return redirect("/")
            except ValueError as exc:
                error = str(exc)
            except OSError:
                error = "Cannot save setup. Check the mounted directories and their permissions."

        if saved and session.get("admin"):
            return dashboard(saved)
        return render_template("home.html", saved=saved, error=error, csrf=csrf,
                               unlocked=not saved and setup.remaining(session.get("setup_ticket"))), 400 if error else 200

    authenticate = register_devices(app, config, load, save, discovery)
    register_backups(app, root, config, load, authenticate, existing_folder, safe_name)
    return app
