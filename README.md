# HomeCloud Docker

HomeCloud is a simple, one-way backup service for photos and videos. The [Android app](https://github.com/CBDesignS/HomeCloud-Android) will send new files from a Pixel 10 to a Raspberry Pi 5 NAS running DietPi. The server will run in an ARM64 Docker container on the home LAN.

**Status — design only.** This repository describes the planned service. No server code has been deployed.

## Where photos go

The default destination is the existing `/srv/storage/photos/Camera Roll/` folder. You can keep browsing it in Windows Explorer at `\\192.168.1.210\photos\Camera Roll`.

Keep each file exactly as the phone created it, including its original name, capitalisation, extension, contents and metadata. Never rename or overwrite an existing file.

## How backups work

HomeCloud keeps the last successful backup date and time for each device in a small settings file that survives container updates.

1. On the next backup, the phone selects only photos and videos taken since that device's saved timestamp.
2. For each selected file, check the exact filename in the destination folder. Skip it if it already exists.
3. Upload missing files and confirm each transfer. An incomplete upload must never appear under the final filename.
4. Advance the saved timestamp only through confirmed files. If a transfer fails, retry it next time. Files taken during a backup must remain eligible for the next run.

For example, if the last successful backup was at 14:30, a photo taken at 14:45 is eligible. A photo backed up at 14:00 and later deleted from the NAS stays deleted.

| What you do | What HomeCloud does |
| --- | --- |
| Delete a photo from the phone | Leaves the NAS copy alone. Nothing is restored to the phone. |
| Delete a backed-up photo from the NAS | Leaves it deleted. The next backup only considers new files. |
| Move a backed-up photo into another album | Leaves it there without repopulating Camera Roll. |
| Take no new photos or videos | Uploads nothing. |

There is no continuous sync, full-library scan, checksum catalogue or photo database. The filename check is deliberately simple. A different file with the same name in the destination will also be skipped.

**Before the first backup**, agree on a starting date and time for the Pixel so older photos deliberately removed from the NAS stay out of Camera Roll.

## Simple HTML dashboard

The Docker server will provide a basic web page for viewing the last successful backup, connected devices, recent uploads and available storage. It will include a simple photo browser and settings for choosing the backup destination.

The folder controls will let you create, rename and delete folders within the storage made available to HomeCloud, subject to filesystem permissions. Folder changes are manual. Changing a folder name does not rename the photos inside it.

On DietPi, `root` is the system administrator and `dietpi` is a regular user. HomeCloud should run with the configured user's UID and GID, initially those of `dietpi`. Both the Docker mount and the NAS permissions must allow a change. If permission is denied, show that in the dashboard and leave the folder alone. HomeCloud must never elevate itself to root or change ownership to bypass permissions.

## Access

Start with authenticated HTTPS on the local network. Remote access is a later phase. Keep device settings, credentials, certificates and personal files out of Git.
