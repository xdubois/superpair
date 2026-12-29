# SuperPair contributor guide

SuperPair gives developers a persistent Ubuntu 26.04 GNOME desktop for coding
agents, editors and browsers inside a local KVM guest. Keep the first run simple.
One **Ubuntu Dev** template lets users choose tools and access at creation time.
The [README](README.md) covers installation, first use and troubleshooting.

## Start here

- Check `git status --short --branch`, `git remote -v` and `./ai --version`.
  Use `./ai` from the checkout to test the code you are editing. The installed
  command is `spair` (also `superpair`). A launcher installed from source can point into this
  checkout, so switching branches can change what runs on the host.
- Run `./ai machines list` and `./ai --machine NAME paths` to identify the target.
  With system libvirt access, `status` and `config diff` inspect the actual VM.
  Specify `--machine NAME` before the command when working with multiple VMs.
- For a startup problem, try `./ai --machine NAME doctor --json` and
  `./ai --machine NAME logs -n 50`. Append `--source libvirt` for QEMU or service
  events. `--source guest` explicitly reads Ubuntu service logs via `ops` on
  a running guest. Inspect logs locally and redact private data before sharing.
- For the next priorities and limits of previous testing, see [Handoff](#handoff).

## Branches and review

- Use [xdubois/ai-workspace](https://github.com/xdubois/ai-workspace) as the private
  upstream. Keep it private until the maintainer decides to publish it.
- Branch from the latest `main`. Use a short, descriptive branch name such as
  `feature/clipboard-settings`, `fix/desktop-black-screen` or `release/1.0.0`.
- Open a merge request (pull request on GitHub) directly into `main` for each
  change, including releases. Never push directly to `main`.
  Include the reason, tests run, untested hardware or guest behavior, and any
  impact on user data or permissions in the merge request. Leave merging to
  the maintainer unless explicitly asked.

## Architecture

Host Python modules in the table below live under [src/ai_workspace](src/ai_workspace).
Use package-relative imports inside the app. The root `ai` launcher resolves its own
path and loads the package from `src/` both in a checkout and in the Debian package.
The package defines `ROOT` for shared resources outside `src/`, including templates,
guest scripts, translations, icons and packaging metadata.

`new` creates, installs and selects a fresh VM. Bare `spair` opens the first-run
wizard or enters the active guest as `dev`. `run` forwards a program and its
arguments to the same account. Keep user commands out of activity logs.
`init` writes a configuration. `bootstrap` creates the VM if needed, boots it,
runs guest setup over SSH and installs host shortcuts. `desktop` starts the VM
if needed and opens the console. Use `./ai --help-all` for advanced operations.

| Area | Where to work |
| --- | --- |
| Entry points | `cli.py` dispatches CLI commands and starts the GTK 4 / libadwaita app. `launcher.py` owns the panel, `ui_preferences.py` the dialogs, and `ui_common.py` the shared widgets and background work. Keep blocking operations off the GTK thread. |
| Configuration | `templates/ubuntu-dev.yaml` seeds new machines. `config.py` validates the strict schema and saves YAML atomically. YAML describes desired state. `machines.py` inspects libvirt XML, computes differences, applies managed changes and handles snapshots. |
| Creation | `scripts/image.sh` prepares the Ubuntu image. `provision.py` builds cloud-init data and provisions storage, networking and the domain. `workspace.py` supplies paths, SSH configuration, virsh helpers and XML definitions. |
| Boot and console | `graphics.py` selects a DRM render node on cold start. `remote.py` handles pending disk growth and mounts over SSH. `virt-manager` displays the local SPICE console. `login.py` handles confirmed password entry at the greeter. |
| Guest setup | `remote.py` deploys `guest/` to `/usr/local/lib/aibox` and runs setup in order. `guest/post-install.sh` manages the update timer. `guest/agent-list.sh` and `guest/agents.sh` select and install Codex, Claude Code, Vibe, OpenCode and Antigravity CLI (selection `gemini`, command `agy`). |
| Software sources | [guest/packages.yml](guest/packages.yml) defines guest packages, repositories, signing fingerprints and tool versions. `packages.py` validates it before `remote.py` sends a root-owned JSON copy. `guest/sources.py` installs APT packages as root and GitLab CLI as `dev`. |
| Diagnostics | `diagnostics.py` runs checks and reads log sources. `ui_diagnostics.py` consumes the same CLI JSON in a worker. `activity.py` records limited events in `~/.local/share/ai-workspace/logs/<name>.log`. Never record raw shell output or command arguments. |
| Distribution | `install.py` manages desktop and SSH integration. `packaging/control` supplies version, homepage and dependencies. Add new host modules to the explicit file list in `scripts/build-deb.sh`. |

For a new setting, check the template, validation, initial XML, inspection,
diff/apply, creation dialog and settings editor together. Test creation and
editing separately. Avoid legacy profile or VM compatibility code unless requested.

## Data and operating constraints

- Default paths are `~/.config/ai-workspace/workspaces/<name>.yaml` for settings,
  `~/.local/share/ai-workspace/machines/<name>/` for credentials and notes, and
  `~/.cache/ai-workspace/` for downloads and GPU detection. Keep secrets out of
  YAML, logs, screenshots and commits.
- Use `qemu:///system` and libvirt storage under `/var/lib/libvirt/images/<name>/`
  for `system.qcow2` and `seed.iso`. Preserve domain identity checks, the per-VM
  network filter and private home permissions. Use disposable VMs for destructive
  tests. Power off before applying hardware changes or creating, restoring
  or deleting snapshots.
  Disk growth is irreversible. Restore and deletion require explicit confirmation.
- Prefer hardware 3D. Keep VirtIO/VirGL with EGL headless rendering separate
  from SPICE. Enabling SPICE OpenGL caused black screens across GPUs. Automatic
  selection can retry other GPUs after a graphics initialization failure and
  fall back to plain VirtIO video. A pinned GPU must fail visibly. The explicit
  `--no-3d` option sets `graphics.acceleration: false` with `graphics.gpu: auto`.
  Keep the console local and check the actual running renderer before probing 3D.
- By default `dev` has no sudo. Only the explicit creation option
  `security.dev_sudo` (`init --dev-sudo`) gives agents passwordless sudo inside
  the guest. Keep the cloud-init policy consistent with libvirt metadata and
  check effective permissions in `guest/check.sh`. Keep root login disabled.
  Reserve `ops` and its separate SSH key for
  guest administration with passwordless sudo. Never mount the host's `.ssh`,
  forward its agent or expose its Docker socket by default.
- `security.clipboard` and `security.file_transfer` default to `true` and can be
  disabled independently. The clipboard is bidirectional and may expose host
  secrets. VirtioFS folders require explicit selection and default to read-only.

## Checks before review

Use Ubuntu's system Python for GI and libvirt. See [CI](.github/workflows/ci.yml)
for dependencies and package inspection. These checks need no live VM.

```bash
for file in install.sh scripts/*.sh guest/*.sh tests/*.sh update.sh; do bash -n "$file" || exit 1; done
./scripts/translations.py --check
LANGUAGE=en PYTHONPATH=src /usr/bin/python3 -B -m unittest discover -s tests
LANGUAGE=fr PYTHONPATH=src /usr/bin/python3 -B -m unittest discover -s tests
./tests/ui.sh
./tests/installer.sh
./scripts/build-deb.sh
git diff --check
```

Write docs and source messages in English. The app detects the system language
and falls back to English. Wrap literal strings in `_()`, then format named
placeholders. Run `./scripts/translations.py --update`, edit `po/fr.po`, run
`./scripts/translations.py` and commit both the PO and compiled MO. The GTK
smoke test uses a private Broadway display and a simulated VM in both languages.

For live checks, `./ai --machine NAME check` can start the guest.
`/usr/bin/python3 tests/live.py` specifically expects the running default
`ai-workspace` machine with its original settings and no shared folders.
Guest scripts run inside the VM only.

For catalog changes, run `./scripts/check-sources.py --online` from the checkout.
The weekly [source check](.github/workflows/sources.yml) checks public metadata and the pinned fnm archive
separately from offline CI. If a key or URL changes, verify it independently
with the publisher before changing the catalog and host validation.
Keep Firefox as the desktop browser. Chromium belongs to Playwright only.
Setup and scheduled updates resolve stable `glab` releases directly from GitLab
and check the publisher's SHA-256 before replacing the binary.
Ubuntu provides `rustup`. Setup installs stable Rust and Cargo as `dev` and the
timer updates the installed stable toolchain. Keep the Bash hook above Ubuntu's
non-interactive return so SSH commands can use `fnm` and Cargo-installed tools.

## Handoff

RC8 adds the guest package catalog and GitLab CLI. Test a clean installation
on a disposable guest after changing the catalog or the APT preferences.
RC7 introduced diagnostics, Google Antigravity CLI, administrator mode and shorter
GTK forms. The app and CLI use the same diagnostics. GTK tests cover English
and French. Live checks on the standard VM returned healthy and both system
and guest log sources were readable. The Antigravity download, verification
and installation ran in a temporary home. Recheck current state before changes.

Next validation on a disposable guest should cover `init --dev-sudo --agents gemini`
followed by `bootstrap --new-only`, `check` and the guest launcher. Cloud-init and
libvirt metadata were tested separately. No Google account was used.

1. Verify clipboard round trips and a file drop in a signed-in GNOME session
   with harmless test data. Test each switch independently after a cold start.
   SPICE connectivity was confirmed. Password entry was tested with mocks only.
2. Test Intel-only and NVIDIA-only hosts. Radeon passed hardware rendering after
   an NVIDIA EGL initialization failure on a mixed-GPU workstation.
3. Before opening the repository to the public, confirm readiness with the
   maintainer and verify remote CI on the release revision.

## RC9 distribution

The host installer uses APT. Run `./install.sh --from-source` only to install
on a test host. Use `bash install.sh --verify` beside downloaded assets to
verify a package without installing it. Leave existing shortcuts in place
unless the user opts into `--migrate`. Keep the public curl command first in the README.
Keep pre-release distribution notes out of the public README and landing page.
The latest endpoint excludes prereleases. Verify a signed stable release before
announcing the installer.

RC9 uses a single-use test key. Before the next release, replace `release_key`
in the installer with the base64 export of the project's trusted public key
and check the download instructions in the README. Keep the
private key out of the checkout. To enable tag automation, configure the
protected GitHub environment `release` with `RELEASE_SIGNING_KEY` (armored
private key) and `RELEASE_SIGNING_PASSPHRASE` if needed. Set the repository
variable `RELEASE_SIGNING_ENABLED` to `true`. Restrict release tags and require
approval for the signing environment.

For package version `1.0.0~rc9`, the matching tag is `v1.0.0-rc9`. For `1.0.0`
use `v1.0.0`. Tag the reviewed commit. The tag job waits for tests, then builds,
signs and verifies five files in a fresh `dist/<tag>/` and creates a draft.
For a manual build, set GNUPGHOME to a dedicated directory containing the
signing key and run `./scripts/prepare-release.sh TAG`. Test the downloaded
package on a clean host and review the release notes before publication.
