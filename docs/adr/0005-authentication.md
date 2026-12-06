# ADR-0005: Authentication and transport security

- Status: accepted
- Date: 2026-12-01

## Context

- **DM-4:** in Host mode only authorized users can connect; remote access is off by default.
- **DM-5:** two ways to authorize a remote user: a fixed list kept by the host owner, and pairing approved once by the host owner. The client gets a key pair, the host keeps the client's public key.
- **DM-6:** the host owner sees the authorized users and keys and can remove any of them; a removed user loses access immediately.
- **QA-9:** remote access needs authentication and an encrypted channel.
- **Driver 9:** every request has a user identity, including the local GUI and MCP clients.
- **Driver 10:** the host has its own key, so clients can check that they connect to the right host.
- **FR-13:** MCP clients on the user's computer work in any mode, as the user of that computer.
- The GUI reaches the core through the Rust side of the Tauri shell ([ADR-0004](0004-api-and-event-transport.md)), because a webview cannot accept a self-signed certificate or use a client key.

## Options for client authentication

1. **Key pair + challenge-response → short-lived token.** The client signs a random challenge from the host with its private key and gets an access token. Matches DM-5 and driver 10; the private key never leaves the client; works at the application level.
2. **Mutual TLS.** As far as known, uvicorn does not pass the client certificate to the application, so the core could not tell which user connected. The check also runs only at the TLS handshake, so open connections (for example an SSE stream) would survive a revoked key.
3. **Bearer secret issued at pairing.** The simplest option, but the secret is sent over the network and kept by the client in a form that can be replayed. Does not match DM-5.

Option 1 is chosen.

## Decision

### Host identity and TLS

- On first start, the core creates a **host key pair and a self-signed TLS certificate**. Every connection to the core uses TLS, including connections over loopback, so local and remote clients share one code path.
- A client **pins the host certificate fingerprint** when it is first authorized, and later accepts only that certificate (trust on first use, like SSH).
- **During pairing, both sides show the same short verification code**, derived from the host key and the client key. The host owner approves the request only if the codes match. This protects the first connection from a man-in-the-middle.

### Client keys and access tokens

- Each client has an **Ed25519 key pair**, one per OS user per computer. It is created on first start and stored in that OS user's configuration directory, readable only by that user.
- To authenticate, the client asks for a challenge, signs it, and gets an **access token**: a random value, kept only in the core's memory, valid for a few minutes. Every request carries the token. When it expires, or after a core restart, the client signs a new challenge.
- The core maps each token to a user. Every request handler gets the user, and nothing in the core runs without one (driver 9).
- **Revoking a key** (DM-6) removes it from `app.db`, drops its tokens and closes the SSE streams opened with them. The access ends at once.

### Network exposure

- The core **always listens on 127.0.0.1**.
- It listens on the LAN interface **only in Host mode, after the owner turns remote access on** (DM-4).

### Local owner

- On first start in Standalone or Host mode, the core creates the **owner user** and authorizes the local client key of the OS user that runs the core. The core and the GUI run as the same OS user, so the core can read that key from the user's configuration directory.
- The owner is an ordinary user with an identity, not a special unauthenticated case (driver 9).

### Adding remote users (DM-5)

- **Fixed list.** The client GUI shows the public key of its computer as text. The host owner pastes it into the host settings together with a user name, as with SSH `authorized_keys`.
- **Pairing.** The host accepts pairing requests only while the owner keeps a **pairing window** open in the GUI (time-limited, for example 10 minutes), and only at a limited rate. The owner sees the client's name and the verification code, and approves or rejects.
- Both ways end the same: a user name and a public key in `app.db`.

### MCP clients: local stdio proxy

- MCP clients cannot authenticate with the key, and they check certificates against the OS trust store, so they would reject the self-signed certificate.
- The core package therefore provides a command (for example `<app> mcp`) that an MCP client starts as a **stdio MCP server**. The command authenticates with the client key of the current OS user and forwards MCP messages to the core's Streamable HTTP endpoint (ADR-0004).
- An MCP client acts as the same user as the GUI on that computer. In Client mode, the proxy connects to the remote host the same way as the GUI.
- The proxy only forwards messages; the MCP tools and all checks stay in the core.

## Consequences

- **Libraries.** Python: `cryptography` (Ed25519, X.509 certificate generation). Rust: `reqwest` with `rustls` and a custom certificate verifier for pinning, and an Ed25519 library chosen during implementation. The spike (S9) built the pinned TLS client: the verifier is ~50 lines, a wrong certificate is rejected during the handshake, and the webview itself cannot reach the core.
- **The client side of the protocol exists twice:** in Rust (GUI) and in Python (MCP proxy). Both need tests against the core; the protocol must stay small.
- **Python on Client computers.** The GUI does not need Python, but the MCP proxy does. A Client computer that uses MCP needs the core package installed from source.
- **Key files are secrets.** The client private key and the host private key are stored with permissions for their OS user only, never logged, and never sent anywhere. Losing the client key means pairing again; losing the host key means all clients pair again.
- **Tests:** challenge-response, token expiry, revocation that closes an open SSE stream, a rejected pairing request, a pairing request outside the window, and a client that sees a different host certificate.
- **Out of scope:** access over the internet, OAuth for MCP, per-user document permissions (see requirements, section 5).
