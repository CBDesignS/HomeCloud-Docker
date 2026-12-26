# HomeCloud Docker

HomeCloud is a one-way photo and video backup service for Android phones and a Docker host on the same local network. You choose which folders to back up and where the files go. Originals stay in ordinary folders you can browse with your existing file manager.

**Project status — design stage.** This repository currently contains documentation only. The first release will cover setup, backup and browsing. It should be usable without requiring anyone to edit the source code or build extra features.

## Set up your installation

The first release will separate host settings from everyday backup choices.

| Where | What you configure |
| --- | --- |
| Docker host | Choose the host storage directory, a persistent settings directory, the web port and the user and group IDs the container runs under. |
| First visit to the web dashboard | Name the server, create an administrator login and choose or create a backup destination inside the mounted storage. |
| Android app | Enter the server address and port, name the device, select source folders and an allowed destination, then choose the first backup date and time. |

For example, you could mount a media drive and select an existing album, or mount an empty directory and create a folder for each phone. Neither choice requires a particular device, operating system account, network address or folder name.

## How backups work

1. **Start from a date you choose.** Choose an earlier date to include existing photos and videos, or start from today for new captures only.
2. **Send only new files.** After the first run, the phone selects media taken since its last successful backup. Each device has its own saved timestamp.
3. **Check the destination filename.** If that exact name already exists in the selected folder, skip the upload. Otherwise, preserve the original filename, capitalisation, extension, file contents and embedded metadata.
4. **Confirm the transfer.** An incomplete upload must never appear under the final filename. A failed transfer stays eligible for retry, and the saved timestamp must never advance past it. Files captured during a run remain eligible for the next one.

The server will keep backup timestamps in a small settings file that survives container updates. No photo database, checksum catalogue or continuous library scan is required.

### What happens to existing files?

| Action | Result |
| --- | --- |
| Delete a photo from the phone | The server copy stays in place. HomeCloud never restores files to the phone. |
| Delete or move a photo on the server after a successful backup | The next backup leaves it alone. It does not reappear in the original folder. |
| Send a different photo with the same filename to the same folder | HomeCloud skips it rather than overwriting the existing file. |
| Run a backup with no new media | Nothing is uploaded. |

**Filename matching has a trade-off.** HomeCloud does not compare file contents. If two phones use the same naming scheme, choose a separate destination for each phone to avoid skipping different photos with identical names.

## Dashboard and photo browser

The simple HTML dashboard will show connected devices, the last successful backup, recent uploads and available storage. Use the photo browser to check saved files and the folder controls to choose a destination, create folders, rename them or delete them manually. Renaming a folder leaves the filenames inside it unchanged.

HomeCloud can only browse storage made available to the container. Folder changes require both a writable mount and permission from the host filesystem. If access is denied, the dashboard will explain which action failed and leave the folder alone. The service must never elevate its privileges or change ownership to bypass permissions.

## Scope and future development

The first release will use authenticated HTTPS on the local network. Remote access and advanced photo management can be added later without changing the basic backup workflow.

Keep installation-specific settings, credentials, certificates, backup history and personal media outside Git. Shared examples should use placeholders so others can adapt HomeCloud to their own storage and devices.
