# mariadb-operator Role — Architecture & Decisions

## Overview

Installs the [mariadb-operator](https://github.com/mariadb-operator/mariadb-operator) in its own namespace,
`mariadb-operator-system` (`k8s.mariadb_operator.namespace`, a cluster setting fixed by the manifest, because
`foundation/mariadb` reads it too). The operator runs MariaDB servers from its objects: the shared MariaDB of
`foundation/mariadb` (a `MariaDB`), and the apps' logins and databases on it (`User`, `Database`, `Grant`), which the
app roles declare through the MariaDB helper (`k8s_mariadb`). This role runs before both, and after
`core/certmanager`: the operator's webhook takes its serving certificate from cert-manager.

It is the MariaDB twin of `core/cnpg`: same shape, same reasons (no `state`, root, the owner label on its namespace).

## Decisions

- **An autobott variant of the release manifest, edited in `files/`, not patched at run time.** The release publishes
  `crds.yaml` (the resource types) and `manifests.yaml` (the operator: the Helm chart rendered for the namespace
  `default`). The resource types are kept as published (`files/mariadb-operator-crds-<version>.yaml`). The operator's
  manifest can't be used as published, so `files/mariadb-operator-<version>.yaml` is a copy with these edits, listed
  in its header too:
  1. the `Namespace` `mariadb-operator-system` first, with `pod-security.kubernetes.io/enforce: restricted` and
     `autobott-k8s/owner: mariadb_operator`, which keeps every app role out of it;
  2. `default` → `mariadb-operator-system` wherever the manifest names its namespace: the subjects of the
     ClusterRoleBindings and the RoleBinding, the webhook's `--dns-name`, the Certificate's `commonName` and
     `dnsNames`, the ValidatingWebhookConfiguration's `cert-manager.io/inject-ca-from` and every
     `clientConfig.service.namespace`;
  3. the two `ServiceMonitor`s deleted: the cluster has no Prometheus operator, so it has no such type and the apply
     would fail;
  4. both Deployments get a pod `securityContext` (`runAsNonRoot`, seccomp `RuntimeDefault`) and a container
     `securityContext` (no privilege escalation, every capability dropped, read-only root filesystem), so they meet
     Pod Security `restricted`. Each block is marked `# autobott:`;
  5. `scope: "*"` on every rule of the ValidatingWebhookConfiguration: the API server fills in that default, and
     server-side apply replaces a rule list as a whole, so without it every run reports the registration as changed
     (the same fix as `core/certmanager/tasks/webhooks.yaml`, done in the file here).
  The alternative, rendering the Helm chart with values, needs Helm on the machine that runs Ansible; patching the
  published file at run time hides the edits in Jinja. A hand-edited file shows them in the diff.
- **No `state`.** Removing the operator would delete its resource types, and with them every `MariaDB`, `User`,
  `Database` and `Grant` of the cluster. To remove it, remove `foundation/mariadb` first (`state: absent`), then
  delete the manifest's objects by hand.
- **Cluster-wide.** The operator watches every namespace (the manifest's default). Only root applies its objects:
  `foundation/mariadb` the server, the MariaDB helper the logins and databases, next to the server.

## Upgrading

1. Download `crds.yaml` (release `mariadb-operator-crds-<version>`) and `manifests.yaml` (release
   `mariadb-operator-<version>`) from https://github.com/mariadb-operator/mariadb-operator/releases.
2. Save `crds.yaml` as `files/mariadb-operator-crds-<version>.yaml`, unchanged.
3. Copy `manifests.yaml` to `files/mariadb-operator-<version>.yaml` and redo the five edits above, with the header.
   Check the result: `grep -n default` finds only `defaultMode` and the header, there is no `ServiceMonitor`, and
   every webhook rule has a `scope`.
4. Point `k8s_mariadb_operator_crds` and `k8s_mariadb_operator_manifest` in `tasks/main.yaml` at the new files, and
   delete the old ones.
5. Read the release notes for changes to the `MariaDB`, `User`, `Database` and `Grant` types that
   `foundation/mariadb` and the MariaDB helper use. Deploy, then run `foundation/mariadb` and an app with a database.

## Checked on the VM

On vagrant.ika.re, 2026-12-30, version 26.10.2: both pods `Running` in a namespace that enforces `restricted`, the
webhook's Certificate `Ready`, its CA injected into the ValidatingWebhookConfiguration, a second run `changed=0`.
