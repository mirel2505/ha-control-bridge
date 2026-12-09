# Security policy

Bridge 0.6.0 is an experimental app, publicly installable; the companion HA Control plugin is currently private. No independent audit is claimed.

## Boundaries
- Remote MCP and local admin Ingress are separate. Remote access and write permissions default off.
- Authenticate remote requests; use dedicated per-installation credentials and exact supported routes. Never expose raw HTTP or local approval UI.
- Writes require relevant explicit scopes and approval of the exact operation locally. No arbitrary shell, arbitrary HTTP proxy, unrestricted service invocation, templates or filesystem access.
- Managed file and YAML operations use validated paths, size limits and backup/verification. Existing YAML paths outside the managed workspace need explicit authorization. The private privileged broker relies on the caller for local approval; this is not an independently audited privilege sandbox.
- Do not retry uncertain operations automatically. Reconcile actual state and use appropriate local recovery.
- Protect app options, audit records, backup contents and pairing bundles. Do not share credentials, private endpoints or personal inventories in GitHub or ChatGPT messages.

## Report a security issue

Contact the repository owner privately. If GitHub's private vulnerability reporting is enabled, use the repository Security tab; do not post exploit details or credentials in a public issue. If it is unavailable, open a minimal issue asking for a private reporting channel, without vulnerability details or secrets.

## Supported release

0.6.0 is the current Bridge version. See [release notes](docs/releases/0.6.0.md) for verified scope and open limitations. No general license or public hosted companion listing is implied by repository visibility.
