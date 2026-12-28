# AI Workspace

**A local Ubuntu desktop for working with multiple coding assistants.** Start one virtual machine and use Claude Code, Codex, Mistral Vibe, OpenCode, Google Antigravity CLI, and your browser side by side. They see the same repositories, paths, and network. Shut the VM down when you’re done. Your files, tools, and browser profile stay on its disk.

The **AI Workspace** GTK app and the **`aibox`** CLI manage the same KVM virtual machines through libvirt. Choose which agents to install, allocate resources, share selected folders, and take snapshots. The control panel runs locally. Your personal browser profile, SSH keys, and home directory stay on the host by default.

![AI Workspace control panel showing a sample VM with a 40 GiB disk](assets/launcher.png)

## Why use a desktop VM?

You might ask Claude Code to make a change, discuss it in ChatGPT, run tests with Codex, and inspect the result in Firefox. A persistent GNOME session gives you a place to do all four. Even a command run outside the project directory operates inside the guest, subject to any host access you grant.

The trade-off is extra memory, disk space, and a second Ubuntu installation to maintain. This setup is designed for Linux workstations. **Use separate VMs for projects or agents that need different levels of access.** Programs running as the same `dev` user can access the same files and credentials inside the guest.

| Alternative | When it fits | What AI Workspace offers |
|---|---|---|
| [Docker Engine](https://docs.docker.com/learn/content/what-is-a-container/) and Dev Containers | Reproduce a project’s dependencies or run a test suite. Standard Linux containers share their host’s kernel. | A guest kernel and a full desktop for the browser, IDE, and CLI tools. Projects can still use rootless Docker **inside** the VM. |
| [Docker Sandboxes](https://docs.docker.com/sandboxes/) | Isolate agents in microVMs and control access to projects, credentials, and network destinations. | A persistent GNOME desktop where you can run your own applications and add Linux tools. |
| [NVIDIA OpenShell](https://docs.nvidia.com/openshell/latest/how-it-works/sandboxes/runtimes) | Manage agent environments through a gateway with multiple runtime options, including microVMs. | A local app that uses the workstation’s libvirt service. The guest handles its own system and agent updates. |
| [GNOME Boxes](https://apps.gnome.org/Boxes/) or [virt-manager](https://virt-manager.org/) | Install and manage general-purpose VMs. | One template sets up networking, SSH access, the desktop, and developer tools together. You can still use virt-manager for the console and advanced settings. |

## Quick start

### If you already have a workspace

1. Open **AI Workspace** from the Ubuntu app menu or run `aibox`. Use the selector at the top to switch machines.
2. Select **Open desktop** and choose **AI Workspace** (`dev`) on the Ubuntu sign-in screen. Click the empty password field. In the host panel, choose **Desktop password → Type in VM** and confirm. Return to the console and press Enter. The launcher stores only the initial password. If you changed it with `passwd` in the VM, enter the new password yourself.
3. Select **SSH terminal** to work in the same VM from a shell. Both shortcuts start the VM if needed. Closing the console leaves jobs running. To release the VM’s memory, save your work and select **Shut down VM**.

**Type in VM** checks that the VM is at the sign-in screen over SSH and types the generated password through libvirt’s virtual keyboard. It cannot check the focused field. Keep the empty password field selected and Caps Lock off. For manual entry, **Copy password** puts the initial password on the host clipboard. The app clears its own copy after 30 seconds if you haven’t copied anything else. Clipboard managers and connected guests may retain copies.

The **ⓘ** button opens **About AI Workspace** with the version and links to the [project on GitHub](https://github.com/xdubois/ai-workspace), documentation, and issues. Run `aibox --version` in a terminal to check the CLI version.

The GTK app and CLI follow the **host system language**. They support English and French and fall back to English for other languages. The guest has its own Swiss French locale and keyboard layout.

To try another language, close the control panel first and run `LANGUAGE=fr aibox` or `LANGUAGE=en aibox`. For a single CLI command, try `LANGUAGE=fr aibox --help`. The app checks `LANGUAGE`, `LC_ALL`, `LC_MESSAGES`, then `LANG`. It recognizes regional variants such as `fr_CH` and `fr_CA`. With a list like `de:fr:en`, it uses the first supported language. Commands, YAML keys, and JSON fields are identical in both languages. External tools may use their own language settings.

When running from a source checkout, you can substitute `./ai` for `aibox` in the commands below.

### First installation on Ubuntu 26.04 amd64

Enable hardware virtualization in your UEFI settings. Your account needs access to `qemu:///system`, and the GPU driver must expose a DRM render node that QEMU can use. Leave enough RAM for the host in addition to the VM’s allocation. Installation requires internet access.

**Install the local Debian package** if you’ve already [built it from source](#testing-and-packaging). Adjust the path as needed.

```bash
sudo apt install ./dist/ai-workspace_1.0.0~rc7_amd64.deb
kvm-ok
virsh -c qemu:///system list --all
ls /dev/dri/renderD*
aibox
```

**Run from source** by installing the dependencies and setting up the user shortcuts from the repository root.

```bash
sudo apt install python3 python3-yaml python3-gi python3-libvirt gir1.2-gtk-4.0 gir1.2-adw-1 \
  ptyxis virt-manager libvirt-clients libvirt-daemon-system qemu-system-x86 \
  qemu-system-modules-opengl qemu-system-modules-spice qemu-utils virtiofsd \
  cpu-checker iproute2 cloud-init-base genisoimage ubuntu-keyring ca-certificates \
  curl gpgv openssl openssh-client desktop-file-utils sensible-utils libxml2-utils pciutils
./ai install
./ai
```

Run AI Workspace **as your regular user**. If libvirt denies access, check your account permissions and local administration policy. Managing system libvirt gives an account significant privileges. For a source installation, keep the repository in place because the links in `~/.local/bin` and the menu entry point to it. If you have both the package and local shortcuts, run `command -v aibox` to see which one your shell uses.

### Create a machine

Select **Create VM** on first launch, or **+** to add a machine. [Ubuntu Dev](templates/ubuntu-dev.yaml) is the single built-in template. It includes Ubuntu 26.04 LTS, GNOME, 3D acceleration, a private network, and the development tools listed [below](#what-gets-installed).

1. Give the machine a name using lowercase letters, digits, and hyphens.
2. Choose any combination of Codex, Claude Code, Mistral Vibe, OpenCode, and Antigravity (Gemini). All five are selected by default. **Deselect all** leaves you with the desktop and development tools. You can add agents later under **Agents and updates**.
3. Choose automatic updates (weekly by default) and expand **Resources** to adjust the 8 vCPUs, 20 GiB of RAM, 40 GiB disk, or automatic GPU selection.
4. Expand **Sharing with the host** to review clipboard and file transfer access. Both are enabled by default. You can turn either off.
5. Leave **Administrator access** off for everyday work. Enable it for a disposable experiment if every agent should have [full guest privileges](#two-accounts-inside-each-vm).
6. Select **Create VM** to review the installation, then **Create and install**. Keep the window open while the installer downloads several GiB. To configure shared folders or edit the YAML first, select **Save settings** and come back to **Create VM** later.

![New machine dialog with Codex, Mistral Vibe and Antigravity selected](assets/new-machine.png)

Each machine gets its own YAML configuration, keys, password, disk, /24 network, filter, and MAC address. The disk grows as you use it, up to its configured capacity. Docker images, caches, and snapshots can consume space quickly.

### Create a machine from the CLI

Use `--machine` before the command for a one-time selection. The GTK selector and `machines use` save the active machine.

```bash
aibox templates
aibox --machine labo init --agents codex,claude --updates weekly
aibox --machine labo config edit
aibox --machine labo bootstrap
aibox machines list
aibox machines use labo
aibox desktop
aibox machines use ai-workspace
```

`init` only saves the YAML. Omit `--agents` to use the template defaults, pass a comma-separated list of `codex`, `claude`, `vibe`, `opencode`, and `gemini`, or use `--agents none`. The update choices are `off`, `daily`, and `weekly`. Use `bootstrap --new-only` to stop if a VM of the same name already exists.

## Everyday commands

| Task | Run on the host |
|---|---|
| Open the control panel, SPICE console, or libvirt settings | `aibox`, `aibox desktop`, `aibox settings` |
| Start the VM, check its status, or request a clean shutdown | `aibox start`, `aibox status`, `aibox stop` |
| Show the initial desktop password in a local terminal | `aibox password` |
| Open a development shell as dev | `aibox ssh` or `ssh ai` if already running |
| Open an administrative shell with sudo inside the guest | `aibox admin` or `ssh ai-admin` if already running |
| Connect to another running machine, such as `labo` | `ssh ai-labo`, `ssh ai-labo-admin` |
| Test 3D rendering, the desktop, and installed tools | `aibox check` |

### Two accounts inside each VM

Use **dev** for the desktop, editor, terminal, Docker, and AI agents. By default, this account has no sudo access. An agent running as `dev` can access that user’s files, browser session, and shared data. Use **Administration** (`ops`) only for system maintenance. It has passwordless sudo inside the guest and a separate SSH key on the host. Setup uses `ops` for Ubuntu packages and system services, while agents are installed and run as `dev`. Keep the administrator key out of the guest.

For a privileged experiment, turn on **Administrator access** when creating a VM, use `aibox --machine lab init --dev-sudo`, or set `security.dev_sudo: true` in the saved YAML before first creation. This gives `dev` and its agents passwordless sudo throughout that VM. GNOME still signs in as `dev`. Use `sudo -i` for a root shell. Direct root login remains disabled.

This setting is fixed at creation. Changing the YAML later does not change the guest account. The app checks the saved policy against libvirt, and `aibox check` tests the effective permissions inside Ubuntu. A privileged agent can change any guest file or service and can modify host files exposed through writable shares. Use a separate machine with limited shares for such work.

### Work with repositories and SSH keys

Clone repositories into `~/projects` **inside the VM**. To copy a single file from the host, run `scp document.md ai:projects/`. VS Code Remote SSH can use the same alias.

AI Workspace generates separate keys for the host to connect to `dev` and `ops`. Private keys stay on the host. Agent forwarding is disabled, and AI Workspace does not mount the host’s `~/.ssh`. Even a read-only mount would let guest processes copy readable private keys. For Git access **from the VM**, create a dedicated key in the guest and grant it access only to the repositories you need.

### Use the browser and preview web apps

Open ChatGPT, Claude, or Le Chat in Firefox **inside the guest**. Cookies persist on the guest disk. Using the guest browser also keeps OAuth callbacks to `localhost` on the same machine as the CLI requesting access. Supply your own accounts, API keys, and subscriptions.

For a development server listening on port 3000 inside the VM, open `http://127.0.0.1:3000` in the guest browser. To preview it on the host, keep the following tunnel open and visit `http://127.0.0.1:8080` on the host.

```bash
ssh -N -L 127.0.0.1:8080:127.0.0.1:3000 ai
```

### Read resource usage

The panel shows CPU activity between samples, QEMU’s resident memory, and disk space allocated on the host. Inside the VM, `df -h /` reports free space on the root filesystem and `docker system df` reports storage used by Docker.

## Where files live

Open **⚙ Settings → Advanced → File locations** to view and copy the current machine’s paths. `aibox paths` returns the same information as JSON. Run `aibox --machine labo paths` to inspect another VM without changing the active machine.

| Data | Default location on the host |
|---|---|
| Machine configuration | `~/.config/ai-workspace/workspaces/<name>.yaml` |
| Active machine name, after the first switch | `~/.config/ai-workspace/active` |
| Disk and internal snapshots | `/var/lib/libvirt/images/<name>/system.qcow2` |
| Cloud-init seed image | `/var/lib/libvirt/images/<name>/seed.iso` |
| SSH keys, initial password, and snapshot notes | `~/.local/share/ai-workspace/machines/<name>/` |
| Recent app events | `~/.local/share/ai-workspace/logs/<name>.log` |
| Downloaded Ubuntu image and GPU detection cache | `~/.cache/ai-workspace/` |

`~` is the home directory of the account running AI Workspace. Set `XDG_CONFIG_HOME` and `XDG_CACHE_HOME` to change the configuration and cache directories. The Ubuntu Dev template supplies the initial settings. Upgrading the package leaves existing YAML files in place.

### How QEMU accesses the disk

System libvirt (`qemu:///system`) manages the VM, its [directory storage pool](https://libvirt.org/storage.html#directory-pool), network, and filter. Machine names must be unique across the workstation. The app prepares the Ubuntu image in a temporary directory and uploads it through libvirt. QEMU can then access the disk without [traversing a private home directory](https://libvirt.org/drvqemu.html). AI Workspace leaves home directory permissions unchanged. Managing the system libvirt instance still requires local authorization.

Use `aibox paths` to see the configured locations, even when libvirt is offline. Check free space on the filesystem containing `/var/lib/libvirt/images`. Disks and internal snapshots use that filesystem. A home directory backup covers your configuration and credentials by default only if it includes hidden directories. Back up the VM volumes separately while the machine is off. Moving them by hand can break paths registered in libvirt.

## Choose a GPU

Open **⚙ Settings → Graphics card**, select a mode or a detected GPU, and save. Use `aibox status` to inspect the actual GPU and `aibox gpu list` to see the choices. Your selection takes effect on the next cold start. An active session keeps running.

```yaml
graphics:
  acceleration: true
  gpu: auto
```

- `auto` prefers a dedicated GPU and tries other available cards if graphics initialization fails. It estimates the order from the PCI model and reported video memory when available. It does not benchmark the cards.
- `power-save` prefers an integrated GPU. Both automatic modes require hardware 3D.
- A PCI identifier such as `pci-0000:01:00.0` pins the VM to a specific GPU. AI Workspace resolves the identifier at each start. If the card is missing or fails to initialize, startup stops with an error.

```bash
aibox gpu list
aibox gpu set auto
aibox gpu set power-save
aibox gpu set pci-0000:01:00.0   # Use an ID from your local list.
aibox status
aibox check
```

The `graphics` section is required. The selected GPU renders on the host through VirGL. OpenGL may work directly on the host while failing under libvirt. In automatic modes, AI Workspace remembers graphics initialization failures for the current user until the host reboots. After fixing a driver issue, run `aibox gpu retry` to retry on the next cold start. Pinning a GPU bypasses this cache. AI Workspace leaves global AppArmor rules and NVIDIA device permissions unchanged.

On the test workstation, NVIDIA driver 620.73.04 returned `EGL_NOT_INITIALIZED` for the RTX 5070 Ti under libvirt. The integrated Radeon then started GNOME and passed the hardware rendering test. Disk errors, network errors, and failures after the guest starts do not trigger a second boot.

## Edit the configuration

The default machine’s configuration file is **`~/.config/ai-workspace/workspaces/ai-workspace.yaml`**. The directory respects `XDG_CONFIG_HOME`. Open the gear menu to edit settings in a form or select **Advanced → Edit YAML**. The CLI tries `VISUAL`, then `EDITOR`, then `sensible-editor`. Saving validates the fields and replaces the file atomically. Keep secrets out of the YAML. Saving rewrites the formatting and drops comments.

YAML describes the desired configuration. **Libvirt stores the actual domain definition as XML.** AI Workspace reads that definition, shows differences, and changes only the fields it manages. Inspect the persistent XML with `virsh -c qemu:///system dumpxml ai-workspace --inactive`. After changing resources in virt-manager, use **Read from VM** to import those values into the form. The IP and MAC addresses are fixed at creation.

```bash
aibox config path
aibox config show
aibox config edit
aibox config validate
aibox config diff
aibox stop
aibox status          # Wait for the "shut off" state.
aibox config apply
aibox start
```

Power the machine off before applying changes to vCPUs, RAM, disk size, SPICE settings, or shared folders. **Growing a disk is permanent.** At the next startup through AI Workspace, the launcher finishes growing the ext4 root partition and applies mounts over SSH. Failed steps remain pending for the next attempt. Agent selection and scheduling sync separately.

### Clipboard and file transfers

The two [SPICE settings](https://libvirt.org/formatdomain.html#graphical-framebuffers) are independent. In **Settings → Sharing with the host**, turn each feature on or off. Save, shut down the VM, apply the changes, then reopen the desktop. In YAML, the defaults are

```yaml
security:
  clipboard: true
  file_transfer: true
```

Use Ctrl+V in a graphical editor or Ctrl+Shift+V in a terminal. At the Ubuntu sign-in screen, use **Type in VM** if paste is unavailable. For a one-time file transfer, drag a file into the signed-in desktop from a supported SPICE client or use `scp`. File transfer never mounts a host directory. For untrusted tasks, turn off clipboard sharing before copying secrets on the host.

### Share a specific folder

Open **Shared folders** and start with read-only access. This YAML excerpt shares an existing directory owned by your host account.

```yaml
shared_folders:
  - source: ~/Projets/documentation
    target: /mnt/docs
    readonly: true
```

The [VirtioFS](https://libvirt.org/kbase/virtiofs.html) share appears at `/mnt/docs` in the VM. Source directories must be subdirectories with no hidden path components of your home directory. Their paths cannot include symbolic links or overlap one another. Check their contents, including nested hidden files such as `.env`. Passthrough permissions use numeric user IDs. Compare `id -u` on each side if access fails. Run `aibox shares sync` to reapply mounts for active devices.

An agent can read and transmit shared data. Write access also lets it modify or delete files on the host. Keep credentials, the launcher checkout, scripts that run on the host, and production data out of shares. **Restoring a VM snapshot never restores shared folders.**

## What gets installed

AI Workspace starts from the official [Ubuntu Cloud 26.04 LTS amd64 image](https://cloud-images.ubuntu.com/releases/26.04/release/). The [download script](scripts/image.sh) verifies the manifest signature against the Ubuntu keyring, then checks the image’s SHA-256 digest. [Cloud-init](src/ai_workspace/provision.py) configures the accounts, local password, network, and disk. The guest uses the Ubuntu GNOME session from `ubuntu-desktop-minimal`, plus the applications selected in [desktop.sh](guest/desktop.sh). This keeps the installation smaller than the extended Ubuntu Desktop ISO installation.

| Component | Packages and sources |
|---|---|
| Desktop | GDM, GNOME Shell on Wayland, Yaru, Nautilus, Ptyxis, GNOME Text Editor, PDF and image tools, keyring, XWayland, Mesa, and the SPICE agent. The guest defaults to `fr_CH.UTF-8`, the `ch+fr` keyboard, and Europe/Zurich time. |
| Development | Git, GitHub CLI, SSH, tmux, ripgrep, jq, compilers, Python, pip, venv, Node.js, and npm from [Ubuntu packages](guest/system.sh). |
| Applications | [Mozilla Firefox, Microsoft VS Code, and Docker](guest/apps.sh) from their vendors’ APT repositories, with signing key fingerprints verified. Docker runs rootless with Buildx and Compose. The system Docker service is disabled. |
| User tools | [uv, pnpm, Playwright, and Chromium](guest/tools.sh) for `dev`. The script pins the direct versions of uv, pnpm, and Playwright. |
| Optional agents | [Codex](https://www.npmjs.com/package/@openai/codex) via `@openai/codex`, [Claude Code](https://www.npmjs.com/package/@anthropic-ai/claude-code) via `@anthropic-ai/claude-code`, [Mistral Vibe](https://pypi.org/project/mistral-vibe/) via `uv tool install mistral-vibe`, [OpenCode](https://www.npmjs.com/package/@opencode/cli) via `@opencode/cli`, and [Google Antigravity CLI](https://antigravity.google/docs/cli/reference/) from Google’s Linux release. The commands `codex`, `claude`, `vibe`, `opencode`, and `agy` live under `~/.local/bin` in the VM. |

### Tested versions

These versions were observed on December 28, 2026. Package repositories may now serve different versions.

- **Host** — Ubuntu 26.04.1, QEMU 10.2.1, libvirt 12.0.0, virt-manager 5.1.0, virglrenderer 1.2.0, virtiofsd 1.13.2, GTK 4.22.4, libadwaita 1.9.1, PyGObject 3.56.2, and PyYAML 6.0.3. See [packaging/control](packaging/control) for the package dependencies.
- **Guest** — GNOME Shell 50.1, Firefox 162.0.2, VS Code 1.151.1, Git 2.53.0, gh 2.46.0, Python 3.14.4, uv 0.14.0, Node 22.22.1, npm 9.2.0, pnpm 12.31.0, tmux 3.6, Docker 29.10.2, Compose 5.8.1, and Playwright 1.66.1.
- **Agents** — Codex 0.180.0, Claude Code 2.1.358, Mistral Vibe 3.2.9, and OpenCode 2.6.7. Run `aibox agents list` to see the current inventory.

### Google Antigravity (Gemini)

Google [moved personal Gemini CLI users to Antigravity CLI](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/). The selection key is `gemini`. It installs the terminal tool `agy`. Launch it in the guest to sign in. The [installer](guest/agents.sh) checks the SHA-512 digest in Google’s Linux x64 release manifest and the reported version before replacing the binary. Installation and update of 1.6.4 were tested in an isolated directory.

To add it to an existing VM, select **Agents and updates → Antigravity (Gemini) → Apply changes**, or set `agents.gemini: true` and run `aibox agents sync`. Existing workspaces without this selection keep it off. To update it individually, use `aibox agents update gemini`. The tool may also update itself independently of the AI Workspace schedule.

## Installation and updates

AI Workspace [copies scripts](src/ai_workspace/remote.py) to `/usr/local/lib/aibox` in the guest. System scripts run through `ops`. Agent downloads and installs through npm, uv and Google’s release service run as `dev`. The [post-install script](guest/post-install.sh) writes the selection to `/etc/aibox-agents` and configures the systemd timer. The [agent list and registries](guest/agents.sh) are defined in code. The YAML contains no executable commands.

| Command | Effect |
|---|---|
| `aibox agents list --json` | Read installed versions from a running VM and show which agents the machine manages. |
| `aibox agents sync` | Install missing agents, refresh shortcuts, and apply the schedule. Deselecting an agent preserves its executable, sessions, and data. |
| `aibox agents update` | Compare selected agents with their upstream release versions and install versions that differ. |
| `aibox agents update vibe` | Update only the specified agent for this invocation. |
| `aibox setup` | Repeat the full installation, upgrade Ubuntu packages, apply settings, and run checks. Close your work session first. |
| `aibox bootstrap` | Create the VM if needed, run `setup`, and install SSH aliases and shortcuts. Run it again to resume an interrupted installation once the VM has been defined. |

In **Agents and updates**, choose a frequency and select **Apply changes**. The configuration accepts `updates.enabled` and `updates.channel` (`daily` or `weekly`). The scheduled job upgrades APT packages and then updates managed agents. It adds a random delay of up to 30 minutes and catches up on missed runs when the guest next boots. It never powers on a stopped VM. Ubuntu security updates run independently. Automatic reboots are disabled.

To check the next run and the log, open `aibox admin` and run `systemctl list-timers aibox-update.timer` and `sudo journalctl -u aibox-update.service`. After a kernel update, check for `/var/run/reboot-required` and choose when to reboot. The timer leaves the host application, project dependencies, and the tools pinned by `tools.sh` unchanged. Vendors may provide their own updaters.

## Isolation and limitations

- **Hardware 3D is required.** [VirtIO-GPU with VirGL](https://www.qemu.org/docs/master/system/devices/virtio/virtio-gpu.html) uses a DRM render node on the host. The [SPICE console](https://libvirt.org/formatdomain.html#graphics-devices) is local and exposes no public port. `aibox check` draws into an EGL/GLES framebuffer, reads the color back, and rejects known software renderers. The desktop has been tested with Radeon and Mesa. Rendering uses host drivers. The VM receives no PCI passthrough, CUDA access, or dedicated VRAM.
- **Each machine has its own NAT network.** The default machine uses bridge `virbr-ai` at `192.168.241.1` and guest address `192.168.241.2`. The [libvirt filter](src/ai_workspace/workspace.py) allows SSH from this gateway, DNS to it, and outbound public connections over TCP 22/80/443 and UDP 123. It blocks specified private and local address ranges. HTTPS can carry data out of the VM. Public addresses reachable through a VPN may still be accessible. The filter does not restrict destinations by domain name.
- **Clipboard sharing is bidirectional.** By default, SPICE clipboard sharing and file transfers are enabled. The guest may receive sensitive data you copy on the host. Host directory mounts, SSH agent forwarding, and the host Docker socket are excluded by default. Use separate identities and limit their permissions on remote services.
- **Protect the access files.** AI Workspace stores both SSH private keys and the initial plaintext password under `~/.local/share/ai-workspace/machines/<name>/`. The private directory uses mode 0700 and credentials use 0600. Never share it. The `ops` account has passwordless sudo in the guest. SSH records the server key on first connection. Investigate unexpected changes. Installation adds an `Include` to `~/.ssh/config` and saves any previous content in `ssh-config.before`.
- **Data persists after uninstall.** Use `aibox paths` to locate the disk and cloud-init seed. Disks and snapshots may contain credentials. Use host disk encryption and keep separate backups. Removing the package leaves VMs and their settings in place.

## Diagnostics and logs

Open **Diagnostics and logs** in the control panel or from an error dialog. The first view checks the host, graphics, settings, libvirt, storage, networking and access files. When the VM is running, it also checks SSH, the desktop, guest disk space and the selected executables. Use the selector for the logs and the refresh button to recheck. The copy button copies only the displayed report. Review it for sensitive details before sharing.

```bash
aibox doctor
aibox --machine labo doctor --json
aibox logs -n 50
aibox logs --source libvirt
aibox logs --source guest --json
```

- `doctor` leaves a stopped VM off. It reports skipped checks, returns 1 on errors and 0 otherwise. JSON includes stable check IDs, status and localized details. Use `aibox check` for a full in-guest test that can start the VM and exercise browsers and 3D rendering.
- `logs` shows recent app actions, setup steps and failures, including those before the VM first boots. The private local log rotates at about 256 KiB. Commands do not record interactive sessions, password output or raw installer streams.
- `--source libvirt` reads startup and error lines from the VM’s QEMU log when accessible, otherwise it searches the local service journal for the machine name. Availability depends on host permissions.
- `--source guest` explicitly requests the current boot’s service logs over the existing `ops` SSH connection, including cloud-init, networking, GDM, SPICE and scheduled updates. The VM must be running. Both log commands and doctor accept `--json`. Log reports can contain filenames, addresses or other private information despite filtering.

## Snapshots and troubleshooting

Shut the VM down completely before taking a snapshot. Snapshots preserve the disk and domain definition. The host YAML and shared folders stay outside the snapshot. **Restoring a snapshot discards later changes inside the VM.** Back up your work first. AI Workspace requires confirmation and refuses to restore a snapshot whose shares differ from the current VM’s.

```bash
aibox snapshot list
aibox snapshot create before-upgrade
aibox snapshot note before-upgrade "Desktop verified before upgrade"
```

In **Snapshots**, the actions become available when the VM is fully off. Select the trash icon to permanently delete one snapshot and its local note. Review the name and confirm. The equivalent CLI command is `aibox snapshot delete before-upgrade --yes`. The current VM disk and any child snapshots are preserved. Deleting a snapshot removes the ability to restore that point.

Only run the following command if you have backed up your work and want to restore a snapshot you kept.

```bash
aibox snapshot restore before-upgrade --yes
aibox config diff
```

### SSH stops working after a desktop change

[network.sh](guest/network.sh) preserves the cloud-init static IP with Netplan’s `networkd` renderer. Check the console, address, filter, and SSH service.

### Installation stops partway through

`aibox create` prepares the base VM. `aibox setup` installs guest components. `aibox install` sets up local shortcuts. If creation stopped before the domain was defined, inspect any keys, storage pool, filter, and network with the same name before retrying. AI Workspace rejects naming conflicts.

### Graphics fail to initialize

AI Workspace pairs [EGL headless rendering with SPICE](https://libvirt.org/formatdomain.html#graphical-framebuffers). QEMU renders the VM on the selected GPU with VirGL and sends the resulting image to the local console. This avoids a black screen when the viewer cannot import graphics buffers across GPUs. The extra copy can cost some display performance. Keep SPICE’s own OpenGL option off and VirtIO 3D on. The console uses a local socket without a TCP listener.

Check QEMU’s permissions on `/dev/dri/renderD*`, the OpenGL and SPICE modules, and the output of `aibox check`. A DRM render node alone does not guarantee VirGL driver compatibility.

## Testing and packaging

The host application lives in [src/ai_workspace](src/ai_workspace). The small
[`ai` launcher](ai) loads it from the checkout or the Debian installation.
[guest/](guest) contains the scripts deployed inside the VM, and [scripts/](scripts)
contains build, download and translation tools. Run the checks from the repository root.

```bash
sudo apt install libgtk-4-bin jq dpkg python3-babel
./scripts/translations.py --check
PYTHONPATH=src /usr/bin/python3 -m unittest discover -s tests -v
./tests/ui.sh
./scripts/build-deb.sh
apt-get -s --no-remove install ./dist/ai-workspace_1.0.0~rc7_amd64.deb
```

The GTK test runs in both languages on a private Broadway display with a simulated VM. Run `AI_UI_CAPTURE=assets/launcher.png AI_UI_NEW=assets/new-machine.png ./tests/ui.sh` to reproduce the screenshots. [CI](.github/workflows/ci.yml) runs the tests that work without a VM and checks the Debian package. The package includes the application, scripts, Ubuntu Dev template, and launcher. Installing it leaves VM creation to you.

On a KVM test host, `aibox check` uses a real VM. `/usr/bin/python3 tests/live.py` expects the default machine to be running with its original configuration and no shared folders. It checks both SSH identities and tests whether the guest can reach a temporary listener on the host bridge. The tests need no provider accounts and make no inference API calls.

### Maintaining the translations

The host application uses Python’s gettext library. English strings live in the source code. The [French catalog](po/fr.po) and its compiled `.mo` file are included in the repository, so normal use requires no translation build tools. To change a message, wrap the English string in `_()` and apply named placeholders after translation. Run `./scripts/translations.py --update`, edit the French catalog, then run `./scripts/translations.py` to rebuild it. Commit both files. The check above verifies missing messages, placeholders and the compiled translations. The desktop file uses native `[fr]` entries. Guest maintenance scripts select their own short status messages using `AIBOX_LANG` for the duration of each command.

## Roadmap

| Milestone | Available in 1.0.0~rc7 |
|---|---|
| 0.2 · Desktop and configuration | Ubuntu GNOME on Wayland, hardware 3D, validated YAML, and live resource readings from libvirt. |
| 0.3 · Control panel | YAML editor, hardware and SPICE settings, and VirtioFS folders with read-only access by default. |
| 0.4 · Maintenance | Installation and inventory for all five agents, individual and scheduled updates, browser and GPU tests. |
| 0.5 · Machines | Separate identities and networks, configurable agents, and creation, restoration, and deletion of cold snapshots. |
| 1.0 · Distribution | First-run wizard, unified CLI, documentation, GTK tests, English and French localization, and a local Debian package. |

Before publication, the project still needs a license, a verified CI run on the remote repository, and testing on Intel and NVIDIA workstations without an AMD GPU. The package installs scripts that fetch tools from their publishers. Each tool remains subject to its own terms of use.
