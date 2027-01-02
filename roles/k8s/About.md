# Deploy model — Architecture & Decisions

## Overview

autobott-k8s deploys apps to a Kubernetes cluster that already runs on the host; it never installs Kubernetes, and it
only talks to the cluster's API (see "Only the API"). The cluster-wide software it adds is cert-manager with the
cluster's ClusterIssuer (`roles/k8s/core/certmanager`), the CloudNativePG operator (`roles/k8s/core/cnpg`) behind the shared
PostgreSQL (`roles/k8s/foundation/postgres`), and the mariadb-operator (`roles/k8s/core/mariadb_operator`) behind the shared
MariaDB (`roles/k8s/foundation/mariadb`).

Every app role is self-contained, like a Helm chart: from its own settings it makes its namespace, its host
directories, its login and database on the shared PostgreSQL or MariaDB, and its routes with their certificates and
single sign-on. The shared settings and the helpers of `roles/k8s/foundation/_helpers` are the plumbing it builds on. The roles
import the helpers by their bare names (`roles/k8s/foundation/_helpers` is on the role path, `ansible.cfg`):

| File or helper | What it does | Who uses it |
|------|--------------|-------------|
| `vars/k8s.yaml` | The cluster settings (`k8s_config`) and the admin login every role reads | The "Kubernetes apps" play of `autobott.yaml` loads it with `vars_files`; the inventory overrides it only through `k8s:` |
| `foundation/_helpers/k8s_namespace` | Creates or deletes one namespace, with its Pod Security level, and claims it for one role (label `autobott-k8s/owner`); checks the admin kubeconfig first | Every app role, first; `foundation/postgres`, `foundation/mariadb`, `foundation/authelia`, `foundation/zitadel` for their own |
| `foundation/_helpers/k8s_volumes` | Turns a role's host directories into local PersistentVolumes reserved for its namespace | After `k8s_namespace`, in the roles with host directories (the media apps, `foundation/authelia`, `foundation/postgres`, `foundation/mariadb`) |
| `foundation/_helpers/k8s_postgres` | An app's logins and databases on the shared PostgreSQL, and their Secrets `<name>-postgres` in its namespace | The roles with a PostgreSQL database (`foundation/zitadel`), after `k8s_namespace` |
| `foundation/_helpers/k8s_mariadb` | An app's logins and databases on the shared MariaDB, and their Secrets `<name>-mariadb` in its namespace | The roles with a MariaDB database (none yet), after `k8s_namespace` |
| `foundation/_helpers/k8s_route` | An app's Ingresses and certificates, the single sign-on check, and the front-page labels | Every role with an address, after its Services and before its workload |

The header of each helper's `tasks/main.yaml` lists its inputs.

A value that two roles, or a role and the helpers, both need is a cluster setting in `k8s_config`: CloudNativePG's
namespace (`k8s.cnpg`), the shared PostgreSQL's namespace and cluster name (`k8s.postgres`), the mariadb-operator's
namespace (`k8s.mariadb_operator`), the shared MariaDB's namespace and name (`k8s.mariadb`), the single sign-on's
ingress controller and Middleware (`k8s.sso`), and the name of the ClusterIssuer (`k8s.tls`). The playbook passes no
data between roles, and no role reads another role's settings (`scripts/role_boundaries.py`, run by `make lint`).

The cluster settings' defaults fit the autobott k3s role (`roles/k8s/k3s/About.md`), which installs and
maintains the cluster and provides the admin kubeconfig and the packages.

## Same inventory as autobott

- The playbook runs with the inventory autobott runs with: same hosts, same connection settings (`ansible_user`,
  `ansible_become_pass` from the sops secrets), same sops key (`<inventory-dir>/sops_key`, `ansible.cfg` enables the
  same `community.sops` vars plugin).
- Ansible connects to the host over SSH, like autobott, and talks to the cluster API from the host itself
  (`https://127.0.0.1:6443`): the API is not reachable from outside (the k3s role firewalls it).
- The play targets `all` without gathering facts. A host is only contacted when a role is enabled on it: every role
  defaults to off.
- **No setting of autobott's is read.** The inventory is shared, but the roles here read only their own settings and
  the cluster settings above (`k8s.*`): the time zone (`k8s.timezone`) and the cluster's HTTPS port
  (`k8s.ingress.https_port`) are set here, even where autobott has the same value. `make lint` checks it
  (`scripts/role_boundaries.py`, see "Role boundaries" in `AGENTS.md`).
- **Every variable starts with `k8s_`.** autobott's roles read `run_role_<name>` and `<name>` from the same
  `host_vars`: an app role here named `homepage` with `run_role_homepage: true` would also switch on autobott's
  bare-OS homepage on that host. So app roles use `run_role_k8s_<name>`, `k8s_<name>`, `k8s_<name>_defaults`, and
  the tag `k8s-<name>`.

## What the cluster must provide

| Piece | Default (`k8s.*`) | On autobott's k3s |
|-------|-------------------|-------------------|
| Admin kubeconfig, root-only, with the API server's CA and address in it | `admin_kubeconfig: /etc/rancher/k3s/k3s.yaml` | yes |
| `python3-kubernetes` 24.2 or newer (Debian 13) on the host | | yes (k3s role) |
| Ingress controller with its CRDs (Traefik `Middleware`, and for the route helper's redirects `IngressRoute` and the internal service `noop@internal`) | `ingress.class: traefik` (pods `app.kubernetes.io/name: traefik` in `kube-system`) | k3s default |
| A LoadBalancer implementation (the SFTP Services of `services/vhosts`) | | ServiceLB, k3s default |
| NetworkPolicy enforcement (the apps' NetworkPolicies) | | yes (k3s' built-in controller, kube-router) |
| Pod Security admission (the namespace labels) | | built into Kubernetes |

The namespace helper (`k8s_namespace`) fails early, with a message and before anything changes, when the admin
kubeconfig is missing. The roles that don't import it (`core/certmanager`, `core/cnpg`) fail at their first API call
instead. For a cluster autobott doesn't install, provide the package yourself, and point `k8s.admin_kubeconfig` at the
cluster's admin kubeconfig.

## Only the API

autobott-k8s talks to the cluster's API and leaves the host to autobott: the admin kubeconfig and the packages come
from autobott's k3s role, the one place that manages the host (its About.md, "Handoff to deploy tools").
`vars/k8s.yaml` hands every role its one login, derived from the settings (don't set it), used as
`module_defaults` (`group/kubernetes.core.k8s: "{{ k8s_admin_access }}"`):

- **`k8s_admin_access`**: the admin kubeconfig, as root. Every role deploys with it: the namespaces, the volumes, the
  operators, the databases, the routes and the apps' manifests.

- **After a k3s reset** (new CA, empty cluster): run autobott's k3s role first, then the whole playbook.

What autobott-k8s still does on the host itself:
- **One change:** root creates the app data folders behind the apps' local volumes (the volumes helper,
  `roles/k8s/foundation/_helpers/k8s_volumes/tasks/main.yaml`).
- **A few reads:**
  - the namespace helper's check for the admin kubeconfig;
  - the shared PostgreSQL's check for old data in its folder.

Zitadel's login key is generated on the machine that runs Ansible.

**Planned: a managed cluster** (TODO.md). Ansible would run on the controller: the cluster's inventory entry gets
`ansible_connection: local` and `ansible_become: false`, and these variables override the roles' `become`. The login
changes with the settings: `k8s_admin_access` takes your kubeconfig and context. Still open for that:
- storage through the provider's storage classes instead of host folders;
- the checks above.

## App deployment

Every role deploys as root with the admin kubeconfig (`k8s_admin_access`). An app role has its own settings for
everything it deploys, in its `k8s_<app>` dict: `namespace` (default the role's name; servarr: one for all its apps),
`state`, `pod_security` (`restricted`, or `baseline` for an app that can't run `restricted`; `privileged` only through
the namespace helper's opt-in, for a feature that needs it, such as transmission's VPN sidecar), its routes, and where it
needs them its volumes, its database and its wildcard domain. Its tasks run in this order:

1. **The namespace** (`k8s_namespace`): created with the label `app.kubernetes.io/managed-by=autobott-k8s` and the Pod
   Security level, and claimed for the role (label `autobott-k8s/owner=<role>`). One role per namespace: a namespace
   another role owns fails the run before anything changes, since each would delete the other's volumes,
   NetworkPolicies and routes. An existing namespace that autobott-k8s didn't create is refused too (a label command in
   the message takes it over). The core and foundation roles' namespaces carry their owner label, so no app lands in
   them.
2. **The host directories** (`k8s_volumes`), if any: local PersistentVolumes reserved for the role's claims.
3. **The database** (`k8s_postgres` or `k8s_mariadb`), if any: see "Shared PostgreSQL" and "Shared MariaDB".
4. **The NetworkPolicy**, then the ConfigMaps, Secrets, claims and **Services**: the pods are isolated before they
   start, and the route helper finds the Services it routes to.
5. **The routes** (`k8s_route`): the Ingresses, their certificates and the single sign-on check. See "Single sign-on"
   and "HTTPS".
6. **The workload** last.

Each app role runs alone by its tag (`-t k8s-<app>`): it makes everything it needs itself, and needs only the
platform roles (cert-manager for TLS, the shared PostgreSQL or MariaDB for a database, Authelia for `sso: true`) to
have run once.

**Removing an app:** `state: absent` on its role, with the role left on. The role deletes its namespace first (`k8s_namespace` with `absent`; its owner
check refuses a namespace of another role before anything goes): the namespace goes with everything in it, its
Ingresses, Certificates and Secrets included, and then its PersistentVolumes. Then its database objects
(`k8s_postgres` or `k8s_mariadb` with no database: the data stays in the server). The host directories stay. None of the app's other settings are checked then.

The owner label and the task's `namespace:` keep a role in its own namespace; nothing in the cluster enforces it (see
"Limits").

## App manifests

- Kubernetes manifests are Jinja templates in the app role's `templates/`, without `namespace:` (the task sets it).
- They are rendered with the template lookup and applied one resource per loop item, so the output shows which
  resource changed, and `--check --diff` is a dry run that shows the diffs
  (`make vagrant-run EXTRA_ARGS="--check --diff"`). The module's own `template:` option is not used: in
  kubernetes.core 6.5 and 6.6 it triggers an ansible-core 2.23 deprecation warning.
- Server-side apply with the field manager `autobott-k8s` and `force_conflicts`: fields removed from a template are
  removed from the cluster, and changes made by hand are taken back.
- **No pruning of a role's own templates:** a resource removed from a template stays in the cluster. Delete it by hand,
  or remove the app (`state: absent`) and deploy it again. The helpers are the exception: each owns its objects by
  label and deletes the ones the role no longer renders (the route helper the Ingresses and Certificates with the
  role's owner label, the PostgreSQL and MariaDB helpers the logins, databases and Secrets of the namespace, each by
  its own label, the volumes helper the
  PersistentVolumes of the namespace).
- **No Ingress in an app role's templates:** the route helper writes them from the role's routes.
- **Egress is open** in the app roles' NetworkPolicies (they only limit what comes in), except for the vhosts
  tenants, which run other people's code: their sites reach DNS, their own databases, the internet (but no private,
  link-local or CGNAT range, and no node address) and the ingress controller's pods on the ports behind 80/443, so a
  site calls its own domain only through the public entry; their SFTP servers reach nothing. On k3s, kube-proxy
  rewrites a pod's connection to a node's 80/443 to the controller's pod before the NetworkPolicy sees it. See
  "Network" in `roles/k8s/services/vhosts/About.md`.

## Addresses

There is no cluster domain setting. The address of each app is the `hosts` of its routes, in its own settings
(`k8s_<app>.routes`; servarr: `apps.<app>.route`; Zitadel and Authelia: `route`), which you write out. The fields of
a route are in the header of `roles/k8s/foundation/_helpers/k8s_route/tasks/main.yaml`. A host is written once: Zitadel
builds its URLs from its `route.host`, and Authelia's portal answers on the hosts of its cookies' `authelia_url`.

- **A real host:** set the hosts of the apps' routes, Authelia's `cookies` and `rules`, and Zitadel's `route.host` in
  the host's inventory. The DNS records (e.g. a wildcard `*.example.com`) are yours: this repo only names the hosts.
- **One cookie domain for the protected apps:** Authelia's single sign-on covers the apps under a cookie's domain, so
  put them under one (or give Authelia one cookie per domain). A cookie domain needs a dot: Authelia refuses one
  without.
- **The catch-all:** a route with `hosts: []` answers every request no other route matches, at the lowest priority.
  At most one in the cluster (the route helper refuses a second), without TLS. The front page
  (`services/samplecontent`) is the catch-all by default.
- **Basic auth:** a route with `basic_auth: {users: [{user, password}]}` needs one of those logins for the whole route
  (Traefik only; not together with `sso: true`). The route helper makes the Secret `<route>-basic-auth` (key `users`,
  htpasswd lines with bcrypt hashes; the salt is derived from the namespace, route and user unless the user gives
  one, so the Secret stays the same between runs) and the Middleware `<route>-basic-auth` in the app's namespace, and
  names it in the route's Ingress. Dropping `basic_auth` deletes both. Put the passwords in the inventory secrets.
- **Upstream basic auth:** a route with `sso: true` and `upstream_basic_auth: {user, password}` adds the app's own
  HTTP basic auth login to every request after the sign-on, so the browser logs in once, at the sign-on (Traefik
  only). For an app that keeps its own login for clients that reach its Service directly (transmission's RPC). The
  browser must not send that login itself: Authelia checks an `Authorization` header before its session cookie and
  refuses one that isn't its user's. The route helper makes the headers Middleware `<route>-upstream-auth`, which holds
  the login in the clear (Traefik reads no Secret there), and names it after the sign-on's in the route's Ingress,
  never in the bypass Ingress. Dropping the field deletes it.
- **Redirects:** a route with `redirect: {to: <URL>, permanent: true}` has no backend: every request on its hosts
  gets a redirect to `to` (an absolute `http(s)://` URL; the request path is not kept). `permanent` (default `true`):
  301 for GET, 308 for other methods (HEAD too); `permanent: false`: 302 for GET, 307 for the others. Traefik's
  `redirectRegex` picks the code by the method, so there is no fixed code to set. Traefik only; the route has hosts
  and no paths, `basic_auth`, `sso` or `sso_except_paths`. The route helper makes the IngressRoute `<route>` (HTTPS,
  with the route's `tls`) and, unless `https_only`, `<route>-http`, both to Traefik's `noop@internal` service, the
  Middleware `<route>-redirect`, and with `tls: host` the Certificate and Secret `<route>-redirect-tls` (an
  IngressRoute has no cert-manager annotation). Dropping the route deletes them (the Secret stays). Any app role can
  use it, not only a vhosts role.
- **The defaults fit the vagrant VM:** browsers and curl resolve every `*.localhost` name to the local machine, so
  `http://<app>.k3s.localhost:8083/` reaches the VM (vagrant forwards 8083 to the same port there, Traefik's HTTP
  port) without DNS. Plain `localhost` would have no dot, hence `k3s.localhost`.
- **`k8s_config` is a group var:** some app roles' defaults read it (e.g. `k8s_config.ingress.https_port`), and so do
  the helpers they import. It is the merge of `k8s_defaults` and the inventory's `k8s`, in `vars/k8s.yaml`,
  so it resolves in every role, also one that runs alone (`-t k8s-<app>`).
- **The front page lists what is deployed:** the route helper labels the Ingress of every route with `link: true` and a
  host `autobott-k8s/link=true`, with the link's title, host, path and single sign-on in annotations. samplecontent
  reads those Ingresses in every namespace, so it runs last in the play.

## Single sign-on

An app role states only the intent: a route with `sso: true`. The rest is the platform's:

- `foundation/authelia` installs Authelia (its About.md covers users, rules and cookies) in its own namespace, and,
  with `k8s.sso.controller: traefik` (the only controller implemented), the Traefik forwardAuth Middleware.
- The Middleware's namespace and name are the cluster settings `k8s.sso.traefik.namespace` and
  `k8s.sso.traefik.middleware` (default `authelia` and `forwardauth`), which Authelia's role and the route helper both
  read. Authelia's role fails when its own namespace differs from `k8s.sso.traefik.namespace`.
- The route helper (`k8s_route`) writes the Middleware's reference into the Ingress of every route with `sso: true`.
  With another controller, a route with `sso: true` fails the run.

What keeps it safe:

- **Traefik asks Authelia about every request** of a route behind the Middleware and passes it on only when Authelia
  approves; a browser that isn't logged in goes to Authelia's portal. One login covers every app under the cookie's
  domain.
- **No protected app without the Middleware:** Traefik doesn't build a route whose Middleware doesn't exist, and its
  requests go to whatever else answers the host (the catch-all, or Traefik's 404): the app is unreachable, and nothing
  says why. So the route helper checks that the Middleware exists before it routes anything, and fails the run when it
  doesn't: deploy Authelia first (`run_role_k8s_authelia: true`, tag `k8s-authelia`). A dry run of Authelia's
  first deploy creates no Middleware, so `--check` fails there too.
- **No app without a login left open:** an app with no login of its own (the *arrs), or one put behind the sign-on on
  top of its own login (transmission with `sso: true`), labels its Service `autobott-k8s/sso: required`. Before anything else changes, the route helper deletes
  the Ingresses of the namespace (any owner, or made by hand) that route to such a Service without the Middleware; the
  bypass Ingresses it renders are kept. Then a route of the run to such a Service without `sso: true` fails the run:
  its Ingress was just deleted, so the app is closed, not open, until the route is fixed.
- **Isolated before it starts:** the app applies its NetworkPolicy before its workload, so its first pods (a new
  namespace has no NetworkPolicy) never answer any pod of the cluster. It applies its Services (with the label) before
  the route helper, and its workload, the pods that may run without a login, after it. The check runs in every run of
  the role, also when it runs alone by its tag. Transmission turns this around for `sso: false`: the workload first,
  then the routes, for a pod from an older run without its login (its About.md, "Order of the routes and the
  workload").
- **Bypass paths:** `sso_except_paths` of a route skip the sign-on, over HTTPS only, in an Ingress `<name>-bypass`.
  Only for apps whose API asks for its own key (the *arrs).
- **HTTPS:** Authelia's session cookie only travels over HTTPS, so the protected apps are used at
  `https://<host>/`: on the vagrant VM `https://<app>.k3s.localhost:8446/` (vagrant forwards 8446 to the
  same port there, Traefik's HTTPS port), with the certificate of the cluster's issuer (see "HTTPS"). The cluster
  redirects HTTP to HTTPS (autobott's `k3s.https_redirect`, on by default), so plain HTTP gets there too; where a host
  opts out of the redirect, Authelia refuses plain HTTP (`400`).
- The Middleware is a resource of Traefik's CRDs (`middlewares.traefik.io`, `traefik.io/v1alpha1`), which k3s
  installs with Traefik.

## HTTPS

Each app gets its own certificate, from the cluster's one ClusterIssuer:

- **The issuer:** `core/certmanager` installs cert-manager and a ClusterIssuer named by the cluster setting
  `k8s.tls.issuer` (default `autobott-k8s`). `k8s_certmanager.issuer` picks its kind: `selfsigned` (the default: no
  account, no token, browsers warn) or `letsencrypt` (ACME with the DNS-01 challenge on Cloudflare: works for wildcards
  and for hosts the internet can't reach). Let's Encrypt needs an email and a Cloudflare API token in the inventory
  secrets, and defaults to the `staging` server: switch a real host to `production` once staging issues. See
  `roles/k8s/core/certmanager/About.md`.
- **Per route** (`tls`, in the route's fields):
  - `"off"`: no `tls` section, the ingress controller's default certificate;
  - `host`: the Ingress names the issuer (annotation `cert-manager.io/cluster-issuer`), and cert-manager makes a
    certificate for the route's hosts in the Secret `<route>-tls`;
  - `wildcard`: the namespace's wildcard certificate. The domain is a role setting (servarr's `tls_wildcard`): the
    route helper applies one Certificate `wildcard` for `*.<domain>`, with the Secret `wildcard-certificate`, and every
    route with `tls: wildcard` names that Secret. Each of its hosts must be one label below the domain.
- **The defaults:** the app roles give their routes `tls: host`; servarr's default to `wildcard` when `tls_wildcard`
  is set. The catch-all has no host to certify, so no TLS. Write `"off"` in quotes: YAML reads a bare `off` as false.
- **Checks:** a role whose routes ask for a certificate fails while the ClusterIssuer doesn't exist (deploy
  `core/certmanager` first). `core/certmanager`'s `state: absent` is refused while any Certificate exists.
- **Pruning:** a Certificate the role no longer renders is deleted (a `host` one goes with its Ingress); its Secret
  stays.
- `https_only: true` on a route keeps it off the plain HTTP entrypoint (Authelia's portal and Zitadel use it).

## Shared PostgreSQL

The `foundation/postgres` role deploys the cluster's shared PostgreSQL, in its own namespace, on the CloudNativePG
operator that `core/cnpg` installs before it. Its namespace and the name of its CloudNativePG Cluster are the cluster
settings `k8s.postgres.namespace` and `k8s.postgres.cluster` (both `postgres` by default), which the role and the
PostgreSQL helper read. Its About.md covers the server, its limits and how apps reach it. An app that keeps its data in
PostgreSQL gets a login and a database there, instead of a server of its own.

- **The app role asks for it:** it imports the PostgreSQL helper (`k8s_postgres`) after its namespace, with the names
  of its databases. The helper makes, as root, a login and a database on the server, both named `<name>` as given (by
  convention the namespace's own name; a namespace that needs more than one adds a suffix itself, e.g.
  `zitadel-stage`, and a name another namespace already holds fails the run), as CloudNativePG objects next to it,
  waits until CloudNativePG has made them, and writes the connection details into the Secret `<name>-postgres` in the
  app's namespace. The app role then fails before its workload while that Secret is missing. See
  `roles/k8s/foundation/zitadel` for the pattern.
- **The order of the run:** `foundation/postgres` runs before the apps. With a database to make and no shared
  PostgreSQL, the helper fails before it changes anything.
- **The app connects** with `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER` and `POSTGRES_PASSWORD`
  from that Secret, over TLS (`sslmode=require`; the server's certificate isn't checked: the traffic never leaves the
  node). The server refuses a connection without TLS. The host is `<cluster>-rw.<namespace>.svc` on 5432. The app must
  support the server's PostgreSQL major version.
- **Extensions:** an extension that the app's login may not create goes in `k8s_postgres_extensions`, and
  CloudNativePG creates it in the app's database as the superuser. `vchord` (VectorChord, for immich) is not in the
  server's image: the cluster setting `k8s.postgres.vectorchord: true` loads it from an image of its own (see
  "VectorChord" in `roles/k8s/foundation/postgres/About.md`).
- **What a new host needs:** `run_role_k8s_cnpg: true` and `run_role_k8s_postgres: true`. No password to set: the
  helper makes one per login, keeps it next to the server and reads it back on the next runs.
- **Each app reaches only its own database:** the login only gets into the database with its own name (`pg_hba`). The
  shared PostgreSQL's NetworkPolicy lets in the pods that carry the label `autobott-k8s/postgres-client: "true"`, and
  the app labels its pods with it. Any app role's pods can set that label, so on the network the isolation between
  apps rests on the roles. What guards the data are the logins: an app has the password of its own login only, and
  that login reaches only its own database.
- **Removing the app** (`state: absent`): the namespace goes with its Secret, then the helper, with no database, deletes
  the objects of its login and database (they are labelled with the app's namespace). The login and the database
  stay in PostgreSQL (`retain`), and so does the login's password: deploying the app again takes them over with the
  same password, and the app finds its data. A database the role drops from its list is pruned the same way.
- **No app in the shared PostgreSQL's namespace:** `foundation/postgres` makes that namespace itself and claims it
  (owner label `postgres`), so an app role that names it fails at the namespace helper; the PostgreSQL helper refuses
  it as an app's namespace too. `foundation/postgres`'s `state: absent` is refused while any `Database` object exists.

## Shared MariaDB

The MariaDB twin of the shared PostgreSQL, with the same shape. The `foundation/mariadb` role deploys the cluster's
shared MariaDB, in its own namespace, on the mariadb-operator that `core/mariadb_operator` installs before it. Its
namespace and the name of its `MariaDB` object (also the name of its Service) are the cluster settings
`k8s.mariadb.namespace` and `k8s.mariadb.name` (both `mariadb` by default), which the role and the MariaDB helper read.
Its About.md covers the server, its limits and how apps reach it.

- **The app role asks for it:** it imports the MariaDB helper (`k8s_mariadb`) after its namespace, with the names of
  its databases. The helper makes, as root, a login, a database and a grant on the server, named `<name>` as given
  (the same convention and the same check for a name that is taken), as operator objects (`User`, `Database`, `Grant`)
  next to it, waits until the operator has made them, and writes the connection details into the Secret
  `<name>-mariadb` in the app's namespace. The app role then fails before its workload while that Secret is missing.
- **The order of the run:** `foundation/mariadb` runs before the apps. With a database to make and no shared MariaDB,
  the helper fails before it changes anything.
- **The app connects** with `MARIADB_HOST`, `MARIADB_PORT`, `MARIADB_DATABASE`, `MARIADB_USER` and `MARIADB_PASSWORD`
  from that Secret, over TLS, without checking the server's certificate (the operator's own CA; the traffic never
  leaves the node; MariaDB's own client checks it by default since 11.4, so it needs
  `--disable-ssl-verify-server-cert`). The server and the login refuse a connection without TLS. The host is
  `<name>.<namespace>.svc` on 3306.
- **What a new host needs:** `run_role_k8s_mariadb_operator: true` and `run_role_k8s_mariadb: true`. No password to
  set: the operator makes root's, and the helper one per login.
- **Each app reaches only its own database:** its login has every right on its own database and none on the others.
  The shared MariaDB's NetworkPolicy lets in the pods that carry the label `autobott-k8s/mariadb-client: "true"`, and
  the app labels its pods with it; the same limits as for the PostgreSQL label apply.
- **Removing the app** (`state: absent`): as with PostgreSQL. The login, the database and its grant stay in MariaDB
  (`cleanupPolicy: Skip`), and so does the login's password.
- **No app in the shared MariaDB's namespace:** owner label `mariadb`, refused by the MariaDB helper too.
  `foundation/mariadb`'s `state: absent` is refused while any `Database` object of the operator exists.

## Backups

An app role whose data should be kept backs up its namespace with the backup helper (`k8s_backup`): its host folders
(its claims) and its databases on the shared MariaDB and PostgreSQL, with [borgmatic](https://torsion.org/borgmatic/),
on a schedule. The role's setting `backup` (off by default) holds the schedule, the repositories, the passphrase and the
retention; the fields are listed in `roles/k8s/foundation/_helpers/k8s_backup/defaults/main.yaml`, the usage in the
header of its `tasks/main.yaml`. The role imports it in two steps: `tasks_from: volumes` before the volumes helper
(it checks the settings, so a wrong one fails the run before any host folder exists, and adds the backup's folders to
the volumes), the rest after its databases and claims. `services/vhosts` (per tenant) and `services/docmost` use it.

- **Per namespace, a CronJob:** the helper makes the CronJob `backup` in the app's namespace, with its ConfigMap (the
  borgmatic configuration), its Secret (the passphrase, the SSH key), its NetworkPolicy and its claims, all labelled
  `autobott-k8s/backup=true`. Its pod runs the image `k8s.backup.image` (autobott's borgmatic image, from
  the `k8s-imgs` repository: the official one needs root) as the app's uid, so it reads the app's claims (mounted read-only at `/data/<claim>`) under `restricted` Pod Security.
  It backs up a whole claim, or only a sub-folder of one (`{claim, path}` in `k8s_backup_claims`). It dumps the
  databases from the same Secrets the app reads (`<name>-mariadb`, `<name>-postgres`), over TLS. Each run
  makes a repository that doesn't exist yet, writes one archive `<namespace>-<time>` to each repository, prunes to the
  retention and checks the repositories at `check_frequency`. The schedule runs in `k8s.timezone` (UTC when empty).
- **SQLite:** an app that keeps a SQLite database in a claim lists it in `k8s_backup_sqlite` (`{name, claim, path}`).
  The backup dumps it with `sqlite3 .dump` from the claim, mounted read-only: a consistent copy while the app writes
  (WAL too; a transaction still open is left out), where a copy of the file could be torn. List only what the dump
  doesn't cover as files: a claim that holds only the database is not in `k8s_backup_claims`; a config folder with
  other files next to it is listed as `{claim, path}`, or the whole claim with the database files in
  `exclude_patterns`. A database file that is missing fails that week's backup Job, the whole archive of the namespace for
  that run (the mount is read-only: borgmatic would otherwise dump a new, empty database).
- **Two kinds of repositories, as many as wanted:** a list of `{label, path}`. A local one, an absolute host folder:
  the repository is the folder `<path>/<namespace>`, owned by the app's uid, which the volumes helper reserves as the
  claim `backup-repo-<label>`. An SSH one, `ssh://user@host[:port]/path`: the repository is `<path>/<namespace>` on
  that server, reached with `backup.ssh_key`, and the server's host key must be in `backup.known_hosts`
  (`ssh-keyscan -p <port> <host>`; every line not starting with `#` must be `<host> <key type> <base64 key>`, a
  placeholder fails the run). The path is never empty: `ssh://user@host/.` puts the repository in the login's home. The NetworkPolicy lets the pod out to the SSH ports of its repositories only.
- **The borg host role as SSH server:** `base-services/borg` with `server.enabled` runs a borg server on a host: for each
  repo of `borg.server.repos` it lets one key into `<data_directory>/<name>` only. Give the repo the namespace's name
  (`name: vhost-alice`, with the public half of `backup.ssh_key`), and set the path `ssh://borg@<host>/.`: the helper
  appends `/<namespace>`. **Each repository needs its own key**: sshd uses the first `authorized_keys` line that
  matches a key, so one key on two repos confines every client to the first repo and the others fail. So give each
  namespace its own `backup.ssh_key` (and the repo the public half of that one). Leave `permissions` unset on that key (the host role's option needs borg 2: borg 1.4's
  `borg serve` has no `--permissions`, and every SSH connection fails with it), and make no key append-only: every run
  prunes and compacts, so it would fail.
- **Run it now:** `kubectl -n <namespace> create job --from=cronjob/backup backup-now`, then
  `kubectl -n <namespace> logs -f job/backup-now`; delete the Job afterwards. Don't start it while the scheduled Job
  runs: each run first breaks the borg locks (a killed run leaves some that no later pod would clear), so it would
  break a live run's lock.
- **Restore:** with borg and the passphrase, on any machine that reaches the repository (the local ones are host folders
  on the storage node): `borg list <repo>`, then `borg extract <repo>::<archive>`. The files are under `data/<claim>/`;
  copy them back into the app's host folder as its uid, with the app stopped. The database dumps are under
  `borgmatic/mariadb_databases/` and `borgmatic/postgresql_databases/`, one file per database, in a folder named after
  the server's host (`borg list <repo>::<archive> borgmatic` shows them): feed a MariaDB dump to `mariadb` and a PostgreSQL one (custom format) to `pg_restore --clean
  --no-owner`, through `kubectl exec -i` into a pod that has the client and the app's login (e.g. the shared server's
  pod, with the password from `<name>-mariadb` / `<name>-postgres`). A SQLite dump is SQL text, under
  `borgmatic/sqlite_databases/localhost/<name>`: with the app stopped, build a new database from it as the app's uid
  (`sqlite3 <new file> < <dump>`), then put it in place of the database file and delete the old `-wal` and `-shm`
  files next to it. Or, with the same borgmatic configuration, `borgmatic restore --archive latest --database <name>
  --restore-path <new file>`.
- **Turning it off** (`enabled: false`): the helper deletes the CronJob, its ConfigMap, Secret, NetworkPolicy and
  claims, and the volumes helper their PersistentVolumes. A local repository dropped from the list loses its claim only.
- **What stays on the host:** the repositories with their archives, and the borg cache of each namespace
  (`<k8s.backup.cache_dir>/<namespace>`, `/var/lib/autobott-k8s/backup-cache/<namespace>` by default). Removing the
  app (`state: absent`) keeps them too.
- **Keep the passphrase:** the repositories are encrypted (`repokey-blake2`: the key is in the repository, locked by the
  passphrase). Without it no archive can be read.
- **The gap:** only the apps' own databases are dumped. The shared PostgreSQL and MariaDB themselves (their other
  databases, their configuration) and the cluster's state have no backup here.

## Limits

- **Every role deploys as cluster admin.** Nothing in the cluster keeps a role's manifests in its own namespace: a
  wrong template or variable can change any namespace, the cluster-wide resources, `kube-system`, cert-manager or the
  shared PostgreSQL or MariaDB. What keeps roles apart is the code: the task sets each manifest's namespace, the owner label
  (`autobott-k8s/owner`) claims a namespace for one role, the helpers delete only what carries their labels, and
  review and `make lint` check the roles.
- **The owner label is a convention, not a lock:** a namespace whose label is removed by hand can be claimed by
  another role. The `autobott-k8s/sso`, `autobott-k8s/postgres-client` and `autobott-k8s/mariadb-client` labels are set by the roles
  themselves too.
- **The sign-on check runs with the role:** the route helper guards a namespace only when its role runs. An Ingress
  made by hand later stays open until the role's next run.
- **The front page lists what was deployed when it ran:** an app deployed or removed alone shows up or drops off at
  samplecontent's next run.
- **A pruned Certificate leaves its Secret** in the namespace, until the namespace goes.
- The Ansible user can sudo to root, and root reads the admin kubeconfig: whoever controls the playbook or the
  inventory controls the cluster.

## Configuration Reference

| File | Purpose |
|------|---------|
| `vars/k8s.yaml` | Cluster settings (`k8s_defaults`, overridden by the inventory's `k8s`): `k8s_config` with `cnpg`, `postgres`, `mariadb_operator`, `mariadb`, `sso` and `tls`, the login `k8s_admin_access` |
| `autobott.yaml` | The play: the roles in order (core, foundation, services, the front page last), without vars |
| `roles/k8s/foundation/_helpers/*/tasks/main.yaml` | The helpers, each with its inputs in its header |
