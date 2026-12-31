# Redoubt

<p align="center">
    <img src="https://img.shields.io/github/v/release/FreyFlyy/Redoubt?style=flat&color=green">
    <img src="https://img.shields.io/badge/platform-Linux-FCC624?style=flat&logo=linux&logoColor=black">
    <img src="https://img.shields.io/badge/platform-Windows-0078D6?style=flat&logo=windows&logoColor=white">
    <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB?style=flat&logo=python&logoColor=white">
    <img src="https://img.shields.io/github/license/FreyFlyy/Redoubt?style=flat">
    </p>

<p align="center">
    <a href="https://sonarcloud.io/summary/new_code?id=FreyFlyy_Redoubt">
        <img src="https://sonarcloud.io/api/project_badges/measure?project=FreyFlyy_Redoubt&metric=alert_status" alt="Quality gate status">
    </a>
    <a href="https://sonarcloud.io/summary/new_code?id=FreyFlyy_Redoubt">
        <img src="https://sonarcloud.io/api/project_badges/measure?project=FreyFlyy_Redoubt&metric=reliability_rating" alt="Reliability Rating">
    </a>
    <a href="https://sonarcloud.io/summary/new_code?id=FreyFlyy_Redoubt">
        <img src="https://img.shields.io/sonar/coverage/FreyFlyy_Redoubt?server=https%3A%2F%2Fsonarcloud.io&color=brightgreen" alt="Coverage">
    </a>
</p>

<p align="center">
    <a href="https://www.bestpractices.dev/projects/18878">
        <img src="https://www.bestpractices.dev/projects/18878/badge"
        alt="OpenSSF badge">
    </a>
    <a href="https://www.bestpractices.dev/projects/18878">
        <img src="https://www.bestpractices.dev/projects/18878/baseline" alt="OpenSSF Baseline">
    </a>
    <a href="https://scorecard.dev/viewer/?uri=github.com/FreyFlyy/Redoubt">
        <img src="https://api.scorecard.dev/projects/github.com/FreyFlyy/Redoubt/badge" alt="OpenSSF Scorecard">
    </a>
</p>

<p align="center">
    <a href="https://github.com/sponsors/FreyFlyy">
        <img src="https://img.shields.io/badge/Sponsor-GitHub-ea4aaa?logo=githubsponsors" alt="Sponsor">
    </a>
    <a href="CONTRIBUTING.md">
        <img src="https://img.shields.io/badge/Requesting-Contributors!-green" alt="Requesting Contributors!">
    </a>
    <a href="https://github.com/FreyFlyy/Redoubt/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22">
        <img src="https://img.shields.io/badge/Issues-Start_here-blue" alt="Issues Start here">
    </a>
</p>

<p align="center">
  <a href="https://github.com/FreyFlyy/Redoubt/releases/latest">
    <img src="https://img.shields.io/badge/Download-GitHub%20Releases-7B2D8E?style=for-the-badge&logo=github&logoColor=white" alt="Download the latest stable release">
  </a>
</p>

![Screenshot](./Screenshot.png)

**Redoubt** is a peer-to-peer messaging application for Linux and Windows built around end-to-end encryption, authenticated peer communication and encrypted local storage.

It is designed to minimize the information exposed to network observers and reduce the amount of sensitive data accessible through offline storage inspection.

The application uses a terminal-based interface powered by Textual and a modular Python architecture.

> **Security status:** Redoubt is an actively developed project. Its security mechanisms have implementation limitations and have not been presented as an independently audited cryptographic protocol. Read the threat model before relying on it for sensitive communications.

---

## Features

- **Peer-to-peer communication:** Direct communication between known contacts.
- **End-to-end encryption:** Cryptographic protection of message contents.
- **Double Ratchet with forward secrecy:** Every message is encrypted with a unique key derived through the Double Ratchet (symmetric HMAC-SHA256 chains plus fresh Diffie-Hellman ratchet steps). Consumed message keys are discarded, so compromising the current ratchet state does not expose already-consumed messages; fresh DH material restores confidentiality after a temporary compromise (post-compromise security).
- **Authenticated peers:** Static public-key authentication during connection establishment.
- **Encrypted identity:** Local identity protected by a vault passphrase.
- **Encrypted storage:** SQLCipher-backed database with additional protection for sensitive fields.
- **Network traffic padding:** Fixed-size 4096-byte padded packets to reduce information leaked through packet sizes.
- **Per-contact Ghost mode (opt-in, `Ctrl+G`):** Generates dummy traffic that is wire-identical to real messages (same format, ratchet step, padding and ACK). The receiver drops dummy payloads silently. `Ctrl+G` cycles the fixed interval between scheduled packets: OFF / 10s / 5s / 2s / 1s. If a real message is pending when a slot fires, that message is sent instead of a dummy; otherwise a dummy packet is sent. When enabled on both peers, kept permanently active and both peers remain continuously connected, real messages are indistinguishable from dummy packets to a passive network observer and real-message timing cannot be derived from packet timing. A `GHOST MODE <interval>` badge appears in the chat area while active.
- **Contact management:** Add, list and revoke contacts.
- **Optional Tor/onion network (off by default):** `.onion` contacts (marked `(On)`), your own onion address and guided Tor installation, without opening any port. See [Tor / onion network](#tor--onion-network).
- **Secure memory (best effort):** Memory locking and buffer zeroization.
- **Terminal interface:** Interactive TUI built with Textual.
- **Optional update check:** Off by default; when enabled, compares the installed version with the latest GitHub release at launch.

## Redoubt vs. other messaging platforms

| Property | Redoubt | WhatsApp | Signal | Matrix |
|---|---|---|---|---|
| Architecture | **Direct peer-to-peer** | *Fully centralized* | Centralized | Federated |
| Message routing | **Direct connection between peers** | *Entirely dependent on Meta infrastructure* | *Through Signal infrastructure* | Through homeservers |
| Central messaging server | **Not required** | *Mandatory; operated by Meta* | *Required* | No single central server; requires a homeserver (federated) |
| Infrastructure ownership | **No messaging infrastructure controlled by a provider** | *Entirely controlled by Meta* | *Signal Foundation-controlled* | Homeserver operator-controlled |
| Identity model | **User-generated cryptographic identity; no real-world identity binding** | *Phone-number-based account managed by Meta* | *Phone-number-based account* | Homeserver-based account |
| Peer authentication | **Static public-key authentication with out-of-band fingerprint verification for authentication and confidentiality** | *Service-managed identity; users rely on Meta's account and key-management infrastructure* | Safety numbers and identity keys | Device and user identity verification |
| End-to-end encryption | Yes | Yes, using the Signal Protocol | Yes, using the Signal Protocol | Yes, for supported encrypted conversations |
| Forward secrecy | **Yes: Double Ratchet derives a unique key per message and discards consumed keys** | Yes, via the Signal Protocol | Yes, via the Double Ratchet | Depends on client and encryption implementation |
| Double Ratchet / post-compromise security | Yes: per-session Double Ratchet with fresh DH ratchet material; bounded skipped-message keys | Yes, via the Signal Protocol | Yes, via the Double Ratchet | Depends on client and encryption implementation |
| Network metadata | **Only IP addresses and communication patterns may be exposed** | *Metadata is processed by Meta; users must trust its handling and retention practices* | Designed to minimize retained metadata | Depends on homeserver operators and federation |
| Traffic padding | **Fixed 4096-byte padded packets to reduce information leaked through packet lengths** | Implementation-dependent | Protocol-dependent | Not a general protocol guarantee |
| Dummy traffic | **Opt-in per-contact Ghost mode: wire-identical dummy packets at fixed intervals (OFF/10s/5s/2s/1s); pending real messages replace the dummy in the next slot** | No user-configurable dummy traffic | No user-configurable dummy traffic | Not a general protocol guarantee |
| Anonymous connectivity | **Optional Tor / onion transport** | No native P2P onion transport | No native P2P onion transport | Depends on client and infrastructure |
| Trust model | **Users independently verify each other's cryptographic identities** | *Trust in Meta's centralized infrastructure, account management, identity distribution and metadata handling* | *Trust in Signal's infrastructure and identity-verification mechanisms* | *Trust distributed across homeservers and device verification* |

**What makes Redoubt different**

- **No messaging intermediary:** messages are exchanged directly between peers instead of being routed through a centralized messaging service.
- **No provider-managed identity:** users generate their own cryptographic identities. A public key identifies a peer, but does not establish their real-world identity.
- **User-controlled trust:** contacts must verify each other's fingerprints out of band. Redoubt does not rely on a provider to establish identity.
- **Forward secrecy and post-compromise security:** the Double Ratchet advances a separate key for every message and mixes in fresh Diffie-Hellman ratchet material, so past message keys are discarded and a temporary state compromise does not permanently break confidentiality.
- **No centralized offline storage:** Redoubt does not provide a provider-operated message queue. Direct communication requires reachable peers.
- **Optional onion connectivity:** users can communicate through Tor v3 onion services without exposing their IP addresses to the remote onion peer.
- **Traffic obfuscation:** fixed-size packet framing reduces information leaked through message length. When Ghost mode is enabled on both peers, kept permanently active, and both peers remain continuously connected, each direction carries wire-identical packets at a fixed interval. To a passive network observer, real messages are indistinguishable from dummy packets, so the timing of real messages cannot be derived from packet timing. This does not hide connection presence/activity or metadata outside the live session (connection setup/teardown, presence, Ghost toggling, offline periods, or active/endpoint attacks).


## Architecture

Redoubt separates its functionality into independent modules:

| Module | Responsibility |
|---|---|
| `app.py` | Application entry point and orchestration |
| `crypto.py` | Cryptographic primitives and key derivation |
| `ratchet.py` | Double Ratchet: session key derivation and forward-secure message keys |
| `identity.py` | Local identity and vault management |
| `contact_validation.py` | Contact input validation shared by the CLI and the UI form |
| `network.py` | Peer-to-peer networking (IPv4 and onion transports) |
| `onion.py` | Onion v3 address validation, onion service keys, SOCKS5 client |
| `onion_service.py` | Orchestrates what the *Use Tor/Onion network* switch turns on and off |
| `tor_manager.py` | Finds/installs Tor, runs Redoubt's private Tor instance and controls it |
| `migration.py` | Database and identity format migration handler (from v2.1.1 to v2.2.0) |
| `protocol.py` | Communication protocol and packet handling |
| `ghost.py` | Ghost mode: wire-identical dummy payload marker and fixed-interval scheduling model |
| `storage.py` | Encrypted persistent storage |
| `secure_memory.py` | Memory locking and buffer zeroization |
| `ratelimit.py` | Rate limiting |
| `logger.py` | Logging |
| `themes.py` | Interface themes |
| `update_check.py` | Optional version check against the latest GitHub release |
| `ui.py` | Terminal user interface |

For a detailed explanation of the implementation, protocol design, trust assumptions and security limitations, see [ARCHITECTURE.md](./ARCHITECTURE.md).

---

## Security model

Redoubt focuses on protecting communications and locally stored information against specific classes of threats.

### What Redoubt is designed to protect against

| Threat | Protection |
|---|---|
| Passive network interception | Message contents and protocol fields are encrypted before transmission. |
| Key compromise over time | The Double Ratchet derives a unique key per message and discards consumed keys (forward secrecy); fresh DH ratchet material restores confidentiality after a temporary compromise (post-compromise security). |
| Packet-size analysis | Packets are padded to a fixed 4096-byte block before wire encryption (4-byte length prefix + 4124-byte `MAX_FRAME_SIZE` = 4128-byte wire frame). |
| Traffic timing analysis (partial) | Per-contact opt-in Ghost mode (`Ctrl+G`) emits wire-identical packets at fixed intervals (10s / 5s / 2s / 1s); a pending real message replaces the dummy in the next slot. With Ghost mode enabled on both peers, kept permanently active and both peers continuously connected, a passive network observer cannot distinguish real messages from dummy packets and cannot derive real-message timing from packet timing. Metadata outside the live session (setup/teardown, presence, toggling, offline periods) and active/endpoint attacks remain observable. |
| Peer impersonation / MITM | Static public-key authentication requires knowledge of the expected peer key. |
| Offline database inspection | SQLCipher database encryption and additional field-level encryption. |
| Offline identity theft | Identity material is protected by a passphrase-derived vault key using Argon2id. |
| Compromised contacts | Explicit contact revocation from the UI, or via `--remove-contact` (which asks for the contact's fingerprint and public key as an anti-mistake confirmation, not as a security check). |

### Known limitations

Redoubt does not currently provide all the security properties of mature messaging protocols.

- **Runtime compromise:** An attacker with access to the running process can potentially access sensitive information in memory.
- **Memory management:** Memory locking and zeroization are best-effort measures. Python objects and copies of sensitive keys can exist outside protected buffers.
- **Network metadata:** IP addresses, connection activity, packet counts and communication patterns remain observable. With Ghost mode enabled on both peers, kept permanently active and both peers continuously connected, wire-identical fixed-interval packets hide real-message timing from a passive network observer; metadata outside the live session (setup/teardown, presence, toggling, offline periods) and active/endpoint attacks remain observable.
- **Trust establishment:** Initial contact verification requires an out-of-band fingerprint exchange. Cryptography cannot independently establish that a public key belongs to the intended person.
- **Update check (opt-in):** If enabled in Settings, every launch sends an HTTPS request to `api.github.com`: GitHub (and anyone observing your network) learns your IP address and when you start Redoubt. It is off by default and is the only automatic connection to a third-party server (excluding Tor/onion connections, when enabled, and incoming connections from contacts).
- **Tor/onion (opt-in):** Only onion contacts use Tor. IP contacts still connect directly and see your IP address, even with Tor on. Tor hides *where* you are, not *that* you use Tor, nor traffic timing. Anyone who knows your `.onion` address can open connections to it (they cannot authenticate without a contact key, but they can cost you CPU: inbound onion connections share one rate-limit bucket). The onion service key lives in the encrypted database, but the Tor process itself is only as trustworthy as the `tor` package installed on your system.
- **No protection against a compromised endpoint:** An attacker controlling the operating system or running process is outside the protection provided by the application.

These limitations are known and documented rather than hidden behind broad security claims.

For the complete analysis, consult [ARCHITECTURE.md](./ARCHITECTURE.md).

---

## Installation

> **New here?** Follow the step-by-step [Quick Start](./QUICK_START.md) to install Redoubt, create your identity, add a contact, and send your first encrypted message.

> ⚠️ **Experimental and unaudited.** Redoubt uses a custom protocol and a
> hand-assembled cryptographic design that no third party has reviewed.
> Do not use it for data whose exposure would cause harm.
> Known limits: [Security model](#security-model) · Report a vulnerability: [SECURITY.md](./SECURITY.md)

### Windows

Open PowerShell and run:

```powershell
irm https://raw.githubusercontent.com/FreyFlyy/Redoubt/main/packaging/install.ps1 | iex
```

The installer automatically:
- Downloads the latest Windows release.
- Installs Redoubt in `%USERPROFILE%\.redoubt`.
- Installs the application icon and MesloLGS Nerd Font.
- Creates Desktop and Start Menu shortcuts.
- Checks for Windows Terminal.

### Linux

Run:

```bash
curl -fsSL https://raw.githubusercontent.com/FreyFlyy/Redoubt/main/packaging/install.sh | sh
```

The installer verifies the latest AppImage against `SHA256SUMS`, installs it and the logo into `~/.redoubt`, installs the MesloLGS Nerd Font into `~/.local/share/fonts/MesloLGS`, then creates the desktop entry in `~/.local/share/applications`.

### Install with pipx (Linux and Windows)

Requires Python 3.12+, Git and [pipx](https://pipx.pypa.io).

```bash
pipx install "git+https://github.com/FreyFlyy/Redoubt@vX.Y.Z" # replace with release tag (e.g. v1.2.3)
redoubt
```

To uninstall:

```bash
pipx uninstall redoubt
```

Uninstalling keeps your data. To permanently delete your identity, contacts and messages, remove the `.redoubt` folder in your home directory. If you also used the install script, that folder contains the installed program too.

### Manual installation

#### Windows

Download the latest Windows ZIP archive from [GitHub Releases](https://github.com/FreyFlyy/Redoubt/releases).

Extract the archive and run `redoubt\Redoubt.exe`.

#### Linux

Download the latest AppImage from [GitHub Releases](https://github.com/FreyFlyy/Redoubt/releases).

Make it executable:

```bash
chmod +x Redoubt-*.AppImage
```

Run it:

```bash
./Redoubt-*.AppImage
```

**Note:** AppImage compatibility depends on the host system's architecture and available system libraries. Some distributions may require FUSE support.

## Building from source

### Building from source (Linux)

#### Requirements

- Linux system.
- Python 3.12 or newer.
- pip and Python virtual environment support.
- Git.
- AppImageKit's `appimagetool`.
- Native development libraries required by SQLCipher and Python dependencies.

#### 1. Install system dependencies

**Debian / Ubuntu**

```bash
sudo apt update
sudo apt install -y \
    python3 \
    python3-pip \
    python3-venv \
    python-is-python3 \
    python3-dev \
    build-essential \
    libsqlcipher-dev \
    libssl-dev \
    libffi-dev \
    squashfs-tools \
    zsync \
    wget \
    desktop-file-utils
```

**Fedora / RHEL**

```bash
sudo dnf install -y \
    python3 \
    python3-pip \
    python3-devel \
    gcc \
    gcc-c++ \
    make \
    sqlcipher-devel \
    openssl-devel \
    libffi-devel \
    squashfs-tools \
    zsync \
    wget \
    desktop-file-utils
```

**Arch Linux and derivatives**

```bash
sudo pacman -S --needed \
    python \
    python-pip \
    base-devel \
    sqlcipher \
    openssl \
    libffi \
    squashfs-tools \
    zsync \
    wget \
    desktop-file-utils
```

Ensure that the installed Python version is at least 3.12:

```bash
python --version
```

#### 2. Install appimagetool

`appimagetool` is required to package the generated AppDir into an AppImage.

```bash
# x86_64
tmp="$(mktemp)"
wget -O "$tmp" \
    https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage \
    && echo "ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0  $tmp" \
        | sha256sum -c - \
    && sudo install -m 0755 "$tmp" /usr/local/bin/appimagetool
rm -f "$tmp"

# aarch64
tmp="$(mktemp)"
wget -O "$tmp" \
    https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-aarch64.AppImage \
    && echo "f0837e7448a0c1e4e650a93bb3e85802546e60654ef287576f46c71c126a9158  $tmp" \
        | sha256sum -c - \
    && sudo install -m 0755 "$tmp" /usr/local/bin/appimagetool
rm -f "$tmp"
```

This is the same pinned `1.9.1` release and checksum used by the release workflow.

Verify the installed binary:

```bash
file /usr/local/bin/appimagetool
```

If AppImage execution fails because FUSE is unavailable, install the appropriate FUSE compatibility package or use the AppImage extraction mode supported by the runtime.

#### 3. Clone the repository

```bash
git clone https://github.com/FreyFlyy/Redoubt.git
cd Redoubt
```

#### 4. Build the AppImage

Build for the current machine's architecture.

**x86_64**

```bash
ARCH=x86_64 ./packaging/build-appimage.sh
```

**ARM64**

```bash
ARCH=aarch64 ./packaging/build-appimage.sh
```

The build script automatically:

1. Creates an isolated Python virtual environment.
2. Installs the exact build/runtime dependencies from `packaging/constraints-linux.txt` in binary-only mode with `--require-hashes`.
3. Installs the project itself without resolving dependencies (`--no-deps --no-build-isolation`).
4. Generates a standalone executable.
5. Creates the AppDir structure.
6. Packages the application using `appimagetool`.

The resulting AppImage is placed in the repository root.

**Important:** Build each architecture natively on a machine with the corresponding architecture. Building on x86_64 does not automatically produce an ARM64 executable, and vice versa.

### Building from source (Windows)

#### Requirements

- Windows 10 or 11 (x86_64).
- Python 3.12 (64-bit), available as `python` in `PATH`. Release builds use Python `3.12.10` x64.
- pip and Python virtual environment support (included in the standard Python installer).
- Git.
- PowerShell. No admin privileges, C compiler, or AppImage tooling are required.

#### 1. Install the prerequisites

Install [Python 3.12](https://www.python.org/downloads/windows/) (64-bit) and enable **Add python.exe to PATH** during setup. Install [Git for Windows](https://git-scm.com/download/win) as well.

Open PowerShell and verify that `python` points to a 64-bit Python 3.12 installation:

```powershell
python --version
python -c "import platform, sys; print(sys.version); print(platform.machine())"
```

`platform.machine()` should report `AMD64` (or `x86_64`).

#### 2. Clone the repository

```powershell
git clone https://github.com/FreyFlyy/Redoubt.git
cd Redoubt
```

#### 3. Build the Windows ZIP

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File packaging\build-windows.ps1
```

The `-ExecutionPolicy Bypass` flag runs the build script only for this invocation, so no system-wide policy change is needed.

The build script automatically:

1. Creates an isolated Python virtual environment (`.build-venv-win`).
2. Installs the exact build/runtime dependencies from `packaging\constraints-windows.txt` with `--require-hashes`.
3. Installs the project itself without resolving dependencies (`--no-deps --no-build-isolation`).
4. Generates a standalone executable with PyInstaller (`--onedir`, `--console`).
5. Checks the output for cache files (`__pycache__`, `.pytest_cache`, `.pyc`, `.pyo`) and removes or rejects them.
6. Creates and validates the distribution archive.

The resulting archive is placed in the repository root:

```text
Redoubt-<version>-windows-x86_64.zip
```

The `<version>` is read from `pyproject.toml`. Extract the archive and run `redoubt\Redoubt.exe` to launch Redoubt. The ZIP contains `redoubt\Redoubt.exe` and its runtime files in `redoubt\_internal\...`.

**Important:** The build produces an x86_64 Windows executable and must be run natively on a 64-bit Windows machine; cross-compiling from Linux is not supported.

---

## Usage

### Menu (top left)

- **About**: shows author, version and license.
- **Show card**: shows your PubKey and Fingerprint (SHA-256 of PubKey, as a double check) and, once created, your onion address.
- **Contact list**: shows, for every saved contact, name, IP (or onion address), PubKey and Fingerprint, with the option to revoke them, deleting every message (the contact must be added again to chat).
- **Add contact**: insert name, IP *or v3 `.onion` address*, PubKey and Fingerprint to add a contact to the database.
- **Settings**: *Use Tor/Onion network* (off by default, see below) and *Check version at launch* (off by default). If on, at launch Redoubt compares its version with the latest GitHub release and shows a popup if a newer release exists, or if the installed version is newer than the latest release (withdrawn release, regression or development build).

### Tor / onion network

Off by default. While the switch is off Redoubt does not need Tor, does not install it and never starts it.

Turning **Settings > Use Tor/Onion network** on:

1. Looks for a `tor` executable. If there is none, a setup screen shows the right install command for your system (apt, dnf, pacman, zypper, apk, xbps; manual steps on Windows) and can run it for you in the terminal: you see the output and type the `sudo` password yourself.
2. Creates your onion service key (kept encrypted in the vault database, never written to disk by Tor) and checks the address derived from it.
3. Starts a **private Tor instance** (own data directory in `~/.redoubt/tor`, random ports, client only, never the system Tor service), publishes your onion service and checks that Tor created exactly the expected address.
4. Opens a loopback-only listener behind the onion service and lets you dial onion contacts through Tor.

Your own address is shown in *Settings* and in *Show card*; *New onion address* replaces it (contacts must be given the new one). Contacts and messages are never touched by switching Tor on or off: with it off, onion contacts stay in the list but are unreachable.

Onion contacts are shown with an `(On)` prefix. The same person (same key/fingerprint) can be saved twice, once with an IP and once with an onion address: they are two contacts with separate chats and sessions. Both sides must add each other with the *same kind* of address (an onion contact on your side needs an onion contact for you on theirs). Names starting with `(On)` are refused so the prefix cannot be faked.

### Contact management from the CLI (Linux legacy)

The same contact operations are still available from the command line:

```bash
./Redoubt-*-*.AppImage --add-contact
./Redoubt-*-*.AppImage --list-contacts
./Redoubt-*-*.AppImage --remove-contact
```

`--remove-contact` also asks for the contact's fingerprint and public key as an anti-mistake confirmation (not a security check).

**Important:** Verify contact fingerprints independently before establishing trust. Never assume that receiving a public key automatically authenticates its owner.

---

## Roadmap

- Continuing bug fixes, regression testing, and supply-chain hardening (`pip-audit`, `bandit`, SonarCloud, SLSA attestations, CycloneDX SBOMs).
- Property-based fuzzing for wire packet parsing and protocol validation.
- Rewrite security-critical components in a memory-safe language (e.g., Rust).
- Migration to post-quantum cryptographic algorithms.
- Improved protection of sensitive material in RAM.
- More advanced traffic-analysis resistance (cover for idle/offline sessions, stronger protection against global/active observers).

### Explicit Non-Goals (What Redoubt Will Not Do)

- **No centralized messaging servers or relay infrastructure:** Redoubt will remain strictly peer-to-peer.
- **No phone numbers, email registration, or identity providers:** Cryptographic keys remain self-generated and local.
- **No telemetry, analytics, or default external network calls:** Opt-in checks only.

---

## Technical documentation

For additional implementation details, governance, and policies, see:

- [docs/INDEX.md](./docs/INDEX.md): Documentation index across user, security, governance, and release guides.
- [QUICK_START.md](./QUICK_START.md): Step-by-step first-run guide (install, identity, contact pairing, first message).
- [ARCHITECTURE.md](./ARCHITECTURE.md): System design, cryptographic primitives, wire protocol, threat limits, and CI pipelines.
- [SECURITY.md](./SECURITY.md): Supported versions and private vulnerability reporting process.
- [vex.json](./vex.json): OpenVEX document recording non-exploitable dependency vulnerabilities and justifications.
- [SECRETS.md](./SECRETS.md): Policy for storing, accessing, and rotating project secrets and credentials.
- [GOVERNANCE.md](./GOVERNANCE.md): Single-maintainer governance model, roles, and decision-making process.
- [CONTRIBUTING.md](./CONTRIBUTING.md): Development setup, testing rules, DCO, and Pull Request workflow.
- [CODE_OF_CONDUCT.md](./CODE_OF_CONDUCT.md): Community standards and enforcement policy.
- [LICENSE](./LICENSE): Project license (`AGPL-3.0-only`).

---

## Main technologies

- **Python 3.12+**: Application implementation.
- **Cryptography**: X25519, HKDF, HMAC-SHA256, AES-256-GCM, Argon2id and the Double Ratchet for per-message forward-secret key ratcheting.
- **SQLCipher**: Encrypted SQLite storage.
- **Textual**: Terminal user interface.
- **PyInstaller**: Standalone application packaging.
- **pytest / pytest-cov**: Automated test suite and Cobertura coverage reporting.
- **GitHub Actions / SonarCloud**: Pull-request and release CI, OS-level artifact builds, static analysis, reliability/security checks, and coverage quality gate.

---

## Author

**Francesco Scolz**

- GitHub: [@FreyFlyy](https://github.com/FreyFlyy)
- LinkedIn: [Francesco Scolz](https://www.linkedin.com/in/francesco-scolz)
- Hugging Face: [@FreyFlyy](https://huggingface.co/FreyFlyy)

## Support

If you find this project useful, consider supporting its development. Thank you in advance! [See Here](https://github.com/sponsors/FreyFlyy)

---

## License

Redoubt is distributed under the **GNU Affero General Public License v3.0 only (AGPL-3.0-only)**.

See [LICENSE](./LICENSE) for the full license text.
