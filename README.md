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

Close the agents, keep the VM running and open **Agent history** in AI Workspace. Choose an action and the agents to include. Export creates one private ZIP on this PC. Restore a trusted ZIP into another VM or back onto this PC, even if the original VM is gone. **Import from this PC** copies local sessions directly into the selected VM.

Each agent keeps its own session format. Existing session IDs are skipped, including when the copies have diverged. Transfers leave the originals in place. Install the corresponding agents and sign in separately. Keep your project files backed up separately too.

**Keep the ZIP private.** It is unencrypted. Conversations may contain secrets, code and tool output. Vibe sessions also carry plugin data. Only import from machines and archives you trust. A VM receiving your history can read it.

<details>
<summary>Commands and supported formats</summary>

```bash
aibox --machine work history export ~/work-history.zip
aibox --machine new-work history restore ~/work-history.zip --yes
aibox --machine new-work history import --agent codex --agent claude --yes
aibox history restore ~/work-history.zip --to-pc --yes
```

Omit `--agent` for all five CLI agents. Restore and import support `--map OLD NEW` for an absolute project directory or prefix. Home paths are adjusted automatically for Codex, Claude Code and OpenCode. Direct imports also recognize active VirtioFS shares. An explicit path mapping takes priority. Message text stays unchanged.

| Agent | Native history in the default user profile |
| --- | --- |
| Codex | Active and archived rollout files, including compressed JSONL. If a session is missing from the picker, use `codex resume ID` with the original provider configured. |
| Claude Code | Project transcripts, subagent conversations and saved text tool results in `~/.claude/projects`. |
| Mistral Vibe | Session journals and saved plugin manifests and blobs in `~/.vibe/logs/session`. Plugin availability and project paths can affect resumption. |
| OpenCode | Local v2 sessions via the installed `opencode session export` and `import` commands. The shared database stays in place. |
| Antigravity (`gemini`) | Experimental per-conversation database snapshots, legacy `.pb` files and available transcripts. The shared picker index is left intact. Verify recovery before retiring a VM. |

Only local CLI stores are covered. Cloud-only chats, app settings, authentication stores and custom storage locations are outside this transfer. A failed transfer may have added some sessions. Check the result and retry with the affected agent selected.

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
