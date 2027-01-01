# Transmission Role — Architecture & Decisions

## Overview

Deploys transmission in its own namespace (`k8s_transmission.namespace`, default `transmission`), with the
flood-for-transmission web UI and the daily cleanup of old torrents of autobott's bare-OS `roles/k8s/services/transmission`. The download directory is shared with the *arrs
(servarr role) and Samba through Unix permissions: root reserves it, and the config directory, for the namespace as
local PersistentVolumes (the volumes helper, `roles/k8s/foundation/_helpers/k8s_volumes`).

## Decisions

- **Settings rendered from the environment:** the home-operations image (`ghcr.io/home-operations/transmission`)
  renders `/config/settings.json` from `TRANSMISSION__<KEY>` variables at every start, with a default for every key it
  knows. So a setting changed in the web UI is reset at the next restart: set it in `settings` instead (e.g.
  `{"speed-limit-up": 100, "speed-limit-up-enabled": true}`). Limits of the image's template
  (`/defaults/settings.json.j2`): keys it doesn't list are ignored, numbers are whole numbers, and booleans are read
  as "non-empty string": the role passes `false` as an empty string. The role sets the download dir, the incomplete
  dir (off, Debian's default, as in autobott), the umask, the peer port and the RPC login; `settings` overrides them.
- **umask:** transmission's own `umask` setting (`umask`, an octal string, passed as the decimal number transmission
  reads), not a wrapper: downloads stay group-writable for the *arrs, which run as another user of the same group.
- **flood web UI:** an init container downloads the pinned flood-for-transmission release into
  `/config/web/flood-<version>` (once per version, checked against `web_ui.sha256`) and deletes older versions;
  `TRANSMISSION_WEB_HOME` points at it. `web_ui.flood: false` keeps the image's stock web UI.
- **Cleanup CronJob:** autobott's `transmission-cleanup.sh` ran from `cron.daily`. Here a CronJob runs the same script
  (`autoclean_schedule`, daily at 04:00 by default) against the RPC Service: one config file per `autoclean` target,
  in a Secret, as in autobott. The job mounts the download directory read-only, to check that a torrent is under its
  target; transmission deletes the files. The CronJob is suspended while `autoclean` is empty.
- **Download clients by label:** the pods labelled `autobott-k8s/transmission-client: "true"`, in any namespace,
  may reach the RPC port, and they log in with the RPC login. The role names no client: a client role labels its own
  pods (the servarr role labels the *arrs, and adds transmission to them as their download client,
  `transmission.transmission:9091`, URL base `/transmission/`). The ingress controller reaches the web UI, the
  cleanup job the RPC port; nothing else gets in.
- **Peer port:** without `expose_peer_port`, transmission only makes outgoing peer connections. With it, the
  `transmission-peers` Service turns into a LoadBalancer that k3s's ServiceLB publishes on the host's address (TCP and
  UDP), and a NetworkPolicy lets peers in from anywhere. Add the port to autobott's `k3s.servicelb_ports`, so the k3s
  role checks no host program uses it, and open it in the host firewall.
- **VPN (`vpn.enabled`, default `false`):** Gluetun (`qmcgaw/gluetun`) as a native sidecar in transmission's pod.
  - **Settings:** `vpn.env` is Gluetun's environment (provider, keys, servers; see the Gluetun wiki), kept whole in the
    Secret `transmission-vpn`: put it in the inventory secrets. `VPN_SERVICE_PROVIDER` is required. The role adds
    `FIREWALL_INPUT_PORTS=9091`; `vpn.env` overrides it.
  - **Order:** Gluetun is the first init container, with `restartPolicy: Always`. Its startup probe
    (`/gluetun-entrypoint healthcheck`) holds the flood download and transmission until the tunnel is up.
  - **Kill switch:** Gluetun's firewall lets the pod's traffic out only through the tunnel. While the tunnel is down,
    transmission has no network; it never falls back to the host's address. It lets in only the RPC port
    (`FIREWALL_INPUT_PORTS`): the ingress controller, the *arrs, the cleanup job and the kubelet's probe reach it.
    Replies to them go out on the pod's own subnet, which on this single-node cluster holds every pod. On a cluster
    with more nodes, add the pod CIDR to `FIREWALL_OUTBOUND_SUBNETS`.
  - **DNS:** the pod resolves at Gluetun's DNS server (`dnsPolicy: None`, nameserver `127.0.0.1`), through the
    tunnel. The cluster DNS would leak the queries outside the VPN, and the kill switch blocks it anyway; transmission
    needs no cluster name.
  - **Pod Security `privileged`:** Gluetun runs as root and adds `NET_ADMIN`, which no other level admits. With the VPN
    on, the role sets the namespace to `privileged`, whatever `pod_security` says, through the namespace helper's opt-in
    (`k8s_namespace_allow_privileged`). With it off again, the level goes back to `pod_security` before the new pod
    replaces the old one. Only the transmission role deploys into the namespace (owner label). Gluetun creates
    `/dev/net/tun` itself when it needs one (OpenVPN; WireGuard uses the kernel module), so the pod mounts no host
    device.
  - **Peer port:** `expose_peer_port` must be `false` with the VPN: peers can only come in through the VPN. For a
    provider that forwards a port, set Gluetun's port forwarding in `vpn.env` (e.g. `VPN_PORT_FORWARDING`,
    `FIREWALL_VPN_INPUT_PORTS`) and the same port in `peer_port`. A port that the provider changes at every connection
    is not passed to transmission: the role has no hook for it.
- **RPC login, always on:** `rpc.username` and `rpc.password`, the password from the inventory secrets (required, also
  with `sso`) and kept in a Secret. The download clients (the *arrs), the cleanup job and, with `sso`, the route log in
  with it. The pod reads it at start: a new password applies after
  `kubectl -n transmission rollout restart deploy/transmission`. One secret in the inventory feeds both this setting
  and servarr's `post_setup.transmission.password`.
- **Self-contained:** the role makes its namespace and claims it (label `autobott-k8s/owner=transmission`), reserves
  the host directories, applies the NetworkPolicies, the Secrets, the ConfigMap, the claims and the Services, then its
  routes (the route helper, `k8s_route`) and the Deployment and the CronJob, in an order that depends on `sso` (see
  "Order of the routes and the workload" below). `state: absent` deletes the namespace
  with everything in it, its routes and its PersistentVolumes; the host directories stay.
- **Routes:** `routes` is a list of the route helper's routes (fields: the header of
  `roles/k8s/foundation/_helpers/k8s_route/tasks/main.yaml`). The role fills in `name: transmission`, `sso` (the role's
  `sso` setting), `tls: host` (a certificate from the cluster's issuer) and `link_path: /transmission/web/` (the web
  UI, for the front page's link); `hosts` has no default, the inventory sets it:
  `routes: [{hosts: [transmission.example.com]}]`.
- **Behind the cluster's single sign-on (`sso`, default `false`):** with `sso: true` the browser logs in at the
  sign-on, and the route logs in at transmission for it, as Caddy's `header_up Authorization` does on autobott's
  bare-OS hosts.
  - The role labels its Service `autobott-k8s/sso: required`, and its routes default to `sso: true`: the route helper
    refuses a route to that Service without `sso`. The cluster's single sign-on (`k8s.sso`) then checks every request,
    and a browser that isn't logged in goes to its portal. The web UI answers over HTTPS, at the route's host and
    `/transmission/web/` (on the vagrant VM `https://transmission.k3s.localhost:8446/transmission/web/`); over plain
    HTTP the sign-on refuses every request (`400`). The sign-on comes first: the route helper fails the run while it
    isn't deployed.
  - The RPC login stays on. Sent by the browser, it would break the sign-on: once transmission asks for it, the
    browser sends it in an `Authorization` header with every request, and Authelia checks that header before its
    session cookie and refuses a login that isn't one of its users. So the routes default to `upstream_basic_auth`
    (the route helper's field) with the RPC login: after the sign-on, the route adds it to every request, and the
    browser never sees transmission's prompt. The route helper keeps it in a Traefik headers Middleware
    (`transmission-upstream-auth`), in the clear: Traefik reads no Secret there. Only the admin kubeconfig reads it.
  - The *arrs and the cleanup job don't go through the route: they reach the Service and log in themselves.
  - Before the Deployment the route helper deletes the Ingresses of the namespace that reach transmission outside the
    single sign-on (left from a run without `sso`, or made by hand), then applies the routes behind it.
  - **Order of the routes and the workload:** the order dates from when `sso: true` turned the RPC login off, and
    still covers a pod from such a run while it is replaced (the Deployment recreates it, and the role waits for the
    new one).
    - `sso: true`: the routes first, then the workload. The route helper deletes any Ingress that reaches
      transmission outside the sign-on and applies the routes behind it; then the new pod starts.
    - `sso: false`: the workload first, then the routes. Turning `sso` off drops the Service's label at once, so
      routes applied first would take the sign-on off while an old pod without its login still runs. Applied first,
      the workload replaces that pod with one that asks for the RPC login while the routes of the last run still sit
      behind the sign-on; then the routes drop it.
  - Clients that can't log in at the portal stop working through the Ingress: transmission remote GUIs and mobile
    apps on the RPC get a redirect to it. With Authelia as the sign-on, one that sends HTTP Basic auth with an
    Authelia user's login gets through where a `one_factor` rule applies (Authelia's default header authorization);
    the route then logs in at transmission for it.

## Migrating from autobott

1. Stop and disable the bare-OS daemon: `systemctl disable --now transmission-daemon` (and turn off its autobott role,
   `run_role_transmission: false`).
2. Copy `resume/` and `torrents/` from `/var/lib/transmission-daemon/.config/transmission-daemon/` into `config_dir`,
   owned by the new `uid:gid`. Their download paths stay valid: the download directory is mounted at its host path.
3. Set the role to the old owner and paths:
   ```yaml
   k8s_transmission:
     uid: 105                     # id -u debian-transmission
     gid: 800                     # smbmedia, the group of the media directories
     umask: "0007"                # autobott's umask was a decimal number: 7 = "0007", 2 = "0002", 18 = "0022"
     downloads: {path: /media/downloads}  # the old transmission.download.path
     rpc: {username: torrent}     # the old remote_user
     autoclean:                   # copied as is
       - {name: sonarr, target: /media/downloads/tv-sonarr, days: 16}
   ```
   and move the `remote_password` secret to `k8s_transmission.rpc.password` in the inventory secrets (also with
   `sso: true`).
4. Deploy (`make run ... TAG=k8s-transmission`). The servarr role then adds transmission to the *arrs as their
   download client, `transmission.transmission:9091` with the RPC login (`post_setup.transmission`, from the same
   secret).

## Configuration Reference

| Setting (`k8s_transmission.*`) | Default | Purpose |
|--------------------------------|---------|---------|
| `namespace` | `transmission` | the namespace it makes and deploys into |
| `state` | `present` | `absent` deletes the namespace (the host directories stay) |
| `pod_security` | `restricted` | Pod Security level of the namespace (`restricted` or `baseline`); `privileged` with `vpn.enabled` |
| `routes` | `[{name: transmission, hosts: []}]` | its addresses; `hosts` is required, `sso` and `tls: host` by default |
| `version` | `4.1.3` | image tag |
| `uid`, `gid`, `umask` | `568`, `568`, `"0002"` | user, group, umask of the downloads |
| `config_dir` | `/var/lib/autobott-k8s/transmission` | `/config`: settings, resume and torrent files, web UI |
| `downloads` | `{path: /srv/downloads, create: false}` | shared download directory, mounted at its path |
| `sso` | `false` | behind the cluster's single sign-on, over HTTPS; the route adds the RPC login after it |
| `rpc` | `{username: transmission, password: ""}` | RPC login, always on; password required (inventory secrets) |
| `peer_port`, `expose_peer_port` | `51413`, `false` | peer port; publish it on the host |
| `vpn` | `{enabled: false, version: v3.41.4, env: {}}` | Gluetun sidecar; `env` its settings (inventory secrets), `resources` |
| `web_ui` | flood `v1.0.1` | `{flood, version, sha256}` |
| `settings` | `{}` | other settings.json keys |
| `autoclean`, `autoclean_schedule` | `[]`, `"0 4 * * *"` | cleanup targets `{name, target, days}` and schedule |
| `resources` | 10m CPU / 64Mi requested, 1Gi limit | |

| File | Purpose |
|------|---------|
| `files/transmission-cleanup.sh` | autobott's cleanup script; changes: connects to `$HOST`, `USER`/`PASS` optional |
| `templates/secret.yaml.j2` | RPC password; Gluetun's settings (`vpn.env`); one cleanup config per `autoclean` target |
| `templates/configmap.yaml.j2` | the cleanup script |
| `tasks/workload.yaml` | applies the Deployment and the CronJob; imported before or after the routes (`sso`) |
| `templates/deployment.yaml.j2` | transmission, with the Gluetun sidecar (`vpn`) and the flood init container |
| `templates/service.yaml.j2` | `transmission` (RPC, web UI) and `transmission-peers` |
| `templates/cronjob.yaml.j2` | the cleanup |
| `templates/netpol.yaml.j2` | ingress controller, same namespace, pods labelled `autobott-k8s/transmission-client`, peers |
