"""Optional, single-worker LAN discovery. No secrets or device data in DNS."""
import ipaddress
import logging
import os
import re
import threading
import time

SERVICE = "_homecloud._tcp.local."
LAN = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def endpoint():
    ip = ipaddress.IPv4Address(os.environ["BIND_IP"])
    port = int(os.environ["WEB_PORT"])
    if not any(ip in net for net in LAN) or not 1024 <= port <= 65535 or port == 5353:
        raise ValueError("Use a private IPv4 address and a port from 1024 to 65535 other than 5353.")
    return str(ip), port


def publish(host, port, mode, label):
    from zeroconf import IPVersion, ServiceInfo, Zeroconf
    # Strip DNS separators and limit the UTF-8 instance label to 63 bytes.
    label = re.sub(r"[^\w -]", " ", label)
    label = " ".join(label.split()).encode()[:52].decode("utf8", "ignore").strip() or "HomeCloud"
    instance = label + "-" + str(port)
    info = ServiceInfo(SERVICE, instance + "." + SERVICE, port=port,
                       parsed_addresses=[host], properties={"v": "1", "mode": mode},
                       server="homecloud-" + host.replace(".", "-") + "-" + str(port) + ".local.",
                       host_ttl=30, other_ttl=30)
    dns = Zeroconf(interfaces=[host], ip_version=IPVersion.V4Only)
    try:
        dns.register_service(info, allow_name_change=True)
    except Exception:
        dns.close()
        raise
    def withdraw():
        try:
            dns.unregister_service(info)
        finally:
            dns.close()
    return withdraw


class Discovery:
    def __init__(self, address, transport=publish):
        self.address = address
        self.transport = transport
        self.condition = threading.Condition()
        self.desired = None
        self.running = False
        self.status = "Idle" if address else "Disabled"

    def update(self, mode=None, name="", until=None):
        if not self.address:
            return
        with self.condition:
            self.desired = (mode, name, until) if mode else None
            if self.desired and not self.running:
                self.running = True
                self.status = "Starting"
                threading.Thread(target=self._run, daemon=True, name="homecloud-mdns").start()
            self.condition.notify_all()

    def _run(self):
        # DNS registration may block. Never hold the request lock or run it on a Flask thread.
        active = close = None
        while True:
            with self.condition:
                target = self.desired
                delay = None
                if target and target[2] is not None:
                    delay = target[2] - time.monotonic()
                    if delay <= 0:
                        target = self.desired = None
                if active and target and active == target[:2]:
                    self.condition.wait(delay)
                    continue
                if not target and not close:
                    self.running = False
                    self.status = "Idle"
                    return
            if close:
                try:
                    close()
                except Exception:
                    logging.warning("Could not send LAN discovery goodbye")
                active = close = None
                continue
            try:
                close = self.transport(*self.address, *target[:2])
                active = target[:2]
                self.status = "Advertising"
            except Exception:
                self.status = "Unavailable"
                logging.warning("LAN discovery unavailable. Direct QR pairing still works.")
                with self.condition:
                    if self.desired == target:
                        self.condition.wait(30 if delay is None else min(30, delay))


def configured():
    return Discovery(endpoint() if os.getenv("HC_LAN_DISCOVERY") == "1" else None)


if __name__ == "__main__":
    print("%s:%d" % endpoint())
