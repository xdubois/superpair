# Publishing SuperPair

## First public release

Version `1.0.0` was merged while the repository was private. Once the repository is public, open [Actions → SuperPair](https://github.com/xdubois/superpair/actions/workflows/ci.yml), select **Run workflow** on `main` and enter `1.0.0`. This tests the current commit and prepares a signed draft. Review the files under [Releases](https://github.com/xdubois/superpair/releases) before publishing.

## Release a new version

1. Include a higher `Version` in [packaging/control](control) in the PR you want to release. For example, `1.0.0` becomes `v1.0.0`.
2. Merge the reviewed PR into `main`. GitHub Actions tests the commit, builds the package, signs its checksums and creates a draft. The first release has a short introduction. Later releases use generated notes. The version comes from the package. GitHub handles the tag.
3. Open [Releases](https://github.com/xdubois/superpair/releases), review the draft and click **Publish release**. That is the only manual release action.

Ordinary merges with an unchanged version only run tests. Signing requires the public upstream `main` branch. Private builds, forks, pull requests and tags never enter the signing job. Manual runs require the exact package version and stop if `main` moves before signing.

## What the workflow verifies

[CI](../.github/workflows/ci.yml) passes the tested package to the release job by artifact ID. It checks repository visibility, refuses existing tags or drafts, verifies the checksums, signs `SHA256SUMS` with Cosign using GitHub OIDC and runs the installer's verification mode before upload. Only this job has token issuance and release write permissions.

Sigstore uses a short-lived certificate for the workflow identity and records the signing event in its public transparency log. No long-lived signing key or passphrase is needed. Keep the certificate identity in [the installer](../docs/install.sh) and [verification instructions](../GUIDE.md#verify-a-download) in sync with the upstream repository, branch and workflow path.

The draft contains five files. Check for `install.sh`, `SHA256SUMS`, `SHA256SUMS.sigstore.json`, `superpair-amd64.deb` and a versioned copy of the same package. The target is the tested commit. If a job fails, re-run it from Actions. If an upload left an incomplete draft, inspect it before retrying. The workflow never overwrites a draft or publishes automatically. Published tags and assets are immutable. Correct mistakes with a higher version.

## First launch

Confirm the published stable assets are publicly accessible. Serve the `docs` directory of `main` at `https://superpair.dev` via GitHub Pages. The checkout's `install.sh` points to the same file. Verify the served script against the release manifest and test the installation on a clean Ubuntu host before announcing the URL.

## Host compatibility

The package must install with APT on the Debian and Ubuntu matrix before a draft can be created. The tests exercise both languages and validate libvirt XML without a VM. Separately test a clean installation on a Debian and Ubuntu KVM host and a derivative such as Mint. Check first boot, the desktop, both terminals, folder access and shutdown with a disposable guest.

The bundled public cloud image keyring comes from Ubuntu's `ubuntu-keyring` package (2023.11.28.1build1, `/usr/share/keyrings/ubuntu-cloudimage-keyring.gpg`). Verify its provenance and fingerprints independently before rotating keys. Never add the Ubuntu archive to the host's package sources. Keep the pinned Cosign fallback URL and digest in the installer aligned with the signing job.
