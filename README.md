# HA Control Bridge

**Your home. Your data. Your approval.**

A Home Assistant app (add-on) in development, designed to connect HA Control and ChatGPT to Home Assistant without making a particular tunnel provider mandatory.

## Status: 0.4.0-dev.1

Experimental local connection and discovery scaffold. The local Ingress interface checks Core through the Supervisor API, counts entities and reads selected sensor, binary sensor and climate states. No user token input is needed for this local adapter. Installation and live behavior remain unverified.

An experimental separate read-only MCP listener is implemented, disabled by default. An opt-in dedicated userspace Tailscale node and assisted setup are implemented as a candidate. Actual routing, build, enrollment and interoperability need tests. Other remote providers use an external trusted TLS proxy. Remote writes, HA installation and restore are not yet implemented or validated. HA Control 3.0.3 remains independent. The repository is private during development; Supervisor access to a private Git URL is not assumed.

## Roadmap
- Guided setup and Tailscale Funnel as first remote provider; custom HTTPS, Cloudflare Tunnel and local-only mode.
- Authenticated MCP read-only discovery.
- Approved dashboard, automation and YAML changes.
- Validation, diffs, backups, rollback and durable audit.
- Recovery and credential re-pairing.

See [architecture](docs/architecture.md), [security policy](SECURITY.md) and [app documentation](ha_control_bridge/DOCS.md). No production secrets or live home data belong in this repository.

See [remote transport design](docs/transports.md). Do not enable the remote listener before validation.

See [assisted setup](docs/setup.md). No remote mode is enabled by default.
