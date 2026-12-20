# Booksnatch

Booksnatch is a self-hosted acquisition tool for ebooks and audiobooks. Find titles, request releases, and import completed downloads. Its discovery → request → library workflow follows [HolyArrs 1.3.28](https://github.com/HolyArrs/HolyArrs/releases/tag/1.3.28).

## Deploy production with GitHub Actions

For DNS changes, apply **Terraform** before approving **Deploy** on the M920 runner. The [release runbook](../../docs/deployment-runbook.md) covers both workflows. Deploy installs the tunnel route and runs the Folio deployment step. It creates the confidential Booksnatch OIDC provider in the existing authentik instance, registers the callback, and binds access to the `folio-users` group. The existing Google-linked homelab owner is enrolled on first deployment.

Booksnatch opens at [booksnatch.shelfgoblin.dev](https://booksnatch.shelfgoblin.dev/). An authentik administrator can grant additional access through `folio-users`. All members share the Booksnatch library. The dedicated downloader is reachable only from Booksnatch's Docker network and from the m920 loopback address.

Application configuration is under `/srv/homelab/appdata/folio` and `/srv/homelab/appdata/folio-qbittorrent`. The deployment generates downloader credentials in the root-owned `/srv/homelab/appdata/folio-deploy` directory. Back up those directories and `/srv/homelab/media/folio` for recovery.

## Admin storage settings

Sign in as an authentik superuser with Booksnatch access and open **Admin**. Sign out and back in if you were signed in before the admin feature was enabled. The page controls `FOLIO_HOLYARRS_MEDIA`, `FOLIO_HOLYARRS_MEDIA_PATH`, and `FOLIO_REIMPORT_AUDIOBOOKS`. Saving sets overrides in Booksnatch's database for the next m920 **Deploy** workflow. **Use GitHub defaults** clears the overrides. The page shows the current mount separately from the saved values.

## Link audiobooks from HolyArrs storage

On m920, the first deployment with bulk import enabled links the existing shared audiobooks into **Library**. It uses Audiobookshelf's read-only catalog for book titles, authors, and track order, and groups supported files missing from that catalog by their folders. The deployment logs the number of books and files found. To run the import again, set `FOLIO_REIMPORT_AUDIOBOOKS=true` in the GitHub `infrastructure` environment, rerun **Deploy**, and clear the variable when finished.

The m920 deployment mounts the HolyArrs audiobook library at `/srv/homelab/video-data/media/audiobooks/Books` read-only. Choose **Link files** on a Booksnatch audiobook request and filter by a title, filename, or `holyarrs-audiobooks` to find existing files. Linking uses the media in place.

Set the GitHub `infrastructure` variable `FOLIO_HOLYARRS_MEDIA` to `false` to disable the shared mount, or set `FOLIO_HOLYARRS_MEDIA_PATH` to another directory beneath `/srv/homelab/video-data/media` on the same volume. Rerun **Deploy** to apply either setting. Changing the mount source after linking files can invalidate saved paths.

For a standalone deployment, set `FOLIO_HOLYARRS_MEDIA_PATH` to your existing media directory and add `-f compose.holyarrs.yaml` after `-f compose.yaml` in your Compose command.

## Run the full stack with Docker

```sh
docker compose up --build -d
```

1. For local sign-in, open [Booksnatch](http://127.0.0.1:6270) and create your owner account with a password of at least 12 characters. For single sign-on, follow the authentik setup below.
2. Run `docker compose logs qbittorrent` and locate the temporary Web UI password. Open [qBittorrent](http://127.0.0.1:6271), sign in as `admin`, then set a permanent Web UI password under **Tools → Options → Web UI**.
3. Copy `.env.example` to `.env` and fill in the qBittorrent Web UI credentials. If the password contains dollar signs or spaces, use single quotes around its value.
4. Run `docker compose up -d folio` to apply the credentials. The credentials connect Booksnatch to its dedicated downloader. Your Booksnatch owner account uses its own password.

The Compose ports are bound to the Docker host's loopback address. On a remote host, connect over an SSH tunnel to complete setup. For HTTPS behind a reverse proxy, preserve the public Host header and set `FOLIO_ALLOWED_HOSTS` to the hostname and `FOLIO_SECURE_COOKIE=1` in Booksnatch's environment. For local sign-in, create the owner account before making the app reachable remotely.

## Sign in with authentik

1. In authentik, create a Booksnatch application with a confidential [OAuth2/OpenID Connect provider](https://docs.goauthentik.io/add-secure-apps/providers/oauth2/create-oauth2-provider/). Use the default per-provider issuer mode, enable the authorization code flow and the `openid` scope, and select an RSA signing key for RS256.
2. Set the strict redirect URI to `https://folio.example.com/api/auth/authentik/callback`. Replace `folio.example.com` with your Booksnatch hostname. Route that HTTPS hostname to Booksnatch on port 6270 and preserve the public Host header.
3. Bind an authentik policy or group to the Booksnatch application to control access. Booksnatch has one shared library. Authorized accounts can use it and submit requests. Admins manage the library and decide regular requests. To pin access to one account, also set `FOLIO_AUTHENTIK_OWNER_SUBJECT` to that user's exact OIDC `sub` value for this provider.
4. Fill in the authentik settings in `.env` and run `docker compose up --build -d folio`.

| Environment variable | Value |
| --- | --- |
| `FOLIO_PUBLIC_URL` | Booksnatch's public HTTPS origin, such as `https://folio.example.com` |
| `FOLIO_AUTHENTIK_ISSUER` | The issuer from authentik's discovery document, such as `https://auth.example.com/application/o/folio/` |
| `FOLIO_AUTHENTIK_CLIENT_ID` | The provider's client ID |
| `FOLIO_AUTHENTIK_CLIENT_SECRET` | The provider's client secret |
| `FOLIO_AUTHENTIK_OWNER_SUBJECT` | Optional exact OIDC subject for the sole authorized account, which becomes an admin |
| `FOLIO_AUTHENTIK_ADMIN_SCOPE` | Optional mapped scope emitting the Boolean claim `folio_admin`; m920 uses `folio_admin` |
| `FOLIO_AUTHENTIK_TRUSTED_SCOPE` | Optional mapped scope emitting the Boolean claim `folio_trusted` |

For a new role mapping, attach the scope mapping to the Authentik OAuth2 provider and emit a Boolean claim based on your groups or superuser policy. For example, a scope named `folio_trusted` can return `{"folio_trusted": request.user.ak_groups.filter(name="Folio Trusted").exists()}`. Set `FOLIO_AUTHENTIK_TRUSTED_SCOPE=folio_trusted` and sign out of Booksnatch and back in after role changes. Existing admin sessions retain their role until expiry. Other existing SSO sessions can use the shared library and must sign back in before submitting requests or creating follows so Booksnatch can associate them with their account. Local owners and configured pinned owners are admins. Trusted requesters bypass approval and admins manage grabs, linking, and removals. Admins can approve or deny pending requests from **Requests** and see decisions in **Admin → Request history**.

Open your Booksnatch HTTPS URL to go directly to authentik. An active authentik session can carry you through sign-in. If sign-in fails or you sign out of Booksnatch, choose **Sign in with authentik** to start again. Your authentik session continues to apply to other applications. Existing local credentials become available again if you remove the authentik settings.

## Download and add a title

1. Select **Search catalogs** to find titles in [Open Library](https://openlibrary.org/dev/docs/api/search), or select **Add title**. Request the ebook, audiobook, or both. Catalog results provide work-level metadata.
2. Open **Requests**, choose **Download from magnet**, and paste the magnet link for the edition you want. Booksnatch accepts BitTorrent v1 magnets with a 40-character hexadecimal BTIH hash.
3. Open **Download status** to check progress. When finished, choose **Link completed files** to add matching files to the library. Files stay in qBittorrent's download volume so the torrent can keep seeding. Removing a Booksnatch entry leaves the torrent and its data in place.
4. Play audiobooks in the browser, open PDFs, or download EPUBs for your reader. Browser audio codec support varies.

You can also place your own files in Booksnatch's media folder and choose **Link files** on the request. In Docker, copy a folder named `books` with `docker compose cp ./books folio:/data/media/`. Supported extensions are EPUB, PDF, MP3, M4B, M4A, Ogg, Opus, FLAC, and WAV. Separate audio tracks are ordered by filename.

## Series search

Set `FOLIO_HARDCOVER_TOKEN` to a [Hardcover API token](https://hardcover.app/account/api) in the Compose `.env` file or the Booksnatch server environment, then recreate the Compose service or restart the standalone server. For GitHub Actions deployments, set it as a secret in the `infrastructure` environment before running Deploy Folio. **Search catalogs** shows matching Hardcover series alongside Open Library books. Expand a series to see its volumes in Hardcover's catalog order, which may differ from audiobook numbering. The token stays on the server.

## Release sources

Open **Admin → Sources** as an admin. Add a name, the Torznab or Newznab API URL for a Prowlarr, Jackett, or compatible indexer, and its API key. Use **Test connection** to check the feed’s capabilities. Choose which formats the feed should serve. Booksnatch searches the Books/EBook category (7020) for ebooks and the Audio/Audiobook category (3030) for audiobooks. Changes take effect immediately.

In **Requests**, choose **Search sources** on a title and select a release. With a compatible download client configured, send the release, then use **Download status** to follow progress and link the finished files. Booksnatch accepts BitTorrent v1 magnets and torrent files served by the configured indexer. Use the indexer's proxied torrent or NZB URLs when the tracker is on another host. Release search reports each failed source alongside successful results.

## Automatic acquisition

1. Back up the existing database and configuration. Start the updated Booksnatch against the same data directory and media mounts. SQLite adds the request and job state on startup. Existing requests remain approved and linked media stays available at its original path.
2. Configure and test your sources and download clients. Each title can have one ebook request and one audiobook request.
3. Open **Admin** and edit the ebook and audiobook profiles. Give allowed extensions without a dot, an optional language code such as `en`, and optional byte limits. A zero byte limit leaves that bound open. Configured size and language rules require enough evidence in the feed to pass. When a profile allows only some extensions, the release name must advertise a permitted extension. Booksnatch checks the completed file extensions again.
4. Open **Automation settings** and enable automatic acquisition. Booksnatch searches approved unfulfilled requests, retries wanted titles on the configured interval, and polls reserved downloads. Eligible releases are ranked by preferred-term matches, author matches, and then seed count. In **Search sources**, select a result to see its rank and individual rule results. Admins can choose a release manually regardless of profile eligibility.
5. Leave the import roots empty to link files in place. To organize imports, set a relative root such as `ebooks` or `audiobooks` beneath `/data/media`. Mount that directory writable and give the Booksnatch service user write access. A separate ebook ingest application can watch the same directory. Booksnatch creates author and title subdirectories and uses hardlinks or copies. Source files remain in the download directory for seeding.
6. Check **Requests** for job status. Use **Retry automation** after fixing a source, mount, or client problem. If the download needs review, open **Download status**, select the correct completed files, and link them. Review entries also support linking files from the regular media folder. Release selection, magnets, and manual linking remain available to admins with automation disabled.

Booksnatch persists the selected release and download assignment before sending it. Run one Booksnatch server process per database. Keep the assigned client configured and keep its queue and history until the import finishes. If a Usenet submission is unresolved, inspect the assigned client for its `folio-<release hash>` job. Restore that job in the client if possible. If you confirm it never arrived, use **Resubmit missing NZB**. Booksnatch checks the queue and history before reissuing the same release.

### Import audiobooks without seeding

In **Admin → Automation settings**, keep the default **Audiobook import root** of `audiobooks` on m920 and enable **Remove completed qBittorrent audiobook downloads after import**. The m920 Compose configuration mounts Audiobookshelf’s `Books/Folio` library subfolder at that location. For a custom deployment, mount a writable directory under Booksnatch’s media root that Audiobookshelf also scans.

Booksnatch saves the organized files and updates its library entry before asking qBittorrent to remove the finished job and original download data. Cleanup retries independently after errors or restarts. This option applies to future audiobook imports, including files selected in **Download status**. Booksnatch retains the original data if the torrent contains additional files requiring review or if the client lacks automatic cleanup. Audiobookshelf can discover the new folders using its watcher or with the optional scan endpoint.

## Download clients

qBittorrent uses the existing `FOLIO_QBIT_*` settings and `/downloads` → `/data/media/.downloads` mapping. Configure additional clients with the server-only JSON array `FOLIO_DOWNLOAD_CLIENTS`. Booksnatch uses the first matching configured client by protocol and format, with qBittorrent as the default torrent route. Use **Admin → Acquisition** to test each configured client. Keep the client IDs stable so existing jobs remain assigned.

```json
[
  {"id":"sab","type":"sabnzbd","url":"http://sabnzbd:8080/api","apiKey":"your-key","category":"books","formats":["ebook"],"remoteRoot":"/complete","mediaRoot":".usenet"},
  {"id":"nzbget","type":"nzbget","url":"http://nzbget:6789/jsonrpc","username":"folio","password":"your-password","category":"books","formats":["audio"],"remoteRoot":"/complete","mediaRoot":".nzbget"},
  {"id":"transmission","type":"transmission","url":"http://transmission:9091/transmission/rpc","username":"folio","password":"your-password","formats":["audio"],"remoteRoot":"/downloads","mediaRoot":".transmission"},
  {"id":"deluge","type":"deluge","url":"http://deluge:8112/json","password":"your-web-password","formats":["ebook"],"remoteRoot":"/downloads","mediaRoot":".deluge"},
  {"id":"aria2","type":"aria2","url":"http://aria2:6800/jsonrpc","token":"your-rpc-secret","formats":["ebook"],"remoteRoot":"/downloads","mediaRoot":".aria2"},
  {"id":"rtorrent","type":"rtorrent","url":"https://seedbox.example/RPC2","username":"folio","password":"your-password","formats":["audio"],"remoteRoot":"/downloads","mediaRoot":".rtorrent"}
]
```

For each client, mount its `remoteRoot` on Booksnatch at `/data/media/<mediaRoot>` using a Compose override. A read-only mount is sufficient for in-place linking or as an organized import source. Ensure completed paths remain under the configured remote root. For Deluge, connect the Web UI to its daemon. The Transmission adapter uses the legacy hyphenated RPC interface. For aria2, enable its session file and preserve stopped jobs until import. For rTorrent, use an authenticated HTTP XML-RPC bridge with rTorrent 0.9.7 or later and a download root without spaces. Each example illustrates a client configuration. Select only the routes you intend to use, since entries for the same protocol and format are resolved in array order. Store settings containing credentials in a protected environment file or the deployment's secret store.

## Follows and upcoming releases

Open **Follows** to track an Open Library author by name or a Hardcover series. You can also follow a series directly from the Discover result. Choose the format per follow. Booksnatch refreshes follows approximately daily and lists future volumes when Hardcover provides a full date. Open Library author follows show the latest catalog results available by exact author name. Turn on **Request missing titles** to place requests for current titles in your chosen format. Automatically generated requests await admin approval. Upcoming volumes become eligible as their dates arrive. Booksnatch reuses same-format requests for the same catalog work or matching normalized title and author across providers.

## Notifications and Audiobookshelf

On m920, completed audiobook downloads use `audiobooks` as the import root unless an admin sets another root. Booksnatch mounts `/srv/homelab/media/audiobooks/Books/Folio` at `/data/media/audiobooks`, and Audiobookshelf sees that directory at `/audiobooks/Books/Folio` in its existing library. This applies to automatic imports and **Link completed files**. Run an Audiobookshelf library scan if automatic scanning is disabled. Previously linked downloads stay at their saved paths.

Set `FOLIO_NOTIFICATIONS` to a server-only JSON array. Give each destination a stable ID, URL, kind (`webhook`, `discord`, or `slack`), and events (`approval`, `grab`, `import`, or `failure`). A generic webhook receives a JSON event with the title, format, timestamp and optional failure detail. Discord and Slack format that same event for their channels. Generic webhook receivers can deduplicate retries using `X-Folio-Event-Id`.

```json
[
  {"id":"activity","kind":"webhook","url":"https://example.com/folio-events","token":"optional-bearer-token","events":["approval","grab","import","failure"]}
]
```

For an Audiobookshelf scan after an audiobook import, set `FOLIO_ABS_SCAN_URL` to the full `https://audiobookshelf.example/api/libraries/LIBRARY_ID/scan` endpoint and set `FOLIO_ABS_SCAN_TOKEN` to an authorized API token. Mount the Booksnatch audiobook destination into that Audiobookshelf library. Direct links can also be scanned if Audiobookshelf can see the same download directory. A failed notification or scan is retried independently of import. Admin shows pending deliveries and exhausted retries.

## Backup, restore, and migration

Run these commands with Node.js 24+, using paths to the Booksnatch data directory and a new directory for each backup or restore. SQLite snapshots include committed WAL data, profiles, requests, source settings, and download assignments. Supply the optional environment file to include server configuration.

```sh
node folio-backup.mjs backup ./data ./folio-backup-2026-12-07 ./.env
node folio-backup.mjs restore ./folio-backup-2026-12-07 ./folio-restored
```

Protect backups like your credentials. To switch to a restored copy, stop Booksnatch, mount the restored directory as its data directory, use the restored `folio.env` or the original deployment secrets, and reattach the media and downloader mounts at their original paths. Media and download client data are backed up separately. Review automation and target mounts before starting a restored instance.

**Readarr.** Keep the source files, mount the existing Readarr library read-only under Booksnatch’s media directory, and export Readarr book metadata and book-file paths to a JSON manifest. Join books to their files by book ID in your export, then rewrite each path to be relative to Booksnatch’s media root. Use a stable string ID, the intended format, and tracks in playback order.

```json
[
  {"id":"42","title":"Example Book","author":"Example Author","format":"ebook","files":["readarr-books/Example Author/Example Book.epub"]}
]
```

Start the updated Booksnatch once to migrate the database. Stop it and back it up before running the manifest import. The default command previews the count. Run with `--apply` after reviewing it. Booksnatch links supported files in place, skips entries with existing library links, and reports conflicting or invalid paths.

```sh
FOLIO_DATA=./data node import-readarr.mjs ./readarr-manifest.json
FOLIO_DATA=./data node import-readarr.mjs ./readarr-manifest.json --apply
```

**Prowlarr.** Use **Admin → Sources → Import Prowlarr sources** with the server URL and Prowlarr API key. Preview feeds, then select **Import eligible feeds** to add enabled indexers advertising ebook or audiobook categories. Existing feeds are skipped. You can also copy one Torznab or Newznab URL from Prowlarr and choose formats manually. Test each feed after import. Private tracker settings and credentials stay in Prowlarr.

Run `node --test` to exercise the request and media routes with mocked services and temporary directories.

## Run Booksnatch directly

Use Node.js 24 or newer and run `npm ci` followed by `npm start`, then visit [Booksnatch](http://127.0.0.1:6270). Booksnatch creates `data/folio.sqlite` and `data/media`. Set `FOLIO_DATA` to change the data directory or `PORT` to change the port. The documented dedicated downloader setup uses Docker Compose.

Install FFmpeg and put `ffprobe` on the server's PATH to display embedded audiobook chapters and durations. The Docker image includes it. When metadata is unavailable, Booksnatch uses one numbered chapter per linked file.
