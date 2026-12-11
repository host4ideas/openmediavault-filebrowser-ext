<p align="center">
  <a href="https://github.com/host4ideas/openmediavault-filebrowser-ext">
    <img src="docs/banner.svg" alt="openmediavault-filebrowser-ext — external URLs and proxy headers that survive Salt deployments" width="100%">
  </a>
</p>

<h1 align="center">openmediavault-filebrowser-ext</h1>

<p align="center">
  <strong>Public share links that stay public.</strong><br>
  A companion plugin for OpenMediaVault 8 that keeps your external URL and Caddy
  proxy headers in place after every File Browser Salt deployment.
</p>

<p align="center">
  <a href="https://www.openmediavault.org/"><img alt="OpenMediaVault 8.8.2+" src="https://img.shields.io/badge/OpenMediaVault-8.8.2%2B-0ea5e9?style=flat-square"></a>
  <a href="https://github.com/openmediavault/openmediavault/tree/master/deb/openmediavault-filebrowser"><img alt="File Browser 8.0.10+" src="https://img.shields.io/badge/FileBrowser-8.0.10%2B-14b8a6?style=flat-square"></a>
  <a href="https://www.debian.org/"><img alt="Debian package" src="https://img.shields.io/badge/Debian-package-a81d33?style=flat-square&logo=debian&logoColor=white"></a>
  <a href="LICENSE"><img alt="GPL-3.0-only" src="https://img.shields.io/badge/License-GPL--3.0--only-22c55e?style=flat-square"></a>
  <a href="https://github.com/host4ideas/openmediavault-filebrowser-ext/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/host4ideas/openmediavault-filebrowser-ext?style=flat-square&color=14b8a6"></a>
  <a href="https://github.com/host4ideas/openmediavault-filebrowser-ext/actions/workflows/tests.yml"><img alt="Tests" src="https://github.com/host4ideas/openmediavault-filebrowser-ext/actions/workflows/tests.yml/badge.svg"></a>
  <a href="https://github.com/host4ideas/openmediavault-filebrowser-ext/pulls"><img alt="PRs welcome" src="https://img.shields.io/badge/PRs-welcome-ec4899?style=flat-square"></a>
</p>

<p align="center">
  <a href="#the-problem">Problem</a> ·
  <a href="#the-fix">Fix</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#install">Install</a> ·
  <a href="#configuration">Configuration</a> ·
  <a href="#troubleshooting">Troubleshooting</a>
</p>

---

> [!NOTE]
> This is a companion to `openmediavault-filebrowser`, not a fork. It does not
> replace the official plugin and it does not edit the official Salt files.

## The problem

The official **Services > File Browser** plugin owns these files and rewrites
them on every deployment:

- `/var/lib/filebrowser/config.yaml`
- `/var/lib/filebrowser/Caddyfile`

Any custom `http.externalUrl` and `X-Forwarded-*` headers are wiped when Salt
runs. File Browser then derives public share links from the incoming request,
so a share link can become:

```text
http://homeomvnas/public/share/...
```

That points at the OMV Web UI instead of File Browser and ends in a 404.

## The fix

Turn the settings into a small, managed overlay that is applied **after** the
official state:

| | Without this plugin | With this plugin |
| :-- | :-- | :-- |
| Public share link | `http://homeomvnas/public/share/...` | `https://homeomvnas:3670/public/share/...` |
| `http.externalUrl` | missing after every deploy | enforced |
| Caddy `Host` | `{host}` | `{http.request.hostport}` |
| Caddy `X-Forwarded-Proto` | `{scheme}` | `https` |
| Survives official settings changes | ❌ | ✅ through the normal **Apply** flow |

## Features

| Feature | What it does |
| :-- | :-- |
| **Workbench UI** | Adds **Services > File Browser (Extended)** with a native OMV form page. |
| **External URL enforcement** | Writes `http.externalUrl` with scheme, host and optional port. |
| **Host/port preservation** | Sends `Host` and `X-Forwarded-Host` as `{http.request.hostport}`. |
| **HTTPS forwarding** | Sends `X-Forwarded-Proto: https` when Caddy sees plain HTTP. |
| **Extra YAML** | Deep-merges a top-level YAML mapping into `config.yaml`, e.g. `userDefaults` or `http.trustProxyHeaders`. |
| **Automatic reapply** | Marks the overlay dirty when the official File Browser settings change. |
| **Targeted restarts** | Restarts `filebrowser-app` only for config changes and `filebrowser-proxy` only for Caddyfile changes. |
| **Safe by design** | Idempotent helper, symlink refusal, atomic replacement, owner/mode preservation and two-stage YAML validation. |

## How it works

OMV does not offer a supported way to inject a state into another package's
Salt directory. Editing `/srv/salt/omv/deploy/filebrowser/` would be fragile
and would conflict with the Debian-owned files.

Instead, this plugin uses the OMV module orchestration:

```mermaid
sequenceDiagram
    autonumber
    actor Admin
    participant WB as Workbench
    participant ENG as omv-engined
    participant FB as filebrowser module
    participant EXT as filebrowserext module
    participant SALT as Salt
    participant PY as Python helper
    participant SVC as Podman services

    Admin->>WB: Save official File Browser settings
    WB->>ENG: Config::set(...)
    ENG-->>FB: mark dirty
    ENG-->>EXT: mark dirty via listener
    Admin->>WB: Apply
    WB->>ENG: Config::applyChanges()
    ENG->>SALT: deploy filebrowser
    SALT-->>SVC: regenerate files, restart pod
    ENG->>SALT: deploy filebrowserext
    SALT->>PY: --check / apply overlay
    PY-->>SVC: restart only changed units
```

Four details make it reliable:

1. **Deploy order.** `filebrowserext.inc` declares
   `deployAfter(): ['filebrowser']`. OMV's topological sort runs the official
   state first whenever both modules are dirty.
2. **Selective baseline reset.** Saving the extension page always marks
   `filebrowserext` dirty. If `enable` or `extra_yaml` changed, the RPC service
   also marks `filebrowser` dirty so a pristine baseline is generated and stale
   YAML keys disappear. URL-only or header-only changes patch the existing
   files directly, avoiding an unnecessary official redeploy.
3. **Change-aware restarts.** The helper has a `--check` mode. Salt uses it as
   an `unless` requisite, then `onchanges` restarts only the service whose file
   actually changed.
4. **Disabled means untouched.** With `enable=false` the helper is a pure
   no-op. A fresh install cannot destroy a manually fixed `config.yaml` before
   you opt in.

| You change | Modules deployed by Apply |
| :-- | :-- |
| Official File Browser page | `filebrowser`, then `filebrowserext` |
| Extension URL or header toggle | `filebrowserext` only |
| Extension `enable` or `extra_yaml` | `filebrowser`, then `filebrowserext` |

> [!IMPORTANT]
> Workbench **Apply** is the supported path. A manual
> `omv-salt deploy run filebrowser` bypasses OMV's module orchestration and
> will not call the extension state by itself. Follow it with
> `omv-salt deploy run filebrowserext`.

## Install

The latest `.deb` and its `.sha256` checksum are attached to the
[latest GitHub release](https://github.com/host4ideas/openmediavault-filebrowser-ext/releases/latest).

### 1. Download the release

On the OMV host:

```sh
VERSION=1.0.0
cd /tmp

curl -fLO "https://github.com/host4ideas/openmediavault-filebrowser-ext/releases/download/v${VERSION}/openmediavault-filebrowser-ext_${VERSION}_all.deb"
curl -fLO "https://github.com/host4ideas/openmediavault-filebrowser-ext/releases/download/v${VERSION}/openmediavault-filebrowser-ext_${VERSION}_all.deb.sha256"

sha256sum -c "openmediavault-filebrowser-ext_${VERSION}_all.deb.sha256"
```

### 2. Install the package

```sh
sudo dpkg -i "/tmp/openmediavault-filebrowser-ext_1.0.0_all.deb"
sudo apt-get -f install
```

### 3. Refresh Workbench

```sh
sudo omv-mkworkbench all
sudo systemctl restart openmediavault-engined
```

The package also triggers `restart-engined` and `update-workbench`, but the
explicit refresh above is the reliable path after a manual `dpkg` install.

### 4. Configure

1. Open **Services > File Browser (Extended)**.
2. Enable **Enable override**.
3. Enter your public URL, e.g. `https://homeomvnas:3670`.
4. Keep **Preserve host and port** and **Force HTTPS forwarded proto** enabled.
5. Save.
6. Click **Apply** in the yellow pending-changes banner.

### 5. Verify

```sh
grep -n externalUrl /var/lib/filebrowser/config.yaml
sed -n '/handle \/public/,/^  }/p' /var/lib/filebrowser/Caddyfile
systemctl status filebrowser-app.service filebrowser-proxy.service
```

Then generate a new share link. It should use your external URL, including the
custom port and HTTPS.

## Build from source

Only needed if you want to modify the plugin:

```sh
git clone https://github.com/host4ideas/openmediavault-filebrowser-ext.git
cd openmediavault-filebrowser-ext

sudo apt-get update
sudo apt-get install -y build-essential debhelper devscripts python3-yaml

sh ./build.sh
sudo dpkg -i ../openmediavault-filebrowser-ext_1.0.0_all.deb
sudo apt-get -f install
```

`build.sh` fixes executable bits that can be lost when copying from Windows and
then runs `dpkg-buildpackage -us -uc`.

## Configuration

| Field | Default | Description |
| :-- | :-- | :-- |
| `enable` | `false` | Enables the overlay. When disabled, the helper does nothing and the official state remains authoritative. |
| `externalurl` | `""` | Public base URL, e.g. `https://homeomvnas:3670`. Required when enabled. Only `http` and `https` are accepted. A trailing slash is removed. |
| `preserve_hostport` | `true` | Sends `Host {http.request.hostport}` and `X-Forwarded-Host {http.request.hostport}`. |
| `force_https_proto` | `true` | Sends `X-Forwarded-Proto https` instead of `{scheme}`. |
| `extra_yaml` | `""` | Optional top-level YAML mapping merged into `config.yaml`. |

The helper always enforces:

```yaml
http:
  port: 8080
  baseURL: /
  externalUrl: https://homeomvnas:3670
```

Extra YAML can add anything else, but it cannot override those three keys.

### Extra YAML example

```yaml
userDefaults:
  preview:
    image: false
    video: true
  ui:
    darkMode: false
http:
  trustProxyHeaders: true
```

`http.trustProxyHeaders` is optional; add it if your reverse-proxy setup needs
File Browser to trust forwarded headers.

### Generated Caddyfile blocks

The two File Browser `handle` blocks are patched; the TLS/global options and
the trailing fallback proxy are left untouched:

```caddyfile
handle /public/* {
  reverse_proxy filebrowser-app:8080 {
    header_up Host {http.request.hostport}
    header_up X-Forwarded-Host {http.request.hostport}
    header_up X-Forwarded-For {remote_host}
    header_up X-Forwarded-Proto https
  }
}

handle /* {
  reverse_proxy filebrowser-app:8080 {
    header_up Host {http.request.hostport}
    header_up X-Forwarded-Host {http.request.hostport}
    header_up X-Forwarded-For {remote_host}
    header_up X-Forwarded-Proto https
  }
}
```

## Requirements

| Component | Requirement |
| :-- | :-- |
| OpenMediaVault | `>= 8.8.2` |
| Official plugin | `openmediavault-filebrowser >= 8.0.10` |
| File Browser | Quantum `2.1.0-stable`, as shipped by the official plugin |
| Runtime | Python 3 with PyYAML, PHP YAML extension, Podman Quadlets |
| OMV 7 | Not supported: it uses `filebrowser.json` and a different Caddyfile layout |

The helper includes defensive unit-name fallbacks, but the config model and
overlay target the OMV 8 FileBrowser Quantum `config.yaml`.

## Troubleshooting

<details>
<summary><strong>The navigation entry is missing</strong></summary>

Rebuild the Workbench assets and restart the engine:

```sh
sudo omv-mkworkbench all
sudo systemctl restart openmediavault-engined
journalctl -u openmediavault-engined -n 100 --no-pager
```

</details>

<details>
<summary><strong>The pending-changes banner does not appear</strong></summary>

Run the extension state directly, then reload the page:

```sh
sudo omv-salt deploy run filebrowserext
```

The RPC service and the module listener both mark `filebrowserext` dirty.

</details>

<details>
<summary><strong>The helper reports a Caddyfile parse error</strong></summary>

The state fails loudly instead of silently leaving broken share links. Confirm
that the official Caddyfile still contains a block like this:

```caddyfile
reverse_proxy filebrowser-app:8080 {
```

and that the two `handle` blocks are present. If the upstream layout changed,
adjust `srv/salt/omv/deploy/filebrowserext/files/filebrowserext_apply.py`.

</details>

<details>
<summary><strong>Share links are still wrong</strong></summary>

- Confirm `enable` is true and the external URL is non-empty.
- Reapply and watch for errors:

  ```sh
  sudo omv-salt deploy run filebrowserext
  ```

- Generate a fresh share link; old links are immutable.
- Check the containers:

  ```sh
  podman logs filebrowser-app
  podman logs filebrowser-proxy
  ```

</details>

<details>
<summary><strong>After upgrading openmediavault-filebrowser</strong></summary>

An official plugin upgrade can run `omv-salt deploy run filebrowser` directly
from its `postinst`, outside OMV's module orchestration. That regenerates the
files without marking this module dirty. Reapply once:

```sh
sudo omv-salt deploy run filebrowserext
```

Normal changes made through the official settings page are handled
automatically.

</details>

## Security

- The helper refuses to follow symlinks for the two target files and rejects
  non-regular files.
- Writes use an atomic `os.replace()` while preserving the original owner and
  mode.
- `extra_yaml` is validated in the PHP RPC service before it is stored and
  again by the Python helper before deployment.
- The external URL is restricted to `http`/`https`; whitespace, control
  characters, query strings, fragments and user information are rejected.
- The helper lives at
  `/usr/lib/openmediavault-filebrowser-ext/filebrowserext_apply.py` and runs as
  root from Salt. Do not make that path writable by the `filebrowser` service
  user.

## Development

```text
.
├── debian/                              # Debian packaging
├── docs/banner.svg                      # README banner
├── srv/salt/omv/deploy/filebrowserext/  # Salt state and Python helper
├── tests/                               # helper unit tests and asset validation
└── usr/share/openmediavault/            # OMV UI, RPC, datamodels and confdb
```

Run the tests locally:

```sh
python3 -m unittest discover -s tests -v
python3 tests/validate_assets.py
```

The helper tests cover URL validation, YAML merging and enforcement, Caddy
header patching, idempotence, disabled no-op behavior and the CLI `--check`
mode. GitHub Actions runs the same checks on every push and pull request.

## Uninstall

```sh
sudo dpkg -r openmediavault-filebrowser-ext
```

The postrm script removes the Workbench entries and marks the official
`filebrowser` module dirty. The next **Apply** regenerates pristine
`config.yaml` and `Caddyfile`; removal does not restart the service from a
maintainer script.

To remove the configuration object as well:

```sh
sudo dpkg -P openmediavault-filebrowser-ext
```

## License

[GPL-3.0-only](LICENSE).

This project is not affiliated with OpenMediaVault or the FileBrowser project.
OpenMediaVault, FileBrowser Quantum, Caddy and Podman are acknowledged with
gratitude for making this integration possible.
