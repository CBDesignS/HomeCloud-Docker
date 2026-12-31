# HomeCloud Docker v0.2.14

## Guided setup

1. Open the NAS setup link or enter the temporary setup code.
2. Name the server and create the HomeCloud administrator login.
3. Select **Set up storage**. On an existing server, open **Storage Settings → Open setup guide**. Browse mounted NAS folders, name each one and check permissions and free space. Save to continue.
4. In **Devices**, select the folders for this phone. Grant subfolder access if needed. Generate the pairing QR and scan it from HomeCloud on the same network.
5. Check each folder on the phone. Create your first rule and try a small backup and restore before enabling automatic transfers. Existing phones can refresh destinations without pairing again.

HomeCloud lists folders mapped beneath `/storage`. Mount remote shares on the Docker host first and keep SMB credentials there. For a local Samba share, map the backing directory. Choose the narrowest folder you need. Separately mapped subfolders keep their own access rules.

Permission and space indicators are estimates. **Test upload support** creates a temporary file in the selected folder, makes a hard link and removes both names. If it fails, check the container user’s permissions, available space and filesystem support for hard links. If cleanup fails, look for a leftover `.hc-check-` file. No permissions are changed.

Authenticated `GET /api/v1/destinations?access=1` returns readable, writable and subfolder flags for granted folders only. It omits host paths. The default response is unchanged.

## Install or upgrade

For a new installation follow the [Compose setup](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.14/README.md#run-locally-with-docker-compose). Keep the service off the public internet.

1. Finish transfers. Record the current image ID and retain a rollback tag. Stop HomeCloud and securely back up the configuration, .env and storage. Preserve ownership and the TLS key pair.
2. Use the v0.2.6 source with the same Compose project name, host address, port, user, group and absolute mount paths. Keep .env outside version control. Run `docker compose config --quiet`, then `docker compose up -d --build homecloud`.
3. Confirm the certificate fingerprint has not changed and verify existing device access. Try one disposable Mobile Files backup and restore. If the service fails, stop it and restore the previous image, Compose settings and matching configuration from the backup. Never overwrite media to roll back an image.

## Known limits

A single server worker can delay other requests during large uploads. The storage filesystem must support hard links. Full checks can be slow for large videos. Direct QR pairing remains available on networks that block discovery. Internet-facing deployments are outside this beta. See [troubleshooting and recovery](https://github.com/CBDesignS/HomeCloud-Docker/blob/v0.2.14/README.md#troubleshooting-and-recovery).
