# SuperPair user guide

[Quick start](README.md) · [Commands](#work-from-the-terminal) · [Software](#whats-installed) · [Snapshots](#change-resources-and-take-a-snapshot) · [Troubleshooting](#troubleshooting)

## Install on Debian, Ubuntu or a derivative

Run the Bash installer as your regular user on the host. The command downloads the latest public stable release.

```bash
curl -fsSL https://superpair.dev/install.sh | bash
```

The script uses Cosign to verify the latest stable package against checksums signed by SuperPair’s GitHub Actions workflow. If Cosign is missing, it uses APT when a suitable version is available or checks a temporary Cosign binary against a pinned SHA-256 digest. APT installs SuperPair and its dependencies. Only APT needs sudo. You can also [verify the installer before running it](#verify-a-download).

To install from a checkout, see [Install from source](README.md#install-on-debian-ubuntu-or-a-derivative). For local development, run `./ai` from the project root.

### What you need

- **Host** — Debian, Ubuntu or a derivative on x86-64 (amd64), with KVM enabled, internet access, APT and sudo. Your repositories must provide Python 3.10+, GTK 4.6+, libadwaita 1.1+ and the virtualization packages below. The [installer](docs/install.sh) checks the architecture. APT resolves the dependencies without a distribution allowlist.
- **Before running the script** — Bash, `curl` and HTTPS certificates. If needed, run `sudo apt install curl ca-certificates` first.
- **VM resources** — 4 virtual CPUs, 8 GiB of RAM and up to 40 GiB of disk by default. Allow room for the host and several gigabytes of downloads. You can change the VM settings before creation.
- **Graphics** — Hardware 3D is on by default when available. Software rendering works without a GPU. You can create and use the VM entirely from a terminal.

**APT installs the host tools** listed in the [Debian package](packaging/control), including QEMU, libvirt, virt-manager, the SPICE and OpenGL modules, Python, GTK, SSH and VirtioFS. The guest is Ubuntu 26.04 GNOME. Its cloud image is verified with the bundled Ubuntu cloud image keyring. Cloud-init runs inside the VM. SuperPair installs [development tools and agents](#whats-installed) inside the VM during setup.

## Set up once

Open **SuperPair** from the app menu or type `spair`. The first launch opens the [VM creation window](assets/new-machine.png). To add another VM later, open the machine selector and choose **New machine…**, or use the **+** button.

The panel follows the host language (English or French). The **Ubuntu Dev** image uses Ubuntu 26.04 GNOME, Swiss French, a Swiss French keyboard and the Europe/Zurich time zone.

1. Give your VM a name, such as `studio`. Keep the preselected tools or choose a smaller set.
2. Check **Resources** and **Sharing with this computer**. Select **Create VM** and confirm **Create and install**. Setup downloads several gigabytes, installs the desktop and development tools, and runs checks.
3. Select **Open terminal** to start working. For the graphical session, use **Open desktop** and sign in as `superpair` with the initial password under **Initial password**. Sign in to the agents you use inside the VM.

**Working headless?** Run `spair new` to create and select the first VM, named `studio` by default. Give additional machines a name, for example `spair new lab`. Use `--no-3d` for software rendering, `--agents none` to skip the optional tools, or `--no-clipboard` and `--no-file-transfer` to turn off either sharing feature at creation.

**Clipboard sharing and file transfers are on by default.** Agents may read text you copy on the host. Turn off clipboard sharing before copying secrets. No host folders are shared by default. Add specific folders in **Shared folders**, initially read-only. The `superpair` account has no sudo access unless you explicitly enable it at creation.

## Work from the terminal

From your host, check the version of Python inside the VM. This works with any tool selection.

```bash
spair run python3 --version
```

Use `spair` for an interactive shell as `superpair`. From a second host terminal, `spair desktop` opens the same VM graphically. Both commands start it if necessary. Sign in to optional tools inside the VM.

`spair` and `superpair` are equivalent. Commands use the active VM by default. Choose a machine in the panel or run `spair use lab` to change that default. Bare `spair` opens the first-run window when no SSH configuration exists.

For a single command, put the VM name after the action, as in `spair status lab`, `spair start lab` or `spair shell lab`. You can also use `spair -m lab status`. Use `-m NAME` before commands that take other arguments, such as `spair -m lab run pwd` and `spair -m lab update codex`. An explicit `spair -m lab` opens a shell.

`spair run` starts in the VM’s home directory. Pass `-C DIR` before the program to choose an existing directory. Arguments, standard input and exit codes pass through. To pass shell syntax, invoke the VM shell explicitly.

```bash
spair run pwd
spair run -C /tmp python3 -c 'print("Hello")'
spair run bash -c 'echo "$HOME"'
```

| Task | Host command |
| --- | --- |
| Open the Ubuntu desktop or manage VMs | `spair desktop` or `spair gui` |
| Open a shell | `spair` or `spair shell` |
| List machines and select one | `spair list`, then `spair use studio` |
| Use another VM once | `spair -m lab run pwd` |
| Inspect or shut down the active VM | `spair status` or `spair stop` |
| Check available tool versions in a running VM | `spair update --check` |
| Update all selected tools or just one | `spair update` or `spair update codex` |
| Diagnose a problem | `spair doctor` or `spair logs` |
| See all commands, including snapshots and configuration | `spair --help-all` |

To save a restore point, shut down the VM and take a snapshot from the app. Snapshots exclude shared folders. For administration, **Machine settings → Advanced → Administrator terminal (ops)** or `spair admin` starts the VM if needed and opens a separate `ops` session with passwordless sudo inside Ubuntu. The `--dev-sudo` creation option permanently grants the same privilege to `superpair` and its programs. Leave it disabled unless required.

### Create a machine in stages

In a terminal, `spair list` marks configurations without local VM files as **settings only**. Both `spair list` and `spair machines list` print just the names and selection marker when piped to a script.

For a one-step installation use `spair new NAME`. For a review before installation, save settings first and inspect them. This example creates a machine named `lab` with both sharing switches off.

```bash
spair -m lab init --no-clipboard --no-file-transfer
spair -m lab config show
spair -m lab config validate
spair -m lab bootstrap --new-only
spair use lab
```

`init` only writes settings. `bootstrap --new-only` refuses an existing VM. It creates, starts, configures and checks the VM, then adds host shortcuts and SSH aliases. The lower-level `create` command only creates and starts a fresh VM. Follow it with `setup` and `install` for the remaining steps. A normal `bootstrap` can reconfigure an existing VM.

### Share a folder

Choose **Shared folders → Add…** and select a folder you own inside your PC home. SuperPair proposes `~/folder-name` in Ubuntu. You can enter a different path under `~/` (the VM's `/home/superpair/`) or `/mnt/`, including subfolders such as `~/work/clients`. Save the changes, shut down the VM and apply the settings. The next start mounts the folder directly.

Sharing starts read-only. Agents can still read everything in the selected folder, including private keys. Enable **Read and write** only if they should also edit or delete files on the PC. A destination must be empty unless you explicitly turn on **Allow a non-empty destination**. Existing VM files reappear when you stop sharing. Avoid symbolic links and overlapping paths.

You can select hidden folders such as `~/.ssh`. To mount it at `~/.ssh`, enable **Allow a non-empty destination** because Ubuntu already has a login key there. SuperPair keeps its VM login separate while the share is active. The PC's `authorized_keys` file does not grant access to the VM.

### Change resources and take a snapshot

Save your work before requesting shutdown. If the machine is paused, resume it with `spair -m lab start` first. Wait until `status` reports `shut off` before proceeding.

```bash
spair stop lab
spair status lab
```

```bash
spair -m lab snapshot create before-change
spair -m lab snapshot list
spair -m lab config edit
spair -m lab config diff
```

Review the differences. **Disk growth is irreversible.** `spair -m lab config apply` applies hardware and sharing changes while powered off. Start with `spair -m lab start` to complete pending disk and mount changes. Software selection and scheduling use `agents sync` separately.

Only restore a compatible snapshot if you intend to discard subsequent VM changes. Shared folders are outside snapshots. The VM must be off for both `snapshot restore LABEL --yes` and `snapshot delete LABEL --yes`. Deletion removes the restore point and its local note. The current disk is preserved.

### Delete a machine

**Back up files you want to keep outside the VM.** Deleting the VM also deletes its disk and all its internal snapshots. Files in shared folders on this computer stay in place.

1. Shut down the VM and wait for **Off**.
2. Open **Machine settings → Delete machine…**. Check the name, type it exactly and select **Delete permanently**.

From a terminal, preview the operation with `spair delete lab --dry-run`. Run `spair delete lab` and type `lab` at the prompt to confirm. With no name, `spair delete` prompts for the active VM’s exact name. For unattended use, specify the target twice with `spair delete lab --confirm lab`. You can also require a matching `--uuid` from `spair status lab`.

SuperPair removes the VM’s private storage, network, filter, settings, SSH keys and aliases, snapshot notes and activity log. It leaves other VMs, the application and the download cache in place. If the default VM is deleted, another configured machine becomes the default. Deleting the last VM brings back the creation wizard.

SuperPair refuses to delete a running or paused VM, an unrecognized VM or one with external snapshots. If cleanup is interrupted, check `spair -m lab paths` and libvirt before reusing that name.

### Graphics and headless use

Automatic mode tries available GPUs with VirtIO and VirGL. On mixed hosts it tries Mesa renderers before the proprietary NVIDIA driver. If none work, the VM starts with software rendering. A GPU you select explicitly must work. SuperPair keeps the SPICE console local in both modes.

To switch an existing VM, choose **Machine settings → Graphics card → Software rendering** or run `spair gpu set software`. Use `spair gpu set auto` to restore automatic selection. Changes take effect on the next cold start. Run `spair gpu retry` to retry previously failed GPUs.

`spair doctor` reports the graphics configuration without starting the VM. `spair check` starts it if needed, tests the desktop and tools and checks hardware 3D when active, even without a desktop login.

## What's installed

Review your selection at creation or change it later in **Software and updates**.

| Category | Inside the VM |
| --- | --- |
| Desktop | Ubuntu, GNOME, Firefox, VS Code |
| Development | Git, GitHub CLI (`gh`), GitLab CLI (`glab`), SSH, Python, uv, PHP CLI, Composer, Rust, Cargo, Node.js, npm, pnpm, fnm |
| Containers and testing | Rootless Docker, Compose, Playwright with its own Chromium |
| Command-line agents | Codex CLI (`codex`), Claude Code (`claude`), Mistral Vibe (`vibe`), OpenCode (`opencode`), Google Antigravity CLI (select `gemini`, run `agy`) |
| Desktop apps | ChatGPT Desktop (`chatgpt`, includes Codex), Claude Desktop (`claude-desktop`), [Antigravity App](https://antigravity.google/download/?os=linux) (`antigravity-app`) |

New VMs start with all eight options selected. You can select each tool independently. To use Codex on the desktop, open **ChatGPT** in GNOME and select **Codex** in the sidebar. Open **Claude** for Claude Desktop or **Antigravity App** for Google's desktop client. Antigravity App works independently of Antigravity CLI (`agy`) and Antigravity IDE. Sign in inside the VM.

Existing VMs keep their selections. To add a desktop app, open **Software and updates**, select it and click **Apply changes**. Each app uses its publisher’s signed APT repository. Deselecting an app and applying the change stops managed updates and keeps the installed app and its data.

<details>
<summary>Advanced tool selection and updates</summary>

In the CLI, `--agents` takes the complete selection. Use `--agents none` to skip both groups. For example, create settings for a VM with only the three desktop apps, or with Codex CLI and Claude Desktop.

```bash
spair -m desktop-only init --agents chatgpt,claude-desktop,antigravity-app
spair -m mixed init --agents codex,claude-desktop
```

After editing the `agents` section of an existing VM's YAML file, run `spair -m NAME agents sync`. Use `spair -m NAME update antigravity-app` to update the desktop app alone, or `spair -m NAME update gemini` to update just the CLI.

In the VM or over SSH, run `fnm install --lts --use` to switch to Node.js LTS or `fnm use system` to return to Ubuntu's version. In a project with a `.nvmrc` or `.node-version`, run `fnm use` to select an installed version.

See the [package list and sources](guest/packages.yml). Run `spair agents list` while the VM is running to compare installed versions with the saved selection. In `--json` output, `enabled` means selected. An installed tool whose version cannot be read has `installed: true` and `version: null`.

### Check and update VM tools

Open **Software and updates** on a running VM or run `spair update --check`. Both show installed and published versions for all eight tools, including those you have yet to select. Use **Check for updates** in the header to repeat the check. The VM queries public registries and reads fresh, signed APT indexes in temporary directories as `superpair`. This leaves the VM’s APT configuration and installed software unchanged. If a source is unavailable, the installed version remains visible.

```bash
spair update --check chatgpt       # check just ChatGPT Desktop
spair update --check --json        # all tools, machine-readable output
spair update claude-desktop        # update just Claude Desktop
spair update                       # update all selected tools in the active VM
spair -m lab update codex          # update only Codex CLI in lab
```

The JSON result includes `latest` when the publisher’s version is available. `update_available` is null when either version is unknown. The longer forms `spair agents list --check-updates` and `spair agents update [TOOL]` remain available.

The default weekly schedule covers selected tools, system packages, GitLab CLI and the Rust toolchain. Choose `--updates daily`, `weekly` or `off` at creation. Inside the VM, the persistent systemd timer `aibox-update.timer` runs at midnight (Monday for weekly updates), with up to 30 minutes of randomized delay. A missed run can catch up on the next boot. Check the next run with `systemctl list-timers aibox-update.timer` inside Ubuntu. Ubuntu’s automatic security updates are independent.

Use the button beside a tool to update just that tool, or **Update selected tools** for all selected agents and desktop apps. Both ask for confirmation and check versions again. The terminal command `spair update` starts the VM if needed and installs the selected tools’ latest versions directly. Manual updates leave the schedule and the host application unchanged.

</details>

<details>
<summary>Run Laravel Sail with rootless Docker</summary>

Setup installs PHP CLI and Composer. If either is missing, run `spair -m NAME setup` on the host.

In the VM, run `composer install` in a project that already uses [Laravel Sail](https://laravel.com/docs/sail). Sail uses the VM's Docker daemon directly. The first image build needs several gigabytes of free space.

Use a port above 1023 and let Sail's CLI write files as `superpair`. Set these values in the project's local `.env` file.

```dotenv
APP_PORT=8080
APP_URL=http://127.0.0.1:8080
APP_USER=root
```

For the PHP server, merge this into the project's local `compose.override.yaml` alongside `compose.yaml`.

```yaml
services:
  laravel.test:
    environment:
      SUPERVISOR_PHP_USER: root
```

Keep these settings local to this VM. With [rootless Docker](https://docs.docker.com/engine/security/rootless/uid-gid-mapping/), container UID 0 maps to `superpair` in the VM. This lets PHP write to `storage`, `bootstrap/cache` and SQLite files without changing their permissions.

Run `./vendor/bin/sail up -d` and open <http://127.0.0.1:8080> in the VM's browser.

</details>

## Move your conversations

Close the agents and their desktop apps, including ChatGPT, on both sides. In **Transfer conversations…**, choose the VM or **This PC**, select the agents and click **Export…** to save a ZIP on this PC. Choose the destination environment and click **Import…** to open that ZIP. Start the VM only if you are transferring its conversations.

For **Codex**, make the project folders available before importing. For example, share your development folder with the VM first. On supported versions, the ZIP includes project names and folder paths. SuperPair asks Codex to refresh the chat list and recreate missing projects whose folders are available. If a folder was unavailable or the ZIP predates project support, open the folder in Codex. Avoid importing the same ZIP over newer messages in the VM.

**Only use ZIP files you trust.** They are unencrypted and can contain secrets, code, tool output and Vibe plugins. Importing into a VM can overwrite matching conversation files. On this PC, existing conversations are kept. Project files, accounts and settings stay separate.

<details>
<summary>CLI and supported agents</summary>

```bash
spair -m work history export ~/work.zip
spair -m new-work history import ~/work.zip --yes
spair history export ~/pc.zip --pc --agent codex --agent claude
spair history import ~/work.zip --pc --yes
```

Use `--pc` for this computer and repeat `--agent` to select specific agents. The default is all five CLI agents. Import uses each agent’s standard local history directory.

- **Codex and Claude Code** use their native transcripts. VM exports include mount points and corresponding paths relative to the PC home. For example, a PC project shared at `~/work/clients` in the VM maps back to its original PC folder on import. Attach the same PC folder before importing into another VM.
- **Mistral Vibe** uses its session files, including compressed chunks and saved plugin data.
- **OpenCode** requires its v2 CLI. A missing project directory falls back to the destination user’s home.
- **Antigravity CLI** (`gemini`) uses per-conversation database snapshots or legacy files. This is experimental. Check that the conversations appear before retiring the source VM.

The VM keeps existing OpenCode and Antigravity conversations and sessions already stored at a different path. An interrupted import may have copied some files. The original ZIP stays intact.

</details>

## Verify a download

The quick install command trusts the website to deliver the installer. To check both the script and the package first, download `install.sh`, `superpair-amd64.deb`, `SHA256SUMS` and `SHA256SUMS.sigstore.json` from the same [GitHub release](https://github.com/xdubois/superpair/releases) into a clean directory.

Use Cosign 2.5 or newer. Install it from APT if available or use a verified upstream binary. These commands verify the GitHub issuer and the exact workflow on `main`, then check both downloaded files against the signed manifest.

```bash
cosign verify-blob --bundle SHA256SUMS.sigstore.json \
  --certificate-identity 'https://github.com/xdubois/superpair/.github/workflows/ci.yml@refs/heads/main' \
  --certificate-oidc-issuer 'https://token.actions.githubusercontent.com' SHA256SUMS &&
sha256sum --check --strict --ignore-missing SHA256SUMS &&
bash install.sh --local
```

With an already trusted installer and Cosign installed, run `bash install.sh --verify` to check the package without installing anything. Verification may need internet access to refresh Sigstore trust data.

## Update or uninstall

Run the stable installation command again to update the host app. The installer refuses downgrades. Source shortcuts stay in place unless you pass `--migrate`, which backs up recognized launchers after installation. Use `bash install.sh --local --migrate` with trusted release files if a previous checkout still takes precedence. The repository's `update.sh NAME` is a developer shortcut for guest setup only. The VM's automatic updates cover guest software only. To remove the host app, run `sudo apt remove superpair`. Your VMs, settings, SSH aliases and credentials remain on the computer.

## Troubleshooting

Open **Diagnostics** or use the following commands. Replace `lab` with the machine name. The folder icon in Diagnostics shows file locations. Review logs before sharing them.

```bash
spair -m lab doctor --json
spair -m lab logs -n 50
spair -m lab logs --source libvirt
spair -m lab paths
```

`doctor` never starts the VM. It checks the host and can query a running guest as `superpair`. Errors produce exit code 1. Warnings and skipped checks alone return 0. The default activity log records operations. Use `--source libvirt` for virtualization events or `--source guest` for the current Ubuntu boot log through `ops` on a running VM. `logs` accepts `--json` and 1–500 lines (80 by default).

| Situation | Next step |
| --- | --- |
| Settings saved, no VM or local machine files | Review the settings, then `spair -m lab bootstrap --new-only`. |
| Missing VM with local files, disks or keys | Stop and check libvirt and `paths`. Preserve the files and investigate before reusing the name. |
| Installation in progress | Follow the current step in the app or run `spair -m lab doctor`. Steps vary in duration. Guest checks resume after setup. |
| Ubuntu installation interrupted on an existing VM | Sign out of GNOME. Use **Continue…** if offered, or `spair -m lab setup` to reconfigure Ubuntu, install tools and run checks. |
| Only host shortcuts or SSH aliases are missing | Once SSH has connected, use `spair -m lab install`. |
| Optional software selection or schedule incomplete | Use `spair -m lab agents sync`. This may start the VM. |
| Inspect the guest desktop, tools or graphics | `spair -m lab check` starts the VM if needed. |
| Clipboard or file drops unavailable right after installation | Check the sharing switches. If `spair doctor` warns about desktop sharing, save your work, shut down the VM fully, open the desktop again and sign in. |
| VS Code missing from the dock | Search for **Visual Studio Code** in Ubuntu, or open a terminal inside the VM and run `code .` in your project. |
| No hardware 3D | Use automatic selection or software rendering. A pinned GPU error requires changing the selection or fixing that GPU. |

If libvirt denies access, check `virsh -c qemu:///system list --all` as your regular user. Ask the host administrator for access if necessary, then sign out and back in after group changes. Avoid running the panel as root.

## License

SuperPair is licensed under [Apache 2.0](LICENSE). Software installed inside the VM has its own licenses.
