# HomeCloud Docker v0.2.0 — Public Beta

Pair Android phones with a self-hosted server on a trusted LAN. Each phone sees only its allowed destinations. Files stay in ordinary directories. The server verifies uploads, keeps differing same-name files separately and supports browsing, downloads and repair.

This source release adds an image version label and updates the Python installer used in the build. Existing v0.1.17 settings, storage and device credentials use the same format. No image is pushed to a registry.

## Install or upgrade

For a new installation follow the [Compose setup](README.md#run-locally-with-docker-compose). Keep the service off the public internet.

1. Finish transfers. Record the current image ID and retain a rollback tag. Stop HomeCloud and securely back up the configuration, .env and storage. Preserve ownership and the TLS key pair.
2. Use the v0.2.0 source with the same Compose project name, host address, port, user, group and absolute mount paths. Keep .env outside version control. Run `docker compose config --quiet`, then `docker compose up -d --build homecloud`.
3. Confirm the certificate fingerprint has not changed and verify existing device access. Try one disposable Mobile Files backup and restore. If the service fails, stop it and restore the previous image, Compose settings and matching configuration from the backup. Never overwrite media to roll back an image.

## Known limits

A single server worker can delay other requests during large uploads. The storage filesystem must support hard links. Full checks can be slow for large videos. Automatic LAN discovery and internet access are outside this beta. See [troubleshooting and recovery](README.md#troubleshooting-and-recovery).
