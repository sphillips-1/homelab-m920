# Folio

Folio is a self-hosted library manager for ebooks and audiobooks. It follows [HolyArrs](https://github.com/HolyArrs/HolyArrs)' discovery → request → library workflow.

## Deploy production with GitHub Actions

The homelab **Deploy** workflow adds the Folio route through Terraform and Cloudflare, then deploys the service on the m920 runner. It creates the confidential Folio OIDC provider in the existing authentik instance, registers the callback, and binds access to the `folio-users` group. The existing Google-linked homelab owner is enrolled on first deployment.

Folio opens at [folio.shelfgoblin.dev](https://folio.shelfgoblin.dev/). An authentik administrator can grant additional access through `folio-users`. All members share the Folio library. The dedicated downloader is reachable only from Folio's Docker network and from the m920 loopback address.

Application configuration is under `/srv/homelab/appdata/folio` and `/srv/homelab/appdata/folio-qbittorrent`. The deployment generates downloader credentials in the root-owned `/srv/homelab/appdata/folio-deploy` directory. Back up those directories and `/srv/homelab/media/folio` for recovery.

## Admin storage settings

Sign in as an authentik superuser with Folio access and open **Admin**. Sign out and back in if you were signed in before the admin feature was enabled. The page controls `FOLIO_HOLYARRS_MEDIA`, `FOLIO_HOLYARRS_MEDIA_PATH`, and `FOLIO_REIMPORT_AUDIOBOOKS`. Saving sets overrides in Folio's database for the next m920 **Deploy** workflow. **Use GitHub defaults** clears the overrides. The page shows the current mount separately from the saved values.

## Link audiobooks from HolyArrs storage

The first m920 deployment with bulk import links the existing audiobooks into **Library**. It reads titles, authors, and track order from Audiobookshelf's catalog. It also links supported audio files outside the catalog using their folders. The import writes only to Folio's database and reports its counts in the deployment logs.

To run the import again, set `FOLIO_REIMPORT_AUDIOBOOKS=true` in the GitHub `infrastructure` environment, rerun **Deploy**, and clear the variable afterward. The import reuses existing links instead of duplicating tracks.

On m920, Folio mounts `/srv/homelab/video-data/media/audiobooks/Books` read-only under `holyarrs-audiobooks`. Open an audiobook request, select **Link files**, and filter by title, filename, or folder. Folio streams files in place.

To disable this mount, set the GitHub `infrastructure` variable `FOLIO_HOLYARRS_MEDIA` to `false`. To choose another source, set `FOLIO_HOLYARRS_MEDIA_PATH` to a directory beneath `/srv/homelab/video-data/media` on the same filesystem. Apply either setting by rerunning **Deploy**. Changing the source directory can invalidate previously linked paths.

For a standalone Docker host, set `FOLIO_HOLYARRS_MEDIA_PATH` to the existing media directory and use `docker compose -f compose.yaml -f compose.holyarrs.yaml up --build -d`.

## Run the full stack with Docker

```sh
docker compose up --build -d
```

1. For local sign-in, open [Folio](http://127.0.0.1:6270) and create your owner account with a password of at least 12 characters. For single sign-on, follow the authentik setup below.
2. Run `docker compose logs qbittorrent` and locate the temporary Web UI password. Open [qBittorrent](http://127.0.0.1:6271), sign in as `admin`, then set a permanent Web UI password under **Tools → Options → Web UI**.
3. Copy `.env.example` to `.env` and fill in the qBittorrent Web UI credentials. If the password contains dollar signs or spaces, use single quotes around its value.
4. Run `docker compose up -d folio` to apply the credentials. The credentials connect Folio to its dedicated downloader. Your Folio owner account uses its own password.

The Compose ports are bound to the Docker host's loopback address. On a remote host, connect over an SSH tunnel to complete setup. For HTTPS behind a reverse proxy, preserve the public Host header and set `FOLIO_ALLOWED_HOSTS` to the hostname and `FOLIO_SECURE_COOKIE=1` in Folio's environment. For local sign-in, create the owner account before making the app reachable remotely.

## Sign in with authentik

1. In authentik, create a Folio application with a confidential [OAuth2/OpenID Connect provider](https://docs.goauthentik.io/add-secure-apps/providers/oauth2/create-oauth2-provider/). Use the default per-provider issuer mode, enable the authorization code flow and the `openid` scope, and select an RSA signing key for RS256.
2. Set the strict redirect URI to `https://folio.example.com/api/auth/authentik/callback`. Replace `folio.example.com` with your Folio hostname. Route that HTTPS hostname to Folio on port 6270 and preserve the public Host header.
3. Bind an authentik policy or group to the Folio application to control access. Folio has one shared library and every authorized account can manage it. To pin access to one account, also set `FOLIO_AUTHENTIK_OWNER_SUBJECT` to that user's exact OIDC `sub` value for this provider.
4. Fill in the authentik settings in `.env` and run `docker compose up --build -d folio`.

| Environment variable | Value |
| --- | --- |
| `FOLIO_PUBLIC_URL` | Folio's public HTTPS origin, such as `https://folio.example.com` |
| `FOLIO_AUTHENTIK_ISSUER` | The issuer from authentik's discovery document, such as `https://auth.example.com/application/o/folio/` |
| `FOLIO_AUTHENTIK_CLIENT_ID` | The provider's client ID |
| `FOLIO_AUTHENTIK_CLIENT_SECRET` | The provider's client secret |
| `FOLIO_AUTHENTIK_OWNER_SUBJECT` | Optional exact OIDC subject for a single authorized account |

Open your Folio HTTPS URL to go directly to authentik. An active authentik session can carry you through sign-in. If sign-in fails or you sign out of Folio, choose **Sign in with authentik** to start again. Your authentik session continues to apply to other applications. Existing local credentials become available again if you remove the authentik settings.

## Download and add a title

1. Select **Search catalogs** to find titles in [Open Library](https://openlibrary.org/dev/docs/api/search), or select **Add title**. Request the ebook, audiobook, or both. Catalog results provide work-level metadata.
2. Open **Requests**, choose **Download from magnet**, and paste the magnet link for the edition you want. Folio accepts BitTorrent v1 magnets with a 40-character hexadecimal BTIH hash.
3. Open **Download status** to check progress. When finished, choose **Link completed files** to add matching files to the library. Files stay in qBittorrent's download volume so the torrent can keep seeding. Removing a Folio entry leaves the torrent and its data in place.
4. Play audiobooks in the browser, open PDFs, or download EPUBs for your reader. Browser audio codec support varies.

You can also place your own files in Folio's media folder and choose **Link files** on the request. In Docker, copy a folder named `books` with `docker compose cp ./books folio:/data/media/`. Supported extensions are EPUB, PDF, MP3, M4B, M4A, Ogg, Opus, FLAC, and WAV. Separate audio tracks are ordered by filename.

## Series search

Set `FOLIO_HARDCOVER_TOKEN` to a [Hardcover API token](https://hardcover.app/account/api) in the Compose `.env` file or the Folio server environment, then recreate the Compose service or restart the standalone server. For GitHub Actions deployments, set it as a secret in the `infrastructure` environment before running **Deploy**. **Search catalogs** shows matching Hardcover series alongside Open Library books. Expand a series to see its volumes in Hardcover's catalog order, which may differ from audiobook numbering. The token stays on the server.

## Release sources

Open **Admin → Sources** as the local owner or an authentik superuser. Add a name, the Torznab API URL for one Prowlarr or Jackett indexer, and its API key. Choose which formats the feed should serve. Folio searches the Books/EBook category (7020) for ebooks and the Audio/Audiobook category (3030) for audiobooks. Changes take effect immediately.

In **Requests**, choose **Search sources** on a title and select a release. With qBittorrent configured, send the release, then use **Download status** to follow progress and link the finished files. Folio accepts BitTorrent v1 magnets and torrent files served by the configured indexer. Use the indexer's proxied torrent URLs when the tracker is on another host.

## Run Folio directly

Use Node.js 24 or newer and run `npm ci` followed by `npm start`, then visit [Folio](http://127.0.0.1:6270). Folio creates `data/folio.sqlite` and `data/media`. Set `FOLIO_DATA` to change the data directory or `PORT` to change the port. The documented dedicated downloader setup uses Docker Compose.

### Audiobook chapters

Folio uses FFmpeg's `ffprobe` to display embedded audiobook chapters and durations. The Docker image includes it. When metadata is unavailable, Folio uses one numbered chapter per linked file.
