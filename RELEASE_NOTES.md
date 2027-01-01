# HomeCloud Docker v0.2.21

## Duplicate detection and storage optimisation

Android v0.2.21 offers a manual scan across selected NAS folders. No scheduled scan or new volume is required. The phone groups nonempty files by size using the existing read-only folder index. The authenticated `POST /api/v1/files/copies` endpoint accepts up to 64 versioned file references per batch. The NAS computes SHA-256 and reuses unchanged entries in the worker's bounded, in-memory digest cache for up to 24 hours. Restarting clears this cache. The scan does not decode media or write to storage.

`POST /api/v1/bin/duplicate` checks access to the selected file and the separate retained file, requires file management rights for the selected file, and freshly hashes both before moving one to its original folder's recycle bin. Stale versions, identical file identities, links, inaccessible paths and differing bytes block the move. Normal retention, exclusions, history and recovery apply. Batch moves are individual requests. Earlier successful moves remain in the bin if a later pair fails.

Space estimates use logical sizes. Files continue to occupy storage in the bin. Large matches can occupy the server worker during hashing. Avoid editing files through other clients during cleanup and retain independent backups.

## Install or upgrade

For a new installation follow the [Compose setup](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.21/README.md#run-locally-with-docker-compose). Keep the service off the public internet.

1. Finish transfers. Record the current image ID and retain a rollback tag. Stop HomeCloud and securely back up the configuration, .env and storage. Preserve ownership and the TLS key pair.
2. Use the source from this release with the same Compose project name, host address, port, user, group and absolute mount paths. Keep .env outside version control. Run `docker compose config --quiet`, then `docker compose up -d --build homecloud`.
3. Confirm the certificate fingerprint has not changed and verify existing device access. Try one disposable Mobile Files backup and restore. If the service fails, stop it and restore the previous image, Compose settings and matching configuration from the backup. Never overwrite media to roll back an image.

## Known limits

A single server worker can delay other requests during large uploads. The storage filesystem must support hard links. Full checks can be slow for large videos. Direct QR pairing remains available on networks that block discovery. Internet-facing deployments are outside this beta. See [troubleshooting and recovery](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.21/README.md#troubleshooting-and-recovery).
