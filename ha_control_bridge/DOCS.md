# HA Control Bridge 0.6.0 — experimental release

This app is experimental. Version 0.6.0 is available on main. The companion HA Control plugin remains private. See the [repository guide](../README.md) for English and Romanian installation steps and the [changelog](CHANGELOG.md).

## Local access and setup

Install or update through the normal Home Assistant App Store using the published repository. Preserve existing options, credentials and connections. Start the app and open its admin-only Ingress panel. The remote listener, extended reads and all write permissions are off by default. For initial setup follow the guided local wizard or configure the existing supported transport explicitly. Managed Tailscale/Funnel is opt-in. The wizard requests consent, saves only its own options, and restarts Bridge, not Home Assistant. For custom HTTPS or Cloudflare use a trusted TLS proxy; never expose raw HTTP directly. The token generator does not itself persist or activate credentials.

The separate pairing bundle includes the existing long-lived bearer token. Export it only in local Ingress and paste it into your own authorized HA Control panel. Never include it in chat, logs, screenshots or URLs.

## Permissions and changes

Full Read and Full Access describe supported, filtered operations. Write access must be enabled both in HA Control and Bridge; approve each exact plan locally. Structured changes are limited to validated schema subsets; complex configurations and secrets are refused. Existing YAML writes outside the managed workspace require exact startup-pinned paths; wildcard writes are not supported. The configuration mount is writable subject to filesystem permissions; the private privileged YAML broker relies on the caller for local approval. Do not treat this as an independently audited privilege sandbox.

Supported system operations include eligible app lifecycle and full backups/restores; disruptive outcomes may remain uncertain until manually verified. Protected backup restoration is local. A failed or uncertain operation must not be automatically repeated. App options are limited to the supported scalar log-level schema and explicitly authorized apps. No arbitrary commands, roles, secret changes or unrestricted service calls.

## Recovery and compatibility

Use verified backups and local state readback before acknowledging an uncertain result. The isolated candidate passed fresh installation, upgrade with option preservation, full restore, MCP communication, and non-admin Ingress denial in HAOS 18.4 / Core 2026.12.1 / Supervisor 2026.12.0. File Editor stop remains an unresolved Supervisor error; do not treat it as success. Both connections were verified in the existing private deployment; physical-device coverage and independent security review remain incomplete. HA backup is not backup of hosted D1 data. Keep credentials and keys secure and preserve the existing configuration during updates.

See [setup](../docs/setup.md), [security policy](../SECURITY.md) and [changelog](CHANGELOG.md).
