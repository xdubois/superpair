# SuperPair

![SuperPair — A second computer for you and your AI agents. A pixel cat and a terminal share a retro computer at sunset.](docs/assets/social.png)

**Your own Ubuntu development box, right on your Linux PC.**

<img src="assets/launcher.png" alt="SuperPair panel with VM status, desktop and terminal shortcuts" width="264" align="right">

Run Claude Code or Codex from your terminal. Edit the same project in VS Code and try it in Firefox, or switch to Claude Desktop. The editor, browser and AI tools all run inside one local virtual machine.

- **Pick your tools.** SuperPair installs the desktop, development tools and selected agents. Weekly updates are on by default.
- **Come back tomorrow.** Your projects, apps and settings stay on the VM’s disk when you shut down.
- **Start fresh.** Make another box for an experiment. Back up what you need, then delete the old one.

<br clear="right">

## Install on Debian, Ubuntu or a derivative

Run the installer as your regular user on a 64-bit Intel or AMD PC with KVM. It selects the same `amd64` package for both. APT handles dependencies. The VM defaults to 4 vCPUs, 8 GiB of RAM and 40 GiB of disk.

```bash
curl -fsSL https://superpair.dev/install.sh | bash
```

<details>
<summary>Install from source</summary>

Build and install the Debian package from a checkout you trust. This uses your local code and skips release signature verification.

```bash
git clone https://github.com/xdubois/superpair.git
cd superpair
./install.sh --from-source
```

</details>

## Create your first box

Open **SuperPair**, pick your tools and click **Create VM**. Or run `spair new studio` in a terminal. The first setup downloads several GB.

| From your PC | What happens |
| --- | --- |
| `spair` | Open a terminal inside your box. |
| `spair desktop` | Open the same box in a window. Select **SuperPair** and use **Initial password** from the panel. |
| `spair update` | Update the selected agents and desktop apps now. |
| `spair stop` | Request a clean shutdown. The next shell or desktop session starts the VM again. |

The terminal and desktop both use the Ubuntu account `superpair`. It has no sudo access by default. Sign in to AI tools inside the VM. Their providers may receive prompts and code.

**Sharing is optional.** No host folders are mounted by default. Clipboard sharing and file transfers start **on**. Disable them before copying secrets.

[User guide](GUIDE.md) · [Verify a download](GUIDE.md#verify-a-download) · [Troubleshooting](GUIDE.md#troubleshooting) · [Apache 2.0](LICENSE)

SuperPair sets up a dedicated Ubuntu VM for development in one command, keeping AI agents off your everyday desktop. They can use a browser and graphical apps inside the VM without the extra setup those tools often need in Docker.
