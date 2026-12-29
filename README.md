# <img src="assets/workspace.svg" width="46" alt=""> SuperPair

**A local Ubuntu desktop for you and your AI coding agents.**

<img src="assets/launcher.png" width="254" align="right" alt="SuperPair lets you open the desktop or a terminal in the same VM">

Start Claude Code or Codex from your terminal. [Edit the same project in VS Code and try it in Firefox](docs/assets/desktop.png), or switch to Claude Desktop. All of them run inside one virtual machine on your Linux PC.

- **Pick your tools.** SuperPair installs the desktop, development tools and selected agents. Weekly updates are on by default.
- **Come back tomorrow.** Your projects, apps and settings stay on the VM’s disk when you shut down.
- **Start fresh.** Make another box for an experiment. Back up what you need, then delete the old one.

<br clear="right">

## Install

On **Debian, Ubuntu or a derivative** with x86-64 and KVM, run the installer as your regular user. APT handles dependencies. The VM defaults to 4 vCPUs, 8 GiB of RAM and 40 GiB of disk.

> **Preview.** The command below needs the first public stable release and website. Until then, use `./ai` from a checkout with the [host dependencies](GUIDE.md#what-you-need) installed.

```bash
curl -fsSL https://superpair.dev/install.sh | bash
```

## Create your first box

Open **SuperPair**, pick your tools and click **Create VM**. Or run `spair new studio` in a terminal. The first setup downloads several GB.

| From your PC | What happens |
| --- | --- |
| `spair` | Open a shell in the VM as `dev`. |
| `spair desktop` | Open the same VM in a window. Sign in as `dev` with **Initial password** from the panel. |
| `spair update` | Update the selected agents and desktop apps now. |
| `spair stop` | Request a clean shutdown. The next shell or desktop session starts the VM again. |

**Sharing is optional.** No host folders are mounted and `dev` has no sudo by default. Clipboard sharing and file transfers start **on**. Disable them before copying secrets. Sign in to AI tools inside the VM. Their providers may receive prompts and code.

[User guide](GUIDE.md) · [Verify a download](GUIDE.md#verify-a-download) · [Troubleshooting](GUIDE.md#troubleshooting) · [Apache 2.0](LICENSE)

Thanks to [Dev Containers](https://containers.dev/) and [DevPod](https://github.com/loft-sh/devpod) for their work on reproducible development environments. SuperPair brings the editor, browser and AI desktop apps into the box too.
