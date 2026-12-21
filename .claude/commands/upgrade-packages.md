---
name: upgrade-packages
description: Bump pinned upstream package versions across roles to their latest release and refresh the download hashes. Use when the user wants to update pinned dependencies / checksums in the Ansible roles ("upgrade packages", "bump versions", "update checksums").
argument-hint: "[role ...]  (optional: limit to one or more role names, e.g. authelia prometheus; default = all)"
---

# Upgrade pinned package versions

Walk the roles that pin an upstream artifact to a specific version, bump each to its
latest upstream release, and — for the roles that verify a download hash — fetch the new
artifact and refresh the checksum.

Run **automatically**: apply every available upgrade without pausing for confirmation.
The result is meant to be reviewed as a **PR diff**, so correctness of the edits matters
more than interactivity. Do **not** commit or push (see [Finish](#finish)).

`$ARGUMENTS` — if given, restrict to the named role(s) (match on the role directory name,
e.g. `authelia`, `prometheus`, `etnafinance`). If empty, process every role below.

## Preflight

1. **Branch guard.** Run `git status`. If on `main`/`master`, stop and ask the user for a
   branch — this repo forbids committing to main. Otherwise continue (edits only; no commit).
2. **Tools.** Requires `gh` (public GitHub API — works even though `gh auth` points at the
   corp host), `curl`, `sha256sum`, `sha1sum`, `sha512sum` (maven), and `jq`. Network access
   is required.
3. Work from the repo root (`git rev-parse --show-toplevel`).

## How pinning works here (the Authelia pattern)

Most roles follow the shape in `roles/web-base/authelia`:

- `roles/<cat>/<role>/defaults/main.yaml` has a scalar `version:` under the
  `<role>_defaults:` dict, **and** a top-level `<role>_checksums:` map of
  `"<version>": "<hash>"`.
- `roles/<cat>/<role>/tasks/main.yaml` downloads the artifact with `ansible.builtin.get_url`
  and verifies it via `checksum: "<algo>:{{ <role>_checksums[..version] }}"`.

So an upgrade is: **bump `version:` → download the new artifact → compute its hash →
append a new `"<version>": "<hash>"` entry to the checksums map.**

## The other pattern: per-tool version catalogs (the catalogue roles)

The `roles/tools/dev-*` roles (dev-ai, dev-generic, dev-go, dev-java, dev-k8s, dev-node), the
`roles/desktop/gui-apps` apps (freecad, jellium-desktop, pcsx2) and `roles/desktop/vbox-guest` do
**not** follow the Authelia shape. Each tool in the role has its own pair of top-level vars
in `defaults/main.yaml`:

- `<tool>_default_version` — the scalar version installed when the tool is selected without
  an explicit pin. **This is the field you bump.**
- `<tool>_versions:` — the checksum lookup, in one of three shapes:
  - a **per-architecture map** `"<version>": { amd64: "<hash>", arm64: "<hash>" }` for tools
    that ship CPU-specific builds. The role resolves the host's Debian arch name into
    `<role>_arch` (via `<role>_arch_names`) and verifies via
    `checksum: "<algo>:{{ <tool>_versions[<tool>_version][<role>_arch] }}"`.
  - a **flat map** `"<version>": "<hash>"` for arch-independent artifacts (jenv, maven, nvm,
    pcsx2, vbox-guest), verified via `checksum: "<algo>:{{ <tool>_versions[<tool>_version] }}"`.
  - a **per-release map** `"<version>": { trixie: "<hash>", resolute: "<hash>" }` for a .deb
    built per Debian/Ubuntu release (jellium-desktop).
  - a **url + hash map** `"<version>": { url: "<url>", sha256: "<hash>" }` when the asset name
    cannot be templated from the version (freecad).
  - a plain **allow-list** of version strings with no hash (golang).

So an upgrade here is: **bump `<tool>_default_version` → download the new artifact (for a
per-architecture tool, the build for every architecture already in the catalog) → append a
new entry to `<tool>_versions` with a hash for each of them (keep the old entries — the
catalog is an allow-list, existing pins stay valid).** For the allow-list tools, just prepend
the new version string; there is no hash. See [Tier 1b](#tier-1b--per-tool-version-catalogs).

## Per-role procedure

For each in-scope role:

1. **Current version** — read the `version:` value from `defaults/main.yaml` (exact string,
   note quoting).
2. **Latest version** — query upstream (see the [reference table](#tier-1--auto-bump--refresh-hash)
   for the exact command + how to transform the upstream tag into the string this role stores).
3. **Compare.** If latest == current → record "up to date", skip. Only ever move forward.
4. **Refresh the hash (Tier 1 only)** — build the real artifact URL by taking the role's own
   `get_url` `url:` and substituting the new version (the table lists the resolved template as
   `V` = new stored version). Then:
   ```bash
   f=$(mktemp)
   curl -fSL "<artifact-url-for-new-version>" -o "$f"
   sha256sum "$f" | awk '{print $1}'   # or sha1sum for stash
   ```
   If the download 404s, the filename/tag convention changed upstream — **do not guess**;
   record the role as "failed: URL changed" and move on.
5. **Edit `defaults/main.yaml`** with the Edit tool:
   - Set `version:` to the new value, **preserving the role's quoting** (some quote it,
     some don't — match what's there).
   - **Append** `  "<new-version>": "<hash>"` to the `<role>_checksums:` map. Keep existing
     entries (history is intentionally retained — aether/etnafinance/stash keep several).
     Match the existing indent (2 spaces) and the `"key": "value"` quoting.
6. Record the result for the summary.

### Editing rules (apply to every edit)

- **Preserve style**: quoting of the `version:` value and the checksum entries must match the
  surrounding lines.
- **Append, don't replace**: add the new checksum entry after the existing ones.
- **Clean hashes only**: a sha256 is exactly 64 hex chars, a sha1 exactly 40. Emit only the
  hash — no trailing characters. (Some existing entries in the repo have stray trailing dots,
  e.g. grafana `12.0.2`, etnafiance `0.9.3` — a latent bug; do not copy that pattern, and if
  you touch such a role you may fix the malformed current entry.)
- **Version-string format** = whatever makes the role's `url:` template resolve to the real
  tag. If the template is `.../download/v{{version}}/...` store **without** the leading `v`;
  if it's `.../download/{{version}}/...` store the tag **as-is**. The table encodes this.

## Tier 1 — auto-bump + refresh hash

All follow the Authelia pattern. Checksum algo is **sha256 unless noted**. `V` = the new
stored version (after the tag transform).

| Role (dir) | version key | checksum map var | algo | latest command | tag → stored | artifact URL (with `V`) |
|---|---|---|---|---|---|---|
| web-base/authelia | `authelia_defaults.version` | `authelia_checksums` | sha256 | `gh api repos/authelia/authelia/releases/latest --jq .tag_name` | strip `v` | `https://github.com/authelia/authelia/releases/download/vV/authelia-vV-linux-amd64.tar.gz` |
| base-services/borg | `borg_defaults.version` | `borg_checksums` | sha256 | `gh api repos/borgbackup/borg/releases/latest --jq .tag_name` | as-is (no `v`) | `https://github.com/borgbackup/borg/releases/download/V/borg-linux-glibc236` |
| k8s/k3s | `k3s_defaults.version` | `k3s_checksums` | sha256 | see k3s note below | strip `v` (`v1.35.1+k3s1` → `1.35.1+k3s1`) | `https://github.com/k3s-io/k3s/releases/download/vV/k3s` with `+` written as `%2B` — hash from the sidecar: `curl -fsSL https://github.com/k3s-io/k3s/releases/download/vV/sha256sum-amd64.txt \| awk '$2=="k3s"{print $1}'` (no download needed) |
| servarr/whisparr | `whisparr_defaults.version` | `whisparr_checksums` | sha256 | `gh api repos/Whisparr/Whisparr/releases/latest --jq .tag_name` | strip `v` (`v2.3.0-release.455` → `2.3.0-release.455`) | `https://github.com/Whisparr/Whisparr/releases/download/vV/Whisparr.V.linux-x64.tar.gz` |
| monitoring/alertmanager | `alertmanager_defaults.version` | `alertmanager_checksums` | sha256 | `gh api repos/prometheus/alertmanager/releases/latest --jq .tag_name` | strip `v` | `https://github.com/prometheus/alertmanager/releases/download/vV/alertmanager-V.linux-amd64.tar.gz` |
| monitoring/grafana | `grafana_defaults.version` | `grafana_checksums` | sha256 | `gh api repos/grafana/grafana/releases/latest --jq .tag_name` | strip `v` | `https://dl.grafana.com/oss/release/grafana-V.linux-amd64.tar.gz` |
| monitoring/node_exporter | `node_exporter_defaults.version` | `node_exporter_checksums` | sha256 | `gh api repos/prometheus/node_exporter/releases/latest --jq .tag_name` | strip `v` | `https://github.com/prometheus/node_exporter/releases/download/vV/node_exporter-V.linux-amd64.tar.gz` |
| monitoring/prometheus | `prometheus_defaults.version` | `prometheus_checksums` | sha256 | `gh api repos/prometheus/prometheus/releases/latest --jq .tag_name` | strip `v` | `https://github.com/prometheus/prometheus/releases/download/vV/prometheus-V.linux-amd64.tar.gz` |
| servarr/kavita | `kavita_defaults.version` | `kavita_checksums` | sha256 | `gh api repos/Kareadita/Kavita/releases/latest --jq .tag_name` | strip `v` | `https://github.com/Kareadita/Kavita/releases/download/vV/kavita-linux-x64.tar.gz` |
| servarr/stash | `stash_defaults.version` | `stash_checksums` | **sha1** | `gh api repos/stashapp/stash/releases/latest --jq .tag_name` | strip `v` | `https://github.com/stashapp/stash/releases/download/vV/stash-linux` |
| servarr/xbvr | `xbvr_defaults.version` | `xbvr_checksums` | sha256 | `gh api repos/xbapps/xbvr/releases/latest --jq .tag_name` | as-is (no `v`) | `https://github.com/xbapps/xbvr/releases/download/V/xbvr_V_linux_x86_64.tar.gz` |
| webservices/aether | `aether_defaults.version` | `aether_checksums` | sha256 | `gh api repos/aether-music-player/aether-server/releases/latest --jq .tag_name` | strip `v` | `https://github.com/aether-music-player/aether-server/releases/download/vV/aether_V_linux_amd64_v3.deb` |
| webservices/dashi | `dashi_defaults.version` | `dashi_checksums` | sha256 | `gh api repos/andresbott/dashi/releases/latest --jq .tag_name` | strip `v` | `https://github.com/andresbott/dashi/releases/download/vV/dashi_Linux_x86_64_v3.zip` |
| webservices/etnafinance | `etnafiance_defaults.version` ⚠ | `etnafiance_checksums` ⚠ | sha256 | `gh api repos/andresbott/etna-finance/releases/latest --jq .tag_name` | strip `v` | `https://github.com/andresbott/etna-finance/releases/download/vV/etna-finance_Linux_x86_64_v3.zip` |
| webservices/fe26 | `fe26_defaults.version` | `fe26_checksums` | sha256 | `gh api repos/AndresBott/Fe26/releases/latest --jq .tag_name` | as-is (no `v`) | `https://github.com/AndresBott/Fe26/releases/download/V/fe26-linux-amd64` |
| webservices/phpmyadmin | `phpmyadmin_defaults.version` | `phpmyadmin_checksums` | sha256 | `gh api repos/phpmyadmin/phpmyadmin/releases/latest --jq .tag_name` | `RELEASE_5_2_3` → `5.2.3` (drop `RELEASE_`, `_`→`.`) | `https://files.phpmyadmin.net/phpMyAdmin/V/phpMyAdmin-V-all-languages.zip` |

> **k3s: one minor version at a time.** The role refuses to skip a Kubernetes minor version
> (1.34 → 1.35 → 1.36) and refuses to go back one. So never take `releases/latest` blindly:
> take the newest **stable** patch of the **current** minor, and only if the current minor has
> none, the newest stable patch of the **next** minor. Stable tags have no `-rc`. List them with
> `gh release list -R k3s-io/k3s --exclude-pre-releases --limit 200 --json tagName -q '.[].tagName'`
> and filter on `v1.<minor>.`. Flag a minor bump in the summary as needing review.

> ⚠ **etnafinance uses a misspelled variable prefix** (`etnafiance_`) throughout its role.
> The role dir is `etnafinance` but the vars are `etnafiance_defaults` / `etnafiance_checksums`
> / `etnafiance_config`. Edit the misspelled names — do not "correct" them here.

**mediawiki (report-only).** `roles/webservices/mediawiki` is also a checksums-map role
(`mediawiki_defaults.version`, `mediawiki_checksums`, sha256, tarball at
`https://releases.wikimedia.org/mediawiki/<MAJOR.MINOR>/mediawiki-V.tar.gz`), **but do not
auto-bump it.** A MediaWiki bump also needs matching `mediawiki_mobile_frontend_file` and
`mediawiki_minerva_skin_file` entries plus the corresponding extension/skin tarballs
committed into the role's `files/` (the download links from ExtensionDistributor expire and
the filenames embed a snapshot hash). It is also LTS-pinned (1.43 is an LTS line). Report
current vs. latest and leave it for a human.

### Worked example (authelia)

```bash
cur=4.39.4
tag=$(gh api repos/authelia/authelia/releases/latest --jq .tag_name)   # e.g. v4.39.22
new=${tag#v}                                                            # 4.39.22
f=$(mktemp)
curl -fSL "https://github.com/authelia/authelia/releases/download/v${new}/authelia-v${new}-linux-amd64.tar.gz" -o "$f"
sha256sum "$f" | awk '{print $1}'                                       # -> the new hash
```
Then edit `roles/web-base/authelia/defaults/main.yaml`: set `version: 4.39.22` and append
`  "4.39.22": "<hash>"` to `authelia_checksums:`.

## Tier 1b — per-tool version catalogs

The [per-tool catalog pattern](#the-other-pattern-per-tool-version-catalogs-the-catalogue-roles):
bump `<tool>_default_version`, append the `"<V>"` entry to `<tool>_versions`. Algo is
**sha256 unless noted**. `V` = the new stored version (after the tag transform). Rows whose
URL has a `{amd64-name,arm64-name}` group are **per-architecture**: hash the build for each
alternative and store them as `"<V>": { amd64: "<hash>", arm64: "<hash>" }` (the first
alternative is the `amd64` build, the second the `arm64` one).

| Role (dir) | version key | catalog var | algo | latest command | tag → stored | artifact URL (with `V`) |
|---|---|---|---|---|---|---|
| tools/dev-ai | `herdr_default_version` | `herdr_versions` | sha256 | `gh api repos/herdrdev/herdr/releases/latest --jq .tag_name` | strip `v` | `https://github.com/herdrdev/herdr/releases/download/vV/herdr-linux-{x86_64,aarch64}` |
| tools/dev-ai | `claude_code_default_version` | `claude_code_versions` | sha256 | `curl -s <claude_code_base_url>/stable` | as-is (no `v`) | binary: `<claude_code_base_url>/V/linux-{x64,arm64}/claude` — hashes from the manifest: `curl -s <claude_code_base_url>/V/manifest.json \| jq -r '.platforms["linux-x64"].checksum, .platforms["linux-arm64"].checksum'` (no download needed). Use the `stable` channel, not `latest`. |
| tools/dev-ai | `copilot_cli_default_version` | `copilot_cli_versions` | sha256 | `gh api repos/github/copilot-cli/releases/latest --jq .tag_name` | strip `v` | `https://github.com/github/copilot-cli/releases/download/vV/copilot-linux-{x64,arm64}.tar.gz` (sidecar: `SHA256SUMS.txt`) |
| tools/dev-ai | `copilot_desktop_default_version` | `copilot_desktop_versions` | sha256 | `gh api repos/github/app/releases/latest --jq .tag_name` | strip `v` | `https://github.com/github/app/releases/download/vV/GitHub-Copilot-linux-{x64,arm64}.deb` — ~450 MB each; hashes from the release API: `gh api repos/github/app/releases/tags/vV --jq '.assets[] \| select(.name \| test("linux-.*deb$")) \| .name + " " + .digest'` (no download needed) |
| tools/dev-ai | `openchamber_default_version` | `openchamber_versions` | sha256 | `gh api repos/openchamber/openchamber/releases/latest --jq .tag_name` | strip `v` | `https://github.com/openchamber/openchamber/releases/download/vV/OpenChamber-V-linux-{amd64,arm64}.deb` — ~160 MB each; hashes from the release API: `gh api repos/openchamber/openchamber/releases/tags/vV --jq '.assets[] \| select(.name \| endswith(".deb")) \| .name + " " + .digest'` (no download needed) |
| tools/dev-generic | `vault_default_version` | `vault_versions` | sha256 | `curl -s https://api.releases.hashicorp.com/v1/releases/vault/latest \| jq -r .version` | as-is (no `v`) | `https://releases.hashicorp.com/vault/V/vault_V_linux_{amd64,arm64}.zip` |
| tools/dev-generic | `databricks_cli_default_version` | `databricks_cli_versions` | sha256 | `gh api repos/databricks/cli/releases/latest --jq .tag_name` | strip `v` | `https://github.com/databricks/cli/releases/download/vV/databricks_cli_V_linux_{amd64,arm64}.zip` (sidecar: `databricks_cli_V_SHA256SUMS`) |
| tools/dev-go | `goreleaser_default_version` | `goreleaser_versions` | sha256 | `gh api repos/goreleaser/goreleaser/releases/latest --jq .tag_name` | strip `v` | `https://github.com/goreleaser/goreleaser/releases/download/vV/goreleaser_V_{amd64,arm64}.deb` |
| tools/dev-go | `nfpm_default_version` | `nfpm_versions` | sha256 | `gh api repos/goreleaser/nfpm/releases/latest --jq .tag_name` | strip `v` | `https://github.com/goreleaser/nfpm/releases/download/vV/nfpm_V_{amd64,arm64}.deb` |
| tools/dev-go | `golangci_lint_default_version` | `golangci_lint_versions` | sha256 | `gh api repos/golangci/golangci-lint/releases/latest --jq .tag_name` | strip `v` | `https://github.com/golangci/golangci-lint/releases/download/vV/golangci-lint-V-linux-{amd64,arm64}.deb` |
| tools/dev-java | `jenv_default_version` | `jenv_versions` | sha256 | `gh api repos/jenv/jenv/releases/latest --jq .tag_name` | as-is (no `v`) | `https://github.com/jenv/jenv/archive/refs/tags/V.tar.gz` |
| tools/dev-java | `maven_default_version` | `maven_versions` | **sha512** | see maven note below | as-is (no `v`) | `https://archive.apache.org/dist/maven/maven-3/V/binaries/apache-maven-V-bin.tar.gz` |
| tools/dev-k8s | `kubectl_default_version` | `kubectl_versions` | sha256 | `curl -sL https://dl.k8s.io/release/stable.txt` | as-is (**with** `v`) | binary: `https://dl.k8s.io/release/V/bin/linux/{amd64,arm64}/kubectl` — hash from sidecar: `curl -sL https://dl.k8s.io/release/V/bin/linux/<arch>/kubectl.sha256` (no download needed). NB: the legacy `storage.googleapis.com/kubernetes-release/...` host no longer serves new releases — use `dl.k8s.io`. |
| tools/dev-k8s | `kubelogin_default_version` | `kubelogin_versions` | sha256 | **held on the v0.1 line** — latest stable v0.1.x only: `gh release list -R Azure/kubelogin --exclude-pre-releases --limit 200 --json tagName -q '[.[].tagName \| select(startswith("v0.1."))] \| first'` (never move to v0.2+ unless the user asks) | as-is (**with** `v`) | `https://github.com/Azure/kubelogin/releases/download/V/kubelogin-linux-{amd64,arm64}.zip` |
| tools/dev-k8s | `k9s_default_version` | `k9s_versions` | sha256 | `gh api repos/derailed/k9s/releases/latest --jq .tag_name` | as-is (**with** `v`) | `https://github.com/derailed/k9s/releases/download/V/k9s_Linux_{amd64,arm64}.tar.gz` |
| tools/dev-node | `nvm_default_version` | `nvm_versions` | sha256 | `gh api repos/nvm-sh/nvm/releases/latest --jq .tag_name` | strip `v` | `https://raw.githubusercontent.com/nvm-sh/nvm/vV/install.sh` |
| desktop/vscodium | `vscodium_defaults.version` | `vscodium_versions` | sha256 | `gh api repos/VSCodium/vscodium/releases/latest --jq .tag_name` | as-is (no `v`) | `https://github.com/VSCodium/vscodium/releases/download/V/codium_V_{amd64,arm64}.deb` — hashes from the release API: `gh api repos/VSCodium/vscodium/releases/tags/V --jq '.assets[] \| select(.name \| endswith(".deb")) \| .name + " " + .digest'` (no download needed). Also bump its extensions, see below. |
| desktop/gui-apps | `freecad_default_version` | `freecad_versions` (url + sha256) | sha256 | `gh api repos/FreeCAD/FreeCAD/releases/latest --jq .tag_name` | as-is (no `v`) | the asset name embeds a non-derivable conda/py suffix: list the assets with `gh api repos/FreeCAD/FreeCAD/releases/tags/V --jq '.assets[] \| select(.name \| test("Linux-x86_64.*AppImage$")) \| .browser_download_url + " " + .digest'` and add `"V": { url: "<url>", sha256: "<hash>" }` |
| desktop/gui-apps | `jellium_desktop_default_version` | `jellium_desktop_versions` (per release) | sha256 | `gh api repos/andresbott/jellium-desktop/releases/latest --jq .tag_name` | strip `v` | `https://github.com/andresbott/jellium-desktop/releases/download/vV/jellium-desktop_V_<release>_amd64.deb` for each `<release>` key already in the catalog (`trixie`, `resolute`); hashes from the release API: `gh api repos/andresbott/jellium-desktop/releases/tags/vV --jq '.assets[] \| .name + " " + .digest'`. Store `"V": { trixie: "<hash>", resolute: "<hash>" }`; a release without a .deb is a **failed** row. |
| desktop/vbox-guest | `vbox_guest_version` | `vbox_guest_versions` | sha256 | `curl -fsSL https://download.virtualbox.org/virtualbox/LATEST-STABLE.TXT` | as-is | `https://download.virtualbox.org/virtualbox/V/VBoxGuestAdditions_V.iso` — hash from the sidecar: `curl -fsSL https://download.virtualbox.org/virtualbox/V/SHA256SUMS \| awk '$2=="*VBoxGuestAdditions_V.iso"{print $1}'` (no download needed). See the vbox-guest note below. |

Special cases inside the catalogue roles:

- **Release-API digests** (`.digest`) come as `sha256:<hash>`: store only the 64-hex part.
- **vbox-guest (desktop/vbox-guest).** The Guest Additions should stay at (or close to) the
  VirtualBox version of the hosts, which install `virtualbox_defaults.package` from
  `desktop/gui-apps` (an apt major, e.g. `virtualbox-7.2`). Only bump within that major; if
  `LATEST-STABLE.TXT` is a newer major, keep the newest release of the current major
  (`curl -fsSL https://download.virtualbox.org/virtualbox/ | grep -oE 'href="7\.2\.[0-9]+/"'`)
  and report the new major under the virtualbox entry in [Tier 3](#tier-3--special-case).
- **freecad (desktop/gui-apps).** Upstream jumped from the 1.0.x line to `26.x`, so
  the asset name and the AppImage layout may differ. Treat a scheme or major change as needing review and flag it in the summary.

- **golang (dev-go), allow-list, no hash.** `golang_default_version` + `golang_versions` is a
  plain YAML **list** of version strings (Go is fetched via godeb from Google, so there is no
  sha we control). Bump `golang_default_version` and **prepend** the new version to the
  `golang_versions` list. Latest: `curl -s 'https://go.dev/VERSION?m=text' | head -1` → strip
  the `go` prefix (`go1.27.1` → `1.27.1`). The separate `golang_godeb_sha256` is a fixed
  installer pin — leave it.
- **maven (dev-java), maven-3 line only.** `maven_base_url` pins the `maven-3` line, so only
  ever bump within 3.x — **do not** jump to Maven 4 (a different line/base_url). Latest 3.x:
  `curl -s https://repo1.maven.org/maven2/org/apache/maven/apache-maven/maven-metadata.xml | grep -oE '<version>3[^<]*</version>' | grep -vE 'alpha|beta|rc' | tail -1`.
  sha512 via the sidecar: `curl -s <artifact-url>.sha512`.
- **vault (dev-generic), non-GitHub + major jumps.** The HashiCorp releases API can return a
  new **major** version (e.g. 1.x → 2.x). Confirm it's GA first —
  `curl -s https://api.releases.hashicorp.com/v1/releases/vault/<V> | jq .is_prerelease`
  must be `false` — and **flag any major jump** in the summary as needing review.
- **vscodium extensions (desktop/vscodium).** Every extension in
  `vscodium_extension_versions` (`<publisher>.<name>` → version → sha256) is in scope: append the new
  version there. Then bump it in `vscodium_defaults.extensions` (the default extensions and the commented
  example) and in the test inventory (`inventory/host_vars/*/desktop.yaml`).
  Newest **stable** version — the plain `/api/<publisher>/<name>` endpoint can return a pre-release:
  `curl -s 'https://open-vsx.org/api/-/query?extensionId=<publisher>.<name>&includeAllVersions=true&size=100' | jq -r '[.extensions[] | select((.preRelease | not) and .targetPlatform == "universal")] | max_by(.timestamp) | .version, .engines.vscode, (.dependencies[] | .namespace + "." + .extension)'`.
  Its `engines.vscode` must accept the pinned VSCodium version, and every dependency it prints must be
  in the catalog too. Hash:
  `curl -sL https://open-vsx.org/api/<publisher>/<name>/V/file/<publisher>.<name>-V.sha256`.
  A `sha256` that is a mapping (`amd64` / `arm64`) pins the native builds; keep it a mapping, hashes:
  `curl -sL https://open-vsx.org/api/<publisher>/<name>/<P>/V/file/<publisher>.<name>-V@<P>.sha256`
  with `<P>` = `linux-x64` / `linux-arm64`. If an extension with a plain `sha256` gains a `linux-x64`
  build, change its entry to a mapping.
  An extension in `vscodium_extension_github_repos` is not on Open VSX. Version (strip `v`) and hash:
  `gh api repos/<owner>/<repo>/releases/latest --jq '.tag_name, (.assets[] | .name + " " + .digest)'`.
- **kubectl/kubelogin/k9s** store the tag **with** its leading `v` (the URL template uses
  `{{ version }}` directly, not `v{{ version }}`).

## Tier 2 — version-only (bump version, no hash to verify)

These pin a version but do not verify a checksum. Bump the version field, **preserving its
quoting and its `v` prefix (or lack of one)**. No hashing needed, except the docker digest
noted below.

| Role (dir) | version key | latest command | tag → stored |
|---|---|---|---|
| base/smartd (nanoSmart) | `smartd_defaults.nanoSmart.version` | `gh api repos/ansible-autobott/nanoSmart/releases/latest --jq .tag_name` | as-is (**with** `v`) |
| base-services/goback | `goback_defaults.version` | `gh api repos/andresbott/goback/releases/latest --jq .tag_name` | strip `v` |
| base-services/borgmatic (pip) | `borgmatic_defaults.version` | `curl -s https://pypi.org/pypi/borgmatic/json \| jq -r .info.version` | as-is |
| webservices/radicale (pip) | `radicale_defaults.version` | `curl -s https://pypi.org/pypi/radicale/json \| jq -r .info.version` | as-is |
| tools/cli-apps (yt-dlp) | `ytdlp_defaults.version` | `gh api repos/yt-dlp/yt-dlp/releases/latest --jq .tag_name` | as-is (date tag, e.g. `2026.12.12`) |
| tools/dev-ai (mcp-inspector, npm) | `mcp_inspector_default_version` | `npm view @modelcontextprotocol/inspector version` | as-is |
| webservices/homepage (docker) | `homepage_defaults.version` | `gh api repos/gethomepage/homepage/releases/latest --jq .tag_name` | as-is (**with** `v`) |
| webservices/mealie (docker) | `mealie_defaults.version` | `gh api repos/mealie-recipes/mealie/releases/latest --jq .tag_name` | as-is (**with** `v`) |
| webservices/immich (docker) | `immich_defaults.version` | `gh api repos/immich-app/immich/releases/latest --jq .tag_name` | as-is (**with** `v`) |
| webservices/docmost (docker, digest) | `docmost_defaults.version` | `gh api repos/docmost/docmost/releases/latest --jq .tag_name` | strip `v`, then append `@<digest>` (see below) |

- **borgmatic** must stay compatible with the borg it drives (`borg_defaults.version`, borg 1.x
  vs 2.x). Read the borgmatic changelog for a dropped borg version before bumping, and flag a
  borgmatic major bump in the summary.
- **immich** often ships breaking changes (compose or DB migrations). Bump within the current
  minor freely; for a new minor, read its release notes and flag "breaking changes" in the
  summary if they mention any. Never touch the redis / pgvecto-rs images here (see Tier 3).
- **docmost pins tag + digest** (`0.21.0@sha256:<digest>`). Get the digest of the new tag's
  multi-arch index from Docker Hub without pulling:
  ```bash
  T=$(curl -s "https://auth.docker.io/token?service=registry.docker.io&scope=repository:docmost/docmost:pull" | jq -r .token)
  curl -sI -H "Authorization: Bearer $T" \
    -H "Accept: application/vnd.oci.image.index.v1+json" \
    -H "Accept: application/vnd.docker.distribution.manifest.list.v2+json" \
    https://registry-1.docker.io/v2/docmost/docmost/manifests/V | grep -i docker-content-digest
  ```
  Store `V@sha256:<digest>`.

> **Note:** kubectl/kubelogin/k9s now live in `tools/dev-k8s` (per-tool catalogs, hashed) —
> see [Tier 1b](#tier-1b--per-tool-version-catalogs), not here. They were
> moved out of `cli-apps` when the desktop apps were split into the `dev-*` roles.

## Tier 3 — special-case

- **web-base/caddy** — built from source. Bump both:
  - `caddy_defaults.caddy_version` (stored **with** `v`) ←
    `gh api repos/caddyserver/caddy/releases/latest --jq .tag_name`.
  - `caddy_defaults.go_version` (bare, no `go` prefix) ←
    `curl -fsSL 'https://go.dev/VERSION?m=text' | head -1` (e.g. `go1.27.1`) with the `go`
    stripped → `1.27.1`.
- **desktop/linux-desktop (Hack Nerd Font)** — pinned in
  `roles/desktop/linux-desktop/defaults/main.yaml` as top-level `nerd_font_version` (shared
  Nerd Fonts release tag, **with** `v`) + `nerd_font_hack_sha256` (per-font); also not seen
  by the `_checksums:` grep. Latest:
  `gh api repos/ryanoasis/nerd-fonts/releases/latest --jq .tag_name`. Hash the per-font asset:
  `curl -fSL https://github.com/ryanoasis/nerd-fonts/releases/download/V/Hack.tar.xz -o "$f"; sha256sum "$f"`.
  Bump `nerd_font_version` and update the hash.
- **desktop/linux-desktop (input-remapper)** — same single-pin shape: top-level
  `input_remapper_version` (no `v`) + `input_remapper_sha256`. Latest:
  `gh api repos/sezanzeb/input-remapper/releases/latest --jq .tag_name` (as-is). Hash:
  `curl -fSL https://github.com/sezanzeb/input-remapper/releases/download/V/input-remapper-V.deb -o "$f"; sha256sum "$f"`.
  Bump `input_remapper_version` and **replace** `input_remapper_sha256`.
- **desktop/linux-kde (Twemoji font)** — same single-pin shape in
  `roles/desktop/linux-kde/defaults/main.yaml`: `twemoji_version` (**with** `v`) + `twemoji_sha256`.
  Latest: `gh api repos/mozilla/twemoji-colr/releases/latest --jq .tag_name`. Hash:
  `curl -fSL https://github.com/mozilla/twemoji-colr/releases/download/V/Twemoji.Mozilla.ttf -o "$f"; sha256sum "$f"`.
  Bump `twemoji_version` and **replace** `twemoji_sha256`.
- **desktop/gui-apps (virtualbox, apt major)** — `virtualbox_defaults.package` names an apt
  package per major (`virtualbox-7.2`); apt picks the newest build within it. List the majors
  Oracle publishes for Debian stable:
  `curl -s https://download.virtualbox.org/virtualbox/debian/dists/<stable-codename>/contrib/binary-amd64/Packages | grep -oE '^Package: virtualbox-[0-9.]+' | sort -V | tail -1`
  (the codename is `trixie` for Debian 13). If a newer major appears, bump `package` and flag
  it in the summary: a new major needs a kernel-module build check on the hosts and a matching
  `vbox_guest_version` major (see the vbox-guest note in Tier 1b).
- **tools/dev-ai (pi installer, report-only)** — `files/pi_install.sh` is a reviewed copy of
  `https://pi.dev/install.sh`. Compare: `curl -fsSL https://pi.dev/install.sh | diff -u roles/tools/dev-ai/files/pi_install.sh -`.
  If it differs, report "pi installer changed — needs review"; **never** replace the file
  automatically (a human must review the script).
- **Docker side images (report-only)** — `immich` (redis, pgvecto-rs) and `docmost` (postgres,
  redis) pin `tag@sha256:<digest>` directly in `templates/docker-compose.yml`. A database image
  bump can need a data migration, so report the image and its current tag only.
- **servarr/romm (report-only, known bug)** — `romm_defaults.version` is copied from docmost and
  is unused: the compose template runs `rommapp/romm:latest` and `mariadb:latest`. Report
  "romm not pinned" until the role is fixed; do not bump the unused value.
- **games/minecraft (report-only)** — `minecraft_defaults.version` + `jar_url` (the URL embeds
  an object hash). Latest release + jar come from Mojang's manifest; a server bump is a
  deliberate world/mod-compat decision and the `overviewer` block's `texture_url` tracks the
  MC minor. Report the latest release only:
  `curl -s https://launchermeta.mojang.com/mc/game/version_manifest_v2.json | jq -r .latest.release`.
- **desktop/gui-apps (pcsx2, report-only)** — `pcsx2_default_version` + `pcsx2_versions`
  (version → sha256), currently `v1.6.0`, the legacy 32-bit AppImage. Upstream moved to `v2.x`
  builds with a different asset name; do not auto-bump. Report only.
- **desktop/gui-apps (prusa-slicer, google-chrome, jdownloader)** — not pinned (installed from
  apt repos or a self-updating installer). Nothing to do.
- **security/lynis** — not pinned (pulls `master.tar.gz`). Nothing to do.

## Finish

1. Run `make lint` and confirm it passes; if it flags a file you edited, fix it.
2. **Do not commit or push.** Leave the working tree dirty for the user to review and open the
   PR. (Suggest a branch name like `chore/upgrade-packages` if they're still on `main`.)
3. Print a summary table so it can seed the PR body:

   | Role | Old → New | Hash | Status |
   |---|---|---|---|
   | authelia | 4.39.4 → 4.39.22 | sha256 updated | upgraded |
   | prometheus | 3.4.2 → 3.14.0 | sha256 updated | upgraded |
   | fe26 | 1.0.9 → 1.0.9 | — | up to date |
   | mediawiki | 1.43.0 → 1.44.1 | — | report-only (needs extensions) |
   | pcsx2 | v1.6.0 → v2.x | — | report-only (asset changed) |

   Group by outcome: **upgraded**, **up to date**, **report-only**, **failed** (with the reason,
   e.g. "URL 404 — filename convention changed").

## Discovery cross-check (catch new roles)

The tables are a snapshot. Before finishing, confirm no pinned role was missed — cover
**both** patterns (the Authelia `_checksums:` map *and* the dev-* `_versions:` /
`_default_version` catalogs):

```bash
grep -rlE '_checksums?:'                 roles/*/*/defaults/main.yaml   # Tier 1 (Authelia pattern)
grep -rlE '_versions:|_default_version:' roles/*/*/defaults/main.yaml   # Tier 1b (per-tool catalogs)
grep -rnE '^[a-z0-9_]+_(sha256|sha512|sha1):' roles/*/*/defaults/main.yaml   # single pins (Tier 3)
grep -rnE '^\s+([a-z_]+_)?version:'        roles/*/*/defaults/main.yaml   # version-only pins (Tier 2)
grep -rnE 'image:.*(@sha256|:[v0-9])'     roles/*/*/templates             # docker image pins
grep -rnE 'image:.*:latest'               roles/*/*/templates             # unpinned images (report)
```
The version-only grep also matches config fields that are not software versions (for example
a goback config schema `version: 1`); skip those. Every other hit must map to a row or bullet in
the tiers above. If a role turns up that isn't covered, derive its handling from its own files —
`checksum: "<algo>:..."` in `tasks/main.yaml` gives the algorithm, the `get_url` `url:` gives
the source and URL template — process it the same way, and flag it in the summary as
**newly discovered — verify**.
