# Shared PostgreSQL Role — Architecture & Decisions

## Overview

Runs one PostgreSQL for every app of the cluster that keeps its data in PostgreSQL, on the CloudNativePG operator (CNPG),
which `core/cnpg` installs before this role (`roles/k8s/core/cnpg/About.md`). One server instead of one per app means one memory cache and one
set of background processes for all of them. The server is a CNPG `Cluster` named `k8s.postgres.cluster`, in the
namespace `k8s.postgres.namespace` (both `postgres` by default): cluster settings (`vars/k8s.yaml`), which this
role and the PostgreSQL helper (`roles/k8s/foundation/_helpers/k8s_postgres`) read, so they are written once. Each app role
makes a login and a database of its own with that helper (see "Logins and databases"), and reaches only those.
PostgreSQL's data stays in a host directory, reserved for the server as a local PersistentVolume.

## Decisions

- **CNPG is `core/cnpg`'s:** this role only declares the `Cluster`. It fails before it changes anything when CNPG's
  `Cluster` type isn't there (`core/cnpg` didn't run).
- **One instance, no standby:** on a single node a standby would only cost memory. `enablePDB: false`: with one
  instance a PodDisruptionBudget would only keep the node from being drained.
- **The namespace is the server's alone:**
  - The role makes its namespace itself, with the namespace helper (`roles/k8s/foundation/_helpers/k8s_namespace`), reserves its
    data directory (the `k8s_volumes` helper) and applies its manifests with the admin kubeconfig (`k8s_admin_access`),
    like every role.
  - No app may live in it: an app there would sit next to every app's data, and its `state: absent` would delete the
    server. The namespace carries the owner label `autobott-k8s/owner: postgres` (the helper's
    `k8s_namespace_owner`), the label an app role claims its namespace with: an app role that names it finds it owned
    by another role and fails. The PostgreSQL helper refuses it as an app's namespace too.
  - The role refuses CloudNativePG's namespace (`k8s.cnpg.namespace`, a cluster setting) as its own, by name. Its
    NetworkPolicy lets the operator in from there.
- **A login and a database per app, declared by the app role through the PostgreSQL helper, not by this role:** see
  "Logins and databases".
- **Each app reaches only its own database:**
  - A NetworkPolicy lets in the pods that carry the label `autobott-k8s/postgres-client: "true"`, in any namespace, on
    5432, plus the operator (`app.kubernetes.io/name: cloudnative-pg` in `cnpg-system`) on 8000, the instance manager's
    status port.
  - **That label is not a lock:** any app role's pods can set it. So on the network, the isolation of one app from another rests on who may create pods; every pod that
    carries the label reaches the port. What guards the data are the logins and the `pg_hba` rules below: an app has
    the password of its own login only, and that login reaches only its own database.
  - `pg_hba` comes after CNPG's own rules (its local socket and replication logins): `hostssl sameuser all all
    scram-sha-256`, then `host all all all reject`. A login reaches only the database with its own name, and only
    over TLS. CNPG's default rule (`host all all all`) becomes unreachable.
  - Apps ask for TLS with `sslmode=require`, without checking the server's certificate (CNPG's own CA): the traffic
    never leaves the node.
- **No superuser access:** `enableSuperuserAccess: false`, nothing logs in as `postgres`. CNPG manages the logins and
  the databases over the local socket. For a look inside, as root on the host:
  `kubectl exec -n postgres -it postgres-1 -c postgres -- psql`.
- **CNPG's own `app` database:** CNPG's bootstrap creates a database and a login `app` (with the Secret
  `<cluster>-app`). Nothing uses them.
- **Data in a host directory:**
  - `data_dir` (default `/var/lib/autobott-k8s/postgres`) is owned by `uid:gid` (26:26, the `postgres` user of CNPG's
    images), mode `0700`.
  - Root reserves the PV `<namespace>-<cluster>-1` for the claim that CNPG names after the instance (`<cluster>-1`).
    The Cluster's claim template (`storageClassName: ""`, `volumeName`) binds that PV, never k3s's local-path
    provisioner.
  - `resizeInUseVolumes: false`: a local volume can't grow, and doesn't limit the space either. The claim's 1Gi is
    nominal.
- **Pod Security `restricted`** on both namespaces. The PostgreSQL pod mounts an API token, the only pod of this repo
  that does: CNPG's instance manager reads its Cluster and its Secrets from the API, with a Role that reaches only its
  own cluster's objects.
- **The image:** `ghcr.io/cloudnative-pg/postgresql:<version>`, CNPG's standard flavour with the common extensions.
  - Its major version (the number before the dot) is every app's: each app must support it (Zitadel: 14 to 18).
  - A new major version upgrades the data in place (pg_upgrade), for every app at once.
- **Settings:** `parameters` are postgresql.conf settings on top of CNPG's. The role passes them as strings, which is
  how CNPG takes them. Some restart PostgreSQL, and with it every app's connections.
- **Removing it:** `k8s_postgres.state: absent`.
  - Refused, before anything changes, while the namespace still holds a CNPG `Database` object (one per app database,
    whatever its labels); the message names them. Remove those apps first (`state: absent`, which deletes their
    database objects), in an earlier run: the app roles run after this role, so the change in the same run would come
    too late. Once the PostgreSQL is gone, an app that asks for a database fails: the helper finds no server to put it
    on.
  - Otherwise it deletes the namespace, with the Cluster and its Secrets, and the PV. `data_dir` stays, and so does the
    operator (`core/cnpg`, which has no state: see its About.md).
  - Deploying it again is refused while `data_dir` holds the old data (next point).
- **Refused, not handled: a new cluster over existing data.** This happens after a k3s reset, on a reinstalled host, or
  when deploying again after `state: absent`. CNPG has no supported way to adopt a data directory: a new
  Cluster moves `data_dir/pgdata` aside (`pgdata_<time>`) and starts an empty server, so every app would come back to an
  empty database (checked on the VM). So when the Cluster doesn't exist but `data_dir/pgdata` does, the role fails the
  run before it changes anything, and the data stays where it is. The apps on it stay down until someone brings the data
  back by hand. TODO.md, "Shared PostgreSQL", tracks this with the backup and restore strategy. Until then the outline
  is:
  - move `data_dir/pgdata` out of `data_dir`, and deploy the shared PostgreSQL alone: it starts empty;
  - load the old databases into it, with `pg_dumpall` from a temporary PostgreSQL (same major version) started on the
    moved directory;
  - then run the app roles: the PostgreSQL helper takes the logins and databases over, with new passwords.

  To start empty instead, move `data_dir/pgdata` away.
- **No backups yet.** Copying `data_dir` while PostgreSQL runs may not restore. The options for later are CNPG's
  backups to S3-style storage (its Barman Cloud plugin), or a nightly dump into a host directory that the host
  backups pick up.
- **Dry runs:** on a host where the operator isn't installed yet, `--check` fails: `core/cnpg`'s dry run creates no
  resource types, so this role finds no `Cluster` type. Like the other first dry runs (TODO.md).

## Logins and databases

Each app role makes them with the PostgreSQL helper, before its workload, as CNPG objects next to the server, applied
by root (see the header of `roles/k8s/foundation/_helpers/k8s_postgres/tasks/main.yaml`):

- a `DatabaseRole` `<name>`: a login that can log in and nothing more, with the password of the Secret
  `<name>-login` next to it. The helper makes the password once and reads it back on the next runs. The name is taken
  as given: by convention the app's namespace, with a suffix when a namespace needs more than one database;
- a `Database` `<name>`, owned by that login, which creates its own schemas and tables in it;
- the Secret `<name>-postgres` in the app's namespace, with `POSTGRES_HOST` (`<cluster>-rw.<namespace>.svc`),
  `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER` and `POSTGRES_PASSWORD`.

Both objects are `retain`: an app that drops its database (or is `absent`) has them deleted, and the login and the
database stay in PostgreSQL with their data, and so does the login's password Secret. Asked for again, the app takes
them over with the same password. CNPG makes them over the local socket, as `postgres`, so the server needs no login that can create
logins or databases.

**Not tested yet:** this replaced db-operator (which made the logins and databases from `Database` objects that the
apps declared in their own namespaces) on 2026-11-14 and has not run on a cluster. Check on the VM: the objects report
`applied`, Zitadel starts on its database, `pg_stat_ssl` shows TLS on its connections, a connection without TLS is
refused, and a second run changes nothing.

**Upgrading a cluster that ran db-operator:** the old database of Zitadel is `zitadel-zitadel`; since 2026-12-30 the
PostgreSQL helper names it `zitadel`, so it starts on a new, empty database and the old one stays in the server. Then, by hand:

- delete db-operator's `Database` objects (`kubectl get databases.kinda.rocks -A`; they are deletion protected, so the
  databases stay), with db-operator and its webhook still running, or they keep their namespace in `Terminating`;
- remove db-operator with its role from before the change (`k8s_db_operator.state: absent`, at commit 2a12846), or
  delete its namespace, its resource types (`*.kinda.rocks`), its webhook registrations and its ClusterRoles;
- drop its login on the server, once the databases have their new owners (`\l`): `DROP OWNED BY "db-operator"` in
  each app's database (`psql -d zitadel-zitadel`, through `kubectl exec -n postgres -it postgres-1 -c postgres --`),
  which takes its grants away, then `DROP ROLE "db-operator"`; and delete the Secret `db-operator-login` next to the
  server.

## VectorChord

Some apps need the `vchord` extension (VectorChord, vector search): immich. CNPG's standard image doesn't ship it.
The cluster setting `k8s.postgres.vectorchord: true` (default `false`) loads it:

- **From an image of its own, not another PostgreSQL image:** the role adds `vchord` to the Cluster's
  `postgresql.extensions`, with the image `vectorchord_image` (`ghcr.io/tensorchord/vchord-scratch`, a scratch image
  with only the library and the SQL files). CNPG mounts it into the pod as an image volume and adds its directories to
  `extension_control_path` and `dynamic_library_path` (PostgreSQL 18). The server keeps its own image. Tensorchord's
  full images (`cloudnative-vectorchord`) are built on Debian bookworm: switching an existing cluster from trixie to
  them would change glibc, and with it the collation order of the text indexes.
- **Preloaded:** `shared_preload_libraries: [vchord]`, as vchord requires. Switching the setting restarts
  PostgreSQL, and with it every app's connections.
- **Its tag names the major version** (`pg18-v1.1.1`): the role fails when it doesn't match `version`'s.
- **In an app's database:** the app role asks the PostgreSQL helper for it (`k8s_postgres_extensions`, e.g.
  `[vector, vchord, cube, earthdistance]`). CNPG creates the extensions there as the superuser (the `Database`
  object's `extensions`), because an app's login can't. The helper fails when an app asks for `vchord` while the
  setting is off.
- **A new VectorChord version:** a new `vectorchord_image` restarts PostgreSQL on the new library. Each database that
  has the extension then needs, as the superuser (`kubectl exec -n postgres -it postgres-1 -c postgres -- psql -d
  <database>`): `ALTER EXTENSION vchord UPDATE;` and the app's own reindex (immich: `REINDEX INDEX face_index;
  REINDEX INDEX clip_index;`).
- **Needs Kubernetes' ImageVolume feature** and a container runtime that supports it (k3s 1.35). Turning the setting
  off while an app's database still has the extension leaves that app without its vector search.

## Configuration Reference

| Setting (`k8s_postgres.*`) | Default | Purpose |
|----------------------------|---------|---------|
| `state` | `present` | `absent` deletes the server's namespace and PV (`data_dir` and the operator stay); refused while apps still have a database on it |
| `version` | `18.6-standard-trixie` | image tag of `ghcr.io/cloudnative-pg/postgresql` |
| `uid`, `gid` | `26`, `26` | user and group of PostgreSQL, owner of `data_dir` |
| `data_dir` | `/var/lib/autobott-k8s/postgres` | PostgreSQL's data (the claim `<cluster>-1`) |
| `parameters` | `{}` | postgresql.conf settings, e.g. `max_connections: 200` |
| `vectorchord_image` | `ghcr.io/tensorchord/vchord-scratch:pg18-v1.1.1` | the VectorChord extension's image, with `k8s.postgres.vectorchord: true` |
| `resources` | 50m / 256Mi, 1Gi limit | of the PostgreSQL container |

The namespace and the server's name are the cluster settings `k8s.postgres.namespace` and `k8s.postgres.cluster`
(default `postgres`, `postgres`; lowercase names of up to 50 letters, digits and '-'). The apps connect to
`<cluster>-rw.<namespace>.svc` (the PostgreSQL helper puts it in their Secret as `POSTGRES_HOST`).

| File | Purpose |
|------|---------|
| `templates/netpol.yaml.j2` | the apps' and the operator's way in |
| `templates/cluster.yaml.j2` | the shared PostgreSQL, with its `pg_hba` rules |
