<!-- todo:guide — managed by todo; this block is rewritten on save. Docs: https://github.com/candy-tools/todo
This file is a todo list managed by "todo", a terminal TODO app:
https://github.com/candy-tools/todo

todo watches this file and reloads it automatically when it changes on disk, so
you — human or agent — can edit it directly in any editor. Keep to this format
so todo can parse what you write:

  # Heading           Headings ("#" to "######") are categories; they nest by
                      heading level.
  - [ ] Open task     A "- [ ]" line is an open task; "- [x]" marks it done.
  - [/] In progress   "- [/]" flags a task in progress, "- [>]" defers it.
  - [x] Done task     Tasks must live under a category heading.
    - [ ] Subtask     Indent by two spaces to nest a subtask under a task.
    Description text  An indented, non-checkbox line is the task's description.

Notes for editors:
- Text above the first heading (this block included) is preserved on save.
- todo rewrites the file into the canonical form above on every change, so any
  other free-form markdown placed between items is not kept.

Prefer the CLI over editing by hand: it writes this file in the exact format
above. `todo add`, `todo done|progress|defer|reopen`, `todo edit`, `todo rm`
and `todo list --json` cover the common actions — run `todo --help`.
-->

# TODO

## ansible-core 2.21 upgrade follow-ups

- [ ] Finish end-to-end Vagrant validation on a **fresh** VM for Debian 13
  (`make vagrant-destroy` + `make vagrant-up`, then `make vagrant-run`). The
  last run reached `ok=788` before the next fix — not yet a clean full pass.
- [ ] Clear remaining ansible-core 2.19 templating fallout as it surfaces:
  - Native types: a whole-value `{{ x | int }}` now stays an `int`; use `| string`
    for strict modules (e.g. `community.general.xml`).
  - Strict undefined: undefined vars in `{% if %}`/conditionals now error
    (dead `run_role_node` guard already removed — watch for more leftovers).
- [ ] (Optional) If releasing this upgrade, bump `autobott_version` in
  `roles/base/enroll/defaults/main.yaml` before opening the PR.

## Borgmatic repo-init: key export/fetch logic bug

- [ ] Drop the redundant `with_subelements` on the **Export Borg keys (2.x)** and
      **Fetch exported Borg keys** tasks. `init_repo.yaml` already runs once per
      *(profile, destination)* pair — the outer include loops `borgmatic_backups`
      (`item` = profile) and the inner include loops `item.destination`
      (`loop_var: destination`) — so those tasks should use `item.name` (profile) +
      `destination` directly instead of re-iterating all profiles × destinations.
      Current problems:
  - redundant O(N²) exports/fetches;
  - **mismatch** — the key file is named after `backup_item.0.name` (the subelements
    profile) while the repo path/label come from the *outer* `destination`;
  - the **Borg 1.x** export task (no loop) uses `item.0.name`, where `item` is the
    profile dict → `item.0` is undefined; latently broken, skipped on borg 2.x.
- [ ] Deferred because it changes real backup key-export behavior and the current
  vagrant inventory can't exercise it (both sample destinations skip — one has no
  `encryption`, the other `encryption: none`). Add an encrypted ssh destination to
  the test inventory first, then fix + verify.

## linux-kde: KDE menu actions (`add_kde_menu_actions`) are still Plasma 5-only

- [ ] Decide: port it to Plasma 6, or remove the feature.
- [ ] If porting:
  - apt: install `qdbus-qt6` instead of `qdbus` — `qdbus` doesn't exist in trixie,
    so enabling the toggle currently fails at the apt step;
  - `files/menu_actions/kim_*`: call `qdbus6` instead of `qdbus` (the kdialog
    progress-bar D-Bus calls);
  - install `kim_convertandrotate.desktop` to `/usr/share/kio/servicemenus/` rather
    than the legacy `/usr/share/kservices5/ServiceMenus/` (KF6 still reads it, but
    it's deprecated), with `MimeType=image/*;` instead of `image/*` in `ServiceTypes`;
  - verify on the vagrant box — enable `linux_kde.add_kde_menu_actions` in its
    inventory first (it's off there).
- [ ] If removing: drop the menu-action block in `tasks/main.yaml`,
  `files/menu_actions/`, the `add_kde_menu_actions` default, and the "Image
  context-menu actions" section of the docs page.

## desktop

- [ ] ssh agents needs to work better
- [ ] ark takes ages to open

# k3s

## Merge blockers and important (rated 7+, deep review 2026-10-24)

## Follow-ups (rated 3-6)

- [x] mutually exlusive hosts: desktop, server and k8s (k8s_clusters group + preconditions checks: k8s excludes server and desktop; server + desktop stays allowed)
- [x] [6] Calico: dropped, back to the k3s default (Flannel + built-in NetworkPolicy controller)
  - [ ] Verify on a fresh VM (destroy + reprovision `13-k3s`): node Ready, CoreDNS/Traefik reach the API
        through the new `k3s pods to host` UFW rule, the apps' NetworkPolicies still isolate namespaces.
  - [ ] Existing Calico clusters (the VM, neptuno) need a rebuild: the role now fails on them.
- [ ] [5] A namespace admin can publish host ports past UFW
  ClusterRole `admin` lets autobott-k8s's `autobott` account create NodePort / LoadBalancer Services (checked: `create services` is allowed in a bound namespace) and Services with `spec.externalIPs` set to the node IP (the CVE-2020-8554 pattern). ServiceLB and kube-proxy publish them with iptables before UFW, so an app role can open any port to the internet, outside `servicelb_ports` and the firewall. Traefik's LoadBalancer also allocates NodePorts (30846 / 32389 on the VM), open today.
  - Here: `kube-apiserver-arg: [enable-admission-plugins=DenyServiceExternalIPs]` in `config.yaml.j2`. The ResourceQuota per app namespace (`services.loadbalancers: "0"`, `services.nodeports: "0"`; `admin` cannot edit quotas) is autobott-k8s's part, tracked in its TODO.md. Alternative: a ValidatingAdmissionPolicy denying those Service types outside `kube-system`.
  - `service.spec.allocateLoadBalancerNodePorts: false` for Traefik through the HelmChartConfig; document.
- [ ] [5] No readiness gate after the Traefik manifest
      The role only waits for the API (`kubectl get nodes`); Traefik is applied in the background by
      the manifests dir. On a fresh host, roles that deploy next (autobott-k8s apps with `wait: true`)
      can hit a NotReady node or a missing IngressClass while images pull.
  - `kubectl wait --for=condition=Ready node --all`, and `rollout status deploy/traefik -n kube-system`
    before handing over.
  - Write the Traefik HelmChartConfig into the manifests dir before the first start: today Traefik
    installs twice on a fresh host (defaults first, then again when `traefik-config.yaml` appears).
- [ ] [4] Docs: no role page for k3s; drop-in and vagrant docs uncommitted in `../docs`
  `../docs/content/docs/roles/` has no k3s page; the `firewall.md` (drop-ins) and `vagrant.md`
  edits sit uncommitted on the docs repo's `main`. Add the page in a new `k8s/` section, like the
  role (what it installs, the UFW side effect, 80/443 exclusivity with Caddy, break-glass access,
  host_vars example, `VER=13-k3s`) and commit the docs.
- [ ] [4] Implicit firewall enablement
  `run_role_k3s: true` overrides `run_role_firewall` through the import vars, so UFW with outbound
  reject lands on hosts that opted out (it already bit nullmailer 587/tcp and NTP 123/udp). Either
  assert `run_role_firewall` with a clear message, or make the side effect prominent in the role
  page and the inventory sample.
- [ ] [3] `kubectl` is managed by both k3s and tools/dev-k8s
  k3s symlinks `/usr/local/bin/kubectl`, dev-k8s downloads to the same path; only a comment in the
  k3s host_vars prevents the two roles from flapping. Skip kubectl in dev-k8s when `run_role_k3s`
  is true, or assert.

# k8s backups

## Next roles

- [x] Back up servarr (SQLite dumps), authelia and jellyfin (config) with the `k8s_backup` helper
- [ ] Back up the next roles with the `k8s_backup` helper: immich, zitadel, romm, dashi, aether, minecraft
- [ ] Back up etnafinance: waiting for its real k8s role (today a placeholder: nginx serves a static page, with no
  image, volume or database). Its backup will cover its data folder, with its own dumps kept, plus a dump of its
  SQLite database
- [ ] Back up the shared PostgreSQL and MariaDB servers themselves (CNPG Barman plugin / mariadb-operator Backup)

## Untested on a cluster

- [ ] The backups (`k8s_backup`, in vhosts and docmost) were built but never run on a cluster: the k3s VM test was
  blocked by another session's change to the VM. Check:
  - the first run in `--check` mode
  - the exact dump paths in the archives
  - `borgmatic --verbosity 1 --stats` with no action
  - the missing-Secret check
  - the pod reaching the VM's SSH server
  - the quota check with `backup.resources: {limits: null}`
  - turning a backup off, and dropping one repository
  - the VM's `k8s.yaml` has the test block; fill the `known_hosts` placeholders first (`ssh-keyscan -t ed25519 10.0.2.15`)
- [ ] The SQLite dumps and sub-folder claims (`k8s_backup_sqlite`, `{claim, path}`) were never run on a cluster either.
  Check:
  - an archive with only the databases (no claims): the DB-only archive
  - the first run of each of servarr, authelia and jellyfin, and the dump paths in their archives
  - a restore of one dump (`sqlite3 <new file> < <dump>`)
- [ ] A database path that moves with an app's version (jellyfin's `data/jellyfin.db` for 12.2, the *arr `db_file`
  names) fails the backup Job after an upgrade. Check it on each version bump.
- [ ] A volume of the role named `backup-cache` or `backup-repo-*` would clash with the helper's claims. No check
  exists yet.

## Other findings

- [ ] The host role `roles/base-services/borg` writes `borg serve --permissions` when `permissions` is set. Borg 1.4
  has no such option, so every SSH connection of that key fails. Drop it for borg 1, or write it only for borg 2.
- [ ] On a fresh k3s VM, time sync is not running after boot (`systemd-timesyncd` enabled but dead), so Authelia
  crash-loops ("system clock is not synchronized accurately enough") until the clock syncs.
