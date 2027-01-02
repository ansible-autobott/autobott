# K3s Server Role — Architecture & Decisions

## Overview

Single-node k3s server that keeps the k3s defaults (Flannel CNI, the built-in NetworkPolicy controller, Traefik),
except where this document says otherwise: k3s only runs on a private address of a dummy interface (never on a
public one), the host firewall is the host's choice, and the admin kubeconfig is readable only by root. The role
installs and maintains the cluster. Deploying apps is the job of a separate repo, autobott-k8s, which only talks to
the API: this role provides the host side of its access, the admin kubeconfig, the deploy user `kubeans` and a public
copy of the API server's CA (see "Handoff to deploy tools").

## Traffic Flow

```
Client → node :80 / :443 (k3s.http_port / https_port, ServiceLB) → Traefik → ClusterIP Services → Pods
```

## Architecture Decisions

### Private address (`private_address`, `private_interface`)

- k3s only runs on a private address that only the host reaches: `k3s.private_address` (`10.254.254.1`) on the dummy
  interface `k3s.private_interface` (`k3s0`). There is no public mode: the role fails when `k3s.extra_args` sets
  `--node-ip` (`-i`), `--advertise-address`, `--bind-address`, `--node-external-ip`, `--flannel-iface` or
  `--flannel-backend`, or hands `address`, `bind-address`, `advertise-address` or `healthz-bind-address` to the
  kubelet, the API server or kube-proxy (`--kubelet-arg` and the like; each argument split on spaces first, as the
  unit joins them). It also fails when the address is not in 10.0.0.0/8, 172.16.0.0/12 or 192.168.0.0/16, or is
  inside `cluster_cidr` or `service_cidr`.
- `k3s-private-address.service` (oneshot, before k3s; `k3s.service` requires it) creates the interface and sets the
  address on every boot, whatever manages the host's network. A new address replaces the old one.
- k3s uses the address as node IP, advertise address and bind address: the API and supervisor (`6443`) listen only
  there, the kubelet (`10250`) too (`kubelet-arg: address=`), and kube-proxy's health port on `127.0.0.1`. The admin
  kubeconfig names `https://<private_address>:6443`.
- Flannel runs the `host-gw` backend on the dummy interface: a single node needs no overlay, and host-gw opens no
  socket (VXLAN listens on `8472/udp` on every address).
- Pods still reach the API: the `kubernetes` Service points at the private address, and the host routes it for them.
- The address is always in `tls-san`, first. A cluster that moves to it (set up before this) validates itself
  against its stored serving certificate at start, and hangs in `activating` while that certificate lacks the
  address; `tls-san` makes k3s issue it again. A moved cluster also keeps Flannel's former VXLAN device `flannel.1`
  (with `8472/udp` open on the former node IP): the role deletes it.
- **Not affected:** ServiceLB. Traefik's ports and `servicelb_ports` are iptables redirects for traffic to any
  address of the node, the public one included, so the apps stay reachable from outside (see "Ingress" below).
  `kubectl get svc` and the Ingresses show the node's private address as their external address.
- **Several nodes** (not built): the dummy interface becomes a private network between the nodes, e.g. WireGuard, and
  host-gw becomes Flannel's `wireguard-native` backend.

### Ingress: the k3s defaults (Traefik + ServiceLB)

- **Traefik** is the ingress controller k3s installs from its bundled Helm chart; this role only overrides its two
  ports and the HTTP → HTTPS redirect (below). Its `LoadBalancer` Service has two entrypoints: `web` for
  HTTP on `k3s.http_port` (80) and `websecure` for HTTPS on `k3s.https_port` (443).
- **HTTPS** uses Traefik's self-signed default certificate unless an Ingress references a TLS secret. The role turns
  on the HTTP → HTTPS redirect by default.
- **ServiceLB** (formerly Klipper LB) is the load balancer built into k3s. For every `LoadBalancer` Service it
  runs `svclb-*` pods that take the Service ports as hostPorts on the node, and the node IP becomes the Service's
  external IP. Traefik is one such Service; any other `LoadBalancer` Service is published on the node the same way.
- hostPorts are iptables redirects, not listening sockets: a host process already listening on the same port does
  not make k3s fail, the redirect silently takes its traffic. So before installing anything, the role lists the
  host's listening TCP ports and fails if a program uses Traefik's two ports or one of `k3s.servicelb_ports` (the
  ports of any other `LoadBalancer` Service, none by default). It checks the host, not other roles' settings, so it
  catches any program. k3s itself never listens on these ports, so re-runs pass.

### Traefik's ports (`http_port`, `https_port`)

- `k3s.http_port` and `k3s.https_port` (80 and 443) are the ports of Traefik's Service, which ServiceLB publishes on
  the node: the chart's `ports.web.exposedPort` and `ports.websecure.exposedPort`. Inside its pod Traefik listens on
  8000 and 8443 whatever they are.
- Keep them the ports clients use: the HTTPS redirect sends browsers to `https_port` (below). Behind a port forward,
  forward the same port numbers to the node.
- The vagrant VM runs Traefik on 8083/8446, and vagrant forwards the same ports from your machine. With Traefik on
  80/443 behind forwards from 8083/8446, the redirect would send browsers to port 443 of your machine, where nothing
  answers.

### HTTP → HTTPS redirect (`https_redirect`)

- `k3s.https_redirect: true` makes Traefik answer every request on `http_port` with a permanent redirect to the
  same URL on HTTPS (`https_port`), for the whole cluster. It is set in the `traefik` HelmChartConfig
  (`traefik-config.yaml` in the k3s manifests dir), which k3s merges into the values of its Traefik chart
  (`ports.web.redirections.entryPoint`, which needs Traefik chart 34+: k3s 1.32.3 ships 34.2, 1.35.1 ships 38.0).
- Cluster-wide, not per app: apps need no redirect of their own. An app deployed with namespace `admin` rights (as
  autobott-k8s deploys them) could not ship one anyway: it would need a Traefik `Middleware`, which `admin` cannot
  create (Traefik's chart does not add its resources to the `admin` ClusterRole, `rbac.aggregateTo: []`).
- On by default, opt out with `k3s.https_redirect: false`. Opt out while the sites have no real certificates
  (Let's Encrypt): HTTPS then serves a self-signed certificate, and the redirect sends every visitor to a browser
  warning. Browsers also cache a permanent redirect, so turning it off later does not reach visitors who already
  got it.
- The redirect points to `https_port`: Traefik's chart builds its target from the `websecure` port of the Service
  (`entryPoint.to=:<exposedPort>`), not from the port the client used. So behind a port forward, keep the port
  numbers the same (see "Traefik's ports" above).
- The file is always deployed, with empty values (`{}`) when nothing is overridden (ports 80/443, no redirect): k3s
  does not delete resources when their manifest file is removed, so deleting the file would leave the last overrides
  on. Earlier versions of this role deployed an empty `traefik-config.yaml`; the same file name replaces it, so two
  files never manage the same object. Other Traefik chart overrides belong in this file too: a chart takes a single
  HelmChartConfig.

### CNI: the k3s default (Flannel)

- Flannel (`host-gw` backend on the private interface, see "Private address") is the pod network; k3s's embedded NetworkPolicy controller (kube-router) enforces the
  standard `NetworkPolicy` resources, ingress and egress, e.g. only Traefik may reach an app's pods.
- Earlier versions of this role replaced Flannel with Calico (2026-11). It was dropped: about 200 MB of memory on the
  single node, a vendored manifest that lagged the Kubernetes version, and no Calico-only feature in use.
- A cluster set up with Calico can't switch in place: the role fails when it finds Calico's manifest
  (`server/manifests/calico.yaml`). Rebuild the host, or remove k3s (`k3s-killall.sh`, then delete
  `/var/lib/rancher/k3s`, `/etc/rancher/k3s`, `/etc/cni/net.d` and `/var/lib/cni`) and run the role again.
- No NetworkManager drop-in: the Calico one (`unmanaged-devices` for `cali*`, `tunl*`, …) went with Calico, and the
  k3s docs ask for nothing similar for Flannel.

### Applications: ClusterIP Services behind an Ingress

- Web apps use a ClusterIP Service and an Ingress; Traefik routes requests by hostname/path. No NodePort or
  hostPort on application pods.
- Multiple replicas work naturally since there's no hostPort conflict on application pods.

### Firewall (UFW) is the host's choice

- k3s does not need the firewall: the API (`6443`) and the kubelet (`10250`) only listen on the private address, and
  Flannel's host-gw opens no port (see "Private address"). So the host's `run_role_firewall` decides. Earlier
  versions of this role forced it on (`run_role_firewall: true` on the import), to keep those ports off the
  internet; hosts that had it forced keep UFW enabled, because the firewall role never disables UFW. Run `ufw
  disable` by hand to turn it off there.
- When the host runs the firewall, the k3s role registers the rules below; when it does not, every task of the
  imported firewall role is skipped.
- People are meant to reach the API through an SSH tunnel or WireGuard to the private address (planned, see the end
  of this document), never through a public port.
- **Not filtered:** ports that k3s publishes with iptables redirects (ServiceLB's: Traefik's 80/443 and
  `servicelb_ports`; NodePorts) are reachable from outside whatever the firewall allows. kube-proxy rewrites them to
  a pod address on arrival (`KUBE-SERVICES` in `nat PREROUTING`) and accepts them in `KUBE-FORWARD`, which runs
  before UFW's forward chains; they never reach UFW's inbound allowlist. Restricting them takes Kubernetes-side
  tools, not UFW: `loadBalancerSourceRanges` on a `LoadBalancer` Service, or not allocating NodePorts at all.
- k3s registers its rules as a drop-in file (`/etc/ufw/autobott.d/k3s.json`). The firewall role applies every
  drop-in, so the rules survive the UFW reset it does whenever its own config changes.
- Rules (found by running without them and reading the UFW block log):
  - **host → pods** (`allow out to <cluster_cidr>`): the firewall rejects outgoing traffic by default, which
    breaks kubelet probes and API server → pod calls (metrics-server, webhooks).
  - **pods → host** (`allow in from <cluster_cidr>`): the firewall rejects incoming traffic by default, which
    breaks pods that call the API (CoreDNS, Traefik, helm-controller jobs), also through the `kubernetes` Service:
    its IP is rewritten to the node's `6443` before UFW sees the packet. Calico used to accept this traffic before
    UFW; Flannel does not. Not yet checked on the VM.
  - **pods → anywhere** (`route allow from <cluster_cidr>`): on hosts that also run Docker, the ufw-docker rules
    drop forwarded traffic to private addresses, which includes pod → pod (e.g. CoreDNS) and CoreDNS → a private
    upstream resolver.
- Service IPs are already rewritten to pod or host IPs when UFW checks the packet, so they need no rules.
- **Limit:** the pods → anywhere rule (and Flannel's own `FLANNEL-FWD` accept rules) let forwarded pod traffic
  through, so the firewall's outbound port allowlist does not apply to pods — pods can reach any port on the
  internet. Restricting pod egress needs egress NetworkPolicies.
- **Limit:** pods → host is any port: a pod can reach every service on the host, also those the firewall keeps
  from the outside. Restricting it needs egress NetworkPolicies too.
- **With the firewall on, the host's own traffic:** outgoing traffic is rejected except DNS, HTTP and HTTPS
  (`firewall_required`). Host services that use other ports stop working until the host's `firewall` settings allow
  them, e.g. `allowed_outbound_tcp: [587]` for nullmailer (SMTP submission). This is the firewall role's behaviour;
  k3s no longer brings it to hosts that did not choose the firewall.

### Upgrades (`k3s.version`)

- Changing `k3s.version` downloads that release's binary, points the `/usr/local/bin/k3s` link at it and restarts
  k3s. The server runs from its own unpacked copy under `/var/lib/rancher/k3s/data/`, so without the restart the old
  version would keep running until the next reboot. Pods keep running while k3s restarts; the API is down briefly.
- The role compares `k3s.version` with the version the server runs (`kubectl version`), not with the link: if a run
  fails after switching the link but before the restart, the next run still restarts k3s.
- One minor version at a time: Kubernetes does not support skipping a minor version, and going back a minor version
  needs a restore of a datastore backup taken on it ([k3s docs](https://docs.k3s.io/upgrades/roll-back)). The role
  fails before changing anything when `k3s.version` would do either: add a release of each minor version in between
  to `k3s_checksums` and run the role once per step.
- Version, config and unit changes restart k3s right after the unit task, not at the end of the play, so the
  manifests are applied to the server that runs the new setup.

### Access model

Acting on the cluster takes the same two steps as admin work on the server: a key that gets you onto the box (SSH,
or a VPN), then a second secret you know. The API is never reachable from the internet, and there is no external
identity provider.

| Who | Credential | Can do | Status |
|-----|------------|--------|--------|
| Admin (break-glass) | `ssh` + `sudo kubectl` on the node | everything | implemented |
| Deploy tools (autobott-k8s) | the admin kubeconfig, as root on the node; then 1h tokens of its `autobott` account, used as `kubeans` | everything for its setup (app namespaces, its account); the apps' manifests only inside the app namespaces | implemented |
| People, daily work | 8h `<user>-dev` token, minted with a GPG-locked master pass | `edit` in their listed app namespaces | planned |
| People, admin work | 1h `<user>-admin` token, minted over `ssh` + `sudo` | everything | planned |

**Limit:** on a single node, root on the box is full control of the cluster. The model keeps attackers off the box
and makes sure a leaked credential is not automatically full cluster control. The planned rows are described in
"Planned (not implemented): API access for people" at the end.

### Admin kubeconfig is root-only (break-glass)

- `write-kubeconfig-mode: 0600`: only root can read `/etc/rancher/k3s/k3s.yaml`, the full-admin credential. On a
  single node, cluster admin is the same as root (a pod can mount `/`), so it takes the same two steps as root:
  SSH key + sudo password. `ssh` + `sudo kubectl` on the node is the break-glass path; root's `kubectl` finds the
  file without `KUBECONFIG`.
- Other clients (k9s, helm) only look at `KUBECONFIG` or `~/.kube/config`. Interactive root shells (`sudo su`,
  `sudo -i`) export `KUBECONFIG` from `/root/.bashrc.d/10_k3s.bashrc`, which the root `.bashrc` of `base/enroll`
  loads (`autobott_enroll.root_bashrc`, on by default). There is deliberately no `/root/.kube/config`: Ansible
  never reads `.bashrc`, so a `kubernetes.core` task that runs as root without explicit credentials fails instead
  of silently getting cluster admin.

### Handoff to deploy tools (autobott-k8s)

This role installs and maintains the cluster. Deploying apps is the job of autobott-k8s (separate repo,
`../autobott-k8s`), which only talks to the API: what it needs on the host comes from this role.

- **The admin kubeconfig** `/etc/rancher/k3s/k3s.yaml`, root-only, with the API address
  (`https://<private_address>:6443`, see "Private address") and the API server's CA in it. autobott-k8s uses it as root to create its own account (`autobott`, admin only
  inside each app's namespace) and the app namespaces, never to deploy apps: see `../autobott-k8s/roles/k8s/About.md`.
- **The deploy user `kubeans`:** a system user with no password, no SSH keys, no sudo and `nologin`. Ansible logs in
  as the enrolled user and switches to `kubeans` to apply an app's manifests, with a 1h token of the `autobott`
  account that it keeps in memory.
- **A public copy of the API server's CA**, `/etc/rancher/k3s/server-ca.crt` (`0644`), copied from
  `/var/lib/rancher/k3s/server/tls/server-ca.crt` on every run: `kubeans` checks the API server with it, since it
  can't read the admin kubeconfig.
- **The packages autobott-k8s deploys with:** `python3-kubernetes` for the `kubernetes.core` modules (24.2 or newer,
  so k3s hosts need Debian 13: the role fails early on an older release) and `acl`, which Ansible needs to switch
  from its login user to `kubeans`.
- **kubectl** at `/usr/local/bin/kubectl` (the k3s symlink).
- **The API only from the node:** `6443` only listens on the private address (see "Private address" above), so
  deploy tools run on the node.
- **Ingress:** Traefik with its CRDs, IngressClass `traefik`, on `k3s.http_port` / `https_port` (80/443) through
  ServiceLB, with the cluster-wide HTTPS redirect (on by default).
- **NetworkPolicy**, enforced by k3s's built-in controller, and **Pod Security admission** (built into Kubernetes) for namespaces that
  set a level.
- **No `HelmChart` for namespace admins:** k3s's helm-controller installs `HelmChart` resources with full admin, and
  the `admin` ClusterRole does not include `helm.cattle.io`, so a namespace admin cannot use it. autobott-k8s
  checks this before it hands out a token.
- **After `k3s-reset.sh`** the cluster has a new CA and is empty: run this role (it copies the new CA), then the
  deploy tool (autobott-k8s creates its account again).

`kubeans`, the CA copy's path and the packages are the contract with autobott-k8s: its settings default to them, and
it checks that they exist before it changes anything. Earlier, autobott-k8s created its own deploy user (`kubeops`)
and CA copy (`/etc/autobott-k8s/`): this role removes both, until the release after next.

### What the API server accepts

1. **Certificates signed by k3s's client CA:** the root-only admin kubeconfig and k3s's own components.
2. **ServiceAccount tokens:** e.g. the 1h tokens of autobott-k8s's `autobott` account, and the token Kubernetes gives
   each pod that mounts one.
3. **Proxy certificates** (request-header CA, used for metrics-server): a trusted proxy can act as any user.
4. **The k3s join token**, on the same port (`6443`): lets a machine join the cluster, and a machine that joins as
   a server receives every CA key. On a single node nothing should ever join.
5. **Bootstrap tokens** (`--enable-bootstrap-token-auth=true`): Secrets of type `bootstrap.kubernetes.io/token` in
   `kube-system` that `k3s token create` makes for joining agents. None exist unless someone creates one
   (`k3s token list`).

Requests without credentials are rejected (`--anonymous-auth=false`); there are no passwords, static token files
or OIDC. `journalctl -u k3s | grep 'Running kube-apiserver'` shows the flags. Every signing key and the join token
(`server/token`) live in root-only files under `/var/lib/rancher/k3s/server/`: protect a backup of that directory
like root.

## Network Security Summary

| Layer | What it protects |
|-------|-----------------|
| Private address (always) | API and kubelet only listen on an address only the host reaches; no VXLAN port |
| UFW (the host's choice) | Host services outside k3s; k3s registers its rules when the host runs it |
| Traefik Ingress rules | Routes only matching hostname/path, not a generic proxy |
| NetworkPolicies (k3s's built-in controller) | Pod-to-pod isolation, e.g. only Traefik reaches app pods |
| ClusterIP services | No ports bound on the host for application pods |
| Admin kubeconfig 0600 (root) | Full cluster admin takes SSH key + sudo, like root |
| Pod Security admission | Namespaces that enforce `baseline` or `restricted` get no privileged pods or host access (autobott-k8s's app namespaces do) |

## Checks on the vagrant VM

Last run 2026-10-18 on `make vagrant-up VER=13-k3s` (a second playbook run changed nothing). The checks of
autobott-k8s's `autobott` account are in `../autobott-k8s/roles/k8s/About.md`, with the account.

- `/etc/rancher/k3s/k3s.yaml` is `root:root 0600` after a k3s restart.
- With the firewall on, pods still reach the API: `https://kubernetes.default.svc` answers `401`.
- A ServiceAccount bound to `admin` in a namespace gets `no` for `kubectl auth can-i create helmcharts.helm.cattle.io`
  there.
- No bootstrap tokens exist (`k3s token list`).
- Traefik on 8083/8446 with the redirect on (2026-10-25): from your machine, `http://sonarr.k3s.localhost:8083/`
  answers `301` to `https://sonarr.k3s.localhost:8446/` (a `POST` gets `308`; path and query stay), which sends a
  browser that isn't logged in to autobott-k8s's Authelia portal. A second run changed nothing.
- Deploy access for autobott-k8s (2026-11-03, `make vagrant-run VER=13-k3s TAG=k3s` on a VM that autobott-k8s had set
  up the old way):
  - `kubeans` exists: a system user with `nologin` and a locked password (`!`);
  - `/etc/rancher/k3s/server-ca.crt` is `root:root 0644` and the same certificate as the CA in the admin kubeconfig;
  - `python3-kubernetes` (30.1) and `acl` are installed;
  - `kubeops` with its home and `/etc/autobott-k8s/` are gone;
  - a second run changed nothing.
- Private address (2027-01-02, `make vagrant-run VER=13-k3s TAG=k3s` on a running cluster set up with VXLAN on the
  public node IP, then a full `make vagrant-run VER=13-k3s`):
  - without `tls-san` for the new address, k3s hung in `activating` ("certificate is valid for … not 10.254.254.1");
    with it, k3s started and issued the certificate again;
  - the admin kubeconfig names `https://10.254.254.1:6443`; the node is `Ready` with INTERNAL-IP `10.254.254.1`;
  - every pod came back (`Running` or `Completed`); `https://auth.k3s.localhost:8446/` answers `200` through the
    vagrant forward, `http://…:8083/` answers `301`;
  - `ss -tulpn` shows no k3s, containerd or Flannel socket outside `127.0.0.1` and `10.254.254.1`, once the role
    deleted the former `flannel.1`;
  - a second run changed nothing; after a reboot `k3s0` has the address and k3s is active;
  - a wrong `private_address` (public, inside `cluster_cidr`) or an `extra_args` with `--node-ip` fails before any
    change.

## Configuration Reference

| File | Purpose |
|------|---------|
| `defaults/main.yaml` | Role variables: version, CIDRs, DNS, Traefik's ports, other ServiceLB ports, HTTPS redirect |
| `templates/config.yaml.j2` | k3s server config, with the private address (node IP, bind address, kubelet, Flannel, `tls-san`) |
| `templates/k3s.service.j2` | systemd unit, requires `k3s-private-address.service` |
| `templates/k3s-private-address.service.j2` | oneshot unit: the dummy interface with the private address, before k3s |
| `templates/traefik-config.yaml.j2` | Traefik chart overrides (HelmChartConfig): ports (`http_port`, `https_port`), HTTP → HTTPS redirect (`https_redirect`) |

## Planned (not implemented): API access for people

Today people only have the break-glass path. This is the design for daily work from a workstation; none of it is in
the role yet.

### Reaching the API

The network step is the first of the two layers (tunnel, WireGuard or both is still open):

- **SSH tunnel:** `ssh -L 16443:<private_address>:6443 <host>` (the API only listens on the private address), then
  `https://127.0.0.1:16443` (k3s keeps `127.0.0.1` in the API server certificate). Forwarding needs a scoped exception to `AllowTcpForwarding no` of `base/linux-basic`, e.g. its
  tunnel group (`linux_basic.ssh.tunnel_group_name`) with `PermitOpen <private_address>:6443`.
- **WireGuard:** enable `base-services/wireguard` and route the private address to the host over `wg0` (the API only
  listens there), plus an inbound `6443/tcp` rule on `wg0` in the k3s firewall drop-in when the host runs the firewall.

### Logging in

| Token | Minted with | Can do | Lifetime |
|-------|-------------|--------|----------|
| master pass (`<user>-minter`) | root (Ansible or by hand), encrypted to the user's GPG key | only mint `<user>-dev` tokens | 90 days |
| `<user>-dev` | the master pass, via `kube-login` | `edit` in the user's listed app namespaces | 8h |
| `<user>-admin` | `ssh` + `sudo`, via `kube-login-admin` | everything (`cluster-admin`) | 1h |

- **Daily:** `kube-login` decrypts the master pass with GPG (passphrase prompt, cached by gpg-agent for the day)
  and mints the day's `<user>-dev` token. **Admin:** `kube-login-admin` mints a `<user>-admin` token through
  `ssh` + `sudo`, so the server checks the sudo password. It reads the password locally and passes it to
  `sudo -S`: prompting through `ssh -t` mixes the prompt text into the captured token.
- **Server side (this role):** namespace `autobott-users` with the ServiceAccounts `<user>-minter`, `<user>-dev`
  and `<user>-admin`. `<user>-dev` gets a RoleBinding to `edit` in each listed app namespace (added by
  autobott-k8s, which owns the app namespaces: who works where is its part), `<user>-admin` a ClusterRoleBinding to
  `cluster-admin`. The master pass can do one thing;
  naming only `<user>-dev` also stops it from minting tokens for itself or for `<user>-admin`:

  ```yaml
  rules:
    - apiGroups: [""]
      resources: [serviceaccounts/token]
      resourceNames: [<user>-dev]
      verbs: [create]
  ```

- **Workstation side (`tools/dev-k8s`):** `gnupg`, `pinentry-qt` and `kubectl`; gpg-agent forgets the passphrase
  8h after last use and after 12h at most (`default-cache-ttl 28800`, `max-cache-ttl 43200`; forget it now with
  `gpgconf --kill gpg-agent`); the encrypted master pass under `~/.kube/`; a kubeconfig with the cluster CA and a
  daily and an admin context; the two shell functions.
- **Creating the master pass:** preferably Ansible mints it on the node and encrypts it there to the user's GPG
  public key (needs `gnupg` on the node), so only the encrypted file leaves the server. By hand, capture it the way
  `kube-login-admin` does (password to `sudo -S`, no `ssh -t`). Do not mint one on every run (see revocation below).

Caveats:

- Permissions limit power, not lifetime: the master pass can request any duration. A server-wide maximum
  (`--service-account-max-token-expiration`) would also cut the 90-day master pass.
- A token cannot be revoked on its own: deleting its ServiceAccount revokes all of them. A token minted bound to a
  Secret (`kubectl create token --bound-object-kind=Secret --bound-object-name=…`) dies with that Secret (checked
  on vagrant: refused about 10s after the Secret is deleted). One throwaway Secret per master pass revokes just that
  pass, and the Secret's age tells Ansible when a renewal is due.
- Anyone who can start pods in a namespace can run them as any ServiceAccount there, so no ServiceAccount in
  `<user>-dev`'s namespaces may be stronger than `<user>-dev`. Keep `<user>-dev` out of `kube-system`,
  `autobott-system` and `autobott-users` (there it could act as `<user>-admin`).
- `edit`, not `admin`: `admin` can hand out permissions inside the namespace. `edit` can still read the namespace's
  Secrets; use `view` where that is too much.
- Stolen workstation: the thief can try to guess the passphrase offline, so use a long one, or later a YubiKey
  (same commands; the PIN locks after 3 wrong tries). Malware running while the passphrase is cached can mint
  `<user>-dev` tokens, not admin ones.

Already checked on vagrant: k3s sets no maximum token lifetime (a 90-day token is accepted), and the bound-Secret
revocation above. To check once built: the master pass can mint `<user>-dev` tokens and nothing else
(`kubectl auth can-i create serviceaccounts/<name> --subresource=token`), `<user>-dev` can do nothing in
`autobott-users` or `kube-system`, and `kube-login` / `kube-login-admin` work end to end.

Open questions:

- Tunnel, WireGuard, or both?
- Should `<user>-dev` also get read-only `view` across the cluster (`view` cannot read Secrets)?
- Master pass renewal: how Ansible knows one is due (the bound Secret's age) and how the encrypted file reaches the
  workstation (e.g. through the inventory into `tools/dev-k8s`).
- Inventory layout for users, e.g. a `k3s.users` list with `name` and `gpg_public_key` here, and each user's app
  namespaces in autobott-k8s's settings.
- Where `tools/dev-k8s` installs the shell functions.

Not chosen:

- `ssh` + `sudo` for every token: kept for admin tokens only; daily work should not need SSH.
- A long-lived GPG-locked credential with full power: 90 days of cluster admin on a workstation.
- Self-signed JWTs (`--authentication-config`): needs a Caddy vhost for the public keys and a custom plugin. Can be
  added later next to the above: the API server accepts several login methods.
- OIDC through Authelia: needs `kubelogin`, and logins would depend on Authelia. Can also be added later.
- An offline root CA with intermediates (an earlier plan): heavy, and no help against root on the box.
- A static token file, a token webhook or auth proxy, an extra ServiceAccount signing key.
