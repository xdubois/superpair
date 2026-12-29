# SuperPair

<img src="assets/launcher.png" alt="SuperPair showing a running Ubuntu VM with Open desktop and Open terminal actions" width="276" align="right">

**A second computer for you and your AI coding agents.**

Start a coding agent from your terminal. Open the same project in VS Code and try it in Firefox. Everything runs in one dedicated Ubuntu VM on your computer, with a full GNOME desktop and hardware graphics. Your repositories, tools and settings stay there between sessions.

Once the VM is set up, run any of these on the host. SuperPair starts the VM if needed.

```bash
spair              # Open a shell in the VM
spair run codex    # Start Codex directly
spair desktop      # Open the Ubuntu desktop
spair gui          # Manage machines and tools
```

`superpair` is the long form of `spair`. Both commands work the same way.

<br clear="right">

## Install on Ubuntu 26.04

**Quick install** · Coming with the first public stable release.

```bash
curl -fsSL https://github.com/xdubois/ai-workspace/releases/latest/download/install.sh | bash
```

**Trying SuperPair today?** Run `./install.sh --from-source` from this checkout. APT installs the host app, QEMU, libvirt and virt-manager. The [older private RC9 package](https://github.com/xdubois/ai-workspace/releases/download/v1.0.0-rc9/ai-workspace-amd64.deb) is available to signed-in testers under the AI Workspace name. That release uses `aibox` and predates the commands above. See [Upgrading from RC9](#upgrading-from-rc9) if you already have it.

You need an amd64 Ubuntu 26.04 desktop with hardware virtualization enabled, a GPU with hardware 3D acceleration and internet access. The default VM uses 8 virtual CPUs, 20 GiB of RAM and up to 40 GiB of disk. You can adjust them before setup.

## Set up once

Open **SuperPair** from the app menu or type `spair`. The first launch opens the [VM creation window](assets/new-machine.png).

1. Give your VM a name, such as `studio`. Keep the preselected tools or choose a smaller set.
2. Check **Resources** and **Sharing with the host**. Select **Create VM** and confirm **Create and install**. Setup downloads several gigabytes, installs the desktop and development tools, and runs checks.
3. Select **Open terminal** to start working. For the graphical session, use **Open desktop** and sign in as `dev` with the initial password under **Desktop password**. Sign in to the agents you use inside the VM.

**Prefer the terminal?** Run `spair new` instead of the wizard. This creates your first VM as `studio` and selects it when setup succeeds. For a smaller install, use `spair new studio --agents codex,claude`. The desktop and core development tools are included either way.

**Clipboard sharing and file transfers are on by default.** Agents may read text you copy on the host. Turn off clipboard sharing before copying secrets. No host folders are shared by default. Add specific folders in **Shared folders**, initially read-only. The `dev` account has no sudo access unless you explicitly enable it at creation.

## Work from either side

Run these commands on the host to start a project in the VM. Replace `demo` with any project folder under the VM's `~/projects`.

```bash
spair run mkdir -p projects/demo
spair run -C projects/demo git init
spair run -C projects/demo codex
```

In a second host terminal, run `spair desktop`. Open `~/projects/demo` in VS Code inside Ubuntu. Edits made by the agent are already there. If you start a web server in the VM, open its localhost address in the VM's Firefox.

`spair run` runs as `dev` in the VM's home directory. Use `-C` before the program to change directories inside the VM. Arguments, standard input and exit codes pass through, so scripts work too.

```bash
spair run -C projects/demo git status --short
spair run python3 --version
spair run claude
```

| Task | Host command |
| --- | --- |
| Open a shell | `spair`, `spair shell` or `spair ssh` |
| List machines and select one | `spair list`, then `spair use studio` |
| Use another VM once | `spair -m lab run codex` |
| Inspect or shut down the active VM | `spair status` or `spair stop` |
| Diagnose a problem | `spair doctor` or `spair logs` |
| See all commands, including snapshots and configuration | `spair --help-all` |

To save a restore point, shut down the VM and take a snapshot from the app. Snapshots exclude shared folders. For administration, `spair admin` opens a separate `ops` session with sudo access.

## What's installed

Start with the defaults and add more apps later in **Agents, apps and updates**.

| Category | Inside the VM |
| --- | --- |
| Desktop | Ubuntu 26.04 LTS, GNOME, Firefox, VS Code |
| Development | Git, GitHub CLI (`gh`), GitLab CLI (`glab`), SSH, Python, uv, PHP CLI, Composer, Rust, Cargo, Node.js, npm, pnpm, fnm |
| Containers and testing | Rootless Docker, Compose, Playwright with its own Chromium |
| Command-line agents | Codex CLI (`codex`), Claude Code (`claude`), Mistral Vibe (`vibe`), OpenCode (`opencode`), Google Antigravity CLI (select `gemini`, run `agy`) |
| Desktop apps | ChatGPT Desktop (`chatgpt`, includes Codex), Claude Desktop (`claude-desktop`), [Antigravity App](https://antigravity.google/download/?os=linux) (`antigravity-app`) |

New VMs start with all eight options selected. You can select each tool independently. To use Codex on the desktop, open **ChatGPT** in GNOME and select **Codex** in the sidebar. Open **Claude** for Claude Desktop or **Antigravity App** for Google's desktop client. Antigravity App works independently of Antigravity CLI (`agy`) and Antigravity IDE. Sign in inside the VM.

Existing VMs keep their selections. To add a desktop app, open **Agents, apps and updates**, select it and click **Apply changes**. Each app uses its publisher’s signed APT repository. Deselecting an app and applying the change stops managed updates and keeps the installed app and its data.

<details>
<summary>Advanced tool selection and updates</summary>

In the CLI, `--agents` takes the complete selection. Use `--agents none` to skip both groups. For example, create settings for a VM with only the three desktop apps, or with Codex CLI and Claude Desktop.

```bash
spair -m desktop-only init --agents chatgpt,claude-desktop,antigravity-app
spair -m mixed init --agents codex,claude-desktop
```

After editing the `agents` section of an existing VM's YAML file, run `spair -m NAME agents sync`. Use `spair -m NAME agents update antigravity-app` to update the desktop app alone, or `spair -m NAME agents update gemini` to update just the CLI.

In the VM or over SSH, run `fnm install --lts --use` to switch to Node.js LTS or `fnm use system` to return to Ubuntu's version. In a project with a `.nvmrc` or `.node-version`, run `fnm use` to select an installed version.

See the [package list and sources](guest/packages.yml). Run `spair agents list` while the VM is running to see installed versions and which tools receive managed updates.

</details>

<details>
<summary>Run Laravel Sail with rootless Docker</summary>

Setup installs PHP CLI and Composer. If either is missing, run `spair -m NAME setup` on the host.

In the VM, run `composer install` in a project that already uses [Laravel Sail](https://laravel.com/docs/sail). Sail uses the VM's Docker daemon directly. The first image build needs several gigabytes of free space.

Use a port above 1023 and let Sail's CLI write files as `dev`. Set these values in the project's local `.env` file.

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

Keep these settings local to this VM. With [rootless Docker](https://docs.docker.com/engine/security/rootless/uid-gid-mapping/), container UID 0 maps to `dev` in the VM. This lets PHP write to `storage`, `bootstrap/cache` and SQLite files without changing their permissions.

Run `./vendor/bin/sail up -d` and open <http://127.0.0.1:8080> in the VM's browser.

</details>

**Tested with** Ubuntu 26.04.1, QEMU 10.2.1, libvirt 12.0.0 and GNOME 50.1.

## Move your conversations

Close the agents first. In **Agent history**, choose the VM or **This PC**, select the agents and click **Export…** to save a ZIP on this PC. Choose the destination environment and click **Import…** to open that ZIP. Start the VM only if you are transferring its conversations.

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

- **Codex and Claude Code** use their native transcripts. Home paths and active VM shares are matched automatically.
- **Mistral Vibe** uses its session files, including compressed chunks and saved plugin data.
- **OpenCode** requires its v2 CLI. A missing project directory falls back to the destination user’s home.
- **Antigravity CLI** (`gemini`) uses per-conversation database snapshots or legacy files. This is experimental. Check that the conversations appear before retiring the source VM.

The VM keeps existing OpenCode and Antigravity conversations and sessions already stored at a different path. An interrupted import may have copied some files. The original ZIP stays intact.

</details>

## Upgrading from RC9

If you installed the old Debian package, close the app and run `sudo apt remove ai-workspace` before installing SuperPair. The new installer refuses to remove packages automatically. VM disks, keys, settings and SSH aliases stay in place. SuperPair continues to use the existing `ai-workspace` data directories. Replace `aibox ssh` with `spair` and `aibox` with `spair gui` in scripts.

If you installed shortcuts from a checkout, they may still point to it. Use `./install.sh --from-source --migrate` or `bash install.sh --local --migrate` to back up matching shortcuts after a successful installation. Open a new terminal and check `command -v spair` and `spair --version`.

<details>
<summary>Release verification and manual builds</summary>

For a signed SuperPair release, download `install.sh`, `superpair-amd64.deb`, `SHA256SUMS` and `SHA256SUMS.asc` together from [Releases](https://github.com/xdubois/ai-workspace/releases). Run `bash install.sh --verify` to check the signed checksum or `bash install.sh --local` to verify, install and run diagnostics. Use your regular account. Only APT needs sudo.

For the old RC9 preview, use the installer and package from that release together. Its one-time test key fingerprint is `85EE 5B29 A126 D1A7 7C0C A3A3 243E 5BAA AEBB 4C55`.

To build and install the SuperPair package manually from this checkout, run the following commands.

```bash
sudo apt install python3-yaml desktop-file-utils
./scripts/build-deb.sh
version=$(awk '/^Version: / {print $2}' packaging/control)
sudo apt install "./dist/superpair_${version}_amd64.deb"
spair
```

</details>

## Update or uninstall

Install a newer release to update the host app. The VM's automatic updates cover guest software only. To remove the host app, run `sudo apt remove superpair`. Your VMs, settings, SSH aliases and credentials remain on the computer.

## Troubleshooting

Open **Diagnostics and logs** in the app or run `spair doctor` on your computer. It works even when the VM is off. For recent startup errors, run `spair logs`.

If libvirt denies access, check `virsh -c qemu:///system list --all` as your regular user. After a change to your group memberships, sign out and back in.

## License

SuperPair is licensed under [Apache 2.0](LICENSE). Software installed inside the VM has its own licenses.
