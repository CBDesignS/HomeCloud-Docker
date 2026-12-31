# HomeCloud Docker v0.2.15

## Device and storage management

On the dashboard, check the free space for each destination. Folders on the same drive share that space. A warning appears at 10% free or less. Choose **Measure folder** for a read-only count of visible files and their logical sizes, including subfolders. The scan skips hidden entries, links to other paths and separately configured destinations. Hard-linked filenames count individually. Inaccessible paths or a limit of 50,000 entries or about three seconds give a partial result. An individual filesystem operation can take longer.

Open **Devices** to review a phone’s last backup, contact, grants and uploads. Seven days without recorded backup API contact marks a device inactive. This does not indicate a live connection or change access. **Pause access** blocks new authenticated requests while keeping permissions, files and pairing. Requests already underway can finish. **Resume access** restores the same pairing. Revoking access requires pairing again.

Android can request `GET /api/v1/destinations?access=1&storage=1` to see drive capacity, free bytes, low-space status and its own upload totals for authorised folders. No folder measurement runs during this request.

Upload totals start with the first new upload recorded by Docker v0.2.15. They count successfully published files per pairing and destination, including files later moved or deleted. Older files cannot be attributed reliably to a phone. Skipped files add nothing to the totals.

## Install or upgrade

For a new installation follow the [Compose setup](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.15/README.md#run-locally-with-docker-compose). Keep the service off the public internet.

1. Finish transfers. Record the current image ID and retain a rollback tag. Stop HomeCloud and securely back up the configuration, .env and storage. Preserve ownership and the TLS key pair.
2. Use the v0.2.6 source with the same Compose project name, host address, port, user, group and absolute mount paths. Keep .env outside version control. Run `docker compose config --quiet`, then `docker compose up -d --build homecloud`.
3. Confirm the certificate fingerprint has not changed and verify existing device access. Try one disposable Mobile Files backup and restore. If the service fails, stop it and restore the previous image, Compose settings and matching configuration from the backup. Never overwrite media to roll back an image.

## Known limits

A single server worker can delay other requests during large uploads. The storage filesystem must support hard links. Full checks can be slow for large videos. Direct QR pairing remains available on networks that block discovery. Internet-facing deployments are outside this beta. See [troubleshooting and recovery](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.15/README.md#troubleshooting-and-recovery).
