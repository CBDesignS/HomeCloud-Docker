# HomeCloud Docker v0.2.16

## Safe NAS file management

1. Update both HomeCloud apps to v0.2.16. In the NAS dashboard, open **Devices**, expand a phone and grant **Move to bin and restore** only for the NAS folder you want. Save permissions. Permanent deletion is a separate permission and requires bin access. Both default to off.
2. On Android, refresh folders and storage. Open a NAS folder, choose **Select**, pick one disposable file and tap **Move NAS file to bin**. You can also use the preview. Check the path before confirming. The phone copy is unchanged. Deleting a phone file never removes the NAS copy.
3. Open **Recycle bin** for that destination. **Restore** puts the file back in its original NAS folder. If another file has taken its place, resolve the conflict on the NAS first. HomeCloud never overwrites it.
4. With permanent deletion enabled, choose **Delete forever** and type **DELETE**. This cannot be undone in HomeCloud.

Permissions apply to all files in the authorised area, including other devices’ files. Subfolder grants and separately mapped folders still apply. Start with Mobile Files. The NAS activity log records the device and file operation.

**Retention and storage.** Storage Settings defaults to 30 days. Choose 1–365 days for new removals. Opening the bin triggers cleanup of up to ten expired entries per visit. Without a visit, expired files can remain on disk. The bin occupies drive space until cleanup or permanent deletion. Checking a large video can take time.

**Backup protection.** HomeCloud records a checksum and path. Matching verified backups skip that file, even after expiry or permanent deletion. Different content at the same path can still back up. While the file is in the bin, use Restore. After permanent deletion, a deliberate full verification and repair can put the phone original back. Older clients may stop a batch containing a protected file until upgraded.

**Server storage.** The server keeps file data in a private `.homecloud-bin` beside the original and the index in `/config/recycle.sqlite3`. Preserve both when migrating or restoring. Include hidden folders in independent backups. Keep the original destination mapping until its bin is empty. The NAS filesystem must support hard links and a private directory owned by the container user. Do not edit these directories over Samba. Permanent deletion unlinks the data and retains the path and checksum for backup protection. It does not securely erase disks or external backups.

## Install or upgrade

For a new installation follow the [Compose setup](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.16/README.md#run-locally-with-docker-compose). Keep the service off the public internet.

1. Finish transfers. Record the current image ID and retain a rollback tag. Stop HomeCloud and securely back up the configuration, .env and storage. Preserve ownership and the TLS key pair.
2. Use the v0.2.6 source with the same Compose project name, host address, port, user, group and absolute mount paths. Keep .env outside version control. Run `docker compose config --quiet`, then `docker compose up -d --build homecloud`.
3. Confirm the certificate fingerprint has not changed and verify existing device access. Try one disposable Mobile Files backup and restore. If the service fails, stop it and restore the previous image, Compose settings and matching configuration from the backup. Never overwrite media to roll back an image.

## Known limits

A single server worker can delay other requests during large uploads. The storage filesystem must support hard links. Full checks can be slow for large videos. Direct QR pairing remains available on networks that block discovery. Internet-facing deployments are outside this beta. See [troubleshooting and recovery](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.16/README.md#troubleshooting-and-recovery).
