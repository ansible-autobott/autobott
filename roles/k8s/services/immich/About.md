# Immich Role — Architecture & Decisions

## Overview

Deploys [Immich](https://immich.app) (photos and videos) into its own namespace (`k8s_immich.namespace`, default
`immich`), from the upstream images `ghcr.io/immich-app/immich-server` and `immich-machine-learning`, both at
`k8s_immich.version`. Three Deployments:

- `server`: the web UI, the API (mobile apps) and the background jobs, on port 2283, behind the Service `immich` that
  the routes name.
- `machine-learning`: smart search, faces and OCR, on port 3003, only with `machine_learning: true` (the default).
- `valkey`: a Redis for the server's job queues, in memory only.

The database is on the shared PostgreSQL (`foundation/postgres`), through the PostgreSQL helper, like every app.

## Decisions

- **Shared PostgreSQL, with VectorChord:**
  - Immich needs the `vchord` extension (VectorChord) for its vector search, and `earthdistance` for places.
    CloudNativePG's standard image has `vector` (pgvector), `cube` and `earthdistance`, not `vchord`.
  - The cluster setting `k8s.postgres.vectorchord: true` makes `foundation/postgres` load vchord from an image of its
    own (CloudNativePG image volumes) and preload it. See `roles/k8s/foundation/postgres/About.md` ("VectorChord"). The
    role fails first when the setting is off.
  - Immich's login is not a superuser. So the role asks the PostgreSQL helper for the extensions
    (`k8s_postgres_extensions: [vector, vchord, cube, earthdistance]`): CloudNativePG creates them in the database as
    the superuser. This is immich's "Without superuser permission" setup.
  - Immich connects with `DB_URL`, built in the pod from the helper's Secret `immich-postgres`, with
    `sslmode=no-verify`: TLS, without checking CloudNativePG's own CA. The password is letters and digits only.
- **Valkey of its own, no persistence:** a Redis is only a queue for immich. A restart loses the jobs that were
  queued; immich queues them again on its next scans. Its own pod, not shared with other apps: nothing else needs one
  today.
- **Its own login:** routes default to `sso: false`. The mobile apps can't pass the single sign-on.
- **Host directories** (the volumes helper):
  - `data_dir` at `/data`: the uploads, thumbnails, encoded videos and immich's own database backups. Back it up.
  - `cache_dir`, one PersistentVolume with two subdirectories: `server` (the server's `/cache`) and
    `machine-learning` (the models, downloaded on first use). A local volume is node-bound, so both pods mount it.
  - `volumes`: external libraries, mounted at their host path, read-only unless `read_only: false`.
  - Owned by `uid:gid` (1000:1000), no `fsGroup`.
- **Non-root, read-only root filesystem,** Pod Security `restricted`: every pod runs as `uid:gid` (Valkey as its
  image's 999), with `/tmp` an emptyDir. `HOME=/tmp` for the machine learning's Python libraries.
- **`enableServiceLinks: false`:** immich reads `IMMICH_*` variables as its settings. The Service `immich` would add
  `IMMICH_PORT=tcp://...`.
- **NetworkPolicies:** the ingress controller reaches only the server; only the server reaches the machine learning
  and Valkey. The server reaches the shared PostgreSQL through the label `autobott-k8s/postgres-client`.
- **`machine_learning: false`** deletes the machine learning's Deployment and Service, and sets
  `IMMICH_MACHINE_LEARNING_ENABLED=false`. Its model cache stays in `cache_dir`.
- **Removing it:** `state: absent` deletes the namespace and the PersistentVolumes, then the database objects. The
  host directories stay, and so do the database and its data in PostgreSQL.

## Limitations

- **Immich's database backups** (Administration, Backups) run `pg_dumpall`, which needs a superuser: they fail on the
  shared PostgreSQL. Back up the shared PostgreSQL instead (its TODO).
- **A new VectorChord version** (`k8s_postgres.vectorchord_image`) needs, as the superuser, in immich's database:
  `ALTER EXTENSION vchord UPDATE; REINDEX INDEX face_index; REINDEX INDEX clip_index;` (immich's login may not).
- **No hardware acceleration** (transcoding, machine learning): the CPU images only.
- **Migration from autobott's immich** (its own PostgreSQL 14 with pgvecto.rs) is not covered: immich v4 dropped
  pgvecto.rs. Restore a dump into the shared PostgreSQL by hand, then start immich, which reindexes with VectorChord.
- **Image volumes:** loading vchord needs Kubernetes' ImageVolume feature (k3s 1.35 has it on). Check on a new cluster.
