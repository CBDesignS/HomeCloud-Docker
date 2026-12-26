"""Exercise HomeCloud on loopback only with three supplied local sample photos."""
import argparse
import datetime as dt
import http.client
import io
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import tempfile
from threading import Thread
import time
from urllib.parse import urlencode

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from PIL import Image
from werkzeug.serving import make_server, WSGIRequestHandler
import zxingcpp

from app import create_app


class Quiet(WSGIRequestHandler):
    def log_request(self, *args):
        pass


def certificate(folder):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "HomeCloud local test")])
    now = dt.datetime.now(dt.timezone.utc)
    san = x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=1)).not_valid_after(now + dt.timedelta(hours=1))
            .add_extension(san, critical=False).sign(key, hashes.SHA256()))
    pub, private = folder / "cert.pem", folder / "key.pem"
    pub.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                         serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return str(pub), str(private)


def simulate(samples, output):
    if not __debug__:
        raise RuntimeError("Run without Python optimization so assertions are enabled.")
    names = [file.name for file in samples]
    assert len(set(names)) == len(names) == 3
    for file in samples:
        with Image.open(file) as photo:
            photo.verify()
    output.mkdir(parents=True, exist_ok=False)
    storage = output / "media"
    camera = storage / "Camera Roll"
    camera.mkdir(parents=True)
    (storage / "Private").mkdir()
    with tempfile.TemporaryDirectory() as directory:
        config = Path(directory)
        cert, key = certificate(config)
        # Isolated fixture. No access to an existing HomeCloud installation.
        settings = dict(name="HomeCloud local test", user="demo", password_hash="disabled",
                        destinations=[dict(id="camera", label="Photos", path="Camera Roll"),
                                      dict(id="private", label="Private", path="Private")])
        (config / "settings.json").write_text(json.dumps(settings))
        app = create_app(config, storage)
        app.config["PREFERRED_URL_SCHEME"] = "https"
        server = make_server("127.0.0.1", 0, app, ssl_context=(cert, key), request_handler=Quiet)
        port = server.server_port
        os.environ.update(BIND_IP="127.0.0.1", WEB_PORT=str(port))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            admin = app.test_client()
            csrf = secrets.token_hex(24)
            with admin.session_transaction() as session:
                session.update(admin=True, csrf=csrf)
            admin.post("/devices", data=dict(csrf=csrf, action="generate", name="Simulated phone",
                                             allowed="camera"))
            image = admin.get("/devices/qr")
            qr = json.loads(zxingcpp.read_barcode(Image.open(io.BytesIO(image.data))).text)
            assert qr["url"] == f"https://127.0.0.1:{port}"
            tls = ssl.create_default_context(cafile=cert)
            token = None

            def connect():
                conn = http.client.HTTPSConnection("127.0.0.1", port, timeout=15, context=tls)
                conn.connect()
                peer = x509.load_der_x509_certificate(conn.sock.getpeercert(binary_form=True))
                assert peer.fingerprint(hashes.SHA256()).hex() == qr["sha256"]
                return conn

            def api(endpoint, payload=None, expected=200, file=None):
                conn = connect()
                headers = {"Authorization": "Bearer " + token} if token else {}
                try:
                    if file:
                        headers.update({"Content-Type": "application/octet-stream",
                                        "Content-Length": str(file.stat().st_size)})
                        with file.open("rb") as stream:
                            conn.request("PUT", "/api/v1/" + endpoint, stream, headers)
                    elif payload is not None:
                        headers["Content-Type"] = "application/json"
                        conn.request("POST", "/api/v1/" + endpoint, json.dumps(payload), headers)
                    else:
                        conn.request("GET", "/api/v1/" + endpoint, headers=headers)
                    response = conn.getresponse()
                    data = response.read()
                    assert response.status == expected, (endpoint, response.status, data[:100])
                    return json.loads(data)
                finally:
                    conn.close()

            assert api("status")["api"] == 1
            token = api("pair", {"code": qr["code"]}, 201)["token"]
            assert api("destinations")["destinations"] == [{"id": "camera", "label": "Photos"}]
            print("Paired via decoded QR and verified server certificate")
            cutoff = int(time.time()*1000)
            files = [dict(name=p.name, size=p.stat().st_size, modified_ms=p.stat().st_mtime_ns//1000000)
                     for p in samples]
            batch = dict(destination_id="camera", rule_id="roll", through_ms=cutoff, files=files)
            api("files/check", dict(batch, destination_id="private"), 403)
            job = api("files/check", batch)
            assert all(v == "upload" for v in job["files"].values())
            complete = {"batch_id": job["batch_id"]}

            def route(name):
                return "files/upload?" + urlencode(dict(complete, name=name))

            conn = connect()
            conn.request("PUT", "/api/v1/" + route(names[0]), b"partial",
                         {"Content-Type": "application/octet-stream", "Authorization": "Bearer "+token,
                          "Content-Length": str(files[0]["size"])})
            conn.close()
            api("backup/complete", complete, 409)
            assert not list(camera.iterdir()) and not api("device")["rules"]
            print("Denied private destination and rejected interrupted transfer without advancing cutoff")
            for file in samples:
                api(route(file.name), expected=201, file=file)
                target = camera / file.name
                assert target.read_bytes() == file.read_bytes()
                assert abs(target.stat().st_mtime_ns - file.stat().st_mtime_ns) < 2000000
                print("Verified original name, bytes and time:", target.name, target.stat().st_size)
            assert api("backup/complete", complete)["uploaded"] == 3
            repeat = api("files/check", batch)
            assert all(v == "exists" for v in repeat["files"].values())
            assert api("backup/complete", {"batch_id":repeat["batch_id"]})["skipped"] == 3
            assert api("device")["rules"] == {"roll": cutoff}
            assert len(list(camera.iterdir())) == 3
            page = admin.get("/")
            assert page.status_code == 200 and b"Backup complete" in page.data
            assert b"Last completed backup" in admin.get("/devices").data
            print("Repeat skipped all three. Dashboard and Devices verified.")
            print("Local copies:", camera.resolve())
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path, help="new local output folder")
    parser.add_argument("photos", type=Path, nargs=3)
    args = parser.parse_args()
    simulate(args.photos, args.output)
