# RomM Role — Architecture & Decisions

## Overview

Deploys [RomM](https://romm.app), a ROM manager with a web UI and in-browser emulation, from its upstream image
(`docker.io/rommapp/romm`) into its own namespace (`k8s_romm.namespace`, default `romm`). It keeps:

- its data (platforms, games, users) in the shared MariaDB or the shared PostgreSQL, picked by `database`, through the
  MariaDB helper (`k8s_mariadb`) or the PostgreSQL helper (`k8s_postgres`);
- its config (`config.yml`), assets (saves, states, screenshots) and resources (covers from the metadata providers) in
  three host directories under `data_dir`, and the game library in `library_dir`, reserved as PersistentVolumes by the
  volumes helper (`k8s_volumes`);
- its task queue (scans, metadata) and cache in a Valkey of its own, in the same namespace, without persistence.

The order, as root with the admin kubeconfig: the namespace, the volumes, the database login and its Secret
(`<namespace>-mariadb` or `<namespace>-postgres`), the NetworkPolicies, the Secret `romm`, the claims and the Services,
the routes, then the Deployments (Valkey, then RomM).

## Decisions

- **`database: mariadb` or `postgres`:** RomM supports both (`ROMM_DB_DRIVER`: `mariadb` or `postgresql`). The role
  imports both helpers, the chosen one with the database `<namespace>`, the other one with none: after a switch, the
  other helper deletes its objects of this namespace. The default is `mariadb`, RomM's own default and what the
  docker-compose role ran.
- **A switch moves no data:** RomM starts on an empty database on the new server, and scans the library again. The
  library, the assets and the config stay in the host directories. The old login and database stay in the old server
  with their data: switching back takes them back.
- **The shared servers, not one of its own:** the autobott role ran a `mariadb:latest` container next to RomM. The pod
  reads `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER` and `DB_PASSWD` from the helper's Secret (its `MARIADB_*` or
  `POSTGRES_*` keys), and carries the label `autobott-k8s/mariadb-client` or `autobott-k8s/postgres-client`.
- **TLS to the database:** both servers refuse a connection without it. RomM passes `DB_QUERY_JSON` to the driver as
  the connection URL's query. MariaDB (MariaDB Connector/Python): `{"ssl": "true", "ssl_verify_cert": "false"}`: the
  connector checks the certificate by default, and the server's comes from the operator's own CA. PostgreSQL
  (psycopg 3): `{"sslmode": "require"}`, TLS without a check of the certificate (CloudNativePG's own CA).
- **Valkey in the namespace:** without `REDIS_HOST` the image runs a Valkey of its own inside the container. The role
  runs it as its own Deployment instead, like docmost's: with no snapshots and no append-only file, no password (its
  NetworkPolicy lets only the namespace's pods in), `--protected-mode no`. A restart loses the queued tasks (a scan in
  progress), never a game.
- **Non-root, read-only root filesystem:** the image starts as root by default and runs s6-overlay, which supervises
  nginx, gunicorn and the task workers. It also boots as a non-root user without capabilities (since 5.5.1), so the pod
  runs as the image's `romm` user (1000:1000), which owns the host directories; no `fsGroup`. Writable `emptyDir`s:
  `/run` (s6's state; it needs exec there, which an `emptyDir` allows), `/tmp` (nginx's temp files and pid, gunicorn's
  logging config, RomM's caches) and `/etc/nginx/conf.d` (the image renders nginx's site there from its template at
  every start).
- **`/run` is the pod user's:** s6-overlay refuses a `/run` that another user owns, unless it is world-writable with
  the sticky bit (1777). An `emptyDir` is root's, 0777, without the sticky bit, and a non-root pod can't change that
  (the pod crash-looped with "/run belongs to uid 0 instead of 1000"). So an init container, as the pod's user, makes
  the directory `run` in the `emptyDir`, and the pod mounts it as `/run` (`subPath`).
- **One port:** nginx in the pod serves the web UI, the API and the library's files on 8080.
- **Own login:** routes default to `sso: false`. `sso: true` puts the cluster's single sign-on in front of it too; the
  RomM login stays.
- **`base_url`:** `ROMM_BASE_URL`. Empty, the role takes the first host of the first route over HTTPS, with the
  cluster's HTTPS port (`k8s.ingress.https_port`) unless it is 443.
- **The library:** root creates `library_dir` only when it is missing (`create: true`): an existing folder, e.g. on a
  media disk, keeps its owner. The pod's user must be able to read it, and write it for uploads.
- **Recreate:** RomM migrates its database as it starts, and its claims are ReadWriteOnce.
- **Probes:** readiness on `/api/heartbeat` (it reads the database and the library, so a generous timeout); liveness a
  TCP check of port 8080.
- **Secrets:** `secrets.auth_secret_key` (32 characters or more; the role fails the run without it) and the metadata
  providers' keys (IGDB, MobyGames, SteamGridDB, ScreenScraper, RetroAchievements) go to the Secret `romm`, only the
  ones that are set; the pod reads it whole (`envFrom`). A change to them, or to the settings, rolls the pod (checksum
  annotation). The database Secret is the helper's, not part of the checksum.
- **Removing it:** `state: absent` deletes the namespace (RomM, Valkey, its Secrets and routes) and the
  PersistentVolumes, then the database's objects on both servers. The host directories stay, and so do the login and
  the database with their data: deploying it again takes them back.

## Limitations

- Moving the data of an autobott docker-compose install is not automated: dump its database (`mariadb-dump`) into the
  shared MariaDB's `romm` database, and copy `config`, `assets` and `resources` to `data_dir` and the library to
  `library_dir`, owned by 1000:1000, before the first start. Or start fresh: RomM scans the library again.
- Tested with Docker (5.5.2, 2027-01-02): as 1000:1000 with a read-only root filesystem, no capabilities and no
  privilege escalation, against a TLS-only MariaDB 12.3 and a TLS-only PostgreSQL 18, with an external Valkey: the
  migrations ran and `/api/heartbeat` answered 200 on both. On a k3s VM (2027-01-02) with `database: postgres` only:
  the pod got ready, with its 49 tables in the shared PostgreSQL over TLS. `database: mariadb` is not tested on k3s
  yet.
