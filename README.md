# HA Control Bridge

**Your home. Your data. Your approval.**

A Home Assistant app (add-on) in development, designed to connect HA Control and ChatGPT to Home Assistant without making a particular tunnel provider mandatory.

## Status

**0.1.0-dev.1 — local foundation only. Not a production release.**

The initial app exposes an authenticated Home Assistant Ingress status page only. No external endpoint, Home Assistant credentials, file access, write operations or tunnel are enabled in this scaffold. HA Control 3.0.3 remains independent.

## Planned capabilities

- Guided setup, Tailscale Funnel as the first remote transport, optional custom HTTPS and Cloudflare Tunnel; local-only mode.
- Authenticated MCP connectivity and read-only discovery.
- Approved configuration changes, dashboard/card creation and automation editing.
- Validation, diffs, backups, rollback and durable audit.
- Recovery and credential re-pairing after reinstallation.

Remote transports, remote writes, HA installation and restore are not yet implemented or validated. The repository is private during development; Supervisor access to a private Git URL is not assumed. Use a local development copy for installation testing until a secure distribution method is established.

See [architecture](docs/architecture.md), [security policy](SECURITY.md) and [app documentation](ha_control_bridge/DOCS.md).

No production secrets, identifiers or live home data belong in this repository.
