# HomeCloud Docker v0.2.20

## Dashboard storage overview

Android v0.2.20 can request recycle bin totals with the usual storage refresh. The authenticated destinations request adds `overview=1` alongside `access=1&storage=1`. Only readable destinations with file management permission include `bin.files` and `bin.bytes`. Counts exclude permanently removed files and respect subfolder permissions and separately configured roots. Missing totals mean unavailable.

The overview reads the recycle index without listing media, opening the bin or triggering expiry. Sizes are logical bytes and may differ from space recovered. Volume capacity can repeat across destinations. Existing clients, settings and permissions are unchanged.

## Install or upgrade

For a new installation follow the [Compose setup](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.20/README.md#run-locally-with-docker-compose). Keep the service off the public internet.

1. Finish transfers. Record the current image ID and retain a rollback tag. Stop HomeCloud and securely back up the configuration, .env and storage. Preserve ownership and the TLS key pair.
2. Use the source from this release with the same Compose project name, host address, port, user, group and absolute mount paths. Keep .env outside version control. Run `docker compose config --quiet`, then `docker compose up -d --build homecloud`.
3. Confirm the certificate fingerprint has not changed and verify existing device access. Try one disposable Mobile Files backup and restore. If the service fails, stop it and restore the previous image, Compose settings and matching configuration from the backup. Never overwrite media to roll back an image.

## Known limits

A single server worker can delay other requests during large uploads. The storage filesystem must support hard links. Full checks can be slow for large videos. Direct QR pairing remains available on networks that block discovery. Internet-facing deployments are outside this beta. See [troubleshooting and recovery](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.20/README.md#troubleshooting-and-recovery).
