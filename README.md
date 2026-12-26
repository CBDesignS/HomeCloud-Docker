# HomeCloud Docker

HomeCloud will back up original photos and videos from a Pixel 10 to a Raspberry Pi 5 NAS running DietPi. The first release will work on the home LAN and provide a backup dashboard and a photo browser. Existing albums will stay accessible through Windows Explorer over Samba.

**Status — design stage.** This README records the intended behaviour and proposed implementation. There is no deployable server in this repository yet. The phone client has its own repository, [HomeCloud-Android](https://github.com/CBDesignS/HomeCloud-Android).

## What a backup should do

- Save new originals directly in the existing `/srv/storage/photos/Camera Roll/` folder. Keep the current album structure and Samba shares.
- Preserve the exact phone filename, including capitalisation, punctuation and extension. A filename copied from the phone should work in an Explorer search. Never add a checksum, date or sequence number to it.
- Keep the original bytes, embedded metadata and modification timestamp. Never recompress an image or convert a video.
- Copy in one direction, from phone to NAS. HomeCloud must never automatically delete originals from either device or overwrite an existing file.
- Let the owner move photos into albums from a PC without causing repeat uploads.

## How duplicate detection will work

On the first run, HomeCloud will index supported photos and videos across **the entire photos share**, including Camera Roll. It will record relative paths, filenames, sizes, modification times, available capture metadata and SHA-256 checksums. Indexing must leave originals untouched. Multiple paths can point to identical content.

The phone will send file details in batches. Names and sizes help narrow the search. A matching SHA-256 checksum confirms an exact content match. A similar-looking edit counts as different content.

| What HomeCloud finds | Expected behaviour |
| --- | --- |
| Identical file in Camera Roll | Confirm the existing copy and skip the transfer. |
| Identical file moved into another album | Record the current path and skip the transfer. |
| Same destination filename, different contents | Keep the NAS file intact. Flag a conflict and leave the phone version pending. |
| No content match and the destination is free | Upload, verify and save under the original filename. |
| Photo removed from the phone | Keep the NAS copy. |

For example, moving `Camera Roll/PXL_001.jpg` to `Family/PXL_001.jpg` should leave just one copy. The dashboard should show where it went.

### Two policies still to decide

- **A PC rename.** If the same bytes exist as `Family/Christmas.jpg`, skipping the upload and recording `PXL_001.jpg` as a searchable alias would save space. Explorer would only find the new name. Decide whether the original filename must also exist on disk before enabling that behaviour.
- **A missing NAS copy.** The proposal is to flag a previously backed-up file for review and offer to upload it again from the phone. First rule out a moved file, unavailable mount or permission error. Never mark a missing copy as safely backed up.

## Safe transfers and low battery use

1. Check that the intended library is mounted and accessible. Pause backups if storage is unavailable.
2. Receive the original into a temporary file outside the visible library on the same filesystem as Camera Roll.
3. Verify its byte count and SHA-256 checksum against the phone's values. Keep interrupted or corrupt transfers out of Camera Roll.
4. Publish the verified file without overwriting anything, even if another upload or a PC created the same filename during the transfer.
5. Update the index and acknowledge success to the phone. A retry after a lost acknowledgement should find the saved copy.

The server should handle library monitoring and reconciliation. The Android client should cache checksums, check for changes in batches and disconnect when done. It should avoid continuous polling and repeated full-library scans. Resumable video uploads are a later improvement.

## Proposed server layout

One custom ARM64 Docker container managed by Docker Compose will serve the mobile API and web interface. The proposed stack is Python, FastAPI, SQLite and a browser interface built with HTML, CSS and JavaScript.

| NAS path | Container path | Purpose |
| --- | --- | --- |
| `/srv/storage/photos/` | `/library/` | Read-only access for indexing and browsing all albums |
| `/srv/storage/photos/Camera Roll/` | `/uploads/` | Write access for verified new originals |
| `/opt/homecloud/` | Separate application mounts | Persistent configuration, database, thumbnails, staging and logs |

Index Camera Roll once through the library mount. The upload mount exposes the same folder. Keep the SQLite database and thumbnail cache outside the photographs. The index should be rebuildable from disk. Back up device records, aliases and backup history separately because a rescan cannot reconstruct them.

A filesystem watcher should track changes made through Samba. A nightly reconciliation and a manual rescan should catch missed changes.

## Dashboard and photo browser

The dashboard should show available storage, paired devices, last successful backup, pending transfers, failures and filename conflicts. The browser should show existing folders, thumbnails, original filenames and current paths. Duplicate reports are for review only. Editing, automatic cleanup and full photo management are outside the first release.

## Network and repository boundaries

- Start with authenticated HTTPS on the home LAN only. Port 8443 is proposed. Pair each phone with the server and verify the server certificate before transferring files.
- Keep live settings, credentials, pairing files, keys, certificates, databases, logs, thumbnails and personal media out of Git, including private repositories.
- Remote access through a Cloudflare Tunnel is a separate future phase. The first release requires no public endpoint.

## Build order

1. Build the container and read-only index against an isolated sample library.
2. Test exact duplicates, PC moves, edits, name collisions, concurrent uploads, interrupted transfers and unavailable storage.
3. Add the dashboard, photo browser, device pairing and upload API. Verify that a new backup is readable over Samba under its exact original filename.
4. Review the sample results before connecting the existing library. Start with a read-only scan.
5. Integrate the Android client and measure battery use on the Pixel 10 before enabling routine backups.
