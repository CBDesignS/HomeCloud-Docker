# HomeCloud Docker v0.2.18

## Gallery and media management

Open a NAS folder on the phone. Scroll the row of gallery controls sideways on smaller screens.

- **Tiles** cycles through small, medium and large thumbnails in grid view. The phone remembers the size. Thumbnails use a memory-only cache sized to the device.
- **Timeline** groups photos and videos by modification month, day or year in the phone’s time zone. Tap again to cycle the grouping. Choose **Search & sort → Include subfolders** for permitted child folders. Separately mapped folders keep their own permissions.
- Tap the **star** on a photo or video to add it to favourites on this phone. **Favourites** filters the current view. Renaming, moving or replacing a file can break the match.
- **Slideshow** advances through loaded photos every five seconds, skips videos and pauses when the app leaves the foreground. Load more photos first if needed.
- **Details** shows available camera, capture, exposure and resolution information. Tap **Show coordinates** to request embedded location information. Missing or filtered metadata cannot be reconstructed.
- **Exact copies** compares photos and videos within the current filters. Only same-size candidates are read on the NAS. Groups require matching SHA-256 checksums. No files are selected or removed automatically. Large videos can take time. Stopping the scan prevents further comparisons after the current request. The existing **Possible copies** filter uses filenames and sizes only.
- In a single folder, tap **Select**, choose 2–25 files and review their paths before moving them to the recycle bin. A failed request stops the batch. Refresh the bin to check the outcome. In recursive or exact-copy results, review individual files in preview. Your NAS administrator must grant bin access. No new permissions are enabled by upgrading.

Use Android and Docker v0.2.18 together for all features. The gallery does not upload media to outside services.

## Install or upgrade

For a new installation follow the [Compose setup](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.18/README.md#run-locally-with-docker-compose). Keep the service off the public internet.

1. Finish transfers. Record the current image ID and retain a rollback tag. Stop HomeCloud and securely back up the configuration, .env and storage. Preserve ownership and the TLS key pair.
2. Use the v0.2.6 source with the same Compose project name, host address, port, user, group and absolute mount paths. Keep .env outside version control. Run `docker compose config --quiet`, then `docker compose up -d --build homecloud`.
3. Confirm the certificate fingerprint has not changed and verify existing device access. Try one disposable Mobile Files backup and restore. If the service fails, stop it and restore the previous image, Compose settings and matching configuration from the backup. Never overwrite media to roll back an image.

## Known limits

A single server worker can delay other requests during large uploads. The storage filesystem must support hard links. Full checks can be slow for large videos. Direct QR pairing remains available on networks that block discovery. Internet-facing deployments are outside this beta. See [troubleshooting and recovery](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.18/README.md#troubleshooting-and-recovery).
