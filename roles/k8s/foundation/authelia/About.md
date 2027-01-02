# Authelia Role — Architecture & Decisions

## Overview

Deploys Authelia (`ghcr.io/authelia/authelia`), the cluster's single sign-on: one login for every app behind it, like
Caddy's `forward_auth` and Authelia in front of the media apps on autobott's bare-OS hosts
(`roles/web-base/authelia`). It makes its own namespace (`k8s_authelia.namespace`, default `authelia`; the
namespace helper, `roles/k8s/foundation/_helpers/k8s_namespace`) and deploys Authelia into it: its Deployment, Service and
NetworkPolicy, the Traefik forwardAuth Middleware that the Ingresses of the routes with `sso: true` name, and the
portal's route (the route helper, `roles/k8s/foundation/_helpers/k8s_route`). Its database stays in a host directory,
reserved for the namespace as a local PersistentVolume (the volumes helper, `roles/k8s/foundation/_helpers/k8s_volumes`).
Users and sessions are its own: nothing is shared with a bare-OS Authelia.

## Decisions

- **One Authelia per cluster:** every protected app of the cluster shares it, so one login and one session cookie
  cover all the apps under the cookie's domain. On with `run_role_k8s_authelia` (default `false`). In
  `autobott.yaml` it runs before the apps: their routes with `sso: true` need its Middleware.
- **The Middleware is this role's, the Ingresses are the route helper's:** with `k8s.sso.controller: traefik` (the
  only one implemented) the role applies the forwardAuth Middleware (`templates/middleware.yaml.j2`), which sends every
  request of a protected route to Authelia's Service,
  `http://authelia.<namespace>.svc.cluster.local:9091/api/authz/forward-auth`. With another controller it applies
  none. The app roles never name it: a route says `sso: true`, and the route helper writes the Middleware's reference
  (`<namespace>-<name>@kubernetescrd`) into its Ingress. Differences between apps (one or two factors, groups) are
  Authelia rules, not more Middlewares.
- **The Middleware's name lives in one place:** the cluster settings `k8s.sso.traefik.namespace` and
  `k8s.sso.traefik.middleware` (`vars/k8s.yaml`, default `authelia` and `forwardauth`), which this role and
  the route helper both read. The role creates the Middleware in its own namespace, so it fails, before it changes
  anything, when `k8s_authelia.namespace` and `k8s.sso.traefik.namespace` differ. To move Authelia, change both.
- **The portal's route:** one route `authelia` (the route helper) to the Service `authelia`, on the hosts of the
  cookies' `authelia_url`s, so the portal's host is written once. `sso: false` (the portal can't sit behind itself),
  `https_only: true`, and from `route`: `tls` (default `host`: a certificate from the cluster's issuer
  `k8s.tls.issuer` for the portal's hosts), `link` and `title` (the front page lists it as `Authelia`).
- **Users from the inventory:** `users`, with the fields of the bare-OS `authelia.users` (`username`, `password`,
  `email`, `displayname`, `groups`, `disabled`, `salt`); the passwords go in the inventory secrets. The role hashes
  them with bcrypt, as on bare-OS, but with a salt that stays the same between runs: the user's `salt` (22
  characters of `./A-Za-z0-9`, checked before anything is deployed), or, when it is empty or left out, one derived
  from the username and `secrets.session`. The bare-OS role's random salt changed every hash on every run; here the
  users file renders byte-identical, so a run restarts Authelia (and logs everyone out) only when a user changed.
  ansible-core hashes with the controller's libxcrypt when it finds it, and falls back to passlib (`libpass` and
  `bcrypt` in `requirements.txt`) otherwise: both give the same hash on every run, but not the same as each other, so
  the first run from a controller of the other kind restarts Authelia once.
- **Cookies and rules, in the bare-OS shape:**
  - `cookies` (`name`, `domain`, `authelia_url`): one session cookie per domain. The default is one cookie on
    `k3s.localhost`, with the portal at `https://auth.k3s.localhost`, which fits the vagrant VM: set your own on a real
    host. The portal's route answers on the host of every `authelia_url`. A host whose browsers reach HTTPS on another
    port gives it in `authelia_url` (the vagrant VM: `https://auth.k3s.localhost:8446`).
  - The role refuses what Authelia refuses: an empty `cookies` or `rules` list, a cookie domain without a dot (bare
    `localhost`, hence the `k3s.localhost` default domain), and an `authelia_url` that isn't https or not on the
    cookie's domain or a host under it. Authelia's pod would never get ready, and the run would wait for it.
  - `rules` (`domain`: one pattern or a list, `policy`, optional `groups` and `resources`), like the bare-OS
    `authelia.sites`: the first rule that matches a request applies, and `default_policy: deny` refuses the rest, so
    an app that no rule covers stays closed. The default rule lets every user in on every host under the cluster
    domain with a password (`one_factor`).
- **HTTPS:** Authelia's portal must be https, and its session cookie only travels over HTTPS. The portal's route has
  `https_only: true` (Traefik's `websecure` only): it takes the password of every protected app, which plain HTTP would
  carry in clear text. Its certificate comes from the cluster's issuer (`route.tls: host`); with `route.tls: "off"`
  Traefik serves its self-signed default certificate (accept it once).
- **Authelia itself:**
  - Image pinned to the latest 4.39 release when the role was written (4.39.28; bare-OS pins 4.39.4).
  - SQLite in `data_dir` (`/data/db.sqlite3`): TOTP registrations survive restarts. Sessions live in memory: one
    replica, `Recreate`, and a restart logs everyone out, as on bare-OS (no Redis).
  - `secrets.session` and `secrets.storage_encryption_key` (same names as bare-OS) come from the inventory secrets
    and go into the Secret `authelia`. Authelia reads them from files (`AUTHELIA_SESSION_SECRET_FILE`,
    `AUTHELIA_STORAGE_ENCRYPTION_KEY_FILE`, and `AUTHELIA_NOTIFIER_SMTP_PASSWORD_FILE` with SMTP): the ConfigMap holds
    no secret. The storage key encrypts the database: Authelia doesn't start on a database encrypted with another
    key, so keep it.
  - Notifications go to `notification.txt` in `data_dir`, or to the SMTP server of `smtp` when `smtp.address` is set
    (same keys as bare-OS). Password reset and password change are off: the users come from the inventory.
  - Timeouts (inactivity 10m, expiration 1h, remember-me 1M) and the TOTP issuer as bare-OS.
  - Pod Security `restricted`: the pod runs as `uid`/`gid`, the owner of `data_dir` (as a non-root user the image's
    entrypoint runs `authelia` directly, without chown or su-exec), with a read-only root filesystem.
    `server.disable_healthcheck` keeps Authelia from writing `/app/.healthcheck.env` (for the image's Docker
    healthcheck) at start; the readiness probe asks `/api/health`.
  - Authelia reads its configuration, users and secrets at start: the pod template carries a checksum of the
    ConfigMap and the Secret, so a change rolls the pod.
  - NetworkPolicy, applied first: only the ingress controller reaches port 9091. That covers the portal and the
    forwardAuth calls, which Traefik makes itself.
  - The order of the run: the namespace, the data volume, then the NetworkPolicy, the ConfigMap, the Secret, the
    claim, the Service and the Middleware, then the portal's route, and the Deployment last.
- **Removing it:** `k8s_authelia.state: absent` deletes the namespace (the namespace helper), with Authelia, the
  Middleware and the portal's Ingress and certificate in it, and its PV (`data_dir` stays). None of the other settings
  are checked then. Requests to the protected apps then never reach the app: Traefik drops a route whose Middleware is
  missing, and autobott's host-less catch-all answers. The app roles fail while their routes still say `sso: true`:
  take it off, or deploy Authelia again.

## Backups

Off by default. With `backup.enabled: true` in `k8s_authelia`, the `k8s_backup` helper puts a borgmatic CronJob
`backup` in the namespace, weekly by default (`0 3 * * 0`). Each run archives:

- the data folder (the claim `data`, read-only, at `/data/data` in the backup pod: `exclude_patterns` use that path):
  `notification.txt` and the rest, and
- a consistent dump of the SQLite database `db.sqlite3` (TOTP registrations, ...), made while Authelia runs.

The default `exclude_patterns` leave the live `db.sqlite3`, `db.sqlite3-wal` and `db.sqlite3-shm` out of the files, so
the archive holds the dump, not a torn copy. A list in the inventory replaces the default: keep those three in it. The
database is encrypted with `secrets.storage_encryption_key`: keep that key with the archives, a restore needs it.
Restore: with Authelia stopped, build a new database from the dump (`sqlite3 <new file> < <dump>`, as `uid`), put it
in place of `db.sqlite3` in `data_dir` and delete the old `db.sqlite3-wal` and `db.sqlite3-shm`. Never feed the dump
into the existing file: that fails and leaves old and restored rows mixed (see "Backups" in `roles/k8s/About.md`).

The CronJob runs as Authelia's `uid` and `gid`. If `db.sqlite3` is missing (Authelia never started) the backup Job
fails, not the Ansible run. The archives go to every repository of `backup.repositories`: a host folder
(`<path>/authelia`) and/or a borg server over SSH. With `backup.enabled: false` the helper deletes what an earlier run
made; the host folders (repositories, cache) stay, as do they when Authelia is removed.

The settings, the repositories, retention and the restore: "Backups" in `roles/k8s/About.md` and the header of
`roles/k8s/foundation/_helpers/k8s_backup/tasks/main.yaml`.

## Configuration Reference

| Setting (`k8s_authelia.*`) | Default | Purpose |
|----------------------------|---------|---------|
| `namespace` | `authelia` | the namespace it makes and deploys into; with Traefik, the same as `k8s.sso.traefik.namespace` |
| `state` | `present` | `absent` deletes the namespace with everything in it (`data_dir` stays) |
| `version` | `4.39.28` | `ghcr.io/authelia/authelia` image tag |
| `uid`, `gid` | `568`, `568` | user and group Authelia runs as, owner of `data_dir` |
| `data_dir` | `/var/lib/autobott-k8s/authelia` | `/data`: the SQLite database and `notification.txt` (claim `data`) |
| `secrets.session`, `secrets.storage_encryption_key` | `""` | required, inventory secrets; storage key 20+ characters |
| `users` | `[]` | required: `{username, password, email, displayname?, groups?, disabled?, salt?}` |
| `cookies` | `authelia_session` on `k3s.localhost`, `https://auth.k3s.localhost` | `{name, domain, authelia_url}` |
| `rules` | `*.k3s.localhost`: `one_factor` | `{domain, policy, groups?, resources?}`; no match: denied |
| `timeout` | `{inactivity: 10m, expiration: 1h, remember_me: 1M}` | session lifetimes |
| `totp_issuer` | `Authelia` | issuer shown in the TOTP apps |
| `smtp` | `address: ""`: no mail, `notification.txt` | `{address, timeout, username, password, sender, identifier}` |
| `log_level` | `info` | |
| `route` | `{tls: host, link: true, title: Authelia}` | the portal's route: its certificate (`host` or `"off"`) and its front-page entry |
| `backup` | off | the weekly backup of the data folder and a dump of `db.sqlite3` (see "Backups") |
| `resources` | 10m CPU / 64Mi requested, 256Mi limit | |

`smtp` keeps the bare-OS keys and defaults (`timeout: 5s`, `sender: "Authelia <admin@example.com>"`,
`identifier: localhost`); its password goes in the inventory secrets.

The Middleware's namespace and name are the cluster settings `k8s.sso.traefik` (`vars/k8s.yaml`), not this
role's; see also `roles/k8s/About.md` ("Single sign-on").

| File | Purpose |
|------|---------|
| `templates/configuration.yml.j2` | Authelia's configuration, no secrets (in the ConfigMap) |
| `templates/users_database.yml.j2` | the users file, with the password hashes (in the Secret) |
| `templates/configmap.yaml.j2`, `templates/secret.yaml.j2` | the configuration; the secrets and the users file |
| `templates/deployment.yaml.j2` | Authelia, restarted by a checksum when its configuration, users or secrets change |
| `templates/pvc.yaml.j2` | the claim `data` on root's PV `<namespace>-data` |
| `templates/service.yaml.j2` | `authelia:9091` |
| `templates/netpol.yaml.j2` | only the ingress controller gets in |
| `templates/middleware.yaml.j2` | the forwardAuth Middleware of the routes with `sso: true` (Traefik only) |
