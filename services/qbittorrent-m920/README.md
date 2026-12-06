# M920 qBittorrent

## Move approved movies and TV to Jellyfin

The **Import media** tile detects movies and `S01E01` TV episodes, searches
Jellyfin metadata, and uses the existing Discord approvals. Approval moves
verified video/subtitles to the movie or TV library, stops seeding, and removes
the corresponding torrent records and verified source files. Rejection leaves
the source untouched and links to manual review. Audiobooks still copy and seed.
See [transfer rules, storage and recovery](../../docs/jellyfin-media-approval.md).

## Discord metadata approval

Completed audiobook downloads can be automatically prepared for Anna's approval
in **#media-approval**. Numbered reactions approve a specific metadata edition;
rejection queues the download for deeper validation in the **Metadata review**
Authentik tile and replies with a direct item link. Files remain on USB for seeding.
See [setup, behavior and recovery](../../docs/audiobook-metadata-approval.md).
Activation requires the private bot configuration and GitHub Actions deployment.

## Import audiobooks

The standalone audiobook import workflow is deprecated. These steps describe
the legacy workflow.

Open the **Import audiobooks** Authentik tile or
`https://torrents.shelfgoblin.dev/imports/`. Choose a completed audiobook,
enter its author and title. Metadata suggestions load automatically after a short
pause. Review the narrator/edition/series, choose **Use this metadata**, then
click **Approve and import**. Every import requires your explicit approval;
search results never start a copy. **Search again** retries a lookup. Changing
the download, author, title or provider clears the selection and prepares new
suggestions. Superseded searches are cancelled and stale responses ignored.
Audible, Google
Books and Open Library use the deployed ABS search API without importing any
file. An explicit manual confirmation is available when no match is suitable.
Editing the author/title invalidates a chosen match; review records expire
after one hour. Selected metadata is written to the copied `metadata.json`
before publication, preserving existing chapter information and USB originals.
Matches are suggestions; they do not verify that the audio is the same edition.

The importer
copies audio, covers and companion metadata into `Books/Author/Title` on the
large library drive, then requests the existing Audiobookshelf library scan.
Original USB files remain untouched for seeding. Imports run on the server
even if the browser closes; the page shows recent results.

Place one audiobook per top-level folder in the USB's `complete` directory,
or use a standalone audio file. Extract ZIP/RAR archives first. Incomplete or
checking torrents, symlinks and existing author/title destinations are refused.
Only one copy runs at a time. Partial copies are staged outside the watched
library in `/srv/homelab/storage/.audiobook-imports` and published after the
copy finishes. Jobs persist under `/srv/homelab/appdata/audiobook-importer`.
An interrupted import is flagged for review; source files are always preserved.

The importer listens only on shared-container loopback. Its gateway checks
Authentik and supplies verified email/group headers. Access requires the same
`torrent-users` membership as qBittorrent, currently granted only to the owner.
POST imports require a same-origin JSON request. USB access is writable only
so the approved video workflow can remove verified source files; audiobook
imports continue to preserve originals. Library
destination and staging mounts refuse automatic directory creation. Runtime
checks prevent copying to a missing library mount. The importer reuses the
existing protected ABS integration credential from `.env.invitation`; no new
credential is stored in Git. If scanning fails after a successful copy, the
result tells the owner to run **Scan** in Audiobookshelf.

## Dedicated torrent USB

The existing 116 GiB ext4 USB (UUID
`e440863e-34ce-4c29-b05a-c5dfda01a743`, label `AUDIOBOOKS`) mounts directly at
`/srv/homelab/media/torrents-m920`. Both complete and incomplete payloads live
on this device. Appdata remains on the M920 internal disk.

`scripts/setup-m920-torrent-storage.sh` mounts this specific existing filesystem
without formatting it, preserves existing files, and installs its UUID-based
fstab entry. It refuses conflicting mounts or pre-existing internal payloads.
Deployment verifies the UUID, ext4, writable mount and download directories.
The container entrypoint independently refuses an internal-disk download bind
or a missing USB marker, including during Docker restart or manual Compose use.
Missing USB storage therefore prevents qBittorrent startup. The rest of the
M920 can boot without this optional device. Do not remove it while downloading;
stop the Compose stack and unmount this path first.

Run `bash scripts/check-m920-torrent-storage.sh` on the host and the existing
API verifier in the qBittorrent network namespace after storage changes.

Separate from the existing Pi instance; no Pi state or downloads are migrated.
Appdata lives in `/srv/homelab/appdata/qbittorrent-m920`; downloads live in
`/srv/homelab/media/torrents-m920/{complete,incomplete}`.

Open `https://torrents.shelfgoblin.dev` or the qBittorrent tile in Authentik.
An administrator must explicitly grant `torrent-users`; ordinary invitations
do not grant torrent administration. Everyone approved shares full control of
this instance. Authentik forward authentication protects the Web UI and API.

The application listens only on container loopback and bypasses native login
only there. An Nginx sidecar shares its network namespace and checks Authentik
on every application request before proxying to loopback. No Web UI or peer
ports are published. Host/CSRF checks remain enabled. Peer connections use
normal M920 internet egress; this service does not provide a VPN.

Deployment is integrated into `scripts/deploy-services.sh`. The configurator
must run while the application is stopped because qBittorrent writes its own
configuration on shutdown. Recreate both application and gateway together.
Terraform manages the new tunnel DNS CNAME; SSO mode routes it to the gateway.
Other tunnel modes return the catch-all 404 for this hostname.

The importer mounts `/srv/homelab/media/audiobooks` at `/audiobooks` so its
staging directory and final library live on the same filesystem. It publishes
completed books into `Books` and lets Audiobookshelf's enabled watcher detect
them; a full scan is requested only when that watcher is disabled. Successfully
imported download sources disappear from the selection list, while failed jobs
remain retryable. The source downloads are preserved.

Before upgrades, stop this stack and archive appdata to
`/srv/homelab/backups/qbittorrent-m920`, then restart it. Back up payloads
separately. To revoke access, remove the user's `torrent-users` membership.
To close public access, restore tunnel safe mode.
