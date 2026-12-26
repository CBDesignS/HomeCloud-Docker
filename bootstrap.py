"""First-run credentials for the single HomeCloud worker."""
import hmac
import os
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

class SetupWindow:
    lifetime = 120

    def __init__(self, settings, emit=print, clock=time.monotonic):
        self.settings = settings
        self.emit = emit
        self.clock = clock
        self.lock = threading.Lock()
        self.timer = None
        self.code = None
        self.ticket = None
        self.until = 0
        self.viewer_epoch = 0
        if not settings.exists():
            self.rotate()

    def rotate(self):
        with self.lock:
            if self.settings.exists():
                return
            alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
            self.code = "-".join("".join(secrets.choice(alphabet) for _ in range(4))
                                 for _ in range(3))
            self.ticket = None
            self.until = self.clock() + self.lifetime
            ends = datetime.now(timezone.utc) + timedelta(seconds=self.lifetime)
            base = "https://{}:{}/".format(os.getenv("BIND_IP", "127.0.0.1"),
                                           os.getenv("WEB_PORT", "8443"))
            self.base = base
            self.link = secrets.token_hex(16)
            self.emit(f"HomeCloud initial setup | {base}\n"
                      f"Setup code: {self.code} | Expires {ends:%H:%M:%S} UTC\n"
                      f"View setup QR: {base}setup/qr/{self.link}\nKeep these logs private.")
            self.timer = threading.Timer(self.lifetime, self.rotate)
            self.timer.daemon = True
            self.timer.start()

    def open_viewer(self, token):
        with self.lock:
            if (not self.code or self.clock() >= self.until or not token.isascii()
                    or not hmac.compare_digest(self.link, token)):
                return None
            # One signed browser session can follow two rotations at most.
            return [self.viewer_epoch, self.clock() + 2 * self.lifetime]

    def image(self, viewer):
        with self.lock:
            now = self.clock()
            if (not viewer or viewer[0] != self.viewer_epoch or now >= viewer[1]
                    or not self.code or now >= self.until or self.settings.exists()):
                return None
            return self.base + "#setup=" + self.code, min(viewer[1], self.until) - now

    def claim(self, value):
        normalized = value.upper().replace("-", "").replace(" ", "")
        with self.lock:
            if (not self.code or self.clock() >= self.until or not normalized.isascii()
                    or not hmac.compare_digest(normalized, self.code.replace("-", ""))):
                return None
            self.code = None
            self.viewer_epoch += 1
            self.ticket = secrets.token_urlsafe(24)
            return self.ticket

    def remaining(self, ticket):
        with self.lock:
            if not ticket or ticket != self.ticket:
                return 0
            return max(0, self.until - self.clock())

    def finish(self, ticket, persist):
        with self.lock:
            if (not ticket or ticket != self.ticket or self.clock() >= self.until
                    or self.settings.exists()):
                raise ValueError("Setup expired. Use the newest code in the container logs.")
            persist()
            self.ticket = None
            self.timer.cancel()
