# Publishing SuperPair

GitHub Actions tests each change using disposable keys. The maintainer signs on a trusted Ubuntu workstation. GitHub receives six public files and creates a draft. Only **Publish release** makes the version available.

Install Git, GitHub CLI (`gh`), GnuPG with a working pinentry, `gpgv`, `dpkg-dev`, `desktop-file-utils` and `python3-yaml`. Run commands from the repository root as your regular user. Authenticate GitHub CLI with `gh auth login` if needed.

## Set up the key once

1. Start a release branch from current `main`. Mount an encrypted removable drive and choose an existing writable folder on it, outside any Git checkout. The script cannot check whether the drive is encrypted.
2. Run the helper below. Paste the absolute path of the backup folder at the prompt. Enter a unique long passphrase (at least 14 characters) directly in GPG. Save it in your password manager separately from the backup. Never paste it in a shell command, issue or chat.

```bash
./scripts/release-key.sh
```

The helper creates one Ed25519 signing key named **SuperPair Release Signing** in `~/.local/share/superpair/release-gnupg`. It has no scheduled expiry. Record its full fingerprint. The helper exports the protected private key, the public key and the revocation certificate into a new backup folder. Keep all three files together on the encrypted drive. Treat the revocation certificate as confidential.

GPG may ask for the passphrase again. The helper imports the backup in a temporary keyring, signs a test file and verifies it against the original public key. Wait for **Backup verified** before ejecting the drive. If interrupted, run the same helper again. It reuses the existing key and creates a fresh backup directory.

3. Review only the three generated public files. `docs/superpair.asc` is the public key. `install.sh` and `docs/install.sh` contain the same public key and must be identical. Publish the fingerprint separately through a trusted channel. Keep backups and the signing directory outside Git and GitHub.
4. Set `Version:` in `packaging/control` to the intended version. For example, `1.0.0` produces `v1.0.0` and `1.0.1~rc1` produces a prerelease named `v1.0.1-rc1`. Commit the public files and version on the branch and open a PR into `main`. Test the full build locally with `./scripts/release.sh --dry-run` from a clean commit. This signs files under `dist/` without calling GitHub.

## Each release

Change the version through a PR. When editing the installer, also copy it with `cp install.sh docs/install.sh`. Merge the reviewed PR, wait for the **push** workflow on `main` to pass, and update your local `main` to that commit. Run one command.

```bash
./scripts/release.sh
```

The script checks the GitHub commit, CI result, release immutability and tag availability. It builds from a clean Git archive, asks GPG to sign the checksums and verifies them. It then creates a GitHub **draft** targeting that commit with generated notes. No manual tag push or signing secret in Actions is needed.

Check the notes, target commit, version and six attachments before publishing. Expect `install.sh`, `superpair.asc`, `SHA256SUMS`, `SHA256SUMS.asc`, `superpair-amd64.deb` and the versioned copy of the package. Download the draft files to a clean directory and [verify the signature and checksums](../README.md#verify-a-download). Test installation on a clean host. If an upload fails, inspect the incomplete draft before retrying.

Use **Publish release** on GitHub after review. Published files and tags are immutable. Fix mistakes with a new version. The installer downloads from GitHub's latest stable release, which excludes prereleases.

For the first launch, confirm public access to the stable files, configure GitHub Pages to serve `main` → `/docs` at `superpair.dev` over HTTPS and compare the served installer with the signed one before announcing the URL. Run the public command on a clean Ubuntu host.

## Recovery

On a replacement workstation, use a trusted checkout containing the public key. Mount the encrypted backup, set `backup` to the specific folder containing `private.asc`, and compare the public fingerprint with your saved copy before importing. Use a new, empty signing directory.

```bash
export GNUPGHOME="$HOME/.local/share/superpair/release-gnupg"
mkdir -p "$(dirname "$GNUPGHOME")"
mkdir -m 700 "$GNUPGHOME" &&
gpg --import "$backup/private.asc" &&
mkdir -p -m 700 "$GNUPGHOME/openpgp-revocs.d" &&
cp "$backup/"*.rev "$GNUPGHOME/openpgp-revocs.d/" &&
./scripts/release.sh --dry-run
```

If the key is compromised, stop releases, revoke it using the saved certificate and announce the affected fingerprint and versions. Replace the public key in the installers and the published certificate in a reviewed PR. Notify users independently so they can replace their trusted copies. The embedded verifier does not fetch revocations.
