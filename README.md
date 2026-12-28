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

1. Select **Create VM**, name the machine and choose your agents. Review **Resources** and **Sharing with the host**, then select **Create VM** and confirm **Create and install**. Setup downloads several gigabytes.
2. Select **Open desktop** and sign in as **AI Workspace** (`dev`). Find the initial password under **Desktop password**.
3. Clone a repository into `~/projects` inside the VM. Open it in VS Code or a terminal and sign in to your chosen agents.

You can change settings, add agents and share folders from the app. To save a restore point, shut down the VM and take a snapshot. Snapshots exclude shared folders.

**Clipboard sharing and file transfers are on by default.** Agents may read text you copy on your computer. Turn off the shared clipboard in **Settings** before copying secrets.

<br clear="right">

## What's installed

| Category | Inside the VM |
| --- | --- |
| Desktop | Ubuntu 26.04 LTS, GNOME, Firefox, VS Code |
| Development | Git, GitHub CLI (`gh`), GitLab CLI (`glab`), SSH, Python, uv, Rust, Cargo, Node.js, npm, pnpm, fnm |
| Containers and testing | Rootless Docker, Compose, Playwright with its own Chromium |
| Optional agents | Codex CLI with ChatGPT, Claude Code CLI with Claude Desktop, Mistral Vibe, OpenCode, Google Antigravity CLI (`agy`) |

Selecting **Codex** or **Claude Code** installs both the terminal tool and its desktop app. Open **ChatGPT** and choose **Codex** in the sidebar, or open **Claude** from the GNOME app grid. Sign in inside the VM. The launchers marked **CLI** open a terminal.

For an existing VM, use **Agents and updates → Apply changes** or run `aibox --machine NAME agents sync` on the host. This also installs missing desktop apps for agents already selected. The apps use their publishers’ signed APT repositories. Turning an agent off and syncing disables its managed repository and keeps the installed tools and user data.

In the VM or over SSH, run `fnm install --lts --use` to switch to Node.js LTS or `fnm use system` to return to Ubuntu's version. In a project with a `.nvmrc` or `.node-version`, run `fnm use` to select an installed version.

See the [package list and sources](guest/packages.yml). Run `aibox agents list` while the VM is running to see your installed agent versions.

**Tested with** Ubuntu 26.04.1, QEMU 10.2.1, libvirt 12.0.0 and GNOME 50.1.

## Update or uninstall

To update the host app, repeat the installation with a newer [release](https://github.com/xdubois/ai-workspace/releases). The VM's automatic updates cover guest software only.

If you previously ran `./ai install`, your local shortcuts may still point to a checkout. Close the app, download the four verification files listed above and run `bash install.sh --local --migrate` from their folder to back up matching shortcuts. Reopen your terminal and check `command -v aibox` and `aibox --version`.

To remove the host app, run `sudo apt remove ai-workspace`. Your VMs, settings, SSH aliases and credentials remain on the computer.

## Troubleshooting

Open **Diagnostics and logs** in the app or run `aibox doctor` on your computer. It works even when the VM is off. For recent startup errors, run `aibox logs`.

If libvirt denies access, check `virsh -c qemu:///system list --all` as your regular user. After a change to your group memberships, sign out and back in.

## License

AI Workspace is licensed under [Apache 2.0](LICENSE). Software installed inside the VM has its own licenses.
