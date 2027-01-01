# Zitadel Role — Architecture & Decisions

## Overview

Deploys Zitadel (`ghcr.io/zitadel/zitadel`), an identity provider: users and organizations, with OIDC and SAML for the
apps that sign in with it. Its login UI (`ghcr.io/zitadel/zitadel-login`) runs next to it, in its own namespace
(`k8s_zitadel.namespace`, default `zitadel`), which the role makes itself (the namespace helper,
`roles/k8s/foundation/_helpers/k8s_namespace`). A standalone app with its own login: it never sits behind the single
sign-on, which stays in front of the protected apps. Its data stays in the cluster's shared PostgreSQL
(`roles/k8s/foundation/postgres`), in a database and with a login of its own, which the role makes with the PostgreSQL helper
(`roles/k8s/foundation/_helpers/k8s_postgres`). Its route and certificate come from the route helper
(`roles/k8s/foundation/_helpers/k8s_route`).

## Decisions

- **Two Deployments:**
  - `zitadel`: the API, the console (`/ui/console/`) and the OIDC and SAML endpoints;
  - `login`: Zitadel's login UI (v2, Next.js) under `/ui/v2/login`, the login of new Zitadel 4 instances. Zitadel
    releases it with the API under the same tag, so both run `version`.
- **HTTPS only, one host:** one route `zitadel` (the route helper) on `route.host`, with `https_only: true`
  (Traefik's `websecure` entry point only), like Authelia's portal, `sso: false`, and two paths: `/ui/v2/login` to the
  Service `login`, `/` to `zitadel`. Its certificate: `route.tls` (default `host`, one from the cluster's issuer
  `k8s.tls.issuer`; `"off"`: Traefik's default certificate). The front page lists it as `route.title` (default
  `Zitadel`), linking to the console (`/ui/console/`), unless `route.link: false`. Traefik talks h2c to Zitadel (an
  annotation on its Service), so gRPC clients work through the ingress too. On the vagrant VM:
  `https://zitadel.k3s.localhost:8446/`.
- **Its URLs:** Zitadel builds every URL from `route.host` and `https_port` (its `ExternalDomain`, `ExternalPort` and
  `ExternalSecure: true`). The OIDC issuer is `https://<host>[:<https_port>]`, without the port on 443. The host is
  written once: the route answers on it and Zitadel builds on it. `https_port` must be the port browsers use: by
  default the cluster setting `k8s.ingress.https_port` (8446 on the VM). A new host or port takes effect on Zitadel's
  next start, which moves the instance to it.
- **The order of the run:** the namespace, the database (with its Secret), then the NetworkPolicies, the Secrets, the
  ConfigMap and the Services, then the route (the route helper checks the Services it routes to), and the Deployments
  last.
- **`init zitadel`, then `start-from-setup`, on every start:** an init container creates or checks Zitadel's schemas
  and tables in its database; then Zitadel migrates them to its version, creates the first instance on an empty
  database, and serves. Both run with Zitadel's own login: the steps of `zitadel init` that need a PostgreSQL admin
  (creating the user and the database, granting) are left out, because the PostgreSQL helper created both. A new `version`
  migrates on its first start, and `Recreate` keeps one version on the database at a time. The very first start takes
  a minute or two; the run waits up to 10 minutes for each pod.
- **Database:** the shared PostgreSQL (`roles/k8s/foundation/postgres`), through the PostgreSQL helper, which the role
  imports with the one database `zitadel`. The helper makes the login and the database `zitadel`
  and writes the Secret `zitadel-postgres` into this namespace: `POSTGRES_HOST`, `POSTGRES_PORT`,
  `POSTGRES_DB`, `POSTGRES_USER` and `POSTGRES_PASSWORD` (a password the helper makes once: nobody sets it). The
  shared PostgreSQL's major version must stay in Zitadel's range: 14 to 18.
  - **The check:** the helper runs right before the manifests and writes the Secret. The role still checks that it is
    there, and fails while it is missing (not in a dry run: the helper's dry run writes nothing).
  - **How Zitadel gets it:** as environment variables, on the init container and on Zitadel itself, from one list in
    `templates/deployment.yaml.j2` (`ZITADEL_DATABASE_POSTGRES_HOST`, `_PORT`, `_DATABASE`, `_USER_USERNAME`,
    `_USER_PASSWORD`). They win over the configuration file, which keeps only the TLS mode of the login
    (`User.SSL.Mode: require`: the server only takes connections over TLS, and the traffic never leaves the node, so
    the certificate isn't checked). The pod `zitadel` (not the login UI, which never talks to PostgreSQL) carries the
    label `autobott-k8s/postgres-client: "true"` that the shared PostgreSQL's network rule asks for.
  - **Who owns what:** Zitadel's login owns its database and creates its own schemas and tables in it, so `init
    zitadel` needs no admin. The login reaches no other database.
  - **The Secret is the helper's,** not a template of this role: the role leaves it out of the pod's
    `checksum/config`. The password stays the same from run to run. Zitadel reads it at start.
- **An older database:** before 2026-12-30 the helper named it `<namespace>-zitadel` (`zitadel-zitadel`). Zitadel now
  starts on a new, empty `zitadel` database; the old one stays in the server, to delete by hand. No migration.
- **The login UI's key:** the login UI calls Zitadel's API as the system user `login-client` (role
  `IAM_LOGIN_CLIENT`), with JWTs signed by an RSA key, and Zitadel checks them with the public half (`SystemAPIUsers`,
  in the ConfigMap). That is how Zitadel's Helm chart connects them, instead of the token file that Zitadel writes once,
  when it creates its first instance: no file to share between the pods, and it works on any database. The role
  generates the key once with `openssl` on the host and keeps it in the Secret `login`, where it reads it back on every
  run, so it needs no setting. A new key (after `state: absent`, or a deleted Secret) only restarts both pods. Zitadel
  logs three warnings for each of these calls (`authz: verify access token`, ...): it tries the JWT as a user's token
  before the system user's, which then passes. Expected, not an error.
- **Secrets,** from the inventory secrets into Kubernetes Secrets:
  - `secrets.masterkey` encrypts the keys in Zitadel's database. Exactly 32 characters, and keep it: Zitadel can't read
    a database encrypted with another one. Zitadel reads it from a file (`--masterkeyFile`), not from the pod spec;
  - the login UI signs its session cookie with a secret derived from the masterkey (sha256): it stays the same
    between runs, without a setting of its own.

  The database login is not among them: the PostgreSQL helper makes it, in its own Secret (see "Database"), so the inventory has
  no database password for Zitadel any more. The ConfigMap holds no secret either.

  The pods read them at start. The Deployments of Zitadel and of the login UI carry checksums, so a change rolls them.
- **The first instance** (`first_instance`): Zitadel creates it when it starts on an empty database, with the
  organization `org_name`, the first admin (owner of the instance) and the login policy, and keeps them in its database.
  Changing these settings afterwards changes nothing: use the console. The admin's password comes from the inventory,
  so Zitadel doesn't ask for a new one at the first login. The role checks it against Zitadel's default password
  policy before it deploys anything (8 characters or more, a lowercase and an uppercase letter, a digit and a symbol):
  Zitadel would refuse it, and its pod would never get ready. The login name is
  `<username>@<org_name, lowercase>.<host>`, `zitadel-admin@zitadel.zitadel.k3s.localhost` on the VM.
- **Self-registration** (`first_instance.registration`, default `false`) sets `AllowRegister` of the login policy that
  Zitadel gives the first instance. Off, only admins create users, in the console. Like the rest of the first instance,
  later changes go through the console (the instance's login settings).
- **Pod Security `restricted`:** the pods run as non-root users (Zitadel as the image's `1000`, the login UI as the
  image's `1001`), with read-only root filesystems (`/tmp` is an emptyDir) and without API tokens.
  `enableServiceLinks: false`: Zitadel reads every `ZITADEL_*` variable as configuration, and Kubernetes would set
  `ZITADEL_PORT=tcp://...` for the Service `zitadel`.
- **NetworkPolicies, applied first:** the ingress controller reaches Zitadel (8080) and the login UI (3000), and the
  pods of the namespace reach each other (login UI → Zitadel). Nothing else gets in. Zitadel reaches the shared
  PostgreSQL through that one's NetworkPolicy, which lets in the pods that carry the label
  `autobott-k8s/postgres-client`, in any namespace (Zitadel's pod does).
- **No usage reports:** Zitadel's service ping to zitadel.com is off.
- **Not set up:** email. Zitadel sends verification and password-reset emails only once an SMTP server is set in the
  console. No Redis cache (Zitadel's default).
- **Removing it:** `k8s_zitadel.state: absent`. The namespace helper deletes the namespace first, with the pods, the
  Secrets, the login UI's key and the route (its owner check refuses a namespace of another role before anything
  goes); then the PostgreSQL helper, with no database, deletes the login's and the database's objects (they are
  `retain`, so the database `zitadel` and its login stay in the shared PostgreSQL with the data, and so does
  the login's password). None of the other settings are checked then. Set back to `present`,
  with the same masterkey, the helper takes the database over again with the same password, and Zitadel finds its
  instance. To give the database up for good, drop it by hand.

Checked on the vagrant VM on 2026-11-06 (history: db-operator made the database then, before the PostgreSQL helper; not
run again since):

- **Deploy** (`make vagrant-run VER=13-k3s TAG=k8s-zitadel`): `failed=0`. `Database/zitadel` reports `status.status: true`; the
  Secret `zitadel-postgres` has `POSTGRES_DB` and `POSTGRES_USER` `zitadel-zitadel`, `POSTGRES_HOST`
  `postgres-rw.postgres.svc`, `POSTGRES_PORT` `5432` (so the Go templates reached the cluster as they were, and
  db-operator filled them in) and `POSTGRES_PASSWORD`. `zitadel` and `login` are `1/1`; the discovery URL answers 200;
  the init container verified its schemas without an admin. `\l` shows `zitadel-zitadel` owned by `db-operator`.
- **Removal guard:** with `Database/zitadel` present, a dry run of `state: absent` for `foundation/postgres` fails with
  "Apps are still deployed on the shared PostgreSQL: their Database objects (zitadel/zitadel) ...".
- **Removed and deployed again keeps the data:** before removal the eventstore held 618 events of the one instance
  `398418598340638992` (plus 363 system events). `state: absent` took 29 s, the namespace was deleted completely (no
  `Terminating`), `\l` still listed `zitadel-zitadel`. After the new deploy: the same instance with the same 618 events
  (995 events in all, up from 981, so nothing was lost), exactly one `instance.added`, `org.added` and
  `user.human.added` event, and the setup only verified its migrations. So the instance came back, not a new one.
  Signing in as the first admin was not tried in that run (it needs a person).
- **Nothing left to change:** `--check --diff` gives `changed=0`.

## Configuration Reference

| Setting (`k8s_zitadel.*`) | Default | Purpose |
|---------------------------|---------|---------|
| `namespace` | `zitadel` | the namespace it makes and deploys into |
| `state` | `present` | `absent` deletes the database's objects (the data stays) and the namespace |
| `version` | `v4.20.0` | image tag of Zitadel and of the login UI |
| `secrets.masterkey` | `""` | required, inventory secrets; exactly 32 characters |
| `first_instance.org_name` | `ZITADEL` | organization of the first admin |
| `first_instance.admin` | `username: zitadel-admin` | `{username, password, first_name, last_name, email}`; `password` required, inventory secrets |
| `first_instance.registration` | `false` | self-registration on the login page |
| `https_port` | `k8s.ingress.https_port` (`443`) | port of Zitadel's URLs |
| `route.host` | `zitadel.k3s.localhost` | Zitadel's one host: its route's, and its `ExternalDomain` |
| `route.tls` | `host` | its certificate: `host` (from `k8s.tls.issuer`) or `"off"` |
| `route.link`, `route.title` | `true`, `Zitadel` | its entry on the front page (a link to `/ui/console/`) |
| `resources`, `login_resources` | 50m / 256Mi, 1Gi limit; 10m / 128Mi, 512Mi limit | `resources` also for the init container |

Its login and database on the shared PostgreSQL are named `zitadel`, whatever the namespace.

| File | Purpose |
|------|---------|
| `templates/zitadel.yaml.j2` | Zitadel's configuration, without secrets (in the ConfigMap, with the login UI's public key) |
| `templates/steps.yaml.j2` | the first instance, with the admin's password (in the Secret `zitadel`) |
| `templates/secret.yaml.j2` | `zitadel` (masterkey, first instance), `login` (key, cookie secret) |
| `templates/deployment.yaml.j2` | `zitadel` (with its init container; both read the database login from the PostgreSQL helper's Secret `zitadel-postgres`) and `login` |
| `templates/service.yaml.j2` | `zitadel:8080` (h2c), `login:3000` |
| `templates/netpol.yaml.j2` | the NetworkPolicies |
