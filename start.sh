#!/bin/sh
set -eu
umask 077
[ "$(id -u)" != 0 ] || { echo "Choose a non-root PUID"; exit 1; }
bind=0.0.0.0:8443
if [ "${HC_LAN_DISCOVERY:-0}" = 1 ]; then
    bind=$(python /app/discovery.py)
fi
cd /config
if [ ! -e key.pem ] && [ ! -e cert.pem ]; then
    openssl req -x509 -newkey rsa:3072 -nodes -days 365 -subj /CN=HomeCloud \
        -addext "subjectAltName=IP:${BIND_IP:-127.0.0.1}" -keyout key.pem -out cert.pem
fi
openssl x509 -in cert.pem -noout -fingerprint -sha256
cd /app
export HC_BIN_SCHEDULE=1
exec gunicorn --no-control-socket --bind "$bind" --workers 1 --timeout 1800 --worker-tmp-dir /tmp \
    --certfile /config/cert.pem --keyfile /config/key.pem 'app:create_app()'
