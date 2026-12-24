# Prowlarr

Prowlarr is an additional indexer manager for HolyArrs. Jackett remains
deployed and existing HolyArrs sources are unchanged. The pinned stable
LinuxServer image runs on the shared `homelab` Docker network, with only
`/srv/homelab/appdata/prowlarr` mounted at `/config`. It does not mount
media or download directories.

## Deployment and first-time setup

The normal GitHub Actions Deploy workflow (infrastructure environment)
starts and verifies Prowlarr. Its admin UI is bound to loopback only; do
not add a public tunnel or router rule.

Use an SSH tunnel for administration only (not deployment):

```sh
ssh -N -L 19696:127.0.0.1:9696 sean@192.168.4.27
```

Visit `http://127.0.0.1:19696`. Set up authentication on first launch,
using a unique password. Keep the API key and any indexer credentials in
the apps' private persistent state, not in Git.

## HolyArrs integration

1. Add and test the authorized Torznab/Newznab feeds you wish to use in
   Prowlarr. Check whether they support anime/TV categories and search.
2. Open HolyArrs Settings > Indexers > Prowlarr or Jackett > Link.
   Select Prowlarr, use the Docker URL `http://prowlarr:9696`, and
   enter the private API key from Prowlarr Settings > General.
   HolyArrs may require a local password on the account before linking.
3. Test and link, checking for duplicate sources. Leave existing
   Jackett and built-in sources intact. Do not enable automatic
   searches for an unverified feed.
4. For authorized anime, use a separate TV quality set rather than
   changing the global Standard profile. Prefer English audio or
   verified dual audio and test the release parser with a synthetic
   sample name. Confirm audio tracks on any authorized test file.

A successful container health check confirms the service is available,
not that any particular indexer is configured or healthy.

Rollback: remove Prowlarr sources from HolyArrs if linked, revert the
service change through GitHub Actions, and preserve its private appdata.
If removing the service permanently, arrange an approved pipeline
cleanup for the container; do not remove its appdata.

References: [LinuxServer Prowlarr](https://docs.linuxserver.io/images/docker-prowlarr/),
[HolyArrs sources](https://docs.holyarrs.com/downloads/sources/).
