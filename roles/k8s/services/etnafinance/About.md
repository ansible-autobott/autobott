# Etna Finance Role — Architecture & Decisions

## Overview

**A placeholder.** Etna Finance (https://github.com/andresbott/etna-finance), a personal finance app, publishes
release zips and `.deb` packages but no container image yet. Until it does, this role holds its place on the cluster:
its namespace (`k8s_etnafinance.namespace`, default `etnafinance`), its routes (listed on the front page as
"Etna Finance") and a static page, served by nginx (`nginx-unprivileged`) from a ConfigMap, that says the app is not
deployed yet and links to the upstream repo. It has the shape of `roles/k8s/services/samplecontent`.

The role is named `etnafinance` (`run_role_k8s_etnafinance`, `k8s_etnafinance`). autobott's bare-OS role spells its
variables `etnafiance` (`run_role_etnafiance`); this repo doesn't carry that typo over.

## Decisions

- **Self-contained:** the role makes its namespace (`k8s_namespace`), applies the NetworkPolicy, the ConfigMap and the
  Service, then its routes (`k8s_route`), then the Deployment. `state: absent` deletes the namespace with everything in
  it, its routes too.
- **Routes:** `hosts` come from the inventory (a route without one is refused: it would be the cluster's catch-all).
  Defaults: `tls: host`, `sso: false`, `link: true`, title `Etna Finance`.
- **Pod Security `restricted`:** non-root nginx, read-only root filesystem with `/tmp` as `emptyDir`, no
  ServiceAccount token. Only the ingress controller reaches the pod.

## What the real role will need

Taken from autobott's bare-OS role (`webservices/etnafinance`, version 0.10.3 there, 0.12.1 upstream):

- **An image** (e.g. a goreleaser `dockers_v2` build to ghcr, as aether does), with the binary started as
  `etnafinance start -c <data_dir>/config.yaml`. Then the nginx Deployment, the ConfigMap page and `nginx_version` go.
- **One server** on port 8085, on `0.0.0.0` in the pod. Observability (9090) stays off.
- **A data directory** (SQLite database, sessions, backups, task logs) as a host volume (`k8s_volumes`, e.g.
  `/var/lib/autobott-k8s/etnafinance`), owned by the image's user, mounted at the configuration's `DataDir`, and a
  `Recreate` strategy: never two pods on one SQLite database. Etna links SQLite and, indirectly, the PostgreSQL and
  MySQL gorm drivers; whether it can use the shared PostgreSQL is to be checked upstream.
- **Secrets** from the inventory, in a Secret: the cookie keys `HashKey` (exactly 64 characters) and `BlockKey`
  (exactly 32), which the role asserts, and the market data API keys (`MarketDataImporters.Massive.ApiKeys`).
- **The settings** (`config.yaml` from autobott's template: currencies, date format, investment instruments, RSU,
  financial simulator) in a ConfigMap, or as `ETNA_*` environment variables.
- **Single sign-on:** autobott runs etna with `Auth.Enabled: false` (every request is the default user). It then has no
  login of its own: its Service carries `autobott-k8s/sso: required` and its routes `sso: true`. With etna's own login
  on, the routes can stay `sso: false`.
