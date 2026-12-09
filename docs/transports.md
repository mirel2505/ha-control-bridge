# Remote transports / Transporturi remote

Bridge 0.6.0 uses a separate authenticated remote MCP listener (port 8100, disabled by default) and local admin Ingress (8099). Never expose port 8099 or raw HTTP publicly.

- **Managed Tailscale:** use your own tailnet, enable HTTPS and permit Funnel, use a short-lived enrollment key and a dedicated Bridge remote token. Managed mode uses a dedicated node, not an existing HA Tailscale identity. Confirm endpoint reachability independently. See [setup](setup.md).
- **Custom HTTPS / Cloudflare:** configure a trusted TLS proxy externally, preserve exact Host and Authorization, and forward only the authenticated /mcp route. Keep the local listener private. Interoperability is not verified for all proxy setups.
- **Local only:** disable remote access and restart Bridge.

The supported MCP transport is Streamable HTTP with JSON responses; discovery in the verified deployment used protocol 2025-03-26. The app reports 22 upstream tools in 0.6.0; scope and approval rules apply. This is not a statement of full MCP conformance.

Tokens live in app options; treat configuration and backups as sensitive. Do not use Supervisor token as remote credential. Do not publish private URLs, tokens or pairing bundles. Never reset working credentials to fix unrelated issues.

[Official Tailscale Funnel documentation](https://tailscale.com/docs/reference/tailscale-cli/funnel) · [Setup](setup.md) · [Security](../SECURITY.md).
