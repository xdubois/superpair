# AI Workspace

Run coding agents, VS Code and a browser together in a local Ubuntu virtual machine. Your projects and tools stay in the VM between sessions. You choose which folders on your computer it can access.

## Install on Ubuntu 26.04

You'll need an **amd64** computer with KVM, hardware 3D acceleration and an internet connection. The default VM uses 8 virtual CPUs, 20 GiB of RAM and up to 40 GiB of disk space. You can adjust these before setup.

Run these commands from the project folder. Open the app as your regular user.

```bash
sudo apt install python3-yaml desktop-file-utils
./scripts/build-deb.sh
sudo apt install ./dist/ai-workspace_1.0.0~rc8_amd64.deb
aibox
```

## Create your first workspace

<img src="assets/launcher.png" alt="AI Workspace with a running Ubuntu VM" width="280" align="right">

1. Select **Create VM**, choose your agents and confirm **Create and install**. The first setup downloads several gigabytes.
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
| Optional agents | Codex, Claude Code, Mistral Vibe, OpenCode, Google Antigravity CLI (`agy`) |

In the VM or over SSH, run `fnm install --lts --use` to switch to Node.js LTS or `fnm use system` to return to Ubuntu's version. In a project with a `.nvmrc` or `.node-version`, run `fnm use` to select an installed version.

See the [package list and sources](guest/packages.yml). Run `aibox agents list` while the VM is running to see your installed agent versions.

**Tested with** Ubuntu 26.04.1, QEMU 10.2.1, libvirt 12.0.0 and GNOME 50.1.

## Troubleshooting

Open **Diagnostics and logs** in the app or run `aibox doctor` on your computer. It works even when the VM is off. For recent startup errors, run `aibox logs`.
