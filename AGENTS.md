# AI Workspace contributor guide

AI Workspace gives developers a persistent Ubuntu 26.04 GNOME desktop for coding
agents, editors and browsers inside a local KVM guest. Keep the first run simple.
One **Ubuntu Dev** template lets users choose tools and access at creation time.
The [README](README.md) covers installation, product decisions and alternatives.

## Start here

- Check `git status --short --branch`, `git remote -v` and `./ai --version`.
  Use `./ai` from the checkout to test the code you are editing. The installed
  command is `aibox`. A user launcher installed from source can point into this
  checkout, so switching branches can change what runs on the host.
- Run `./ai machines list` and `./ai --machine NAME paths` to identify the target.
  With system libvirt access, `status` and `config diff` inspect the actual VM.
  Specify `--machine NAME` before the command when working with multiple VMs.
- For the next priorities and limits of previous testing, see [Handoff](#handoff).

## Gitflow and review

- Use Gitflow. Branch from `develop` for regular work and open a merge request
  (pull request on GitHub) back to `develop`. Use a short, descriptive name such
  as `feature/clipboard-settings`, `fix/desktop-black-screen`, `docs/setup` or
  `chore/ci-dependencies`. Check the remote branches before choosing the base.
- Prepare `release/*` from `develop` and urgent `hotfix/*` from `main`. Target
  `main` for the release or hotfix and bring the changes back to `develop` via review.
- Keep each change on its own branch. Never push directly to `main` or `develop`.
  Include the reason, tests run, untested hardware or guest behavior, and any
  impact on user data or permissions in the merge request. Leave merging to
  the maintainer unless explicitly asked.

## Architecture

`init` writes a configuration. `bootstrap` creates the VM if needed, boots it,
runs guest setup over SSH and installs host shortcuts. `desktop` starts the VM
if needed and opens the console. Use `./ai --help` for individual operations.

| Area | Where to work |
| --- | --- |
| Entry points | `ai` dispatches CLI commands and starts the GTK 4 / libadwaita app. `launcher.py` owns the panel, `ui_preferences.py` the dialogs, and `ui_common.py` the shared widgets and background work. Keep blocking operations off the GTK thread. |
| Configuration | `templates/ubuntu-dev.yaml` seeds new machines. `config.py` validates the strict schema and saves YAML atomically. YAML describes desired state. `machines.py` inspects libvirt XML, computes differences, applies managed changes and handles snapshots. |
| Creation | `scripts/image.sh` prepares the Ubuntu image. `provision.py` builds cloud-init data and provisions storage, networking and the domain. `workspace.py` supplies paths, SSH configuration, virsh helpers and XML definitions. |
| Boot and console | `graphics.py` selects a DRM render node on cold start. `remote.py` handles pending disk growth and mounts over SSH. `virt-manager` displays the local SPICE console. `login.py` handles confirmed password entry at the greeter. |
| Guest setup | `remote.py` deploys `guest/` to `/usr/local/lib/aibox` and runs setup in order. `guest/post-install.sh` manages the update timer. `guest/agent-list.sh` and `guest/agents.sh` select and install Codex, Claude Code, Vibe and OpenCode. |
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
- Hardware 3D is required. Keep VirtIO/VirGL with EGL headless rendering separate
  from SPICE. Enabling SPICE OpenGL caused black screens across GPUs. Automatic
  selection can retry another GPU on initialization failure. A pinned GPU must
  fail visibly. Keep the console local.
- Run agents as `dev` without sudo. Reserve `ops` and its separate SSH key for
  guest administration with passwordless sudo. Never mount the host's `.ssh`,
  forward its agent or expose its Docker socket by default.
- `security.clipboard` and `security.file_transfer` default to `true` and can be
  disabled independently. The clipboard is bidirectional and may expose host
  secrets. VirtioFS folders require explicit selection and default to read-only.

## Checks before review

Use Ubuntu's system Python for GI and libvirt. See [CI](.github/workflows/ci.yml)
for dependencies and package inspection. These checks need no live VM.

```bash
for file in scripts/*.sh guest/*.sh tests/*.sh update.sh; do bash -n "$file" || exit 1; done
./scripts/translations.py --check
LANGUAGE=en /usr/bin/python3 -B -m unittest discover -s tests
LANGUAGE=fr /usr/bin/python3 -B -m unittest discover -s tests
./tests/ui.sh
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

## Handoff

At `1.0.0~rc6` (`1028748`), both language runs passed 74 tests each, GTK smoke
tests passed, and the Debian package built locally. Snapshot deletion preserved
the child snapshot on a disposable QCOW2 disk. The panel includes password copy,
confirmed keyboard entry, snapshot deletion and About. Recheck the working tree
and live state before relying on this baseline.

1. Verify clipboard round trips and a file drop in a signed-in GNOME session
   with harmless test data. Test each switch independently after a cold start.
   SPICE connectivity was confirmed. Password entry was tested with mocks only.
2. Test Intel-only and NVIDIA-only hosts. Radeon passed hardware rendering after
   an NVIDIA EGL initialization failure on a mixed-GPU workstation.
3. Before publishing, confirm the license with the maintainer and verify remote
   CI. The configured [GitHub project](https://github.com/xdubois/ai-workspace)
   link alone does not establish a Git remote or a published release.
