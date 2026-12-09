# Architecture / Arhitectură

<img src="images/overview.svg" alt="Architecture diagram showing separate remote and local approval paths" width="100%">

ChatGPT → authorized HA Control panel/backend → authenticated HTTPS MCP transport → Home Assistant or Bridge → constrained Home Assistant adapters.

Local Home Assistant administrator → admin-only Ingress → exact approval of a pending Bridge operation.

The direct HA MCP and Bridge connections are independently configured. The remote interface must never be able to approve its own requests. Bridge can provide filtered Core/administrative access when used as primary route; no silent cross-installation fallback is intended.

The app starts with remote access and writes disabled. Supported scopes cover selected or eligible full reads, typed writes, validated structured objects, managed files and selected system actions. See [features](features.md) and [security](../SECURITY.md).

Tailscale Funnel is optional; the local admin UI must never be exposed via the remote route. Custom HTTPS and Cloudflare require a trusted proxy. Compatibility is not exhaustive. Hosted identity and runtime encryption depend on the authorized HA Control deployment, not on this app alone.
