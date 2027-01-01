# CloudNativePG Role — Architecture & Decisions

## Overview

Installs the CloudNativePG operator (CNPG, `ghcr.io/cloudnative-pg/cloudnative-pg`) in `cnpg-system`
(`k8s.cnpg.namespace`, a cluster setting fixed by the manifest, because `foundation/postgres` reads it too). The
operator runs PostgreSQL servers from CNPG objects: the shared PostgreSQL of `foundation/postgres` (a `Cluster`), and
the apps' logins and databases on it (`DatabaseRole`, `Database`), which the app roles declare through the PostgreSQL
helper (`k8s_postgres`). This role runs before both.

## Decisions

- `files/cnpg-1.30.1.yaml` is CNPG's release manifest, kept exactly as published. It holds the resource types (CRDs),
  the operator's RBAC, its webhooks, and its Deployment in `cnpg-system`. Nothing goes on the host. The file is
  excluded from lint (`roles/.ansible-lint`).
- Root applies the manifest's objects in its order, with server-side apply, plus three additions:
  - Pod Security `restricted` on `cnpg-system` (the operator's pod meets it), and the owner label
    `autobott-k8s/owner: cnpg`, which an app role's namespace claim (`k8s_namespace`) refuses to take over;
  - the operator's configuration (`templates/configmap.yaml.j2`), applied right after that namespace;
  - a checksum of that configuration on the operator's pod, which restarts the operator when it changes.

  The resource types wait until the API serves them, the operator until it is available.
- The configuration turns on in-place instance manager updates. An operator upgrade then replaces the instance manager
  inside the running PostgreSQL pod instead of restarting PostgreSQL.
- No app may live in `cnpg-system`: the operator's ServiceAccount reaches every namespace's Secrets and pods. The owner
  label keeps the app roles out; `foundation/postgres` refuses it by name too.
- **No state:** the role only installs. Removing CNPG's resource types would delete every CNPG object of the cluster,
  the shared PostgreSQL included. To remove the operator by hand, once no `Cluster` is left:
  `kubectl delete -f files/cnpg-1.30.1.yaml`.
- **Upgrading the operator:**
  - put the new release's manifest in `files/`;
  - point `k8s_cnpg_manifest` in `tasks/main.yaml` at it;
  - read the release notes first: some upgrades have manual steps.
- **Dry runs:** on a host where the operator isn't installed yet, `--check` fails: its namespace doesn't exist in a dry
  run, nor do CNPG's resource types later on. Like the other first dry runs (TODO.md).

| File | Purpose |
|------|---------|
| `files/cnpg-1.30.1.yaml` | CNPG's release manifest, as published |
| `templates/configmap.yaml.j2` | the operator's configuration (in `cnpg-system`) |
