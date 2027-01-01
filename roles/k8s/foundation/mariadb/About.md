# Shared MariaDB Role — Architecture & Decisions

## Overview

One MariaDB server for every app that keeps its data in MariaDB, run by the mariadb-operator, which
`core/mariadb_operator` installs before this role (`roles/k8s/core/mariadb_operator/About.md`). It is the MariaDB twin of
`foundation/postgres`, with the same shape and the same guards. The server is a `MariaDB` object named
`k8s.mariadb.name`, in the namespace `k8s.mariadb.namespace` (both `mariadb` by default): cluster settings
(`vars/k8s.yaml`), which this role and the MariaDB helper (`roles/k8s/foundation/_helpers/k8s_mariadb`) read, so
they are written once. Each app role makes a login and a database of its own with that helper (see "Logins and
databases"), and reaches only those. MariaDB's data stays in a host directory, reserved for the server as a local
PersistentVolume.

## Decisions

- **One server for all apps, one replica.** On a single node a replica would only cost memory. The operator runs it
  as a StatefulSet `<name>`, with the Service `<name>` (port 3306) that the apps reach.
- **Its own namespace, made by the role:** the namespace helper (`k8s_namespace`) creates it, with Pod Security
  `restricted`, and claims it with the owner label `autobott-k8s/owner: mariadb`: an app role that names it fails.
  The MariaDB helper refuses it as an app's namespace too. The role refuses the operator's namespace
  (`k8s.mariadb_operator.namespace`) as its own.
- **A login and a database per app, declared by the app role through the MariaDB helper, not by this role.**
- **Each app reaches only its own database:**
  - A NetworkPolicy lets in the pods that carry the label `autobott-k8s/mariadb-client: "true"`, in any namespace, on
    3306; another one lets the operator in (it logs in as root to make the logins, databases and grants).
  - Every login has `ALL PRIVILEGES` on its own database only (a `Grant`), and nothing on the others.
  - **TLS only:** `tls.enabled` and `tls.required` on the server, and every login the helper makes requires TLS. The
    operator makes the CA and the server certificate itself (Secrets `<name>-ca`, `<name>-server-cert`) and renews
    them. The apps connect with TLS without checking the certificate, like the apps of the shared PostgreSQL: the
    traffic never leaves the node. An app that checks it can mount the CA bundle (`<name>-ca-bundle`) from the
    server's namespace into its own by hand; the helper doesn't copy it.
- **Root:** the operator makes the root password once, in the Secret `<name>-root` (`generate: true`), and uses it
  to manage the logins. No app gets it.
- **The data in a host directory**, `data_dir` (`/var/lib/autobott-k8s/mariadb`): the volumes helper makes it a
  PersistentVolume reserved for the claim `storage-<name>-0`, which the operator's StatefulSet creates. No `fsGroup`:
  MariaDB runs as the owner of `data_dir` (uid and gid 999, the image's mysql user), like the shared PostgreSQL. Root
  keeps it `0750`.
- **A new server never starts over old data.** When `data_dir/mysql` exists but the `MariaDB` object doesn't (a k3s
  reset, a reinstalled host, `state: absent` before), the run fails before anything changes: the new server would get
  a new root password, which the old data doesn't know, so the operator could never log in. To bring the data back:
  - move `data_dir` aside, and deploy the shared MariaDB alone: it starts empty;
  - start a temporary MariaDB (same major version) on the moved directory with `--skip-grant-tables`, and dump the
    apps' databases with `mariadb-dump`;
  - load them into the new server as root (the password is in the Secret `<name>-root`), then run the app roles:
    the MariaDB helper makes the logins and grants again, with new passwords, and the apps take their databases over.

  To start empty instead, move `data_dir` away.
- **Removing it:** `state: absent` is refused while any `Database` of the operator exists in the namespace (an app
  still has a database). Remove those apps first, in an earlier run. Then the namespace goes with the server and its
  Secrets, and the PersistentVolume; `data_dir` stays with the data, and so does the operator.
- **No backups yet.** The operator has `Backup` and `PhysicalBackup` objects for later.

## Logins and databases

Each app role makes them with the MariaDB helper, before its workload, as operator objects next to the server, applied
by root (see the header of `roles/k8s/foundation/_helpers/k8s_mariadb/tasks/main.yaml`). For each database `<name>` of an
app in the namespace `<namespace>` (the name is taken as given: by convention the namespace, with a suffix when a
namespace needs more than one database):

- a `User` `<name>` (host `%`, TLS required), with the password of the Secret `<name>-login`
  next to it. The helper makes the password once and reads it back on the next runs;
- a `Database` `<name>` (`utf8mb4`), and a `Grant` of `ALL PRIVILEGES` on it to that login;
- the Secret `<name>-mariadb` in the app's namespace, with `MARIADB_HOST` (`<name>.<namespace>.svc` of the server),
  `MARIADB_PORT`, `MARIADB_DATABASE`, `MARIADB_USER` and `MARIADB_PASSWORD`.

All three objects have `cleanupPolicy: Skip`: an app that drops its database (or is `absent`) has them deleted, and
the login, the database and its data stay in MariaDB. Asked for again, the app gets them back, with the same password.

## Checked on the VM

On vagrant.ika.re, 2026-12-30, MariaDB 12.3.3 on mariadb-operator 26.10.2: the server `Ready`, its claim bound to
`mariadb-storage-mariadb-0`, `data_dir/mysql` made by MariaDB as 999:999; a second run `changed=0`; after deleting the
`MariaDB` object by hand, the next run refused to start over `data_dir`, and started empty once the data was moved
away.
