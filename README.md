# SuperPair

<img src="assets/launcher.png" alt="SuperPair showing a running Ubuntu VM with Open desktop and Open terminal actions" width="276" align="right">

**A second computer for you and your AI coding agents.**

Start Claude Code from your terminal. Open the same files in VS Code and preview your work in Firefox. Everything runs in a dedicated Ubuntu VM on your computer. Your projects, tools and settings stay there between sessions.

## Install on Debian, Ubuntu or a derivative

Run the Bash installer as your regular user on the host.

```bash
curl -fsSL https://superpair.dev/install.sh | bash
```

The script uses Cosign to verify the latest stable package against checksums signed by SuperPair’s GitHub Actions workflow. If Cosign is missing, it uses APT when a suitable version is available or checks a temporary Cosign binary against a pinned SHA-256 digest. APT installs SuperPair and its dependencies. Only APT needs sudo. You can also [verify the installer before running it](#verify-a-download).

<br clear="right">

### What you need

- **Host** — Debian, Ubuntu or a derivative on x86-64 (amd64), with KVM enabled, internet access, APT and sudo. Your repositories must provide Python 3.10+, GTK 4.6+, libadwaita 1.1+ and the virtualization packages below. The [installer](docs/install.sh) checks the architecture. APT resolves the dependencies without a distribution allowlist.
- **Before running the script** — Bash, `curl` and HTTPS certificates. If needed, run `sudo apt install curl ca-certificates` first.
- **VM resources** — 4 virtual CPUs, 8 GiB of RAM and up to 40 GiB of disk by default. Allow room for the host and several gigabytes of downloads. You can change the VM settings before creation.
- **Graphics** — Hardware 3D is on by default when available. Software rendering works without a GPU. You can create and use the VM entirely from a terminal.

**APT installs the host tools** listed in the [Debian package](packaging/control), including QEMU, libvirt, virt-manager, the SPICE and OpenGL modules, Python, GTK, SSH and VirtioFS. The guest is Ubuntu 26.04 GNOME. Its cloud image is verified with the bundled Ubuntu cloud image keyring. Cloud-init runs inside the VM. SuperPair installs [development tools and agents](#whats-installed) inside the VM during setup.

## Set up once

Open **SuperPair** from the app menu or type `spair`. The first launch opens the [VM creation window](assets/new-machine.png).

1. Give your VM a name, such as `studio`. Keep the preselected tools or choose a smaller set.
2. Check **Resources** and **Sharing with this computer**. Select **Create VM** and confirm **Create and install**. Setup downloads several gigabytes, installs the desktop and development tools, and runs checks.
3. Select **Open terminal** to start working. For the graphical session, use **Open desktop** and sign in as `dev` with the initial password under **Initial password**. Sign in to the agents you use inside the VM.

**Working headless?** Run `spair new` from your terminal to create and select your first VM, named `studio`. For software rendering from the start, use `spair new --no-3d`. To install just Claude Code alongside the desktop and core tools, add `--agents claude`. You can start working over SSH without opening a desktop window.

**Clipboard sharing and file transfers are on by default.** Agents may read text you copy on the host. Turn off clipboard sharing before copying secrets. No host folders are shared by default. Add specific folders in **Shared folders**, initially read-only. The `dev` account has no sudo access unless you explicitly enable it at creation.

## Start Claude Code

Once setup finishes, run this on the host. SuperPair starts the VM if needed.

```bash
spair run claude
```

To work interactively, type `spair` on the host, then `claude` at the VM’s shell prompt. Sign in to Claude Code when prompted. Both routes run Claude as `dev` inside the VM.

Ask Claude to create a simple page in `~/projects/index.html`. In another host terminal, run `spair desktop` and open that file in VS Code or Firefox. Both see the agent’s edits immediately.

`superpair` and `spair` are equivalent. `spair run` starts in the VM’s home directory. Use `-C` before the program to work in an existing project. Arguments, standard input and exit codes pass through.

```bash
spair run -C projects claude
spair run codex
spair run python3 --version
```

| Task | Host command |
| --- | --- |
| Open the Ubuntu desktop or manage VMs | `spair desktop` or `spair gui` |
| Open a shell | `spair`, `spair shell` or `spair ssh` |
| List machines and select one | `spair list`, then `spair use studio` |
| Use another VM once | `spair -m lab run codex` |
| Inspect or shut down the active VM | `spair status` or `spair stop` |
| Diagnose a problem | `spair doctor` or `spair logs` |
| See all commands, including snapshots and configuration | `spair --help-all` |

To save a restore point, shut down the VM and take a snapshot from the app. Snapshots exclude shared folders. For administration, `spair admin` opens a separate `ops` session with sudo access.

### Graphics and headless use

Automatic mode tries available GPUs with VirtIO and VirGL. If none work, the VM starts with software rendering. A GPU you select explicitly must work. SuperPair keeps the SPICE console local in both modes.

To switch an existing VM, choose **Machine settings → Graphics card → Software rendering** or run `spair gpu set software`. Use `spair gpu set auto` to restore automatic selection. Changes take effect on the next cold start. Run `spair gpu retry` to retry previously failed GPUs.

`spair doctor` reports the graphics configuration without starting the VM. `spair check` starts it if needed, tests the desktop and tools and checks hardware 3D when active, even without a desktop login.

## What's installed

Start with the defaults and add more apps later in **Software and updates**.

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

## Move your conversations

Close the agents first. In **Transfer conversations…**, choose the VM or **This PC**, select the agents and click **Export…** to save a ZIP on this PC. Choose the destination environment and click **Import…** to open that ZIP. Start the VM only if you are transferring its conversations.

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

Install a newer release to update the host app. The VM's automatic updates cover guest software only. To remove the host app, run `sudo apt remove superpair`. Your VMs, settings, SSH aliases and credentials remain on the computer.

## Troubleshooting

Open **Diagnostics** in the app or run `spair doctor` on your computer. It works even when the VM is off. For recent startup errors, run `spair logs`.

If libvirt denies access, check `virsh -c qemu:///system list --all` as your regular user. After a change to your group memberships, sign out and back in.

## License

SuperPair is licensed under [Apache 2.0](LICENSE). Software installed inside the VM has its own licenses.
