# Docmost Role — Architecture & Decisions

## Overview

Deploys [Docmost](https://docmost.com), a collaborative wiki, from its upstream image (`docker.io/docmost/docmost`)
into its own namespace (`k8s_docmost.namespace`, default `docmost`). It keeps:

- its data (spaces, pages, users) in the shared PostgreSQL, through the PostgreSQL helper (`k8s_postgres`);
- its uploads (attachments, images, avatars) in a host directory (`data_dir`), reserved as a PersistentVolume by the
  volumes helper (`k8s_volumes`) and mounted at `/app/data/storage`;
- its cache and job queues in a Valkey of its own, in the same namespace, without persistence.

The order, as root with the admin kubeconfig: the namespace, the volume, the database login and its Secret
`docmost-postgres`, the NetworkPolicies, the Secret `docmost`, the claim and the Services, the routes, then the
Deployments (Valkey, then docmost).

## Decisions

- **The shared PostgreSQL, not a server of its own:** the autobott role ran a `postgres:16-alpine` container next to
  docmost. Here the helper makes the login and the database `docmost` and the Secret `docmost-postgres`. Docmost reads
  one `DATABASE_URL`, so the pod reads the five `POSTGRES_*` keys of the Secret as variables, and builds the URL from
  them with Kubernetes' `$(VAR)` expansion. The helper's passwords are letters and digits: the URL needs no escaping.
- **TLS to PostgreSQL:** `sslmode=require`. Docmost's driver is postgres.js, which reads `require` as TLS without a
  check of the server's certificate (`rejectUnauthorized: false`): the server's certificate comes from CloudNativePG's
  own CA, which docmost doesn't know. Docmost's own `normalizePostgresUrl` drops `sslmode=no-verify`, so `require` is
  the value that gives TLS.
- **Extensions:** docmost's migrations run `CREATE EXTENSION IF NOT EXISTS pg_trgm` and `unaccent`. Both are trusted
  extensions, which the database's owner (docmost's login) may create: no superuser, nothing to add to the helper.
- **PostgreSQL 18:** docmost's own `docker-compose.yml` runs `postgres:18`, the shared server's major version.
- **Valkey in the namespace:** docmost needs Redis (`REDIS_URL`) for its cache, its job queues (BullMQ) and the
  real-time editing. There is no shared Redis in the cluster, and the data is not worth keeping: a Valkey of its own,
  with no snapshots and no append-only file (`--save "" --appendonly no`). A restart loses the queued jobs, never a
  page. No password: its NetworkPolicy lets only the namespace's pods in (`allow-redis-clients`), and only docmost
  runs there. `--protected-mode no` because protected mode refuses every client from outside the pod when there is no
  password.
- **One port:** the web UI, the API and the real-time editing (WebSocket at `/collab`) all go to port 3000. The
  ingress controller passes the WebSocket upgrade through.
- **Own login:** routes default to `sso: false`. `sso: true` puts the cluster's single sign-on in front of it too; the
  docmost login stays.
- **`app_url`:** docmost builds its links and e-mails from `APP_URL`. Empty, the role takes the first host of the
  first route over HTTPS, with the cluster's HTTPS port (`k8s.ingress.https_port`) unless it is 443.
- **User and files:** the image's `node` user (1000:1000) owns `data_dir`; no `fsGroup`. The root filesystem is
  read-only. docmost writes to the uploads directory (its local storage driver writes a temporary file next to the
  target there, `.<uuid>.tmp`), and at every start it writes its settings into the web client's `index.html`
  (`/app/apps/client/dist`; without a writable copy it fails with only "Application failed to start", checked on the
  VM). So an init container copies the client into an `emptyDir` with `node` (the image has no shell), mounted over
  `dist`. `/tmp` is an `emptyDir` all the same. The image's `/app/data/storage` volume is the claim `storage`.
- **Recreate:** docmost migrates its database as it starts, so two versions never run at once.
- **Probes:** readiness on `/api/health`, which checks PostgreSQL and Valkey too; liveness on `/api/health/live`.
- **Secrets:** `secrets.app_secret` (32 characters or more; the role fails the run without it), and the SMTP password
  or the Postmark token, go to the Secret `docmost`. A change to them, or to the settings, rolls the pod (checksum
  annotation). The Secret `docmost-postgres` is the helper's, not part of the checksum.
- **Removing it:** `state: absent` deletes the namespace (docmost, Valkey, its Secrets and routes) and the
  PersistentVolume, then the database's objects. `data_dir` stays, and so do the login and the database in
  PostgreSQL with their data: deploying it again takes them back.

## Backups

Off by default. With `backup.enabled: true` in `k8s_docmost`, the `k8s_backup` helper puts a borgmatic CronJob `backup`
in the namespace, weekly by default (`0 3 * * 0`). Each run archives:

- the uploads (the claim `storage`, read-only, at `/data/storage` in the backup pod: `exclude_patterns` use that
  path), and
- a dump of docmost's PostgreSQL database (`docmost`), with the login of the Secret `docmost-postgres`.

Valkey is not backed up: it has no persistence (cache and job queues). The archives go to every repository of
`backup.repositories`: a host folder (`<path>/docmost`) and/or a borg server over SSH. The pod runs as docmost's uid
and gid. With `backup.enabled: false` the helper deletes what an earlier run made; the host folders (repositories,
cache) stay, as do they when docmost is removed.

The settings, the repositories, retention and the restore: "Backups" in `roles/k8s/About.md` and the header of
`roles/k8s/foundation/_helpers/k8s_backup/tasks/main.yaml`.

## Limitations

- Only the `local` storage driver. S3 or Azure would need their settings and secrets in the role; `env` can carry
  the settings that are no secret.
- Moving the data of an autobott docker-compose install is not automated: dump its database (`pg_dump`) into the
  shared PostgreSQL's `docmost` database and copy its storage directory to `data_dir`, owned by 1000:1000, before the
  first start.
- Tested on the VM (v0.99.0, 2026-12-31): the database over TLS, the migrations and Valkey.
