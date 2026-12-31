"""Local QR generation and password-free device registration (one web worker)."""
import hashlib
import hmac
import io
import json
import os
import secrets
import ssl
import threading
import time
from uuid import uuid4

import segno
from flask import Response, abort, redirect, render_template, request, session


def qr_image(payload):
    output = io.BytesIO()
    segno.make_qr(payload, error="m").save(output, kind="png", scale=8, border=4)
    return Response(output.getvalue(), mimetype="image/png")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def register_devices(app, config, load, save, discovery):
    # Pending codes deliberately expire on worker restart. Credentials persist.
    pending = {}
    lock = threading.Lock()
    path = config / "devices.json"

    def registry():
        return json.loads(path.read_text("utf-8")) if path.exists() else {}

    def write(devices):
        temp = config / "devices.tmp"
        temp.write_text(json.dumps(devices), encoding="utf-8")
        temp.replace(path)

    def prune():
        for key in list(pending):
            if pending[key]["until"] <= time.monotonic():
                del pending[key]

    def advertise(saved):
        if pending:
            discovery.update("pair", saved["name"], max(row["until"] for row in pending.values()))
        else:
            discovery.update()

    def fingerprint():
        pem = (config / "cert.pem").read_text("ascii")
        return hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()

    @app.route("/devices", methods=["GET", "POST"])
    def devices():
        if not session.get("admin"):
            abort(403)
        saved = load()
        options = {row["id"]: row["label"] for row in saved["destinations"]}
        owner = session["csrf"]
        error = None
        with lock:
            prune()
            phones = registry()
            if request.method == "POST":
                action = request.form.get("action")
                key = request.form.get("device", "")
                name = request.form.get("name", "").strip()
                ids = list(dict.fromkeys(request.form.getlist("allowed")))
                nested = [item for item in ids if item in request.form.getlist("subfolders")]
                manage = [key for key in ids if key in request.form.getlist("manage")]
                purge = [key for key in manage if key in request.form.getlist("purge")]
                if action == "cancel":
                    pending.pop(owner, None)
                    advertise(saved)
                elif action in ("pause", "resume") and key in phones:
                    phones[key]["paused"] = action == "pause"
                    write(phones)
                elif action == "revoke" and key in phones:
                    del phones[key]
                    write(phones)
                elif action in ("generate", "edit"):
                    if not name.isprintable() or not 1 <= len(name) <= 64:
                        error = "Enter a device name of up to 64 characters."
                    elif not ids or not set(ids).issubset(options):
                        error = "Select at least one available destination."
                    elif action == "generate":
                        if not saved.get("server_id"):
                            saved["server_id"] = str(uuid4())
                            save(saved)
                        pending[owner] = dict(name=name, allowed=ids, subfolders=nested, manage=manage, purge=purge,
                                              code=secrets.token_urlsafe(32),
                                              until=time.monotonic() + 300)
                        advertise(saved)
                    elif key in phones:
                        phones[key].update(name=name, allowed=ids, subfolders=nested, manage=manage, purge=purge)
                        write(phones)
                    else:
                        abort(400)
                else:
                    abort(400)
                if not error:
                    return redirect("/devices", code=303)
            invite = pending.get(owner)
            return render_template("dashboard.html", device_page=True, saved=saved,
                                   csrf=owner, error=error, options=options, phones=phones,
                                   invite=invite, remaining=int(invite["until"]-time.monotonic()) if invite else 0,
                                   discovery=discovery.status, preview=not request.is_secure), 400 if error else 200

    @app.get("/devices/qr")
    def qr():
        if not session.get("admin"):
            abort(403)
        if request.args.get("test") == "1":
            return qr_image("https://example.com/")
        with lock:
            prune()
            invite = pending.get(session["csrf"])
            if not invite:
                abort(410)
            saved = load()
            host = os.getenv("BIND_IP", "127.0.0.1")
            port = os.getenv("WEB_PORT", "8443")
            data = dict(v=1, server=saved["server_id"], name=saved["name"],
                        url=f"https://{host}:{port}", sha256=fingerprint(), code=invite["code"])
            return qr_image(json.dumps(data, separators=(",", ":")))

    @app.get("/devices/pending")
    def status():
        if not session.get("admin"):
            abort(403)
        with lock:
            prune()
            return {"active": session["csrf"] in pending}

    @app.post("/api/v1/pair")
    def pair_phone():
        if not request.is_secure:
            abort(403)
        body = request.get_json()
        code = body.get("code") if isinstance(body, dict) else None
        if not isinstance(code, str) or not code.isascii():
            abort(400)
        with lock:
            prune()
            owner = next((k for k, v in pending.items() if hmac.compare_digest(v["code"], code)), None)
            if owner is None:
                return {"error": "Invalid or expired pairing code"}, 403
            invite = pending.pop(owner)
            saved = load()
            advertise(saved)
            live = {row["id"] for row in saved["destinations"]}
            if not set(invite["allowed"]).issubset(live):
                return {"error": "Destinations changed. Generate a new code."}, 409
            phones = registry()
            key, token = str(uuid4()), secrets.token_urlsafe(32)
            phones[key] = dict(name=invite["name"], allowed=invite["allowed"], subfolders=invite["subfolders"],
                               manage=invite["manage"], purge=invite["purge"], token_hash=digest(token))
            write(phones)
            return {"device_id": key, "token": token}, 201

    def authenticate():
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            abort(401)
        hashed = digest(token)
        for key, phone in registry().items():
            if hmac.compare_digest(phone["token_hash"], hashed):
                if phone.get("paused"):
                    abort(423, "Device access paused by the NAS administrator.")
                return key, phone
        abort(401)

    return authenticate
