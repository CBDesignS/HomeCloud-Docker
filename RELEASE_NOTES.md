# HomeCloud Docker v0.2.17

## Recycle bin management and storage recovery

**Existing installations:** after the Docker upgrade, expired items can be permanently removed without anyone opening the bin. Review and restore anything you need before updating. Existing expiry dates stay in effect. The service checks hourly while running and removes up to 50 eligible files each time. A failed check leaves the file for a later attempt. The first scheduled pass is one hour after startup. Older clients may still trigger cleanup when opening the bin.

- On Android, open a NAS folder and its **Recycle bin**. The Files tab shows the accessible count and total file sizes. The NAS dashboard shows totals by destination. These are logical file sizes. Actual free space depends on the filesystem, snapshots and other storage activity.
- Select up to 25 files on one page and choose **Restore selected**. Confirm the paths. A name conflict leaves that entry in the bin while other files can restore. Selection stays on the current page.
- **Empty bin** requires the separate permanent deletion grant. Review the destination, count and size, then type **EMPTY**. This affects all accessible pages and permitted subfolders of that destination. Refresh if the contents changed. A large operation may stop after a batch. Check what remains before trying again. Phone copies stay intact.
- **History** shows permitted activity recorded since v0.2.17. The NAS retains the latest 2,000 bin events across destinations. Earlier activity is not reconstructed.
- **Exclusions** shows permanently removed items that automatic backups skip. **Allow backup again** clears the matching path and content exclusion across devices. It does not restore a file or reset a rule’s checkpoint. Use full verification and a deliberate repair if the original is still on the phone. Items still in the bin must be restored from Files.

Update Docker and Android together for the full set of controls. Existing grants remain in place. Start with disposable Mobile Files data.

## Install or upgrade

For a new installation follow the [Compose setup](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.17/README.md#run-locally-with-docker-compose). Keep the service off the public internet.

1. Finish transfers. Record the current image ID and retain a rollback tag. Stop HomeCloud and securely back up the configuration, .env and storage. Preserve ownership and the TLS key pair.
2. Use the v0.2.6 source with the same Compose project name, host address, port, user, group and absolute mount paths. Keep .env outside version control. Run `docker compose config --quiet`, then `docker compose up -d --build homecloud`.
3. Confirm the certificate fingerprint has not changed and verify existing device access. Try one disposable Mobile Files backup and restore. If the service fails, stop it and restore the previous image, Compose settings and matching configuration from the backup. Never overwrite media to roll back an image.

## Known limits

A single server worker can delay other requests during large uploads. The storage filesystem must support hard links. Full checks can be slow for large videos. Direct QR pairing remains available on networks that block discovery. Internet-facing deployments are outside this beta. See [troubleshooting and recovery](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.17/README.md#troubleshooting-and-recovery).
