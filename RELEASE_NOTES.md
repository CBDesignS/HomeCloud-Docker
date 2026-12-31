# HomeCloud Docker v0.2.11 — Public Beta

## Changes since v0.2.6

- Browse and create folders from Android under authorised storage roots, including directories shared through Samba.
- Grant subfolder access per phone and destination under **Devices**. Existing device grants remain limited to the destination root. No re-pairing is needed.
- Support nested paths in verified backups, conflict copies, repairs, browsing, previews and downloads. Other configured destinations are kept separate.
- Use Android v0.2.11 to enable **Include subfolders** on individual backup rules.

Pair Android phones with a self-hosted server on a trusted LAN. Each phone sees only its allowed destinations. Files stay in ordinary directories. The server verifies uploads, keeps differing same-name files separately and supports browsing, downloads and repair.

Optional LAN discovery is available through the Linux host-network overlay. The default bridge configuration remains QR-only. Follow the [discovery instructions](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.11/README.md#optional-lan-discovery-on-linux) before choosing this mode. Existing v0.2.2 settings, storage and device credentials use the same format. No image is pushed to a registry.

## Install or upgrade

For a new installation follow the [Compose setup](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.11/README.md#run-locally-with-docker-compose). Keep the service off the public internet.

1. Finish transfers. Record the current image ID and retain a rollback tag. Stop HomeCloud and securely back up the configuration, .env and storage. Preserve ownership and the TLS key pair.
2. Use the v0.2.6 source with the same Compose project name, host address, port, user, group and absolute mount paths. Keep .env outside version control. Run `docker compose config --quiet`, then `docker compose up -d --build homecloud`.
3. Confirm the certificate fingerprint has not changed and verify existing device access. Try one disposable Mobile Files backup and restore. If the service fails, stop it and restore the previous image, Compose settings and matching configuration from the backup. Never overwrite media to roll back an image.

## Known limits

A single server worker can delay other requests during large uploads. The storage filesystem must support hard links. Full checks can be slow for large videos. Direct QR pairing remains available on networks that block discovery. Internet-facing deployments are outside this beta. See [troubleshooting and recovery](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.11/README.md#troubleshooting-and-recovery).
