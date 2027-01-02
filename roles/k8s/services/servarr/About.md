# Servarr Role — Architecture & Decisions

## Overview

Deploys the *arr apps — sonarr, radarr, lidarr, whisparr and prowlarr — together in one namespace of their own
(`k8s_servarr.namespace`, default `servarr`), which the role makes itself (the namespace helper,
`roles/k8s/foundation/_helpers/k8s_namespace`). Same apps as autobott's bare-OS `roles/servarr/*`: their config stays in host directories, and they share the media and download
directories with transmission, jellyfin and Samba through Unix permissions. Root reserves these directories for the
namespace as local PersistentVolumes (the volumes helper, `roles/k8s/foundation/_helpers/k8s_volumes`). Each present app
gets one route (the route helper, `roles/k8s/foundation/_helpers/k8s_route`), behind the cluster's single sign-on: the
apps have no login of their own.

## Decisions

- **One namespace, one `state` per app:** the *arrs talk to each other all the time (prowlarr pushes indexers to the
  others, they search through it), so they share a namespace, where a NetworkPolicy lets them in. Each app has its
  own `state` (default `absent`): `absent` deletes its Deployment, Service and config claim, and root deletes the
  claim's PersistentVolume; the config directory stays on the host. The route helper deletes its route (the Ingresses
  `<app>` and `<app>-bypass`). The namespace itself is the role's, one for all its apps: the namespace helper claims it
  for `servarr` (label `autobott-k8s/owner`), whichever apps are present. With every app absent and the role on, the
  namespace stays, empty. The role's own `state: absent` deletes the namespace with every app, their routes and their
  PersistentVolumes (the host directories stay).
- **Images:** the rootless builds of home-operations (`ghcr.io/home-operations/<app>`): they run as any uid, keep
  their state in `/config`, and work with a read-only root filesystem. LinuxServer images are not used: their umask
  setting doesn't work without root, and they have no whisparr. Pinned versions:

  | App | Version | Channel |
  |-----|---------|---------|
  | sonarr | `4.0.20.3012` | the last v4 build: v5 is a pre-release whose database upgrade is one way |
  | radarr | `6.4.4.10685` | upstream stable |
  | lidarr | `3.1.6.5078` | develop: the image has no stable builds |
  | whisparr | `2.0.0.2151` | nightly, as in autobott |
  | prowlarr | `2.6.5.5623` | upstream stable |

- **Behind the cluster's single sign-on:** as on autobott's bare-OS hosts, one login opens every app, and the apps
  have no login of their own.
  - Each present app gets one route, named after it, from `apps.<app>.route` (fields: the header of
    `roles/k8s/foundation/_helpers/k8s_route/tasks/main.yaml`). The role fills in `sso: true` and the TLS (below); `hosts`
    has no default, the inventory sets it: `route: {hosts: [sonarr.example.com]}`. The sign-on (`k8s.sso`) checks
    every request (bypass paths aside, below), and a browser that isn't logged in goes to its portal. The apps answer
    over HTTPS, at their route's host (on the vagrant VM `https://<app>.k3s.localhost:8446/`); over plain HTTP the
    sign-on refuses every request (`400`).
  - The role labels every app's Service `autobott-k8s/sso: required`: the route helper refuses a route to it without
    `sso: true`, so an app with no login can't be left open by a missing line. Before the Deployments, the helper also
    deletes the Ingresses of the namespace that reach an app outside the sign-on (left from an older deploy, or made
    by hand). A `<app>-bypass` that the role renders stays.
  - The apps' own login is off: `<APP>__AUTH__METHOD=External` (an auth proxy in front of the app) and
    `<APP>__AUTH__REQUIRED=Enabled`, from the environment. Everything else is set in the app's UI and stored in its
    config directory.
  - The sign-on comes first (`foundation/authelia`): the route helper fails the run while it isn't deployed.
  - `External` is safe because only the ingress controller reaches the apps from outside their namespace: the
    NetworkPolicies let in the ingress controller and the namespace's own pods, nothing else. The role applies them
    first, then the Services, the routes behind the sign-on, and the Deployments last, so no app runs before it is
    isolated and its routes are closed.
- **TLS:** with `tls_wildcard` set (e.g. `example.com`) the routes default to `tls: wildcard`: one Certificate for
  `*.example.com` in the namespace, from the cluster's issuer, for all the apps, and each host must be one label below
  the domain (`sonarr.example.com`). Without it they default to `tls: host`, a certificate per route. A route may set
  its own `tls`.
- **Bypass paths:** the tools that call an app's API (scripts, other apps) send its API key and can't log in at
  the sign-on's portal. They are the `sso_except_paths` of the app's route, as in autobott's Caddy vhosts:
  `sso_except_paths: [/api]`. Default none: the whole app stays behind the sign-on. Caddy matches those entries
  exactly (`/rest` plus `/rest/*` for a subtree), while an entry here covers the paths below it: port `/rest/*` as
  `/rest`. How they work (the `<app>-bypass` Ingress, HTTPS only, the exact path rules, the pruning) is in the route
  helper, `roles/k8s/foundation/_helpers/k8s_route`.
  - Only the *arrs should have them. Their API asks for the app's API key even with `External` login (`401` without
    it): the key is all that protects a bypassed path, and it stays secret as long as the UI, which hands it out,
    stays behind the sign-on. The other apps behind the sign-on have no login of their own left, so a bypass would
    open them to anyone.
  - Everything else (`/`, the UI, `/initialize.json`, which gives out the API key) still goes through the sign-on.
- **whisparr's settings in its `config.xml`:** whisparr 2.0 reads no `WHISPARR__*` variable (its binaries have no
  support for options from the environment, unlike sonarr's), so the environment above does nothing for it. An init
  container, `config-xml` (whisparr's image, with its own `sh`, `sed` and `grep`), writes `AuthenticationMethod
  External`, `AuthenticationRequired Enabled`, `BindAddress *` and `Port <port>` into `/config/config.xml` before
  every pod start: it replaces an element that is there, adds a missing one before `</Config>`, and starts a
  missing file (fresh install) as `<Config></Config>`, which whisparr completes, API key included. It runs as the
  app's user, with its umask.
- **Listen address and port from the environment:** `<APP>__SERVER__BINDADDRESS=*` and `<APP>__SERVER__PORT=<port>`
  win over `config.xml` (whisparr's init container writes them into it). A `config.xml` from autobott's bare-OS
  install binds to `127.0.0.1` (its `bind_ip`, behind Caddy): without them the migrated app would only listen inside
  its pod and never get ready.
- **umask wrapper:** the container runs `sh -c 'umask <umask> && exec /usr/bin/catatonit -- /entrypoint.sh'` (the
  image's entrypoint), so the files the app writes stay group-writable (`0002`) for the other apps of the media
  group.
- **User and group, no `fsGroup`:** the pods run as `uid`/`gid` (`runAsUser`/`runAsGroup`), the owner of the host
  directories. `fsGroup` would make the kubelet chown the whole media library.
- **Mounts at the host path:** shared volumes are mounted at their host path (`/srv/media` in the pod is
  `/srv/media` on the host), so the paths stored in the apps' databases keep working after a move from the bare-OS
  install. The config directory is mounted on `/config`.
- **NetworkPolicies:** the ingress controller reaches the app ports, and the namespace's pods reach each other.
  Nothing else gets in. Egress is open: the apps need indexers, metadata providers and download clients.
- **In-cluster URLs:** download client `transmission.transmission:9091` (transmission lets in the pods labelled
  `autobott-k8s/transmission-client`, as the *arrs are), jellyfin `jellyfin.jellyfin:8096` (once the jellyfin role
  lists `servarr` in its `allowed_namespaces`), prowlarr ↔ apps `http://<app>.servarr:<port>` (e.g. `http://sonarr.servarr:8989`).
- **`Recreate` updates:** the apps keep SQLite databases in their config directory, so two pods never run on it at
  once.
- **Post setup (`post_setup`, `tasks/setup.yaml`):** after the Deployments, the role connects the present apps over
  their APIs. Two steps, each with its own `enabled`:
  - `prowlarr` (default on, with prowlarr present): every present *arr in prowlarr's Applications (Settings → Apps),
    named after the app (`Sonarr`), with the URLs `http://prowlarr.<namespace>:<port>` and
    `http://<app>.<namespace>:<port>`, full sync. Prowlarr then pushes its indexers to them. The entry of an app set to
    `absent` is deleted, if it still points at the app's Service.
  - `transmission` (default off): transmission as a download client of every present *arr but prowlarr (whose own
    download client is only for manual grabs), named `Transmission`, at `host:port` and `url_base` with the RPC login
    (`username`, `password`). The password is required: in the inventory secrets, the same secret as
    `k8s_transmission.rpc.password`. New entries get the schema's default categories (`tv-sonarr`, `radarr`,
    `lidarr`: subfolders of transmission's download directory, which its `autoclean` targets can name). Saved without
    the app's connection check (`forceSave`): the role doesn't depend on transmission running. The playbook runs
    transmission first anyway.
  - The *arrs' pods carry the label `autobott-k8s/transmission-client: "true"`: transmission's NetworkPolicy lets
    the pods with that label in. Transmission names no client namespace, and the servarr role reads none of its
    settings: the inventory gives both roles the same address and login.
  - Each app's API key comes from the `<ApiKey>` of the `config.xml` in its config directory, which the app writes on
    its first start. Ansible reads it on the host and keeps it out of the output (`no_log`). The inventory holds no key.
  - Ansible calls the APIs from the host, at the Services' ClusterIPs. The NetworkPolicies let the node's own traffic
    in (the readiness probes come from there too).
  - An entry is matched by name. A missing one is added. One is updated when a compared setting differs (the URLs, or
    host, port, URL base and username), or when the app's connection test fails: the apps return API keys and
    passwords masked, so a changed secret shows up only in the test, which checks the entry with the stored one.
    Entries under other names, and the sync level, categories, priority and tags of an entry, stay as set in the UI.
  - Skipped in check mode: a new app has no `config.xml` yet, and the API calls would change the apps.

## Backups

Off by default. With `backup.enabled: true` in `k8s_servarr`, the `k8s_backup` helper puts a borgmatic CronJob `backup`
in the namespace, weekly by default (`0 3 * * 0`). Each run archives only a dump of the main SQLite database of every
present app: `sonarr.db`, `radarr.db`, `lidarr.db`, `whisparr2.db` and `prowlarr.db` (`apps.<app>.db_file`, the name the
app gives it, checked by starting each pinned image once). The dump is consistent while the app runs. Nothing else is
backed up, by choice: not the config folders (`config.xml` with the API key, the backups the apps make themselves), not
`logs.db`, and never the media or downloads. Restore: with the app stopped, build a new
database from the dump (`sqlite3 <new file> < <dump>`, as the role's `uid`), put it in place of `<db_file>` in the app's
config folder and delete the old `<db_file>-wal` and `<db_file>-shm`. Never feed the dump into the existing file: that
fails and leaves old and restored rows mixed (see "Backups" in `roles/k8s/About.md`).

- **One uid.** The CronJob runs as the role's `uid` and `gid`, and every config folder is mode 0750 for its app's uid and
  gid. With `backup.enabled`, a present app with another `uid` or `gid` fails the run before anything changes, naming
  the apps: give them all the same user. Apps migrated from autobott under their own users (see below) can't be backed
  up until they are moved to one.
- **An app that never started fails the backup Job, not the run.** The role only applies the CronJob: it runs no
  backup and never reads the databases, so the deploy succeeds. The backup mounts the config folders read-only and can't
  create a database, so when the scheduled Job runs and a present app's `db_file` is missing, that Job fails and the
  whole servarr archive of that week is lost, the other apps' dumps too. See it with
  `kubectl -n <namespace> get jobs` and the Job's logs (`kubectl -n <namespace> logs job/<job>`). Set the app to
  `absent` to leave it out, or let it start once.
- The archives go to every repository of `backup.repositories`: a host folder (`<path>/servarr`) and/or a borg server
  over SSH. With `backup.enabled: false` the helper deletes what an earlier run made; the host folders (repositories,
  cache) stay, as do they when servarr is removed.

The settings, the repositories, retention and the restore: "Backups" in `roles/k8s/About.md` and the header of
`roles/k8s/foundation/_helpers/k8s_backup/tasks/main.yaml`.

## Migrating from autobott

For each app, on a host where autobott installed it:

1. Stop and disable the bare-OS app: `systemctl disable --now <app>.service` (and turn off its autobott role,
   `run_role_<app>: false`).
2. Point the app at its old state and owner:
   ```yaml
   k8s_servarr:
     gid: 800                       # smbmedia, the group of the media directories
     umask: "0007"
     volumes:                       # the media directories, as they are: no create
       - {name: tv, path: /media/library/tv}
       - {name: downloads, path: /media/downloads}
     apps:
       sonarr:
         state: present
         config_dir: /opt/sonarr/data
         uid: 1001                  # id -u sonarr
         volumes: [tv, downloads]
         route:
           hosts: [sonarr.example.com]
   ```
3. Deploy (`make run ... TAG=k8s-servarr`), with the cluster's single sign-on already deployed or enabled in the
   same run. The app keeps its database, settings and the API key of its `config.xml`. Its login and listen address come
   from the role: the environment wins over `config.xml`, and whisparr's init container rewrites its auth and bind
   settings at every pod start. Download client and inter-app URLs change to the in-cluster ones above.

## Configuration Reference

| Setting (`k8s_servarr.*`) | Default | Purpose |
|---------------------------|---------|---------|
| `namespace` | `servarr` | the namespace of all the apps, which the role makes |
| `state` | `present` | `absent` deletes the namespace with every app (the host directories stay) |
| `pod_security` | `restricted` | Pod Security level of the namespace (`restricted` or `baseline`) |
| `tls_wildcard` | `""` | domain of one wildcard certificate for the apps; set, the routes default to `tls: wildcard` |
| `data_dir` | `/var/lib/autobott-k8s/servarr` | parent of the apps' config directories |
| `uid`, `gid`, `umask` | `568`, `568`, `"0002"` | user, group and umask of every app |
| `volumes` | `[]` | shared host directories: `{name, path, read_only: false, create: false}` |
| `post_setup.prowlarr.enabled` | `true` | with prowlarr present, add the present *arrs to its Applications |
| `post_setup.transmission` | `{enabled: false, host: transmission.transmission, port: 9091, url_base: /transmission/, username: transmission, password: ""}` | transmission as the *arrs' download client; password required with `enabled` |
| `apps.<app>.state` | `absent` | `present` deploys the app |
| `apps.<app>.version` | see the table above | image tag |
| `apps.<app>.port` | app port | Service port |
| `apps.<app>.config_dir` | `""` (`<data_dir>/<app>`) | the app's config directory |
| `backup` | off | the weekly dump of the present apps' SQLite databases (see "Backups") |
| `apps.<app>.volumes` | `[]` | names of the shared volumes it mounts |
| `apps.<app>.route` | `{hosts: []}` | its route; `hosts` is required, `sso: true` and the TLS above by default |
| `apps.<app>.db_file` | app's database name | the SQLite file in the config directory that the backup dumps (`sonarr.db`, ...) |
| `apps.<app>.uid`, `gid`, `umask` | role values | per-app override |
| `apps.<app>.resources` | 10m CPU / 128Mi requested, 1Gi limit | |

| File | Purpose |
|------|---------|
| `tasks/main.yaml` | checks, namespace, host directories, deletes absent apps, manifests, routes, Deployments |
| `tasks/setup.yaml` | post setup: the *arrs in prowlarr's Applications, transmission as their download client |
| `templates/pvc.yaml.j2` | a claim per shared volume and per app config |
| `templates/deployment.yaml.j2` | one per present app; whisparr's with the `config-xml` init container |
| `templates/service.yaml.j2` | one per present app, labelled `autobott-k8s/sso: required` |
| `templates/netpol.yaml.j2` | ingress controller → app ports; pods of the namespace → each other |
