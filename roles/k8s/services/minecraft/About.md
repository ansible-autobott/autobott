# Minecraft Role — Architecture & Decisions

## Overview

A Minecraft Java server in its own namespace (`k8s_minecraft.namespace`, default `minecraft`), ported from autobott's
bare-OS `games/minecraft` role. It runs the community image `docker.io/itzg/minecraft-server`, which downloads the
server (Mojang's, or Paper) at start and writes `server.properties`, the whitelist and the ops from environment
variables. The world stays in a host directory. Players connect over raw TCP on `server.port` of the node: the role has
no route.

## Decisions

- **Under `services/`:** it is an app people use, like the others. A `games/` layer would hold one role and add a
  layer to the docs and the playbook for nothing.
- **Image:** `itzg/minecraft-server`, pinned by tag (`image_tag`, default `2026.12.2-java21`). The tag fixes both the
  image's scripts and its Java: Minecraft 1.20.5 to 1.21.x needs Java 21; newer releases may need `java25`. `type`
  (`VANILLA` or `PAPER`) and `version` pick the server the image downloads.
- **EULA:** the image starts the server only with `EULA=TRUE`. The role sets it only when the inventory accepts
  Mojang's EULA (`eula: true`), and fails the run before anything changes while it is false.
- **Settings as variables:** the image writes `server.properties` from `MOTD`, `SEED`, `LEVEL`, `MAX_PLAYERS`,
  `VIEW_DISTANCE`, `SIMULATION_DISTANCE`, `DIFFICULTY` and `SPAWN_PROTECTION` (0, as autobott had it). Properties the
  role doesn't set keep the image's defaults, which match autobott's file (survival, pvp, online mode on).
- **Whitelist and ops follow the inventory:** `WHITELIST` and `OPS` list the players of `server.whitelist_users` and
  `server.admins` (a UUID when given, else the name, which the image looks up online), with `EXISTING_WHITELIST_FILE`
  and `EXISTING_OPS_FILE` `SYNCHRONIZE`. Each start resets both files to the inventory's lists, as autobott's templates
  did: players added or removed in the game don't survive a restart.
- **Data:** `data_dir` (default `/var/lib/autobott-k8s/minecraft`) is a local PersistentVolume reserved for the claim
  `data` (the volumes helper, `k8s_volumes`), owned by `uid:gid` (1000:1000), mode 0750, mounted at `/data`. It holds
  the world, the server jar, `server.properties`, the whitelist, the ops and the plugins. No `fsGroup`: it would chown
  the world at every start.
- **Non-root, `restricted`, read-only root:** the pod runs as `uid:gid`, the image's own `minecraft` user (home
  `/data`). As non-root the image skips its root setup (`usermod`, `chown`, `/etc/nsswitch.conf`) and starts the server
  directly. Its writes go to `/data` and `/tmp` (an emptyDir), so the root filesystem is read-only. Not yet checked on
  a cluster.
- **No RCON:** `ENABLE_RCON=FALSE`. The image then sends its stop command through the server's console. Without RCON
  the image's interactive console (`rcon-cli`) is gone; `kubectl attach` reaches the console instead.
- **Graceful stop:** the image waits `STOP_DURATION` (60 s) for the server to save the world;
  `terminationGracePeriodSeconds: 120` leaves it that time. `strategy: Recreate`: the old pod stops before the new one
  opens the world.
- **Memory:** the Java heap is `server.xms` / `server.xmx` (`INIT_MEMORY` / `MAX_MEMORY`). The pod asks for and is
  limited to `xmx` plus `memory_overhead_mb` (default 512 MiB), the JVM's own memory. `cpu_request` (default `500m`)
  is its CPU request, with no CPU limit.
- **Probes:** `mc-health`, the image's own check (a status ping on the game port). The startup probe allows 15
  minutes: the first start downloads the server and generates the world. The deploy task waits up to 15 minutes too.

## Network: a LoadBalancer, not a route

Minecraft speaks its own protocol over TCP. The cluster's ingress (Traefik, with Ingresses) carries HTTP only, so
the server can't have a route. This is why the role has no `routes` and doesn't import `k8s_route`, and why it isn't
on the front page.

- **Service `minecraft`: `type: LoadBalancer`**, against the "ClusterIP Services" convention, on `server.port`
  (default 25565). On k3s, ServiceLB publishes that port on the node. On another cluster, a load balancer gives it an
  address. The same pattern as the SFTP server of `services/vhosts`, checked there on the VM.
- **`externalTrafficPolicy: Local`:** the server sees the player's own address (its logs, bans and IP limits), not
  the address of whatever forwarded the connection.
- **The port must be in autobott's `k3s.servicelb_ports`.** ServiceLB publishes with iptables redirects, not a
  listening socket. A program on the host that already listens on the port would lose its traffic without an error.
  With the port in that list, autobott's k3s role fails instead. In the host's inventory:

  ```yaml
  k3s:
    servicelb_ports:
      - 25565
  ```

  ServiceLB's redirect comes before the host firewall's filter, so the firewall doesn't need the port. It can't block
  the port either.
- **NetworkPolicy `allow-players`:** one ingress rule on the game port with no source, so any address may connect.
  The source the pod sees depends on the forwarding (the player's address with `Local`), and a rule that names no
  source matches all of them. Nothing else reaches the pod. Egress stays open: the image downloads the server, the
  plugins and the players' profiles.

## Limitations

- **The bundled plugins are not ported:** autobott ships `InfoHUD-1.5.1.jar` and `CoordinatesHud.jar` from its
  `files/`. This repo doesn't copy files to the host. With `type: PAPER`, `plugins` takes plugin URLs (the image's
  `PLUGINS`), which the image downloads into `<data_dir>/plugins`. A jar without a URL can be copied there by hand.
  The role never removes a plugin: autobott's `plugins.remove` has no counterpart.
- **Overviewer is not ported:** autobott's map renderer (a cron job on the host, with its web output) has no k8s
  counterpart here. A CronJob with the same data volume and a route for its output could replace it.
- **Untested on a cluster:** the read-only root filesystem with the non-root start, and the whitelist synchronization
  with UUIDs, are not yet checked on the VM.
- **Moving an existing world:** the role starts with an empty `data_dir`. To keep autobott's world, copy autobott's
  `/opt/minecraft/data/<name>` (its `--universe`) into `data_dir`, owned by `uid:gid`, before the first start. Keep
  `server.name` the same.
