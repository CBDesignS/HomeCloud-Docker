# HomeCloud Docker

HomeCloud is a one-way photo and video backup service for Android phones and a Docker host on the same local network. You choose which folders to back up and where the files go. Originals stay in ordinary folders you can browse with your existing file manager.

**v0.2.21 Public Beta · [Android v0.2.21](https://github.com/CBDesignS/HomeCloud-Android) · [MIT licence](LICENSE)**

## Duplicate detection and storage optimisation

Android v0.2.21 offers a manual scan across selected NAS folders. No scheduled scan or new volume is required. The phone groups nonempty files by size using the existing read-only folder index. The authenticated `POST /api/v1/files/copies` endpoint accepts up to 64 versioned file references per batch. The NAS computes SHA-256 and reuses unchanged entries in the worker's bounded, in-memory digest cache for up to 24 hours. Restarting clears this cache. The scan does not decode media or write to storage.

`POST /api/v1/bin/duplicate` checks access to the selected file and the separate retained file, requires file management rights for the selected file, and freshly hashes both before moving one to its original folder's recycle bin. Stale versions, identical file identities, links, inaccessible paths and differing bytes block the move. Normal retention, exclusions, history and recovery apply. Batch moves are individual requests. Earlier successful moves remain in the bin if a later pair fails.

Space estimates use logical sizes. Files continue to occupy storage in the bin. Large matches can occupy the server worker during hashing. Avoid editing files through other clients during cleanup and retain independent backups.

## Dashboard storage overview

Android v0.2.20 can request recycle bin totals with the usual storage refresh. The authenticated destinations request adds `overview=1` alongside `access=1&storage=1`. Only readable destinations with file management permission include `bin.files` and `bin.bytes`. Counts exclude permanently removed files and respect subfolder permissions and separately configured roots. Missing totals mean unavailable.

The overview reads the recycle index without listing media, opening the bin or triggering expiry. Sizes are logical bytes and may differ from space recovered. Volume capacity can repeat across destinations. Existing clients, settings and permissions are unchanged.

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

The authenticated `GET /api/v1/files/digest` endpoint accepts the same destination, folder, name and version as preview. It checks permissions and the file version before returning a SHA-256 digest for a photo or video. Large reads can delay other requests on the single worker. The photo details endpoint returns decimal latitude and longitude only with `location=1` and a valid GPS pair. No serial numbers or raw EXIF are returned.

## Recycle bin management and storage recovery

**Existing installations:** after the Docker upgrade, expired items can be permanently removed without anyone opening the bin. Review and restore anything you need before updating. Existing expiry dates stay in effect. The service checks hourly while running and removes up to 50 eligible files each time. A failed check leaves the file for a later attempt. The first scheduled pass is one hour after startup. Older clients may still trigger cleanup when opening the bin.

- On Android, open a NAS folder and its **Recycle bin**. The Files tab shows the accessible count and total file sizes. The NAS dashboard shows totals by destination. These are logical file sizes. Actual free space depends on the filesystem, snapshots and other storage activity.
- Select up to 25 files on one page and choose **Restore selected**. Confirm the paths. A name conflict leaves that entry in the bin while other files can restore. Selection stays on the current page.
- **Empty bin** requires the separate permanent deletion grant. Review the destination, count and size, then type **EMPTY**. This affects all accessible pages and permitted subfolders of that destination. Refresh if the contents changed. A large operation may stop after a batch. Check what remains before trying again. Phone copies stay intact.
- **History** shows permitted activity recorded since v0.2.17. The NAS retains the latest 2,000 bin events across destinations. Earlier activity is not reconstructed.
- **Exclusions** shows permanently removed items that automatic backups skip. **Allow backup again** clears the matching path and content exclusion across devices. It does not restore a file or reset a rule’s checkpoint. Use full verification and a deliberate repair if the original is still on the phone. Items still in the bin must be restored from Files.

Update Docker and Android together for the full set of controls. Existing grants remain in place. Start with disposable Mobile Files data.

## Safe NAS file management

1. Update both HomeCloud apps to v0.2.16. In the NAS dashboard, open **Devices**, expand a phone and grant **Move to bin and restore** only for the NAS folder you want. Save permissions. Permanent deletion is a separate permission and requires bin access. Both default to off.
2. On Android, refresh folders and storage. Open a NAS folder, choose **Select**, pick one disposable file and tap **Move NAS file to bin**. You can also use the preview. Check the path before confirming. The phone copy is unchanged. Deleting a phone file never removes the NAS copy.
3. Open **Recycle bin** for that destination. **Restore** puts the file back in its original NAS folder. If another file has taken its place, resolve the conflict on the NAS first. HomeCloud never overwrites it.
4. With permanent deletion enabled, choose **Delete forever** and type **DELETE**. This cannot be undone in HomeCloud.

Permissions apply to all files in the authorised area, including other devices’ files. Subfolder grants and separately mapped folders still apply. Start with Mobile Files. The NAS activity log records the device and file operation.

**Retention and storage.** Storage Settings defaults to 30 days. Choose 1–365 days for new removals. The running server checks hourly for expired entries. The bin occupies drive space until cleanup or permanent deletion. Checking a large video can take time.

**Backup protection.** HomeCloud records a checksum and path. Matching verified backups skip that file, even after expiry or permanent deletion. Different content at the same path can still back up. While the file is in the bin, use Restore. After permanent deletion, a deliberate full verification and repair can put the phone original back. Older clients may stop a batch containing a protected file until upgraded.

**Server storage.** The server keeps file data in a private `.homecloud-bin` beside the original and the index in `/config/recycle.sqlite3`. Preserve both when migrating or restoring. Include hidden folders in independent backups. Keep the original destination mapping until its bin is empty. The NAS filesystem must support hard links and a private directory owned by the container user. Do not edit these directories over Samba. Permanent deletion unlinks the data and retains the path and checksum for backup protection. It does not securely erase disks or external backups.

## Device and storage management

On the dashboard, check the free space for each destination. Folders on the same drive share that space. A warning appears at 10% free or less. Choose **Measure folder** for a read-only count of visible files and their logical sizes, including subfolders. The scan skips hidden entries, links to other paths and separately configured destinations. Hard-linked filenames count individually. Inaccessible paths or a limit of 50,000 entries or about three seconds give a partial result. An individual filesystem operation can take longer.

Open **Devices** to review a phone’s last backup, contact, grants and uploads. Seven days without recorded backup API contact marks a device inactive. This does not indicate a live connection or change access. **Pause access** blocks new authenticated requests while keeping permissions, files and pairing. Requests already underway can finish. **Resume access** restores the same pairing. Revoking access requires pairing again.

Android can request `GET /api/v1/destinations?access=1&storage=1` to see drive capacity, free bytes, low-space status and its own upload totals for authorised folders. No folder measurement runs during this request.

Upload totals start with the first new upload recorded by Docker v0.2.15. They count successfully published files per pairing and destination, including files later moved or deleted. Older files cannot be attributed reliably to a phone. Skipped files add nothing to the totals.

## Guided setup

1. Open the NAS setup link or enter the temporary setup code.
2. Name the server and create the HomeCloud administrator login.
3. Select **Set up storage**. On an existing server, open **Storage Settings → Open setup guide**. Browse mounted NAS folders, name each one and check permissions and free space. Save to continue.
4. In **Devices**, select the folders for this phone. Grant subfolder access if needed. Generate the pairing QR and scan it from HomeCloud on the same network.
5. Check each folder on the phone. Create your first rule and try a small backup and restore before enabling automatic transfers. Existing phones can refresh destinations without pairing again.

HomeCloud lists folders mapped beneath `/storage`. Mount remote shares on the Docker host first and keep SMB credentials there. For a local Samba share, map the backing directory. Choose the narrowest folder you need. Separately mapped subfolders keep their own access rules.

Permission and space indicators are estimates. **Test upload support** creates a temporary file in the selected folder, makes a hard link and removes both names. If it fails, check the container user’s permissions, available space and filesystem support for hard links. If cleanup fails, look for a leftover `.hc-check-` file. No permissions are changed.

Authenticated `GET /api/v1/destinations?access=1` returns readable, writable and subfolder flags for granted folders only. It omits host paths. The default response is unchanged.

[Release notes and upgrades](RELEASE_NOTES.md) · [Security](SECURITY.md) · [Third-party software](THIRD_PARTY.md)

The server supports pairing, manual and scheduled phone backups, browsing, original downloads and transfer checks. Use separate destinations for testing.

![HomeCloud server dashboard with three sample destinations](docs/dashboard.png)

**First trial** — Set up the server below, then open **Storage Settings** and add an empty **Mobile Files** folder. In **Devices**, create an invitation restricted to that destination. Scan it from HomeCloud Android and confirm the address. Try a small backup and restore before trusting the setup with originals.

## Preserve photo and video locations

On Android 10 or newer, ask each phone owner to open **Backup rules → Allow original media** before the first photo or video backup. Android can hide GPS tags when an app reads media. HomeCloud requests the original automatically once the owner grants permission. Limited access can expire. For unattended backups, choose **Allow all** if comfortable sharing embedded locations with people who can access those NAS files.

The server verifies the bytes sent by the phone. It cannot recreate missing GPS tags. If a filtered copy and an original differ, HomeCloud keeps both to avoid overwriting data. Review older copies with **Full verification** on the phone before making repairs. No Docker setting is needed.

## Server protections

Browser responses prevent content type guessing and embedding in frames, and disable access to the camera, microphone and location in the web page. The Android QR scanner uses its own camera permission. The recovery test restores separate configuration and storage copies and checks that a paired device retains access to Mobile Files while a used invitation stays invalid.

## Run locally with Docker Compose

1. Use a Linux Docker host with Compose v2. From the project directory, copy `.env.example` to `.env`.
2. Create two separate directories outside the project. Set `CONFIG_DIR` to the absolute path of a private directory for settings and keys. Set `STORAGE_DIR` to the absolute path of a test media directory. Neither directory should contain the other.
3. Set `PUID` and `PGID` to the numeric IDs of a non-root user and group with access to both directories. On Linux, check with `id -u` and `id -g`. Restrict the configuration directory to that user.
4. Choose an unused host port with `WEB_PORT`. The default is **8443**. For example, set `WEB_PORT=9443` to use **https://127.0.0.1:9443**. Only that host port is published. The internal HTTPS port stays at 8443. No binding on 80 or 8080 is required.
5. Leave `BIND_IP=127.0.0.1` for host-only access. To use another computer on the LAN, set it to the Docker host's specific private IPv4 address and use that address in the URL. Keep it off the public internet.
6. Run `docker compose config --quiet`, then `docker compose up -d --build`. After changing just the web port, run `docker compose up -d` to apply it without rebuilding.

### First sign-in

The container generates a self-signed certificate on first start. Before entering any information, compare the SHA-256 certificate fingerprint shown by your browser with the one printed by `docker compose logs homecloud`. Stop if they differ. The certificate is valid for one year and tied to the configured address. Replace both `cert.pem` and `key.pem` in the private configuration directory while stopped if the address changes or the certificate expires.

Open HomeCloud's container logs in Dozzle or use `docker compose logs --follow --no-log-prefix homecloud`. Click the newest **View setup QR** link to display a QR image in your browser. The link and short code rotate together every two minutes. An open browser view can refresh automatically for up to four minutes. After that, use the latest log link. Redeeming a code invalidates all open viewers. Treat the logs and temporary URLs as private.

- **Computer:** open the HTTPS address and enter the latest 12-character code. Hyphens are optional.
- **Phone:** scan the QR image in the browser with the normal camera. Open the setup link in a browser to go directly to administrator setup. This needs a reachable LAN address, not the default loopback address. Verify the certificate fingerprint before proceeding. The fragment containing the code is cleared from the address bar before submission.
- **Both:** choose a server name, administrator username and password of at least 12 characters. Finish within two minutes of code generation. The countdown shows the time left. If it expires, use the next code. Each code unlocks just one setup session.

Only an unconfigured server issues these codes. Each restart invalidates existing codes. The worker keeps the current code in memory and never writes a setup-code file. Docker logging drivers and log viewers can retain past output, including scannable codes. Restrict log access before starting the container. Anyone who sees a live code can claim the installation. Old setup-code files from earlier versions are ignored. Keep the single-worker configuration. Phone pairing is separate and still uses five-minute codes.

Successful setup stops the timer and saves `settings.json` with a password hash. The configuration persists across container replacements. Restarting signs out existing sessions. To stop the service, run `docker compose down`. The two host directories remain in place.

### Storage Settings

From the dashboard, open **Storage Settings → Add destination**. Give it a unique name and click **Browse** to navigate under the mounted storage root. **New folder** creates a directory immediately and opens it. Cancelling selection does not undo folder creation. Select the folder and click **Save changes** to store the mapping. A successful save returns you to the dashboard with a confirmation and the updated list. If saving fails, the form stays open with your entries and an error message. Multiple destinations can share a folder.

**Remove** only removes the mapping when you save. It never deletes folders or their contents. The dashboard shows saved destinations and available space. Existing single-folder settings appear as a Photos destination.

### Destination IDs and Android backup rules

HomeCloud assigns each destination a unique ID (UUID) when you save it. Existing destinations receive IDs automatically on upgrade. Rename a destination or change its folder in the same row to keep its ID. Removing it and adding it again creates a new ID, even with the same name and path. Changing a path does not move existing files.

**Docker chooses where files go. Android chooses what to send.** Android lists destination names and uses their IDs internally. Only the server needs to know the physical paths. Choose another destination if one disappears.

| Phone folder | Android file selection | HomeCloud destination |
| --- | --- | --- |
| DCIM/Camera | All accessible files | Camera Roll |
| Pictures/Screenshots | Photos only | Screenshots |

To split camera photos and videos, create two rules for the same phone folder with different filters and destinations. Each rule on each device tracks its own last successful backup time, even when rules share a destination.

### Devices and QR pairing

Open **Devices → Test QR code** to scan a harmless link to https://example.com/ with a normal camera. This does not register a phone. HomeCloud generates both types of QR locally.

To enrol a phone, use **Add device**, enter a friendly name and choose destinations. All current destinations start selected. New destinations added later require an explicit permission change. Generate a fresh code for each phone. Multiple phones may share a destination. Expand a registered device to rename it, change permissions or revoke access without affecting files or other devices.

Treat the pairing QR like a temporary password. Whoever redeems it first gains the selected access. It expires after five minutes, cancellation, regeneration, successful redemption or worker restart. Keep the single-worker configuration. Pending codes live in memory and registered devices persist in the private configuration directory in `devices.json`.

**Client protocol** (HTTPS only)

1. Configure a reachable LAN IPv4 address and published port. The QR encodes JSON with `v`, `server`, `name`, `url`, `sha256` and `code`. Verify the server certificate against the scanned SHA-256 fingerprint of its DER bytes before sending anything. A host-only address cannot be reached from a phone.
2. POST JSON containing `code` to `/api/v1/pair`. A 201 response returns `device_id` and a private `token`. Store this credential securely. No dashboard password goes to the phone.
3. GET `/api/v1/destinations` with an Authorization Bearer token to receive only permitted IDs and labels. Device tokens do not grant dashboard access.

### Release checks

Keep this beta on a trusted LAN. Use one destination per source when filenames could overlap. Update older clients before relying on conflict protection. Verify a restore before relying on the backup.

The [container check](.github/workflows/container.yml) builds a disposable image and checks the HTTPS status endpoint on a GitHub Linux runner using temporary directories. It does not publish an image or contact an installed NAS. The workflow also runs the Python tests. An isolated ARM64 recovery check passed on the previous build. Verify your own recovery process before relying on this service. See the [Android readiness review](https://github.com/CBDesignS/HomeCloud-Android/blob/main/RELEASE_READINESS.md).

### Local application tests

In a Python 3.12 virtual environment, run `python -m pip install -r requirements.txt` and `python -m unittest -v`. Tests use temporary folders and Flask's test client. They do not build or start a Docker container.

## Troubleshooting and recovery

| Symptom | What to check |
| --- | --- |
| Phone cannot reach the server | Use the host LAN address and published port. Check Wi-Fi client isolation and the host firewall. Keep the port closed to the internet. |
| Setup QR expired | Open the newest link in the container logs. To add a phone to an existing server, use Devices instead. |
| A folder is missing | Check the storage mount, numeric user and group, and the device's allowed destinations. Refresh destinations on the phone. |
| Certificate warning after a move | Stop and compare the fingerprint with the server logs. After an intentional certificate change, revoke obsolete credentials and pair again. |

For a recovery drill, stop writes and back up the entire private configuration directory, Compose settings and storage independently. Protect these copies like credentials. Restore to separate paths on an isolated host with the same directory layout and ownership. Keep the test server off the production network. Verify the fingerprint and settings, test a disposable device with Mobile Files, then compare a restored file with its source. Avoid running two servers with the same device credentials on the LAN. Keep a separate backup of important originals.

## Backup API v1

Use HTTPS and the paired Bearer token for all requests below except public service discovery at `GET /api/v1/status`. Paths below are relative to `/api/v1`.

1. Read `GET /device` for the device ID, name, last contact, optional last backup and `rules` mapping stable rule IDs to completed cutoffs in Unix milliseconds. Use a new ID for a new rule. IDs allow 1–64 letters (ASCII), digits, underscores or hyphens.
2. POST JSON to `/files/check` with the permitted destination ID and a capture cutoff chosen before scanning.

```json
{"destination_id":"example","rule_id":"camera","through_ms":1800000000000,
 "files":[{"name":"IMG 001.jpg","size":12000,"modified_ms":1799999999000}]}
```

3. The response includes `batch_id` and a `files` map from filename to `exists` or `upload`. For each missing file, PUT raw bytes to `/files/upload?batch_id=...&name=...` with URL-encoded values, matching Content-Length and Content-Type `application/octet-stream`. Expect 201 for a new file or 200 for an existing file. Clients without integrity mode retain the legacy name-only policy. Use ordinary visible filenames without path separators or colons, up to 255 UTF-8 bytes. Size must be 1 byte to 64 GiB. Modification time is optional.
4. POST `{"batch_id":"..."}` to `/backup/complete`. Only success confirms the returned `through_ms`, `uploaded` and `skipped` counts for that batch. An empty scan can also be confirmed. Retry interrupted files before completing. On a lost response, read the checkpoint again and recheck outstanding names. A fresh check replaces the phone's previous batch. Batches expire after 24 hours or server restart.

Process one batch per phone at a time, up to 500 names and 512 KiB of JSON. Sort by capture time and advance only through fully covered timestamps. For a timestamp split across batches, hold the cutoff back until the last part succeeds. The client is responsible for selecting new files and supplying a safe cutoff. The server cannot tell which photos the client omitted.

Storage must support hard links for atomic publication. A forced shutdown can leave hidden partial files. The single Docker worker handles one request at a time, so large uploads can delay dashboard requests. The worker timeout is 30 minutes.

## Android diagnostics and retries

Android 0.1.14 requires this Docker update for health checks and repairs. Its transfer check creates three small synthetic files, verifies the original and both conflict copies by download and checks repeat handling. It uses the independent `homecloud-transfer-test-v1` checkpoint.

Clients can recover a lost confirmation by reading `GET /api/v1/device`. When a checkpoint has not advanced, check filenames again before resending. In integrity mode the NAS rechecks matching filenames by size and digest. A partly uploaded file restarts from byte zero. Downloads can retry individual ranges while the file version remains unchanged.

For fault-injection tests, place both development checkouts side by side and run the [Android loopback tests](https://github.com/CBDesignS/HomeCloud-Android/blob/development/README.md#test-without-a-nas). These tests run a disposable server and do not touch the installed NAS.

## PC simulation

In a Python 3.12 virtual environment run `python -m pip install -r requirements-test.txt`, then `python -m unittest -v` and `python simulate_phone.py output photo1.jpg photo2.jpg photo3.jpg`. Supply three distinct sample images and a new output directory. The simulator starts a temporary HTTPS service on loopback, verifies QR pairing, permissions, interrupted uploads, retries and duplicates, then stops. Copies remain under `output/media/Camera Roll`. Keep this directory outside the repository.

## Backup behaviour

1. **Start from a date you choose.** Choose an earlier date to include existing photos and videos, or start from today for new captures only.
2. **Send only new files.** After the first run, the phone selects media taken since its last successful backup. Each backup rule on each device has its own saved timestamp.
3. **Check the destination filename.** Verified backups keep both versions of a conflicting name.
4. **Confirm the transfer.** An incomplete upload must never appear under the final filename. A failed transfer stays eligible for retry, and the saved timestamp must never advance past it. Files captured during a run remain eligible for the next one.

The server keeps backup timestamps and the latest 100 activity entries in a private file named `activity.json` that survives container updates. No photo database, checksum catalogue or continuous library scan is required.

### What happens to existing files?

| Action | Result |
| --- | --- |
| Delete a photo from the phone | The server copy stays in place. HomeCloud never restores files to the phone. |
| Delete or move a photo on the server after a successful backup | The next backup leaves it alone. It does not reappear in the original folder. |
| Send a different photo with the same filename to the same folder | Verified clients preserve the original and store a separate conflict copy. |
| Run a backup with no new media | Nothing is uploaded. |

### Backup health API

Authenticated clients POST to `/api/v1/files/verify` with `destination_id`, `mode` (size or sha256) and a list of 1–500 files with name, size and, for full checks, sha256. Responses echo the mode and return a results array in request order. Size checks return size, missing or different. Full checks return verified, alternate, missing, different or blocked. Alternate means an exact match in the deterministic conflict copy. Blocked means a differing file also occupies that alternate name. Verification leaves media, pending batches and backup history untouched.

After user confirmation, POST a verified batch to `/api/v1/files/repair` with the same fields as files/check and a positive through_ms placeholder. Upload and complete as usual. Repairs require SHA-256, preserve existing files and record a repair event without changing the normal rule cutoff or last backup time. Keep repair and upload batches serial for each device.

### Verified backup protocol

Update the server before Android. Send `"integrity":"sha256"` on the check request with a 64-character lowercase hex `sha256` field per file. Require the same integrity marker on check and completion responses. Check replies include a `conflicts` array of source names. Use the original source name for PUT even when a conflict is reported.

The NAS checks existing file sizes and compares SHA-256 for equal sizes. Differing content uses a deterministic HomeCloud suffix with the first 16 digest characters, shortening the stem to fit when needed. The full digest decides whether the alternate can be reused. Occupied alternatives with different content or destination changes stop the batch. The server verifies uploaded bytes before atomic creation, rejects a mismatched upload with HTTP 422 and checks file identity and metadata again before confirmation. Retry an incomplete batch after resolving any conflicts. Legacy clients without the marker still skip by name. This feature applies only to files submitted by the client and does not audit old checkpoints.

## Android file browser

Starting in v0.2.6 the first page of an authorised file listing can include `capacity_bytes` and `available_bytes`. Both describe the filesystem hosting that destination. The folder total still counts only visible files directly inside it. Destinations on the same volume share free space. Do not add their capacities together. If the filesystem cannot report space, the server omits both fields and returns the file list as usual.

### Use an existing Samba share

The setup username and password are for HomeCloud administration. After initial setup, choose storage roots in **Storage Settings** and assign phone permissions under **Devices**. For a remote SMB share, configure its credentials and mount on the host before starting Docker. Local directories already shared through Samba need no additional SMB login.

Expose the backing directory of the Samba share under the configured storage mount. If a share already lives under that mount, choose its directory in **Storage Settings → Add destination**. For a share elsewhere, the NAS administrator must mount that directory inside the container under /storage first. Grant the container user read, write and directory traversal permissions. Use a dedicated share or directory for each access boundary and avoid exposing a whole disk. HomeCloud requires hard-link support for publishing uploads.

In **Devices**, authorise this phone for the destination and enable **Allow subfolders** for that destination. On Android, open **Backup rules → NAS folder → Browse**. Select the share, open or create a folder, then choose **Use this folder**. The phone uses the paired HTTPS connection. It does not discover arbitrary SMB hosts or receive Samba credentials.

The folder picker uses authenticated `GET /api/v1/folders` with `destination_id`, relative `folder` and optional `offset`. It lists up to 100 child folders at a time. A root-only grant returns no children. `POST /api/v1/folders` accepts the same destination and existing parent plus a single `name` in JSON. It creates one directory immediately, rejects collisions and cannot change the administrator’s destination mappings. Creation requires the subfolder grant, including at the root.

### Subfolder access

Existing grants stay limited to files directly in the destination. Open **Devices**, edit a phone, select its allowed destination and tick **Allow subfolders** for that destination. Save to enable browsing, downloads and backup inside visible child folders. You can revoke this permission without pairing again. A separately configured child destination remains a boundary even when the phone can access both destinations. Open it by its own ID.

On Android v0.2.11, turn on **Include subfolders** in the backup rule. Files below the chosen source retain their relative paths. Empty directories are not backed up. Paths support 16 levels, 1,024 UTF-8 bytes for the folder path and 255 bytes per component. Hidden entries, links and parent traversal are excluded. Use the Linux container with its normal proc filesystem for descriptor-based access.

The device endpoint reports `paths` and the destination IDs under `subfolders`. For check, repair and verification, send `paths: true` with relative names and use the same relative name for upload. Nested backups require SHA-256. For browsing send `paths=1` and an optional URL-encoded `folder`. Page zero includes immediate child folder names. Use the same folder and the returned leaf name when requesting previews, videos or originals.

**Review device permissions before updating.** Paired phones can browse all visible files directly inside their allowed destinations, including files from other devices. Separate private collections into separate destinations. Rebuild the container with `docker compose up -d --build homecloud` using the same configuration and storage mounts. No re-pairing is required.

All browser GET endpoints require HTTPS, a device bearer token and a permitted `destination_id`. They reject links and check subfolder permission on every nested request. They exclude dotfiles and unsupported names. Media requests require the exact URL-encoded `name` and `version` returned by the listing. Refresh after a 409. A permitted phone can download original files from the authorised folders, including files saved by other devices.

- `/api/v1/files?destination_id=…&sort=date&offset=0` returns total count, bytes and at most 100 entries ordered newest first. Use `sort=name` for alphabetical order.
- `/api/v1/files/preview` returns a JPEG thumbnail up to 320 pixels or a preview up to 2048 pixels with `size=large`. Unsupported images show metadata only.
- `/api/v1/files/video` accepts a single HTTP byte range of up to 1 MiB. Playback depends on the Android decoder.
- `/api/v1/files/original` returns the original bytes for any listed file. Send a single HTTP byte range of up to 4 MiB for each request. An empty file accepts a GET without a range. Permissions and version are checked per request. Downloads do not edit files or advance backup checkpoints.

### Read-only media browsing in v0.2.12

- `GET /api/v1/files/index` streams newline-delimited JSON for an authorised destination and optional relative folder. The last row gives file and subfolder totals. Discard incomplete listings or responses with an error row. Each traversal is limited to 25,000 files and 5,000 subfolders. The app applies search and timeline filters locally. Only visible files in authorised folders are included. Separately mapped destinations keep their own access boundaries.
- `GET /api/v1/files/details` takes the same folder, name and version as a preview. It returns orientation-adjusted image dimensions, format and selected camera and exposure fields when available. It omits GPS by default and always excludes device serial numbers. Browsing never writes metadata to the originals.
- The single worker keeps up to 512 small JPEG thumbnails or 8 MiB of JPEG data in memory, whichever limit comes first. Each request checks authorisation and file version before using a cached thumbnail. Large previews are generated on demand.

## Dashboard and photo browser

The dashboard shows recent uploads, completed batches and available storage. Devices shows last contact and last completed backup. Browsing is available in Android. Web dashboard photo browsing and additional folder management are planned.

HomeCloud can only browse storage made available to the container. Folder changes require both a writable mount and permission from the host filesystem. If access is denied, the dashboard will explain which action failed and leave the folder alone. The service must never elevate its privileges or change ownership to bypass permissions.

## Scope and future development

HomeCloud uses authenticated HTTPS on the local network. Remote access is a future feature.

### Optional LAN discovery on Linux

By default, the service uses the original bridge network and direct QR pairing. On a trusted Linux LAN with modern Docker Compose supporting `!reset`, set BIND_IP to the host's private IPv4 address and WEB_PORT to a free port from 1024 to 65535 (except 5353). Use both files for every Compose operation, including upgrades.

```sh
docker compose -f compose.yaml -f compose.discovery.yaml config --quiet
docker compose -f compose.yaml -f compose.discovery.yaml up -d --build
```

This opt-in mode shares the host network namespace, removes Docker port mappings and binds HTTPS directly to BIND_IP and WEB_PORT. Only use it on a trusted host. Allow local mDNS on UDP 5353 and the chosen HTTPS port on your LAN. Never forward either to the internet. To disable discovery, recreate HomeCloud using only compose.yaml. Keep the same project, mounts and TLS identity.

During first setup the service advertises **HomeCloud Setup**. After setup it advertises the server name only while at least one device invitation is open. Each invitation lasts up to five minutes. Pairing, cancellation or expiry of the last invitation withdraws the announcement. Cached entries may briefly remain. The DNS-SD service `_homecloud._tcp.local.` contains a display name, private address, HTTPS port, protocol version and setup or pairing state. No QR codes, credentials, destination details or certificate fingerprints are announced.

On an unpaired phone, tap **Find HomeCloud server**. Check the displayed address against the NAS. For first setup, verify the certificate fingerprint in the server logs before entering the setup code in your browser. For an additional device, choose **Scan device QR**. If multicast is blocked or discovery is disabled, use **Scan QR Code** directly.

Keep installation-specific settings, credentials, certificates, backup history and personal media outside Git. Shared examples should use placeholders so others can adapt HomeCloud to their own storage and devices.
