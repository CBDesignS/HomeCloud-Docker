# HomeCloud Docker v0.2.19

## Backup intelligence and performance

Open **Backup rules → Verify files** for the rule you want to check.

- **Incremental verification** lists the phone files again and asks the NAS about each file. Both sides can reuse SHA-256 hashes for up to 24 hours. The first run can take as long as a full check. On a repeat run, look for the phone and NAS reuse counts. A missing or inaccessible file still needs attention.
- **Full verification** reads both copies again, even with a warm cache. Use this for an independent integrity check, after an unexpected change or before relying on the last copy. Changes that preserve all compared metadata can escape an incremental check. Backups, repairs and restore comparisons still use fresh checksums.
- **Queue background check** schedules one incremental verification. Charging is required by default and can be switched off. Wi-Fi, a reachable paired NAS and a battery above Android’s low threshold are required. Android controls start time and may defer or interrupt work. This job does not upload or repair anything.
- **Pause background check** cancels queued work and keeps recent hashes. Resume rechecks folder listings and uses eligible hashes again. The foreground pause button still pauses between batches while the app stays open. For an interrupted foreground run, choose incremental verification to reuse completed work.
- Each rule shows its last completed full or incremental result, matched bytes and issues. These totals cover eligible phone files, not total NAS disk usage. Review missing files and the recycle bin before repairing. Once there is a recorded check, the app flags verification older than 30 days and automatic rules without a successful backup check for seven days.
- Longer uploads show estimated time remaining for the current file. Transfer summaries include average throughput when a transfer lasts at least one second. Speeds include checking and waiting time.

Exact-copy searches can reuse recent NAS hashes. Changing a file or restarting the server can make the next comparison slower. Older Docker versions ignore the incremental request and still calculate fresh NAS hashes.

**Server API.** For SHA-256 checks, send `incremental: true` to `POST /api/v1/files/verify` to permit reuse and receive a `cached` count. Omit the flag for strict verification. The digest endpoint indicates a cache hit through its `cached` boolean. A worker keeps at most 25,000 entries in memory, keyed by device, inode, file size and nanosecond modification and change times. Hits still require authorisation, safe file opening, a single link and file version checks. Neither the media folder nor the server configuration gets a checksum database.

## Install or upgrade

For a new installation follow the [Compose setup](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.19/README.md#run-locally-with-docker-compose). Keep the service off the public internet.

1. Finish transfers. Record the current image ID and retain a rollback tag. Stop HomeCloud and securely back up the configuration, .env and storage. Preserve ownership and the TLS key pair.
2. Use the v0.2.6 source with the same Compose project name, host address, port, user, group and absolute mount paths. Keep .env outside version control. Run `docker compose config --quiet`, then `docker compose up -d --build homecloud`.
3. Confirm the certificate fingerprint has not changed and verify existing device access. Try one disposable Mobile Files backup and restore. If the service fails, stop it and restore the previous image, Compose settings and matching configuration from the backup. Never overwrite media to roll back an image.

## Known limits

A single server worker can delay other requests during large uploads. The storage filesystem must support hard links. Full checks can be slow for large videos. Direct QR pairing remains available on networks that block discovery. Internet-facing deployments are outside this beta. See [troubleshooting and recovery](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.19/README.md#troubleshooting-and-recovery).
