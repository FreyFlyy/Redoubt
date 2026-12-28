# Quick Start

This guide walks you through installing Redoubt, creating your local identity, and sending your first encrypted message to a peer.

> **Security note:** Redoubt is experimental and unaudited. Read the [Security model](./README.md#security-model) before using it for sensitive communications.

## 1. Install Redoubt

Choose one of the installation methods in [README.md#installation](./README.md#installation):

- **Windows:** run the PowerShell installer from the README.
- **Linux:** run the AppImage installer command from the README.
- **pipx (Linux and Windows):** install a tagged release with `pipx install "git+https://github.com/FreyFlyy/Redoubt@vX.Y.Z"`, then run `redoubt`.
- **Manual:** download the latest release asset from [GitHub Releases](https://github.com/FreyFlyy/Redoubt/releases) and launch it.

## 2. Launch Redoubt and create your identity

Start Redoubt from the desktop shortcut, the installed launcher, `redoubt`, or the `.AppImage`/`.exe`.

On first run there is no identity yet, so Redoubt asks you to choose and confirm a vault passphrase (minimum 8 characters). This passphrase protects your local identity and encrypted database; it is never stored on disk. Redoubt generates your X25519 key pair and stores the encrypted data under `~/.redoubt`.

On later launches, enter the same vault passphrase to unlock your identity.

## 3. Share your public identity

Open **Menu > Show card**. The card shows:

- **Fingerprint** (SHA-256 of your public key)
- **Public key** (base64)
- **Onion address**, if you have enabled the Tor/onion network

Send your public key and fingerprint to your peer through a trusted out-of-band channel, and exchange and verify fingerprints independently before messaging. Also tell your peer the IP address (or v3 `.onion` address) they should use to reach you.

## 4. Add your peer

On each side, open **Menu > Add contact** and fill in:

- **Name** (visible only to you)
- **IP or `.onion` address** of the peer
- **Public key** (base64) of the peer
- **Fingerprint** of the peer

Redoubt verifies that the fingerprint matches the public key before saving the contact. Both peers must add each other before a session can be established.

## 5. Send your first encrypted message

Select the contact in the sidebar, type a message in the input box (limited to 2500 bytes), and press Enter. Messages are encrypted end to end with the peer's session keys; if the peer is offline, the message stays in the outbox and is retried when the session becomes available.

The status bar reports connection and delivery state. Keep both peers reachable by IP (LAN or routable IPv4), or enable **Settings > Use Tor/Onion network** if you want to use v3 onion addresses instead of direct IP connections.
