# AutoBott
Ansible playbooks to manage self-hosted services on Debian servers  (_and basic debian desktop_)

## About:

Ansible-autbott allows to maintain several self-hosted services on debian based machines.
Minimal desktop functionality is also provided.

## Autobot includes:
* basic Debian management and security hardening
    * lynis repot
    * crowdsec
* Automate installation and configuration* of:
    * zfs
    * wireguard and tailscaile
    * authelia
    * samba (windows shared folders)
    * mariadb
* backup with borg and borgmatic
* monitoring: prometheus/grafana stack
* media: installation of jellifyn and kavita
* servarr: start your servarr stack.
* productivity:
    * homepage as main dashboard.
    * wikis: Docmost and mediawiki
    * Immich photo manager
* Kubernetes: a single-node k3s cluster, and apps deployed onto it (`roles/k8s`):
    * each app in its own namespace, with Pod Security enforced; `state: absent` removes an app (its data stays)
    * single sign-on with Authelia, and Zitadel as identity provider (OIDC, SAML)
    * TLS certificates from cert-manager: Let's Encrypt (DNS-01 with Cloudflare) or self-signed
    * a shared PostgreSQL (CloudNativePG) and a shared MariaDB (mariadb-operator), with a login and database per app
    * apps: the servarr stack, transmission, jellyfin, immich, docmost, aether, minecraft, shared hosting, and
      monitoring (Prometheus, Alertmanager, Grafana), with a front page that links them
    * dry runs with the diff of every changed resource (`--check --diff`)


### This is for you if:
* you want to have control of your setup but are fine with a set of sensible defaults.
* you want to host web-services and/or php-mariadb apps
* you are conformable opening an ssh connection on your VPS/Server
* you embrace (or accept) that you are running debian stable on your server/system

### This is NOT for you if:
* you want a Click UI to setup your infra (similar to synology)
* you don't have a basic understanding of the technologies involved: Ansible, git ( or don't want to learn them)

## Documentation

for detailed information check the [documentation](https://ansible-autobott.github.io/docs/)