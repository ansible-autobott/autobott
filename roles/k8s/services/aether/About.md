# Aether Role — Architecture & Decisions

## Overview

Aether (https://github.com/aether-music-player/aether-server), a music server with a web player and an
OpenSubsonic API, in its own namespace (`k8s_aether.namespace`, default `aether`). It runs the upstream image
`ghcr.io/aether-music-player/aether-server` (`version`, default `0.14.1`). Its data directory (SQLite database, artwork
cache, task logs) and the music libraries are host directories, reserved for the namespace as local PersistentVolumes
(the volumes helper, `k8s_volumes`). It ports autobott's bare-OS role `webservices/aether` (a `.deb` with a systemd
unit).

## Decisions

- **Self-contained:** the role makes its namespace (`k8s_namespace`), reserves `data_dir` and the music `volumes`
  (`k8s_volumes`), applies the NetworkPolicy, the ConfigMap, the Secret, the claims and the Service, then its routes
  (`k8s_route`), then the Deployment. `state: absent` deletes the namespace with everything in it, and its
  PersistentVolumes; the host directories stay.
- **Database:** see "Database" below. Only `database: sqlite`; `postgres` fails the run.
- **Configuration:** `config.yaml` is rendered from the role's settings into the ConfigMap `aether`, mounted read-only
  at `/etc/aether` (where the image's command reads it). The secrets (the first admin's password, the fanart and
  TheAudioDB API keys) are in the Secret `aether`, mounted at `/etc/aether-secrets`; the configuration points at them
  with aether's `@file` syntax, like autobott's role did with root-only files. A change to either rolls the pod (a
  checksum annotation).
- **Data directory:** `data_dir` (default `/var/lib/autobott-k8s/aether`), owned by `uid:gid` (1000:1000, the image's
  `aether` user), mode `0750`, mounted at `/var/lib/aether` (the configuration's `DataDir`).
- **Music at its host path:** each entry of `volumes` is mounted at its host path, read-only unless `read_only: false`
  (the metadata editor writes tags, covers and artist images back). So `scan_folders` name host paths, as in
  autobott's role, and the role fails when a scan folder lies outside every volume. `extra_groups` become the pod's
  supplementary groups (e.g. autobott's `smbmedia`, 800), and `umask` wraps the image's command in `sh -c "umask ..."`
  (the image is Alpine, with `/bin/sh`). This replaces autobott's `readwrite_paths` and `extra_groups`.
- **Pod Security `restricted`:** non-root (the image's `aether` user), no privilege escalation, every capability
  dropped, read-only root filesystem with an `emptyDir` on `/tmp`, no ServiceAccount token. No fsGroup: it would chown
  the music libraries. `Recreate`: never two pods on one SQLite database.
- **Network:** a ClusterIP Service `aether` on 8075; a NetworkPolicy that lets only the ingress controller in.
  Observability (health and metrics) stays off; the readiness probe is a TCP check on 8075.

## Authentication

- **`none` is refused:** in a pod aether must listen on every interface (`0.0.0.0`), and aether itself refuses method
  `none` on a wildcard address. The role fails the run before anything changes.
- **`native` (default):** users in aether's database, with its own login form. The first admin
  (`auth.admin_bootstrap.user`, with the password from the inventory secrets) is seeded only while the user store is
  empty; the role fails without both. The routes default to `sso: false`.
- **`proxy-header`:** the identity comes from the cluster's single sign-on (Authelia sets `Remote-User` and
  `Remote-Groups`). The Service carries `autobott-k8s/sso: required`, so the route helper refuses a route without
  `sso: true` and deletes any Ingress that reaches aether outside the sign-on. The routes default to `sso: true` with
  `sso_except_paths: [/rest]`: the Subsonic clients sign in there with their API key.
  - `trusted_proxies` may stay empty (trust any peer): the NetworkPolicy lets only the ingress controller reach aether.
  - On the `/rest` bypass Ingress nothing strips identity headers that a client sends itself. That is safe: aether reads
    the identity headers only on `/api/v0` (`app/router/proxy_auth.go`, `headerGuard`), and `/rest` authenticates only
    with its personal access tokens (`patIdentityResolver` in `app/router/main.go`). The bypass routes only `/rest`, so
    `/api/v0` stays behind the sign-on, where Authelia sets the headers. Checked in aether's source (main, 2026-12-31).

## Database

aether has **no PostgreSQL support**. Its only storage is SQLite (gorm with the `glebarez/sqlite` driver; `go.mod` has
no PostgreSQL driver), and its configuration has no database setting. So the role offers `database: sqlite` only, and
`database: postgres` fails the run with a message that points here. When aether gains a PostgreSQL driver, the role
would import the PostgreSQL helper (`k8s_postgres`, see `roles/k8s/foundation/zitadel`) for `database: postgres`, label the
pod `autobott-k8s/postgres-client: "true"` and pass the connection from the Secret `aether-postgres`.

## Limitations

- **No PostgreSQL** (above).
- **Untested on a cluster:** the read-only root filesystem, the `@file` secrets and the proxy-header mode come from
  the upstream Dockerfile and configuration, not from a run. The image is public on ghcr: k3s pulls it without a
  pull secret.
- **No observability endpoint:** the health and metrics server stays off.
