# Dashi Role — Architecture & Decisions

## Overview

**A placeholder.** Dashi (https://github.com/andresbott/dashi), a personal landing page, publishes release zips and
`.deb` packages but no container image yet. Until it does, this role holds dashi's place on the cluster: its namespace
(`k8s_dashi.namespace`, default `dashi`), its routes (listed on the front page as "Dashi") and a static page, served by
nginx (`nginx-unprivileged`) from a ConfigMap, that says dashi is not deployed yet and links to the upstream repo. It
has the shape of `roles/k8s/services/samplecontent`.

## Decisions

- **Self-contained:** the role makes its namespace (`k8s_namespace`), applies the NetworkPolicy, the ConfigMap and the
  Service, then its routes (`k8s_route`), then the Deployment. `state: absent` deletes the namespace with everything in
  it, its routes too.
- **Routes:** `hosts` come from the inventory (a route without one is refused: it would be the cluster's catch-all).
  Defaults: `tls: host`, `sso: false`, `link: true`, title `Dashi`.
- **Pod Security `restricted`:** non-root nginx, read-only root filesystem with `/tmp` as `emptyDir`, no
  ServiceAccount token. Only the ingress controller reaches the pod.

## What the real role will need

Taken from autobott's bare-OS role (`webservices/dashi`, version 0.3.1 there, 0.4.1 upstream):

- **An image** (e.g. a goreleaser `dockers_v2` build to ghcr, as aether does), with the binary started as
  `dashi start -c <data_dir>/config.yaml`. Then the nginx Deployment, the ConfigMap page and `nginx_version` go.
- **Two servers:** the viewer (read-only dashboards, port 8087) and the editor (full CRUD, port 8088), both on
  `0.0.0.0` in the pod. Two Services, two routes (or one route with paths). Observability (9090) stays off.
- **A data directory** (database, sessions) as a host volume (`k8s_volumes`, e.g. `/var/lib/autobott-k8s/dashi`),
  owned by the image's user, mounted at the configuration's `DataDir`; `Recreate` if it keeps SQLite.
- **The configuration** (`config.yaml` from autobott's template) in a ConfigMap, or as `DASHI_*` environment variables.
- **Single sign-on:** autobott runs dashi with `Auth.Enabled: false` (every request is the default user). The editor
  then has no login of its own: its Service carries `autobott-k8s/sso: required` and its route `sso: true`. The viewer
  can stay public, or sit behind the sign-on too.
