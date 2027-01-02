# Jellyfin Role — Architecture & Decisions

## Overview

Deploys Jellyfin in its own namespace (`k8s_jellyfin.namespace`, default `jellyfin`), with the official image (`docker.io/jellyfin/jellyfin`). It reads the
media libraries that the *arrs and Samba write; root reserves them, and Jellyfin's own directories, for the namespace
as local PersistentVolumes (the volumes helper, `roles/k8s/foundation/_helpers/k8s_volumes`). The role makes its own
namespace (the namespace helper, `k8s_namespace`) and its addresses (the route helper, `k8s_route`), from its own
settings.

## Decisions

- **Self-contained:** the role makes its namespace and claims it (label `autobott-k8s/owner=jellyfin`), reserves the
  host directories, applies the NetworkPolicies, the claims and the Service, then its routes, then the Deployment.
  `state: absent` deletes the namespace with everything in it, its routes and its PersistentVolumes; the host
  directories stay.
- **Routes:** `routes` is a list of the route helper's routes (fields: the header of
  `roles/k8s/foundation/_helpers/k8s_route/tasks/main.yaml`). The role fills in `name: jellyfin`, `sso: false` (Jellyfin
  has its own login) and `tls: host` (a certificate from the cluster's issuer); `hosts` has no default, the inventory
  sets it: `routes: [{hosts: [jellyfin.example.com]}]`. A route with `link: true` (default) is on the front page.
- **Read-only media:** Jellyfin only reads the libraries, so every media volume is mounted read-only unless it sets
  `read_only: false` (e.g. to let Jellyfin save artwork or subtitles next to the media).
- **Paths:** the data directory, and the config, cache and log directories, are mounted at their host path and passed
  to Jellyfin as `JELLYFIN_*_DIR`: its database stores absolute paths into them, and into the media. Empty
  `config_dir`, `cache_dir`, `log_dir` put them inside the data directory (`<data_dir>/config`, ...), as one volume.
  `XDG_CACHE_HOME` follows the cache directory (the image points it at `/cache`).
- **umask wrapper:** `sh -c 'umask <umask> && exec /jellyfin/jellyfin'` (the image's entrypoint).
- **User and group, no `fsGroup`:** the pod runs as `uid`/`gid`; `fsGroup` would chown the media libraries. To read
  media that only the media group can read, set `gid` to it.
- **NetworkPolicies:** the ingress controller reaches port 8096, and so do the pods of the namespaces in
  `allowed_namespaces` (e.g. `[servarr]`, for the *arrs' Connect → Jellyfin at `jellyfin.jellyfin:8096`).
- **Not included:** GPU transcoding (needs the GPU device in the pod, against the `restricted` Pod Security level),
  and DLNA and client auto-discovery (they need the host network or multicast). Clients connect through the Ingress;
  set `published_url` to the URL they should use.

## Backups

Off by default. With `backup.enabled: true` in `k8s_jellyfin`, the `k8s_backup` helper puts a borgmatic CronJob
`backup` in the namespace, weekly by default (`0 3 * * 0`). Each run archives, as the user's choice, the config only:

- the config folder (`system.xml`, `encoding.xml`, `database.xml`, ...): the claim `config` when `config_dir` is set,
  else the sub-folder `config` of the claim `data` (at `/data/data/config` in the backup pod: `exclude_patterns` use
  that path), and
- a consistent dump of the SQLite database `jellyfin.db` (users, libraries, watch state), made while Jellyfin runs. The
  database is in the data folder (`<data_dir>/data/jellyfin.db`), not in the config one: the helper mounts the claim
  `data` read-only for the dump, and the archive holds nothing else of it.

Not backed up: metadata and images (`<data_dir>/metadata`), plugins, the cache, the log and the media. A library
rescan rebuilds the metadata and images; the media are shared storage. Restore: with Jellyfin
stopped, build a new database from the dump (`sqlite3 <new file> < <dump>`, as Jellyfin's uid), put it in place of
`jellyfin.db` in `<data_dir>/data` and delete the old `jellyfin.db-wal` and `jellyfin.db-shm`. Never feed the dump
into the existing file: that fails and leaves old and restored rows mixed (see "Backups" in `roles/k8s/About.md`).

The CronJob runs as Jellyfin's `uid` and `gid`. If `jellyfin.db` is missing (Jellyfin never started) the backup Job
fails, not the Ansible run. The archives go to every repository of `backup.repositories`: a host folder
(`<path>/jellyfin`) and/or a borg server over SSH. With `backup.enabled: false` the helper deletes what an earlier run
made; the host folders (repositories, cache) stay, as do they when Jellyfin is removed.

The settings, the repositories, retention and the restore: "Backups" in `roles/k8s/About.md` and the header of
`roles/k8s/foundation/_helpers/k8s_backup/tasks/main.yaml`.

## Migrating from the Debian package (autobott)

1. Stop and disable the bare-OS server: `systemctl disable --now jellyfin` (and turn off its autobott role,
   `run_role_jellyfin: false`).
2. Point the role at the package's directories, so the paths in the database keep working:
   ```yaml
   k8s_jellyfin:
     data_dir: /var/lib/jellyfin
     config_dir: /etc/jellyfin
     cache_dir: /var/cache/jellyfin
     log_dir: /var/log/jellyfin
     uid: 110                     # id -u jellyfin
     gid: 800                     # smbmedia, the group of the media directories
     volumes:                     # the libraries, as they are: no create
       - {name: tv, path: /media/library/tv}
   ```
3. Deploy (`make run ... TAG=k8s-jellyfin`). Root keeps the four directories owned by `uid:gid`.

## Configuration Reference

| Setting (`k8s_jellyfin.*`) | Default | Purpose |
|----------------------------|---------|---------|
| `namespace` | `jellyfin` | the namespace it makes and deploys into |
| `state` | `present` | `absent` deletes the namespace (the host directories stay) |
| `pod_security` | `restricted` | Pod Security level of the namespace (`restricted` or `baseline`) |
| `routes` | `[{name: jellyfin, hosts: []}]` | its addresses; `hosts` is required, `sso: false` and `tls: host` by default |
| `version` | `"12.2"` | image tag |
| `uid`, `gid`, `umask` | `568`, `568`, `"0002"` | user, group and umask |
| `data_dir` | `/var/lib/autobott-k8s/jellyfin` | Jellyfin's data directory |
| `config_dir`, `cache_dir`, `log_dir` | `""` (inside `data_dir`) | directories of their own |
| `volumes` | `[]` | media: `{name, path, read_only: true, create: false}` |
| `allowed_namespaces` | `[]` | namespaces allowed to port 8096 |
| `published_url` | `""` | `JELLYFIN_PublishedServerUrl` |
| `backup` | off | the weekly backup of the config folder and `jellyfin.db` (see "Backups") |
| `resources` | 100m CPU / 512Mi requested, 4Gi limit | |

