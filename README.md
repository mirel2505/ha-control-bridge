# HA Control Bridge

<img src="ha_control_bridge/icon.png" alt="HA Control Bridge icon" width="128" />

**Your home. Your data. Your approval.**

A Home Assistant app (add-on) in development, designed to connect HA Control and ChatGPT to Home Assistant without making a particular tunnel provider mandatory.

## Status: 0.4.2-dev.1

Experimental local connection and discovery scaffold. The local Ingress interface checks Core through the Supervisor API, counts entities and reads selected sensor, binary sensor and climate states. No user token input is needed for this local adapter. Installation and live behavior remain unverified.

An experimental separate read-only MCP listener is implemented, disabled by default. An opt-in dedicated userspace Tailscale node and assisted setup are implemented as a candidate. Actual routing, build, enrollment and interoperability need tests. Other remote providers use an external trusted TLS proxy. Remote writes, HA installation and restore are not yet implemented or validated. HA Control 3.0.3 remains independent. The repository is intended for public experimental distribution. No GitHub token is required when it is public.

## Install in Home Assistant (experimental)

> **Development preview.** CI checks passed for 0.4.0-dev.1; installation on a live Supervisor and remote connectivity are not yet validated. Start in local-only mode. Do not enable Funnel or expose port 8100 until validation is complete.

[![Add repository to Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fmirel2505%2Fha-control-bridge)

Add the repository, open the App Store, select HA Control Bridge and install. Keep the existing HA Control connection unchanged. If a local development copy was previously placed in the local apps directory, remove that copy before installing from the repository to avoid confusion.

## Roadmap
- Guided setup and Tailscale Funnel as first remote provider; custom HTTPS, Cloudflare Tunnel and local-only mode.
- Authenticated MCP read-only discovery.
- Approved dashboard, automation and YAML changes.
- Validation, diffs, backups, rollback and durable audit.
- Recovery and credential re-pairing.

See [architecture](docs/architecture.md), [security policy](SECURITY.md) and [app documentation](ha_control_bridge/DOCS.md). No production secrets or live home data belong in this repository.

See [remote transport design](docs/transports.md). Do not enable the remote listener before validation.

See [assisted setup](docs/setup.md). No remote mode is enabled by default.

## Support the project

HA Control Bridge is an independent community project. If you find it useful and would like to support its ongoing development, you can buy me a coffee. Contributions are entirely optional and do not unlock features or access.

[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-Support%20the%20project-FFDD00?style=for-the-badge&logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/rmirel2505o)

[Support HA Control Bridge on Buy Me a Coffee](https://buymeacoffee.com/rmirel2505o)

Generate a new Bridge token in the local Ingress UI, then copy it into app Configuration. No terminal is needed for token generation.
