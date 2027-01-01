# Monitoring

Prometheus, Alertmanager, Grafana and kube-state-metrics in the namespace `monitoring`, at Pod Security `restricted`.
A first version: the stack runs and collects; alert delivery, more rules and dashboards come later.

## What it collects

| Job | From | What |
|-----|------|------|
| `cadvisor` | the kubelet's cAdvisor, on the kubelet's port | per container: CPU, memory, network. With `id="/"`: the node itself (CPU, memory, filesystems per device, network per interface) |
| `kubelet` | the kubelet's own metrics, same port | kubelet state, `kubelet_volume_stats_*` |
| `kube-state-metrics` | kube-state-metrics in the namespace | pods, restarts, last termination reason (OOM kills), readiness, replicas of Deployments and StatefulSets |
| `ingress` | the ingress controller's pods, port `k8s.ingress.metrics_port` | requests per service, status codes, latencies (k3s's Traefik: `traefik_service_*`, `traefik_entrypoint_*`) |
| `prometheus`, `alertmanager` | themselves | |

**No node exporter.** It needs `hostNetwork`, `hostPID` and host mounts, which need a `privileged` namespace. cAdvisor's
root container (`id="/"`) covers what the first version asks for: on k3s it reports the block devices
(`/dev/mapper/...-root`, `/dev/sda1`) and tmpfs mounts (named by their mount point: `/run`, `/tmp`), and every interface
(`eth0`, `eth1`, `cni0`, `flannel.1`). It does not report: mounts that are not block devices (NFS, vboxsf, e.g.
`/vagrant`), load average, systemd units, hardware sensors, SMART. A node exporter in a namespace of its own is the
next step for those.

**The kubelet on its own port** (the node's address, 10250), with Prometheus's token and the cluster CA. Prometheus's
ClusterRole grants `nodes/metrics` only. Not through the API server's node proxy: that needs `nodes/proxy`, which opens
the whole kubelet API (exec into any pod), so a leaked Prometheus token would be root on the node. The pods must reach
port 10250 of the node: on autobott's k3s hosts they do. Where the host's firewall closes it, the `kubelet` and
`cadvisor` targets are down (`InstanceDown`): open it in autobott, not here.

**The ingress controller's metrics** must be on: k3s's Traefik runs with `--metrics.prometheus=true` on its entrypoint
`metrics` (9100), the cluster setting `k8s.ingress.metrics_port` names that port. Empty: no `ingress` job. On a cluster
whose Traefik doesn't serve them, turn them on in autobott's k3s role (a HelmChartConfig for the traefik chart), not
from here: this repo never patches `kube-system`.

## Alerts

From `files/rules/`, the ones of `rules_files`: `DeadMansSwitch` (always fires), `InstanceDown`, `DiskSpaceLow` (below
10 % warning, 5 % critical, block devices only), `PodCrashLooping`, `ContainerOOMKilled`, `PodRestarting`,
`PodNotReady` (pods of finished Jobs left out), `DeploymentReplicasMissing`, `StatefulSetReplicasMissing`.

Alertmanager sends everything to the receiver `null` (nowhere) until the inventory adds `alertmanager.receivers` and
`alertmanager.routes`. Its silences live in an `emptyDir`: a new pod (a config change rolls it) starts without them.

## Grafana and the single sign-on

Grafana's route is behind the cluster's single sign-on (`sso: true`, its Service is labelled `autobott-k8s/sso:
required`, so a route with `sso: false` fails the run). Grafana runs its auth proxy: it logs in the user named in the
`grafana.user_header` header (`Remote-User`, which the sign-on's forwardAuth sets), creates them on their first visit
and gives them the org role `Admin`. Whoever passes the sign-on is Grafana admin.

Grafana trusts that header from anyone who reaches it, so its NetworkPolicy lets in only the ingress controller, and
Grafana has no route outside the sign-on: the role refuses `sso: false` (the route helper) and `sso_except_paths` (its
own check), since a path that skips the sign-on would let a client send the header itself. A sign-on user named
`admin` becomes Grafana's own server admin. Its own admin login (`admin`, `grafana.admin_password`) stays as the fallback;
Grafana takes that password on its first start only (it lives in its database, on `<data_dir>/grafana`).

The dashboards (`files/dashboards/`: Node, Workloads, Traffic) are provisioned into the folder `autobott-k8s`,
read-only. Dashboards made in Grafana stay in its database.

## Routes

`routes` defaults each entry to `name: grafana`. `{name: prometheus, hosts: [...]}` or
`{name: alertmanager, hosts: [...]}` opens those UIs, behind the sign-on too (they have no login).

## Cluster-wide objects

The role owns two ClusterRoles and their ClusterRoleBindings, `<namespace>-prometheus` (discovery, `nodes/metrics`) and
`<namespace>-kube-state-metrics` (list and watch the resources of its `--resources`: no Secrets, no ConfigMaps),
labelled `autobott-k8s/owner: monitoring`. `state: absent` deletes them after the namespace. Prometheus and
kube-state-metrics are the only pods with a ServiceAccount token.

## Data

`<data_dir>/prometheus` (owned by 65534) and `<data_dir>/grafana` (owned by 472), as local PersistentVolumes. Prometheus
and Grafana use `Recreate`: one pod at a time on their data. `state: absent` keeps the directories.

## Later

Node exporter (privileged namespace), SMART, the apps' own `/metrics`, alert receivers, more dashboards.
