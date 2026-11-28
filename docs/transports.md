# Remote transport — experimental design

The same read-only MCP endpoint is used for all transport providers. A separate listener on 8100 is disabled by default; the local admin Ingress listener on 8099 must never be proxied publicly. The container includes an optional dedicated Tailscale client; no provider is activated by default. See [assisted setup](setup.md).

## Configuration

In Supervisor app Configuration, remote_enabled defaults to false. Choose remote_provider (tailscale, custom_https or cloudflare), a canonical external remote_host (include port for non-default HTTPS port), a unique high-entropy remote_token generated in a trusted password manager, and explicit remote_entities (sensor, binary_sensor, climate IDs only). Never reuse the Supervisor token. The token lives in app options, not Git; app configuration and backups containing it must be treated as confidential. The password schema masks the field in the UI; it is not a claim of encryption at rest.

The listener will not start with invalid settings. Restart applies configuration; disabling or rotating the token requires restart. Leave host port 8100 disabled until a trusted proxy path has been validated. Do not expose raw HTTP to the internet or untrusted LAN. The proxy must terminate HTTPS, preserve the configured Host and Authorization, and forward only /mcp to the Bridge. Do not trust client-supplied forwarding headers.

## Tailscale (first target)

Use a separate Funnel route or dedicated node, without altering the existing working HA Control route. Funnel requires HTTPS and an eligible tailnet configuration. The proxy must reach the dedicated Bridge port within a trusted network. Do not forward port 8099 or Home Assistant's own UI. Managed mode starts its own userspace daemon and uses only fixed commands against its private socket, after explicit opt-in. The existing HA Tailscale app is untouched. Funnel and Host forwarding need live tests.

Official reference: https://tailscale.com/docs/features/tailscale-funnel

## Alternative providers

Custom HTTPS reverse proxy and Cloudflare Tunnel use the same endpoint contract; actual integration and transport reachability remain untested. In local-only mode there is no remote listener. No mandatory paid service is designed in.

## MCP compatibility

Experimental JSON responses over Streamable HTTP, protocol 2025-03-26, no SSE or session ID. The GET stream is not offered (405). Three tools: bridge_status, bridge_list_entities (explicitly permitted IDs), bridge_get_state. Browser Origin is rejected, exact Host and Bearer authentication are required. No writes or arbitrary service calls. This is not a claim of full MCP conformance; interoperability with HA Control and a real proxy must be tested before use.

Reference: https://modelcontextprotocol.io/specification/2025-03-26/basic/transports

## Installation gate

Do not enable remote connectivity until unit and container tests, Supervisor installation, TLS/proxy reachability, malicious-request tests and data allowlist validation have passed. Existing HA Control stays on its current endpoint. 
