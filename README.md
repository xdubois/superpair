# AI Workspace

Run coding agents, VS Code and a browser together in a local Ubuntu virtual machine. Your projects and tools stay in the VM between sessions. You choose which folders on your computer it can access.

## Install on Ubuntu 26.04

**Quick install** · Available with the first public stable release.

```bash
curl -fsSL https://github.com/xdubois/ai-workspace/releases/latest/download/install.sh | bash
```

**Testing the private preview?** [Download RC9 for Ubuntu (.deb)](https://github.com/xdubois/ai-workspace/releases/download/v1.0.0-rc9/ai-workspace-amd64.deb) while signed in to GitHub. Run this command from the download folder.

```bash
sudo apt install ./ai-workspace-amd64.deb
```

Open **AI Workspace** from the app menu or run `aibox`. APT installs QEMU, libvirt and virt-manager. You create the VM on first launch.

You'll need an **amd64** desktop with hardware virtualization enabled, a GPU with hardware 3D acceleration and an internet connection. The default VM uses 8 virtual CPUs, 20 GiB of RAM and up to 40 GiB of disk. You can adjust these before setup.

<details>
<summary>Releases and package verification</summary>

From [Releases](https://github.com/xdubois/ai-workspace/releases), download `install.sh`, `ai-workspace-amd64.deb`, `SHA256SUMS` and `SHA256SUMS.asc` into one folder. Run `bash install.sh --verify` to check the signed package checksum or `bash install.sh --local` to verify, install and run diagnostics. Run the script as your regular user. Only APT needs sudo.

RC9 uses a one-time preview signing key. Obtain the installer from the trusted repository. The public key fingerprint is `85EE 5B29 A126 D1A7 7C0C A3A3 243E 5BAA AEBB 4C55`.

</details>

<details>
<summary>Build from source</summary>

From a checkout of this repository, run `./install.sh --from-source` to build and install a local package. To build it yourself first, run the following commands from the project folder.

```bash
sudo apt install python3-yaml desktop-file-utils
./scripts/build-deb.sh
version=$(awk '/^Version: / {print $2}' packaging/control)
sudo apt install "./dist/ai-workspace_${version}_amd64.deb"
aibox
```

</details>

## Create your first workspace

<img src="assets/launcher.png" alt="AI Workspace with a running Ubuntu VM" width="280" align="right">

1. Select **Create VM**, name the machine and choose your command-line agents and desktop apps. Review **Resources** and **Sharing with the host**, then select **Create VM** and confirm **Create and install**. Setup downloads several gigabytes.
2. Select **Open desktop** and sign in as **AI Workspace** (`dev`). Find the initial password under **Desktop password**.
3. Clone a repository into `~/projects` inside the VM. Open it in VS Code or a terminal and sign in to your chosen agents.

You can change settings, add agents and share folders from the app. To save a restore point, shut down the VM and take a snapshot. Snapshots exclude shared folders.

**Clipboard sharing and file transfers are on by default.** Agents may read text you copy on your computer. Turn off the shared clipboard in **Settings** before copying secrets.

<br clear="right">

## What's installed

| Category | Inside the VM |
| --- | --- |
| Desktop | Ubuntu 26.04 LTS, GNOME, Firefox, VS Code |
| Development | Git, GitHub CLI (`gh`), GitLab CLI (`glab`), SSH, Python, uv, PHP CLI, Composer, Rust, Cargo, Node.js, npm, pnpm, fnm |
| Containers and testing | Rootless Docker, Compose, Playwright with its own Chromium |
| Command-line agents | Codex CLI (`codex`), Claude Code (`claude`), Mistral Vibe (`vibe`), OpenCode (`opencode`), Google Antigravity CLI (select `gemini`, run `agy`) |
| Desktop apps | ChatGPT Desktop (`chatgpt`, includes Codex), Claude Desktop (`claude-desktop`), [Antigravity App](https://antigravity.google/download/?os=linux) (`antigravity-app`) |

New VMs start with all eight options selected. You can select each tool independently. To use Codex on the desktop, open **ChatGPT** in GNOME and select **Codex** in the sidebar. Open **Claude** for Claude Desktop or **Antigravity App** for Google's desktop client. Antigravity App works independently of Antigravity CLI (`agy`) and Antigravity IDE. Sign in inside the VM.

Existing VMs keep their selections. To add a desktop app, open **Agents, apps and updates**, select it and click **Apply changes**. Each app uses its publisher’s signed APT repository. Deselecting an app and applying the change stops managed updates and keeps the installed app and its data.

In the CLI, `--agents` takes the complete selection. Use `--agents none` to skip both groups. For example, create settings for a VM with only the three desktop apps, or with Codex CLI and Claude Desktop.

```bash
aibox --machine desktop-only init --agents chatgpt,claude-desktop,antigravity-app
aibox --machine mixed init --agents codex,claude-desktop
```

After editing the `agents` section of an existing VM's YAML file, run `aibox --machine NAME agents sync`. Use `aibox --machine NAME agents update antigravity-app` to update the desktop app alone, or `aibox --machine NAME agents update gemini` to update just the CLI.

In the VM or over SSH, run `fnm install --lts --use` to switch to Node.js LTS or `fnm use system` to return to Ubuntu's version. In a project with a `.nvmrc` or `.node-version`, run `fnm use` to select an installed version.

See the [package list and sources](guest/packages.yml). Run `aibox agents list` while the VM is running to see installed versions and which tools receive managed updates.

<details>
<summary>Run Laravel Sail with rootless Docker</summary>

Setup installs PHP CLI and Composer. If either is missing, run `aibox --machine NAME setup` on the host.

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
aibox --machine work history export ~/work.zip
aibox --machine new-work history import ~/work.zip --yes
aibox history export ~/pc.zip --pc --agent codex --agent claude
aibox history import ~/work.zip --pc --yes
```

Use `--pc` for this computer and repeat `--agent` to select specific agents. The default is all five CLI agents. Import uses each agent’s standard local history directory.

- **Codex and Claude Code** use their native transcripts. Home paths and active VM shares are matched automatically.
- **Mistral Vibe** uses its session files, including compressed chunks and saved plugin data.
- **OpenCode** requires its v2 CLI. A missing project directory falls back to the destination user’s home.
- **Antigravity CLI** (`gemini`) uses per-conversation database snapshots or legacy files. This is experimental. Check that the conversations appear before retiring the source VM.

The VM keeps existing OpenCode and Antigravity conversations and sessions already stored at a different path. An interrupted import may have copied some files. The original ZIP stays intact.

</details>

## Update or uninstall

To update the host app, repeat the installation with a newer [release](https://github.com/xdubois/ai-workspace/releases). The VM's automatic updates cover guest software only.

If you previously ran `./ai install`, your local shortcuts may still point to a checkout. Close the app, download the four verification files listed above and run `bash install.sh --local --migrate` from their folder to back up matching shortcuts. Reopen your terminal and check `command -v aibox` and `aibox --version`.

To remove the host app, run `sudo apt remove ai-workspace`. Your VMs, settings, SSH aliases and credentials remain on the computer.

## Troubleshooting

Open **Diagnostics and logs** in the app or run `aibox doctor` on your computer. It works even when the VM is off. For recent startup errors, run `aibox logs`.

If libvirt denies access, check `virsh -c qemu:///system list --all` as your regular user. After a change to your group memberships, sign out and back in.

## License

AI Workspace is licensed under [Apache 2.0](LICENSE). Software installed inside the VM has its own licenses.
