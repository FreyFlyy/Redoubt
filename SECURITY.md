# Security Policy

Redoubt is an experimental, unaudited peer-to-peer messenger. Vulnerability reports are welcome and appreciated.

For what the project does and does not protect against, read the [Security model](./README.md#security-model) and [ARCHITECTURE.md](./ARCHITECTURE.md) first.

---

## Supported versions

Redoubt supports the latest major release line (currently v2.x.x), including its minor and patch releases.

- **Scope of support:** security fixes, bug fixes, compatibility fixes, and documentation corrections for supported releases.
- **Duration of support:** each major release line (`vX.y.z`) is guaranteed support until the next major (stable OR pre-release, either) is published, or for 3 months from its publication if no new major (stable OR pre-release, either) is published, whichever comes first. Pre-releases (`vX.Y.Z-rc.N`) are preview releases and are supported only until the corresponding stable release is published, or for 3 months from its publication if no stable release is published.
  - **Examples**:
    - v1.2.3 to v2.0.0 = v1 is **UNSUPPORTED**
    - v1.2.3 to v2.0.0-rc.1 = v1 is **UNSUPPORTED**
    - v1.2.3 to v1.3.0 = v1 is **SUPPORTED**
- **Obtaining support:** general questions, bug reports, and feature requests can be submitted through [GitHub Issues](https://github.com/FreyFlyy/Redoubt/issues); security vulnerabilities must be reported privately as described below. Support is provided on a best-effort basis by the project maintainer, without a guaranteed response time or SLA. 

---

## Reporting a vulnerability

**Do not open a public issue or pull request for a security problem.**

Use one of these private channels:

1. **GitHub private vulnerability reporting (preferred):**
   [Report a vulnerability](https://github.com/FreyFlyy/Redoubt/security/advisories/new)
2. **Email:** `francesco.scolz@gmail.com` with the subject `[Redoubt security]`

Please include:
- Affected version (`redoubt --version` or AppImage filename) and platform
- Description of the issue and its impact
- Steps to reproduce, or a proof of concept
- Relevant logs or packet captures (remove your own keys and messages)
- Whether you plan to disclose publicly, and when

---

## What to expect

Redoubt is maintained by one person, so these are targets, not guarantees.

| Step | Target |
|---|---|
| Acknowledgement of your report | within 7 days |
| Initial assessment (accepted / declined / need more info) | within 14 days |
| Fix or mitigation for confirmed issues | depends on severity; critical issues first |
| Public disclosure | coordinated with you, **90 days** after the report by default, earlier once a fix is released |

If you do not receive an acknowledgement within 7 days, please resend.

---

## Scope

### In scope

- Handshake, wire-key derivation and authentication (`protocol.py`, `network.py`, `crypto.py`)
- Message encryption, ratchet and AAD handling
- Packet parsing: crashes, memory exhaustion, resource exhaustion, bypass of the rate limiters
- Identity and vault handling, key derivation (`identity.py`)
- Encrypted storage and leakage of data that should be encrypted (`storage.py`)
- Bypass of contact authentication, fingerprint verification or contact revocation
- Supply chain issues in the build and release pipeline (workflows, packaging, released AppImage)

### Out of scope

These are documented limitations of the current version, not vulnerabilities:

- Attacker with access to the running process, root, ptrace or cold-boot on powered RAM
- Network metadata: IP addresses, timing, packet counts
- Plaintext copies of the vault key in ordinary process memory (see [Secure memory](./ARCHITECTURE.md#secure-memory))
- Compromised endpoint, malicious OS or malicious AppImage obtained from an unofficial source
- Social engineering, or skipping the out-of-band fingerprint verification
- Vulnerabilities in third-party dependencies that are not exploitable through Redoubt (report them upstream)

A report that goes beyond a documented limitation (for example, a way to exploit one remotely or without the preconditions stated in the threat model) **is** in scope.

---

## Disclosure and credit

- Reports are handled confidentially until a fix is available or the disclosure deadline passes.
- Confirmed issues are published as a GitHub Security Advisory, with a CVE requested when appropriate.
- Reporters are credited in the advisory unless they ask to stay anonymous.
- There is no bug bounty.

---

## Safe harbor

Good-faith security research on your own installations, accounts and test peers is welcome. I will not pursue legal action for research that:

- stays within the scope above,
- avoids accessing, modifying or destroying other people's data,
- does not degrade a service or network you do not own,
- and is reported privately and given reasonable time to be fixed.

Do not test against other people's Redoubt instances without their explicit consent.

---

## Secrets and credentials

How project secrets, CI/CD credentials, and the release signing key are stored, accessed, and rotated is defined in [`SECRETS.md`](./SECRETS.md).

---

## Dependency monitoring

Pinned dependencies are audited with pip-audit weekly, on dependency changes and on every release. Dependabot alerts and security updates are enabled; routine version-update PRs are disabled in `.github/dependabot.yml` with `open-pull-requests-limit: 0`. Security-update PRs must regenerate the pinned SHA-256 hashes and pass CI. Exploitable vulnerabilities are fixed by updating the affected dependency; findings considered unexploitable are recorded in the project OpenVEX document [`vex.json`](./vex.json) with their exploitability status, justification, and mitigation or non-exploitability rationale. The VEX document is reviewed during the same weekly, dependency-change, and release audits, and each statement identifies the vulnerability, affected component/version, status, and impact statement. Dependabot has no deprecation filter; deprecated dependencies are reviewed manually when `.github/workflows/deprecation-check.yml` announces them.

---

## Verifying releases

Release artifacts are published on the [Releases page](https://github.com/FreyFlyy/Redoubt/releases).

Release tags are signed with the project's SSH release signing key, which is pinned in the release workflow and verification scripts. Its public key is reproduced here and committed for convenience at [`docs/release-signing-key.pub`](./docs/release-signing-key.pub) (fingerprint `SHA256:vQkfqz2ypEh7Psvvq/k5TwY6VnQQ+Y7zX5PmpEY+fzk`). Verify a tag using the pinned key below, not a copy read from the checked-out tag tree:

```bash
git clone https://github.com/FreyFlyy/Redoubt.git
cd Redoubt
printf '%s %s\n' "francesco.scolz@gmail.com" "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHc85SKQgIgAqdeqJZEATqOmOpnpiJY+DJSy/Ij1ScOd" > /tmp/redoubt_allowed_signers
git -c gpg.ssh.allowedSignersFile=/tmp/redoubt_allowed_signers verify-tag vX.Y.Z
```

A valid tag prints `Good "git" signature for francesco.scolz@gmail.com`. The release workflow rejects unsigned or wrongly signed tags, and `developers/p6_verify_tag.sh` performs the same verification locally.

Every Release also attaches a signed SLSA v1 build provenance bundle named `Redoubt-<version>-provenance.intoto.jsonl`, covering the AppImage, its CycloneDX SBOM, the Windows ZIP, its CycloneDX SBOM and `SHA256SUMS`. Each compiled asset (AppImage and Windows ZIP) is delivered with a CycloneDX SBOM generated at build time by pinned Syft: `Redoubt-<version>-x86_64.AppImage.sbom.cdx.json` and `Redoubt-<version>-windows-x86_64.zip.sbom.cdx.json`. Verify a downloaded artifact against GitHub's attestation store, or against the bundle attached to the Release (local bundle verification):

```bash
gh attestation verify Redoubt-X.Y.Z-x86_64.AppImage --repo FreyFlyy/Redoubt
gh attestation verify Redoubt-X.Y.Z-x86_64.AppImage \
  --bundle Redoubt-X.Y.Z-provenance.intoto.jsonl \
  --repo FreyFlyy/Redoubt
```

See [RELEASE_STRUCTURE.md](./RELEASE_STRUCTURE.md#8-integrity-and-trust-model) for the release trust model.

Only trust AppImages downloaded from this repository's official releases.
