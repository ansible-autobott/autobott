# AutoBott — Agent Guide

Ansible playbooks to manage self-hosted services on Debian servers (and basic Debian desktops).

## Project Overview

AutoBott automates the installation and configuration of a full self-hosted stack on Debian:
- Base system hardening, ZFS, VPN (WireGuard/Tailscale), backup (Borg/Borgmatic)
- Web stack: Caddy, PHP-FPM, Authelia
- Monitoring: node_exporter, Monit
- Productivity: Docmost, Aether, Dashi, Etnafinance
- Kubernetes (k3s): the servarr stack, Transmission, Jellyfin, RomM, Immich, monitoring, shared MariaDB/PostgreSQL, ...
  (the native roles of these services were removed)
- Desktop: KDE, developer tools, desktop apps

## Documentation

Full project documentation lives in a **separate `docs` repository**, available
two ways:

- **Online:** https://ansible-autobott.github.io/docs/
- **Locally:** a colocated sibling directory next to this repo — `../docs`
  (on this machine: `/home/bott/.datos/edit/programacion/autobott/docs`).

It is a Hugo site; the Markdown sources live under `../docs/content/docs/`,
grouped into `Getting Started/`, `Guides/`, and `roles/`. Prefer the local copy
when it is present (it may be ahead of the published site); otherwise use the
online version.

## Development Setup

```bash
make prepare           # Create venv + install ansible==11.6.0 and deps
source venv/bin/activate
```

## Common Commands

```bash
# Lint (strict) — CI (.github/workflows/lint.yml) runs `make lint` on every PR;
# it also runs the role-boundary check of the Kubernetes roles (scripts/role_boundaries.py)
make lint
make lint-fix          # review the diff: the fixer can reflow Jinja/long lines

# Run playbook against real inventory
make run INV=../inventory/main.yaml HOST=myhost TAG=docker
make run-verbose INV=../inventory/main.yaml TAG=caddy

# Enroll a new host
make enroll INV=../inventory/main.yaml HOST=myhost ANSIBLE_USER=root

# Vagrant testing (Debian 13 VMs; Debian 14 placeholder)
make vagrant-up
make vagrant-run TAG=docker              # Test a specific role
make vagrant-test                        # Run validation tests (test.yaml)
make vagrant-up VER=13-k3s               # k3s VM, for the Kubernetes roles
make vagrant-run VER=13-k3s TAG=k8s-samplecontent
make vagrant-run VER=13-k3s EXTRA_ARGS="--check --diff"   # dry run, with the diff of every changed resource
make vagrant-destroy

# Secrets
make encrypt INV=../inventory/main.yaml KEY=docmost_db_pass VALUE=s3cr3t
make decrypt INV=../inventory/main.yaml

# Release (clean git, on main branch)
# First bump autobott_version in roles/base/enroll/defaults/main.yaml, then tag.
# Pushing the tag triggers .github/workflows/release.yml, which publishes the
# GitHub release (with auto-generated notes).
make tag version=v0.2.0
```

## Before Opening a PR

Review whether the change should ship as a release. If it should, bump `autobott_version` in
`roles/base/enroll/defaults/main.yaml` **before** opening the PR, so the version bump is part
of the reviewed diff. Tagging later (`make tag`) triggers `.github/workflows/release.yml`, so
the version file must already reflect the intended release by the time the PR is merged.

## After Every Change: Say How to Apply It

Every reply that reports a change to a role, a template, or inventory vars ends with the
`make run` command(s) that apply it, ready to copy. Work them out; do not guess:

- **Inventory:** use the real inventory when it is present — the sibling
  `../autobott-inventory/inventory.yaml` on this machine — else write `INV=<inventory>`.
- **Hosts:** find the hosts that actually run the changed role. Grep `run_role_<name>` in the
  inventory's `host_vars/` and `group_vars/`, and check the role's default (`true` means every
  host of the play's group in `autobott.yaml`, unless a host sets it to `false`). Join several
  hosts with commas (`HOST=athena.lan,zeus.lan`). Omit `HOST` only when the change really
  applies to every host.
- **Tags:** the role's tag (its directory name, see Role Conventions). Add the tag of every other
  role the change needs, joined with commas — e.g. a new web app also needs `vhosts` (Caddy
  site) and `authelia` (access rule); a changed Authelia rule needs `authelia`. A role in the
  inventory's own `roles/` (e.g. `ifmrip`) runs through the inventory's `playbook.yaml`, which
  `make run` picks up automatically. Tags marked `never` (e.g. `linux-upgrade`) run only when
  named. A Kubernetes role's tag is `k8s-<dir>` (e.g. `k8s-immich`), never the bare `immich`,
  which is the host role.
- **One command per distinct host/tag set.** If hosts need different tags, give one line each,
  in the order they must run.
- **Manual steps** the playbook does not do (delete an old directory, edit a secret with
  `make edit-secrets`, a one-off migration) go after the command, as numbered steps.

Example, for a bump of the private `ifmrip` role, which only `athena.lan` enables:

```bash
make run INV=../autobott-inventory/inventory.yaml HOST=athena.lan TAG=ifmrip
```

## Architecture

### Playbook Structure

`autobott.yaml` has 7 plays:
1. **All hosts** — base, base-services, security foundation
2. **linux_servers** — web-base, monitoring, webservices
3. **k8s_clusters** — crowdsec, firewall, k3s
4. **k8s_clusters (Kubernetes apps)** — the roles of `roles/k8s/core`, `foundation` and `services`, which deploy
   to the cluster through its API. A play of its own after the k3s one: it loads `vars/k8s.yaml` (`vars_files`),
   gathers no facts, and its preflight (`pre_tasks`) fails a host with a `run_role_k8s_*` switch on and no cluster
   answering. See `roles/k8s/About.md`
5. **linux_desktop** — KDE, gui-apps, vscodium
6. **All hosts (tools)** — cli-apps, dev-* toolchains
7. **post-setup** — finalization, version write

A `k8s_clusters` host may also be in `linux_servers` (k3s only listens on its private address; the k3s role fails when
a service of the server play, e.g. Caddy, holds a port ServiceLB publishes), never in `linux_desktop`:
`base/preconditions` fails a host in `k8s_clusters` and `linux_desktop`, and a host with `run_role_k3s: true` outside
`k8s_clusters`. (`linux_servers` + `linux_desktop` on one host is allowed.)

### Role Organization

```
roles/
  base/          # preconditions, enroll, linux-apt, linux-basic, zfs, nullmailer, smartd, hdparm
  base-services/ # wireguard, tailscale, docker, samba, rsyncd, borg, borgmatic, goback
  security/      # lynis, malwarescan, crowdsec, firewall
  web-base/      # php-fpm, caddy, authelia, vhosts
  monitoring/    # node_exporter, monit
  webservices/   # docmost, etnafinance, aether, dashi
  desktop/       # linux-desktop, linux-kde, vbox-guest, gui-apps, vscodium
  tools/         # cli-apps, dev-node, dev-go, dev-java, dev-k8s, dev-ai, dev-generic
  games/         # minecraft
  k8s/           # k3s (the cluster, a host role), and the Kubernetes roles, by layer:
    core/        #   certmanager, cnpg, mariadb_operator: cluster-wide operators
    foundation/  #   postgres, mariadb, authelia, zitadel: what the apps build on; _helpers/: k8s_namespace,
                 #   k8s_volumes, k8s_postgres, k8s_mariadb, k8s_route, k8s_backup (imported by bare name, no switch, no tag)
    services/    #   the apps: transmission, servarr, jellyfin, romm, vhosts, aether, dashi, docmost, etnafinance,
                 #   immich, minecraft, monitoring, samplecontent (the front page; the template for new apps)
  validation/    # test roles
```

> The desktop app catalogue is split across several roles, each following the
> same pattern (a `<role>_config` selection mapping validated against a
> `<role>_available` list; per-app tasks in `tasks/apps/<app>.yaml`; per-app
> defaults in `defaults/main.yaml`):
> - **`desktop/gui-apps`** — GUI apps (via `gui_apps_config`)
> - **`tools/cli-apps`** — general CLI utilities: ytdlp, linux-candy, dibs,
>   todo (via `cli_apps_config`)
> - **`tools/dev-node`** — Node.js toolchain (via `dev_node_config`)
> - **`tools/dev-go`** — Go toolchain + go-deps-view (via `dev_go_config`)
> - **`tools/dev-java`** — jenv + maven (via `dev_java_config`)
> - **`tools/dev-k8s`** — kubectl + k9s (via `dev_k8s_config`)
> - **`tools/dev-ai`** — AI coding agents: herdr, claude-code, pi,
>   copilot-cli, copilot-desktop, openchamber, mcp-inspector, playwright-mcp (via `dev_ai_config`). Install-only: pinned, checksummed,
>   root-owned binaries (self-updaters can't replace them); no auth or config.
>   copilot-desktop is a GUI app, installed from GitHub's .deb (dpkg package `github`).
>   openchamber is a GUI app too (.deb, bundles OpenCode); it only offers updates, the role's version wins.
>   Exception: pi is installed per user by pi's own installer, on the Node from
>   `dev-node` (requires `node` in `dev_node_config`), and updates itself (`pi update`).
>   mcp-inspector is a pinned per-user npm install in its own prefix (outside `~/.nvm`, like pi),
>   with `mcp-inspector` linked into `~/.local/bin`. playwright-mcp is installed the same way
>   (`playwright-mcp` command); it drives Google Chrome, so it also requires `google-chrome` in
>   `gui_apps_config`, and the role installs no browser and adds it to no agent config.
>   claude-code also gets a per-user `~/.bashrc.d` snippet (`CLAUDE_CODE_TMPDIR`, shell aliases)
> - **`tools/dev-generic`** — other dev tools: vagrant, vault, github-cli, databricks-cli
>   (via `dev_generic_config`)
>
> The candy-tools shared apt repo is used by both `cli-apps` (dibs, linux-candy,
> todo) and `dev-go` (go-deps-view); each role adds it idempotently.

### Role Conventions

Every role follows this layout:
```
roles/<category>/<role-name>/
  defaults/main.yaml   # All variables; always includes run_role_<name>: true
  tasks/main.yaml      # All tasks wrapped in block: with when: run_role_<name> guard
  handlers/main.yaml   # Handlers (if needed)
  templates/           # Jinja2 templates (.j2)
  meta/main.yaml       # Role metadata (if needed)
```

Some roles include an `About.md` file with detailed architecture decisions and technical context. Always check for this file when working on a role.

Key rules:
- Every role has a boolean `run_role_<name>: true` in defaults — this is how per-host opt-out works
- Tasks always use `block:` with `tags: [<rolename>]` and `when: run_role_<name>` — the tag is the role's directory name, kebab-case, with no `role_` prefix (`TAG=docker`, `TAG=gui-apps`); only the variable carries the `run_role_` prefix (snake_case). Every kebab-case tag is followed by its snake_case alias (`- gui-apps` then `- gui_apps`), so both spellings work. Group tags (`servarr`, `monitoring`, `tools-all`, `linux-desktop-all`) may be added next to it
- Use `ansible.builtin.*` fully-qualified module names
- Variables follow `<rolename>_<setting>` pattern (e.g. `wireguard_port`, `docmost_db_pass`)
- Sensitive defaults (passwords, keys) use empty string `""` — must be overridden in inventory
- User-configurable dicts: define `<role>_defaults` in defaults/, merge with inventory dict via `combine(recursive=True)`
- **Exception, the Kubernetes roles** (`roles/k8s/<layer>/<dir>`, not `k8s/k3s`): the tag is `k8s-<dir>` then
  `k8s_<dir>` (`TAG=k8s-immich`), the switch `run_role_k8s_<dir>: false` (opt-in), the variables `k8s_<dir>_*`. The
  prefix keeps them apart from the host roles of the same name (`authelia`, `immich`, `vhosts`, ...). Their own rules
  follow

### Kubernetes roles

The roles of `roles/k8s/core`, `foundation` and `services` deploy to the cluster that `k8s/k3s` runs on the host:
every role renders Kubernetes manifests (Jinja templates) and applies them through the cluster API, as root, with the
admin kubeconfig. The deploy model (what the cluster must provide, namespaces, single sign-on, HTTPS, the shared
PostgreSQL and MariaDB, limits) is in `roles/k8s/About.md`; each role has its own `About.md`. The settings every role
reads (`k8s_config`, `k8s_admin_access`) are in `vars/k8s.yaml`; the inventory overrides them only through `k8s:`.

Layout: `defaults/main.yaml`, `tasks/main.yaml`, `templates/` (one manifest per resource kind), `About.md`.

Key rules:
Key rules:
- **Every variable starts with `k8s_`**: the host roles read `run_role_<name>` / `<name>` from the same
  `host_vars`, so an unprefixed `run_role_docmost` here would also switch on the bare-OS `webservices/docmost`
- **Role boundaries** (checked by `make lint`, `scripts/role_boundaries.py`): a role reads only the names it defines
  itself (defaults, facts, registered results, task vars), the shared settings of `vars/k8s.yaml`
  (`k8s_config`, `k8s_admin_access`, ...), and what the helpers of `foundation/_helpers` it imports define (the
  helpers are checked too). Never another role's settings, and never a host role's (`k3s.*`, `linux_basic.*`,
  `run_role_k3s`). Exceptions are listed in the script with their reason (none today)
- **No data between roles.** A value that two roles, or a role and the helpers, both need is a cluster setting in
  `k8s_config` (`vars/k8s.yaml`, e.g. `k8s.postgres`, `k8s.sso`, `k8s.tls`), and the inventory overrides it
  there (`k8s:`). The playbook's entries have no `vars:`
- **Intent only:** an app role's settings, templates and tasks never name Traefik, Authelia, its Middleware or
  CloudNativePG. The role says what it needs (a route with `sso: true`, `tls: host`, a database, a volume); the
  helpers and `k8s_config` translate it for the platform. Those names live only in the helpers, `k8s_config` and the
  platform roles
- Every app role has `run_role_k8s_<name>: false` in defaults (opt-in per host)
- Tasks always use `block:` with `tags: [k8s-<name>, k8s_<name>]` (kebab-case, then the snake_case alias) and `when: run_role_k8s_<name> | bool`
- Use fully-qualified module names (`ansible.builtin.*`, `kubernetes.core.*`)
- Variables follow `k8s_<rolename>_<setting>`; the user dict `k8s_<rolename>` is merged into
  `k8s_<rolename>_defaults` with `combine(recursive=true)` into `k8s_<rolename>_config`
- Sensitive defaults (passwords, keys) use empty string `""` — must be overridden in the inventory secrets
- **An app role owns its namespace:** its settings `namespace` (default the role's name; servarr: one for all its
  apps), `state` (`present` or `absent`) and `pod_security` (`restricted`, or `baseline` only if the app can't run
  `restricted`; `privileged` only through the helper's opt-in `k8s_namespace_allow_privileged`, set by the role for a
  feature that needs it: transmission's VPN sidecar). It imports `k8s_namespace` first (`k8s_namespace_name`, `k8s_namespace_owner`: the role's name as a
  literal, `k8s_namespace_pod_security`), which creates the namespace and claims it (label `autobott-k8s/owner`: one
  role per namespace, a second one fails). On `state: absent` it imports `k8s_namespace` with `k8s_namespace_state: absent` first (its owner check
  fails before anything is deleted), then `k8s_postgres` or `k8s_mariadb` with `[]` (if it has a database): the namespace goes with
  everything in it, its routes and certificates too, and then its PersistentVolumes; the host directories stay. It imports neither
  `k8s_route` nor `k8s_volumes` then, and checks none of its other settings
- **One template per resource kind**, named after the kind: `configmap.yaml.j2`, `deployment.yaml.j2`,
  `service.yaml.j2`, `secret.yaml.j2`, and the usual short name for long kinds (`netpol.yaml.j2`, `pvc.yaml.j2`).
  Never mix kinds in one file; several resources of one kind go in its file as `---` documents. The deploy task
  lists the files in apply order (`k8s_<rolename>_manifests`): a ConfigMap, Secret or PVC before the workload that
  uses it
- Manifests: no `namespace:` (the task sets it; the PostgreSQL and MariaDB helpers' manifests set it, as they go to
  two namespaces); ClusterIP Services; a NetworkPolicy that only lets the ingress controller in; non-root pods with a
  read-only root filesystem and no ServiceAccount token
- **Routes through the route helper:** an app role has no Ingress template. Its addresses are routes in its own
  settings (`routes`, a list; servarr: `apps.<app>.route`; a foundation role with one address: `route`), each with
  `name`, `hosts`, and `paths`, `sso`, `sso_except_paths`, `https_only`, `tls`, `link`, `title`, `link_path` where
  needed (fields and defaults: the header of `roles/k8s/foundation/_helpers/k8s_route/tasks/main.yaml`). The role fills
  in its own defaults (its name, `sso`, `tls: host`) and imports `k8s_route` (`k8s_route_namespace`,
  `k8s_route_owner`: the role's name as a literal, `k8s_route_list`, and `k8s_route_tls_wildcard` for a wildcard
  certificate) after its Services and before its workload. The helper deletes the routes the role no longer renders.
  A host the app also needs in its own config (Zitadel's `route.host`, Authelia's `authelia_url`) is written once,
  in the role's settings. There is no cluster domain setting (see "Addresses" in `roles/k8s/About.md`)
- **TLS per app:** every route with a host gets a certificate by default (`tls: host`, from the cluster's
  ClusterIssuer `k8s.tls.issuer`, which `core/certmanager` makes). A role whose apps share one domain may offer a
  wildcard (servarr's `tls_wildcard`): one Certificate in the namespace for `*.<domain>`, named by the routes with
  `tls: wildcard`. See "HTTPS" in `roles/k8s/About.md`
- **Single sign-on:** an app with no login of its own (the *arrs), or one put behind the sign-on (transmission with
  `sso: true`, on top of its RPC login), labels its Service `autobott-k8s/sso: required`, and its routes default to
  `sso: true`. The route helper deletes the Ingresses
  of the namespace that reach such a Service outside the sign-on, and fails the run on a route to it without
  `sso: true`. So the role applies its NetworkPolicy and its Services (with the label) before `k8s_route`, and its
  workload after it (transmission with `sso: false` turns that around: see its About.md). See
  "Single sign-on" in `roles/k8s/About.md`
- **The front page finds the apps:** the route helper labels the Ingress of every route with `link: true` (the
  default) and a host; samplecontent lists them. `link: false` keeps a route off the page. Nothing to add to
  samplecontent
- Host directories (app data, media): pass them to the volumes helper (`k8s_volumes`, after `k8s_namespace`) as
  `k8s_volumes_list`, with `k8s_volumes_namespace` the role's namespace. It turns each into a local
  PersistentVolume reserved for one claim of that namespace; the role mounts that claim (`volumeName:
  <namespace>-<claim>`). Never `hostPath`. See the header of `roles/k8s/foundation/_helpers/k8s_volumes/tasks/main.yaml` and
  `roles/k8s/services/jellyfin`
- An app that keeps its data in PostgreSQL uses the shared one, never a server of its own: it imports `k8s_postgres`
  after its namespace (`k8s_postgres_namespace`, `k8s_postgres_names`, e.g. `[myapp]`), which makes the login and the
  database `<name>` (the name as given; by convention the namespace's own name, a namespace with more than one adds a
  suffix: `zitadel-stage`) and the Secret `<name>-postgres` in the app's namespace. The app labels its pods
  `autobott-k8s/postgres-client: "true"`, reads `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER` and
  `POSTGRES_PASSWORD` from that Secret, connects over TLS (`sslmode=require`: the server refuses it without), and
  fails before its workload when the Secret is missing. The app must support the shared server's
  PostgreSQL major version. Extensions its login may not create go in `k8s_postgres_extensions` (CloudNativePG creates
  them as the superuser); `vchord` also needs the cluster setting `k8s.postgres.vectorchord` (see
  `roles/k8s/services/immich`). See `roles/k8s/foundation/zitadel` and "Shared PostgreSQL" in `roles/k8s/About.md`
- An app that keeps its data in MariaDB (or MySQL) uses the shared MariaDB the same way: it imports `k8s_mariadb`
  (`k8s_mariadb_namespace`, `k8s_mariadb_names`), which makes the login, the database and its grant `<name>` (as
  given, the same convention) and the Secret `<name>-mariadb`. The app labels its pods
  `autobott-k8s/mariadb-client: "true"`, reads `MARIADB_HOST`, `MARIADB_PORT`, `MARIADB_DATABASE`, `MARIADB_USER`
  and `MARIADB_PASSWORD`, and connects over TLS without checking the server's certificate (the server and the login
  refuse it without), and fails before its workload when the Secret is missing. See `roles/k8s/foundation/mariadb` and
  "Shared MariaDB" in `roles/k8s/About.md`
- An app with data worth keeping offers a weekly backup through the backup helper (`k8s_backup`): a `backup` setting,
  off by default (`enabled`, `repositories`, `passphrase`, `ssh_key`, ...). The role imports `k8s_backup` with
  `tasks_from: volumes` before `k8s_volumes` (it checks the settings and gives `k8s_backup_volumes`, which the role
  adds to `k8s_volumes_list`), and `k8s_backup` itself after its workload (`k8s_backup_claims`,
  `k8s_backup_postgres_names` / `k8s_backup_mariadb_names`). A claim is backed up whole or only a sub-folder
  (`{claim, path}`), and a SQLite database is dumped, not copied (`k8s_backup_sqlite`: `{name, claim, path}`; a
  missing file fails the backup Job). Each repository needs its own SSH key. See "Backups" in
  `roles/k8s/About.md` and `roles/k8s/services/docmost`
- Apply manifests as root, one resource per loop item, with server-side apply (field manager `autobott-k8s`) — copy
  the deploy block of `roles/k8s/services/samplecontent`
- Never spell out the API login. Take it from `vars/k8s.yaml` as `module_defaults`: `group/kubernetes.core.k8s:
  "{{ k8s_admin_access }}"`
- Change nothing on the host: what it needs belongs in a host role (e.g. `k8s/k3s`). The one exception is the app data folders that the
  volumes helper (`k8s_volumes`) creates: an app's (`k8s_volumes_list`), and the shared PostgreSQL's and MariaDB's. Work
  that runs locally, such as generating a key, runs on the machine that runs Ansible (`delegate_to: localhost`, `become:
  false`)

### Inventory Structure

Per-host config lives in `inventory/host_vars/<hostname>/` with files grouped by category (base.yaml, webservices.yaml, etc.). Secrets are SOPS-encrypted `secrets.sops.yaml` files, decrypted at runtime by the `community.sops` vars plugin; the age private key lives at `<inventory-dir>/sops_key` (never commit a real key).

An inventory can also carry its own `playbook.yaml`, next to the inventory file or directory. When it exists, `make run`, `make run-verbose` and `make run-local` run it instead of `autobott.yaml` (override with `PLAYBOOK=<path>`). It imports `autobott.yaml` — via `$AUTOBOTT_DIR`, which the Makefile exports as the absolute path of this checkout, so the checkout directory can have any name — and adds plays for roles that live in the inventory's own `roles/` directory — private roles that stay out of this repo and follow the same role conventions. `autobott.yaml` never references them.

## Adding a New Role

1. Create `roles/<category>/<rolename>/defaults/main.yaml` and `tasks/main.yaml`
2. In defaults: define `run_role_<rolename>: true` and all variables
3. In tasks: wrap all tasks in `block:` guarded by `when: run_role_<rolename>` with `tags: [<rolename>]`
4. Add the role to the correct play in `autobott.yaml`
5. Test: `make vagrant-run TAG=<rolename>`
6. Lint: `make lint`

### A Kubernetes role

1. Copy `roles/k8s/services/samplecontent` to `roles/k8s/services/<rolename>/` (an app; a shared service goes to
   `roles/k8s/foundation/<rolename>/`), without its list of apps (`show_services`, `https_port`, and the two tasks that
   find and list the apps)
2. In defaults: `run_role_k8s_<rolename>: false`, `k8s_<rolename>: {}` and `k8s_<rolename>_defaults`, with
   `namespace: <rolename>`, `state: present`, `pod_security: restricted` and `routes` (a route named `<rolename>`;
   its `hosts` come from the inventory, not the catch-all of samplecontent)
3. In tasks: keep the shape — merge the config, check it (only on `present`), then as root (`k8s_admin_access`):
   `k8s_namespace` (`k8s_namespace_name: "{{ k8s_<rolename>_config.namespace }}"`, `k8s_namespace_owner: <rolename>`,
   `k8s_namespace_pod_security`), then, if it has host directories, `k8s_volumes` (see the comment in samplecontent's
   tasks, or `roles/k8s/services/jellyfin`), then, if it keeps its data in PostgreSQL or MariaDB, `k8s_postgres` or
   `k8s_mariadb` (step 5), then the manifests into `k8s_<rolename>_config.namespace`, then `k8s_route`
   (`k8s_route_owner: <rolename>`), then the workload. A `Remove` block for `state: absent`: `k8s_namespace` with
   `k8s_namespace_state: absent`, then `k8s_postgres` or `k8s_mariadb` with `[]` if it has a database. Tag `k8s-<rolename>`
4. Write the manifests in `templates/`, one file per resource kind (`deployment.yaml.j2`, `netpol.yaml.j2`, ...),
   and list them in apply order in `k8s_<rolename>_manifests` of the deploy task: the NetworkPolicy first, the
   Services before `k8s_route`, the workload after it
5. If the app keeps its data in PostgreSQL, copy from `roles/k8s/foundation/zitadel` the `k8s_postgres` import, the
   reading of the Secret `<name>-postgres` (environment variables, the label `autobott-k8s/postgres-client`) and the
   check that fails while that Secret is missing. With MariaDB: the same with `k8s_mariadb`, the Secret
   `<name>-mariadb` and the label `autobott-k8s/mariadb-client`
6. If the app has no login of its own: the label `autobott-k8s/sso: required` on its Service, and `sso: true` as its
   routes' default. `pod_security: baseline` only if the app can't run `restricted`
7. Add the role to the "Kubernetes apps" play of `autobott.yaml`, with the other services and before `k8s/services/samplecontent`, without `vars:`.
   The front page lists its routes by itself (`link: false` keeps one off)
8. Enable it, with its routes' hosts, in `inventory/host_vars/ansible-autobott2-linux-debian-13-k3s/k8s.yaml` and
   test: `make vagrant-run VER=13-k3s TAG=k8s-<rolename>,k8s-samplecontent`
9. Lint: `make lint`

## Key Files

| File | Purpose |
|------|---------|
| `autobott.yaml` | Main playbook — add new roles here |
| `roles/base/enroll/defaults/main.yaml` | Contains `autobott_version` — bump before release |
| `Makefile` | All commands — read before running anything |
| `inventory/vagrant.yaml` | Vagrant test inventory |
| `.sops.yaml` | SOPS creation rules — which age keys encrypt which files; edit secrets via `make edit-secrets` |
| `vars/k8s.yaml` | Cluster settings of the Kubernetes roles (`k8s_config`: ingress, storage node, and the values two roles share: `cnpg`, `postgres`, `mariadb_operator`, `mariadb`, `sso`, `tls`) and the admin login (`k8s_admin_access`); loaded by the "Kubernetes apps" play |
| `roles/k8s/About.md` | The deploy model of the Kubernetes roles |
| `roles/k8s/foundation/_helpers/*` | The helpers every Kubernetes role imports: `k8s_namespace`, `k8s_volumes`, `k8s_postgres`, `k8s_mariadb`, `k8s_route`, `k8s_backup`; each lists its inputs in the header of its `tasks/main.yaml` |
| `roles/k8s/services/samplecontent` | The cluster's front page — the template for new Kubernetes app roles |
| `scripts/role_boundaries.py` | Run by `make lint`: fails when a Kubernetes role reads another role's or a host role's settings |
| `CLAUDE.md` | Symlink to `AGENTS.md` — Claude Code reads the same guide |
| `../docs/content/docs/` | Full documentation sources (see [Documentation](#documentation)) |
