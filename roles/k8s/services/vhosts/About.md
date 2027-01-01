# Vhosts Role — Architecture & Decisions

## Overview

Shared hosting: each entry of `k8s_vhosts.tenants` is one tenant, with one namespace (`vhost-<tenant>`), one site
(nginx and PHP-FPM in one pod, `serversideup/php`), one host folder, at most one database on the shared MariaDB and one
on the shared PostgreSQL (both named after the namespace), and its routes. The tenants are other people's sites: the
role sets each one up (domains, routes, limits, database), the tenant's owner then uploads the code and runs the site.

## Decisions

- **One role, many namespaces:** every tenant namespace is claimed for `vhosts` (label `autobott-k8s/owner=vhosts`).
  `tasks/main.yaml` merges the settings, fills in each tenant from the role-wide defaults (`image`, `resources`,
  `quota`, `php`), checks them, and runs `tasks/tenant.yaml` once per tenant (`include_tasks` in a loop, `loop_var:
  k8s_vhosts_tenant`). The helpers are imported inside `tenant.yaml`, so each run imports them with that tenant's
  values; one import of `k8s_route` per tenant namespace, as the helper wants.
- **The namespace is everything:** the prefix `vhost-` (fixed in the role, not a setting) and the tenant's name make the namespace, and
  the namespace names the database, the login and the Secret `<namespace>-mariadb` / `<namespace>-postgres` (the
  database helpers take the name as is): the tenant `wp` gets `vhost-wp` for all of them. The prefix keeps tenants
  apart from the other roles' namespaces and databases. So a namespace is a DNS label, never one of the database
  servers' own logins (`postgres`, `app`, `streaming_replica`, `root`, `mysql`, `mariadb`, `mariadb.sys`), and never
  another role's namespace (the namespace helper refuses it before anything changes) or another namespace's database
  (the database helpers refuse it). The host folder (`<data_dir>/<tenant>`), the default route name and the SFTP login
  stay the tenant's name.
- **uid:** required, an integer of at least 10000 (no host account, no other app: the shared MariaDB runs as 999),
  unique among the present tenants. The pod runs as `uid:uid`, and root keeps the host folder `<data_dir>/<tenant>`
  owned by it, mode `0750`. No `fsGroup`: the kubelet would chown and chmod the tenant's files on every start.
- **Read-only root filesystem:** the image runs with `DISABLE_DEFAULT_CONFIG=true` (its entrypoint would write its
  config into `/etc`), `S6_READ_ONLY_ROOT=1`, and `S6_YES_I_WANT_A_WORLD_WRITABLE_RUN_BECAUSE_KUBERNETES=1` (`/run` is
  an `emptyDir`, root's and world-writable; only the tenant's uid runs in the pod). `emptyDir`s: `/tmp` (sessions,
  uploads), `/run` (s6, nginx's pid), `/var/cache/nginx`, `/var/log/nginx` (only nginx's start-up message). Checked
  on the VM, 2026-12-30.
- **nginx config is ours:** with the image's config off, the ConfigMap `nginx` is the whole of it: `nginx.conf` (gzip,
  `client_max_body_size` = `php.post_max_size`, logs to stdout/stderr) and the server block `default.conf` per `type`:
  `php` (`try_files $uri $uri/ /index.php?$args`, FastCGI to the pod's PHP-FPM, `fastcgi_read_timeout 300s`),
  `static` (files only), `spa` (`try_files $uri /index.html`); these two refuse `.php`, `.phtml` and `.phar` files
  (403), which they would otherwise serve as their source. All three deny dotfiles (except `/.well-known`) and
  backups, dumps, logs and config files (`.sql`, `.bak`, `.ini`, ...), and answer `/healthcheck` with PHP-FPM's ping,
  which the image's start-up check waits for. Document root: `/var/www/html[/<document_root>]`; root creates the
  `document_root` folder. A checksum of the ConfigMap rolls the pod when it changes (the files are `subPath` mounts).
- **HTTPS behind the ingress controller:** PHP gets `HTTPS=on` when the controller says the browser came over HTTPS
  (`X-Forwarded-Proto`; only the controller reaches the pod), so WordPress builds `https://` URLs.
- **PHP settings** are the image's environment variables: `PHP_MEMORY_LIMIT`, `PHP_UPLOAD_MAX_FILE_SIZE`,
  `PHP_POST_MAX_SIZE`, `PHP_FPM_PM_CONTROL` (`ondemand` by default: no worker while idle), `PHP_FPM_PM_MAX_CHILDREN`,
  OPcache on with timestamps checked every 2 seconds (files change over SFTP and through the apps' updaters),
  `PHP_DATE_TIMEZONE` and `TZ` from `k8s.timezone`.
- **Databases:** `mariadb: true` / `postgres: true` import the helpers with `[<tenant>]`; `false` imports them with `[]`
  (a database dropped later loses its objects, the data stays). The pod reads the Secrets with `envFrom`
  (`MARIADB_*`, `POSTGRES_*`) and carries the client labels. The app's own config (`wp-config.php`) is the tenant's:
  both servers require TLS (WordPress: `define('MYSQL_CLIENT_FLAGS', MYSQLI_CLIENT_SSL |
  MYSQLI_CLIENT_SSL_DONT_VERIFY_SERVER_CERT);`).
- **Routes** are the route helper's, with its `redirect` and `basic_auth`. The role fills in `name` (the tenant's),
  `paths: [{path: /}]` to the Service `web` (none on a redirect) and `tls: host`. `link` keeps the helper's default
  `true`, so the front page lists the sites; `link: false` keeps one off. No single sign-on, so no
  `autobott-k8s/sso` label.
- **Limits:** one replica, `Recreate` (files and sessions on one local volume), `resources` per tenant, and a
  ResourceQuota `tenant` from `quota`. The role fails when the quota limits a resource the site doesn't set (the API
  would refuse the pod).
- **SFTP** (`sftp.enabled`, opt-in): one OpenSSH `sshd` pod per tenant (never one process holding every tenant's
  files), SFTP only, on the tenant's folder (`/data`, the login's home). Details below.
- **NetworkPolicies** (`templates/netpol.yaml.j2`): `default-deny` holds every pod of the namespace, `web` lets the
  ingress controller reach port 8080 and the site out to DNS, its databases, the internet and the public entry (see
  "Network"), `sftp` lets anyone reach the SFTP server's port 2222 and gives it no egress at all, DNS included
  (`sftp` is always applied; without an SFTP pod it selects nothing). Unlike the other roles, which leave egress open:
  the tenants run code nobody here reviewed.
- **Removal:** `state: absent` on a tenant deletes its namespace (site, routes, certificates, PV), then its database
  objects; role-level `state: absent` does that for every listed tenant. The host folder and the databases' data stay:
  wiping them is manual. A tenant dropped from the inventory without `state: absent` is left alone, and the role warns
  about every `vhosts` namespace that no tenant names.

## Network

The tenants are known people, but their sites run uploaded code (plugins, themes) that may have holes. So a hacked
site reaches the internet, as the site itself needs to, and nothing on the local network or in the cluster.

Egress of the site's pod (the NetworkPolicy `web`):

| To | Ports | Why |
|----|-------|-----|
| the cluster DNS (pods `k8s-app: kube-dns` in `kube-system`) | 53 UDP/TCP | names |
| the shared MariaDB's namespace (`k8s.mariadb.namespace`), with `mariadb: true` | 3306 | its database |
| the shared PostgreSQL's namespace (`k8s.postgres.namespace`), with `postgres: true` | 5432 | its database |
| `0.0.0.0/0` except 10/8, 172.16/12, 192.168/16 (the LAN, and k3s' pod and Service ranges), 169.254/16 (link-local, cloud metadata), 100.64/10 (CGNAT: Tailscale) and every node's address `/32` | all | updates, plugin downloads, remote APIs, the tenant's SMTP server |
| the ingress controller's pods (`k8s.ingress.namespace`, `k8s.ingress.pod_labels`) | the container ports behind 80 and 443 | self-calls (below) |

- **Self-calls through the public side** (decided by Andrés): a site may call its own domain (WordPress wp-cron, its
  loopback check, Site Health), but as any internet client does, through the public entry on 80/443, never a pod or a
  Service directly. Like anyone on the internet, it can also call the other tenants' public sites that way.
- **What the policy sees** (tested on the VM, k3s with Flannel and its built-in NetworkPolicy controller, kube-router;
  not Calico, which autobott's k3s role dropped): a connection from a pod to a node's address on 443 is rewritten by
  kube-proxy in `PREROUTING` (the LoadBalancer IP rule of the ingress controller's Service, which comes before
  ServiceLB's `hostPort` rule) to the controller's pod, `10.42.0.8:8443`. kube-router checks egress afterwards, in
  `FORWARD`, so it sees the pod and its container port, never the node's address. With a rule for the nodes'
  addresses on 80/443 alone, the self-call was refused; with the rule for the controller's pods alone, it went
  through. So the policy has only the latter: a rule for the nodes on 80/443 would never match here.
- **The controller's ports are read from the API** (`tasks/main.yaml`, once per run): the target ports of the ports
  80 and 443 of the Services in `k8s.ingress.namespace` that select the controller's pods (on k3s: `web` and
  `websecure`, named ports, 8000 and 8443). Not the controller's other ports (its dashboard on 8080, its metrics).
  The run fails when it finds none, rather than render an empty port list (which would mean every port).
- **The nodes' addresses** come from the Node objects (`InternalIP`, `ExternalIP`, IPv4 only: the pods have no
  IPv6). They are in the block list so that a node's public address doesn't count as the internet: a site never
  reaches the node's SSH, the API (6443), the kubelet or the SFTP ports. A new node needs a rerun of the role.
- **Blocked means refused:** kube-router rejects (`icmp-port-unreachable`), so a blocked connection fails at once
  with "Connection refused" rather than timing out.
- **The SFTP pod** has no egress at all, not even DNS: sshd only answers.

## SFTP

A tenant with `sftp.enabled` gets the Secret `sftp`, the Deployment `sftp` and the `LoadBalancer` Service `sftp` on
`sftp.port`; without it the role deletes the three (a new host key comes with the next one). Checked on the VM,
2026-12-30.

- **Image:** `linuxserver/openssh-server` (Alpine, OpenSSH 10.3p1), pinned by digest (`sftp_image`). Only its sshd
  binary runs: `command: /usr/sbin/sshd.pam -D -e -f /etc/ssh/sshd_config`; the image's init and scripts (which want
  root) never do.
- **Non-root:** sshd runs as the tenant's uid (`runAsUser`/`runAsGroup`, as the site: uploaded files belong to both),
  `restricted`, read-only root filesystem, no ServiceAccount token. A non-root sshd can't chroot or switch users: it
  logs in only the user whose uid it runs as, the tenant (login: the tenant's name). The container is the jail: it
  mounts only the tenant's folder, and `ForceCommand internal-sftp -d /data` with `PermitTTY no`, `DisableForwarding
  yes`, `PermitTunnel no` leaves no shell, no tunnel and no port forward. The login can still read the container's
  own files (`ls /`, its `/etc/shadow` hash, the host key): hence one host key per tenant, and nothing of another
  tenant in the pod.
- **The Secret `sftp`** (`templates/secret.yaml.j2`) holds the pod's files, each a `subPath` mount: `sshd_config`,
  the host key `ssh_host_ed25519_key`, `passwd`, `group`, `shadow` and `authorized_keys` (`AuthorizedKeysFile
  /etc/ssh/authorized_keys/%u`). `UsePAM no`: sshd reads the password hash from `/etc/shadow` (SHA-512 crypt, a salt
  derived from the tenant's name and uid, so the Secret renders the same on every run). Without a password the hash
  is `*` and `PasswordAuthentication no` (not `!`, which locks the keys out too). A checksum of the Secret rolls the
  pod when it changes.
- **No `fsGroup`** (it would chown the tenant's files on every start): the Secret's files are root's with
  `defaultMode` 0444. sshd refuses a group- or world-readable host key only when its own uid owns the file, so a
  root-owned 0444 key is accepted. Readable by all in the pod means readable by the tenant only: nothing else runs in it.
- **Host key:** made once per tenant with `ssh-keygen` (ed25519) on the machine that runs Ansible, and read back from
  the Secret on later runs, so clients never see it change.
- **Service:** `type: LoadBalancer` on `sftp.port`, `externalTrafficPolicy: Local`, so sshd sees the client's own
  address and its penalties for failed logins (`PerSourcePenalties`) hit that client only. ServiceLB (k3s) publishes
  the port on the node, unfiltered by the host firewall; **the port must also be listed in autobott's
  `k3s.servicelb_ports`**, so that the k3s role refuses a host program on it. A managed cluster gives it a cloud
  address. No readiness probe: OpenSSH penalizes connections that never log in, the kubelet's TCP probe included.
- **Limits:** `sftp_resources` (requests 10m / 16Mi, limit 64Mi), overridable per tenant (`sftp.resources`); the
  quota check covers them.

Connect: `sftp -P <port> <tenant>@<node>`, with the password or a key of `sftp.keys`.

## Image

The default image is `serversideup/php:8.4-fpm-nginx`, pinned by digest. Its PHP has no `mysqli`, `gd`, `intl` or
`exif`: **WordPress does not run on it** (`Undefined constant "MYSQLI_CLIENT_SSL"`, and WordPress needs `mysqli`).
A derived image adds them:

```Dockerfile
FROM docker.io/serversideup/php:8.4-fpm-nginx@sha256:e2c7ddc8c085f2175c63a1293fbad009cfee04f32cbe81791587f5581a425b4a
USER root
RUN install-php-extensions mysqli gd intl exif
USER www-data
```

A tenant pins its own image with `image` (e.g. to move one site to a new PHP version first).

## Adding a tenant

1. Pick a name (the namespace and database name) and a free uid of at least 10000.
2. Add it with its routes:
   ```yaml
   k8s_vhosts:
     tenants:
       acme:
         uid: 10001
         mariadb: true
         routes:
           - hosts: [acme.com, www.acme.com]
           - name: old
             hosts: [old-acme.com]
             redirect: {to: "https://acme.com/"}
   ```
3. Deploy (`make run ... TAG=k8s-vhosts`). The site's files go to `<data_dir>/acme`, owned by uid 10001.

## Known gaps

- **Mail:** the pod has no `sendmail`, so PHP's `mail()` doesn't work. The site sends through an SMTP server of the
  tenant's (e.g. a WordPress SMTP plugin), which the egress rules allow (any port on the internet).
- **Disk:** no quota on the host folder: a tenant can fill the disk. The fix would come from the host (ZFS quota or
  similar).
- **Backups** of the tenants' files and databases: a separate project.
- **No single sign-on** in front of the sites: basic auth only (the route helper's `basic_auth`).
- **No database tool** (phpMyAdmin or similar).
- **The PHP image:** the default has no `mysqli` (see "Image"); our own image comes later.
- **Outbound abuse:** a hacked site can still send spam or attack hosts on the internet; nothing limits its outbound
  traffic. It can also reach the other tenants' public sites, as anyone can.
- **Node addresses the API doesn't list** (a second public address on a node, not in the Node object) are not in the
  block list: a site could reach the node's services on it. The private ranges are blocked whatever the Node says.
- **The database namespaces** are let in whole on 3306 / 5432: only the database pods listen there.

## Configuration Reference

| Setting (`k8s_vhosts.*`) | Default | Purpose |
|--------------------------|---------|---------|
| `state` | `present` | `absent` removes every listed tenant |
| `data_dir` | `/var/lib/autobott-k8s/vhosts` | the host folders, `<data_dir>/<tenant>` |
| `image` | `serversideup/php:8.4-fpm-nginx@sha256:…` | the web image, unless a tenant pins its own |
| `sftp_image` | `linuxserver/openssh-server:10.3_p1-r2-ls249@sha256:…` | the SFTP image |
| `resources` | requests 10m / 64Mi, limit 256Mi | the web container's, per tenant overridable |
| `sftp_resources` | requests 10m / 16Mi, limit 64Mi | the SFTP container's, per tenant overridable (`sftp.resources`) |
| `quota` | pods 4, requests 1 CPU / 512Mi, limits 1Gi | the namespace's ResourceQuota, per tenant overridable |
| `php` | `memory_limit: 256M`, `upload_max_filesize: 64M`, `post_max_size: 64M`, `pm: ondemand`, `pm_max_children: 5` | per tenant overridable |
| `tenants` | `{}` | the tenants, by name |

| Tenant field (`tenants.<name>.*`) | Default | Purpose |
|-----------------------------------|---------|---------|
| `state` | `present` | `absent` deletes the namespace and the database objects |
| `uid` | required | user and group of the site, owner of its host folder (>= 10000, unique) |
| `image` | the role's | pin another web image |
| `type` | `php` | `php`, `static` or `spa` |
| `document_root` | `""` | the served folder, relative to the host folder |
| `mariadb` / `postgres` | `false` | a database `<name>` on the shared server |
| `routes` | required, at least one | the route helper's routes, each with `hosts` |
| `sftp` | `{enabled: false, port, password, keys: [], resources}` | SFTP upload (see "SFTP"): login the tenant's name, with the password, a key, or both (at least one); port unique, 1024-65535, also in `k3s.servicelb_ports` |
| `resources`, `quota`, `php` | the role's | overrides |
