# Sample Content Role — Architecture & Decisions

## Overview

The cluster's front page, in its own namespace (`k8s_samplecontent.namespace`, default `samplecontent`): nginx
(`nginx-unprivileged`) serving a static page from a ConfigMap. The page shows how it was deployed and, with
`show_services`, links to the apps: the routes of the cluster that ask for a link. It is also the smallest app role of
the repo, the starting point for new ones: copy it without its list of apps (`show_services`, `https_port` and the two
tasks that find and list the apps).

## Decisions

- **Self-contained:** the role makes its namespace and claims it (the namespace helper, `k8s_namespace`; label
  `autobott-k8s/owner=samplecontent`), finds the links, applies the NetworkPolicy, the ConfigMap and the Service, then
  its route (the route helper, `k8s_route`), then the Deployment. `state: absent` deletes the namespace with
  everything in it, its route too.
- **The template for new app roles:** `tasks/main.yaml` shows the shape every app role keeps: merge the config, check
  it, then as root with `k8s_admin_access`: `k8s_namespace`, then (for an app with host directories, in a comment
  here; see `roles/k8s/services/jellyfin`) `k8s_volumes`, then (for an app with a database on the shared PostgreSQL; see
  `roles/k8s/foundation/zitadel`) `k8s_postgres`, then the NetworkPolicy, ConfigMaps, Secrets, claims and Services, then
  `k8s_route`, then the workload. A `Remove` block for `state: absent` (`k8s_postgres` with `[]` first, when the app
  has a database, then `k8s_namespace` absent).
- **Its route is the catch-all by default:** `routes: [{name: samplecontent, hosts: [], link: false}]`: no host and
  the lowest priority, so it answers every request no other Ingress matches, without TLS (a catch-all has no host to
  certify). With a host, e.g. the bare domain of the apps, `routes: [{hosts: [example.com]}]`, it gets `tls: host` by
  default. `link: false`: the page doesn't list itself. Fields: the header of
  `roles/k8s/foundation/_helpers/k8s_route/tasks/main.yaml`.
- **No login:** the front page is not behind the single sign-on unless its route says `sso: true`, and with
  `show_services` the list of apps is public too. On a public host where the names of the apps should stay private,
  set `show_services: false`.
- **NetworkPolicy:** only the ingress controller reaches the page.
- **A new page rolls the pod:** the Deployment carries a checksum of the page, so a changed list shows at once.

## Services

- **Read from the cluster:** the route helper labels the Ingress of every route with `link: true` and a host
  `autobott-k8s/link=true`, and writes the link in its annotations: `autobott-k8s/link-title`, `link-host` (the
  route's first host), `link-path` and `link-sso`. The role lists those Ingresses in every namespace (`k8s_info`) and
  builds one link per Ingress, `https://<host>[:<https_port>]<path>`, named by its title, marked "Single sign-on"
  when `link-sso` is `"true"`, sorted by title. It reads no other role's settings, and the playbook passes it nothing.
- **It lists what is deployed when it runs:** so it runs last in the play, after every app role. Deploying an app
  alone (`-t k8s-<app>`) adds its link only at this role's next run (a full run, or `-t k8s-samplecontent`).
  An app removed (`state: absent`, its namespace goes) drops off the page the same way.
- **A new app is listed by its route:** nothing to add here; `link: false` on the route keeps it off the page.
- **Links over HTTPS:** `https://<host>[:<https_port>]<link_path>`, for every app: the apps behind the single sign-on
  only work over HTTPS, the others work over it too. `https_port` is the port browsers reach the ingress controller's
  HTTPS on: by default the cluster setting `k8s.ingress.https_port` (443 unless set, then left out of the links; 8446
  on the vagrant VM). Transmission links its web UI and Zitadel its console through their routes' `link_path`.

## Configuration Reference

| Setting (`k8s_samplecontent.*`) | Default | Purpose |
|---------------------------------|---------|---------|
| `namespace` | `samplecontent` | the namespace it makes and deploys into |
| `state` | `present` | `absent` deletes the namespace |
| `pod_security` | `restricted` | Pod Security level of the namespace (`restricted` or `baseline`) |
| `nginx_version` | `1.30.5-alpine` | image tag |
| `show_services` | `true` | list the apps (the Ingresses labelled `autobott-k8s/link`), with links |
| `https_port` | `k8s.ingress.https_port` (`443`) | port of the links |
| `routes` | `[{name: samplecontent, hosts: [], link: false}]` | its addresses: the catch-all by default |
