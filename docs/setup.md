# Connection setup (development candidate)

No actual Tailscale node or public endpoint is created on installation by default.

## Local first

1. Start Bridge and open its Ingress UI. Confirm Home Assistant Core connectivity.
2. Keep the existing HA Control connection intact.
3. Validate the Docker build, Supervisor permissions and local UI on a test installation.

## Dedicated Tailscale route

1. In the user's own Tailscale account, enable HTTPS certificates and allow Funnel for the dedicated Bridge node under the tailnet policy. Create a short-lived, preferably single-use auth key if a new node needs enrollment. Do not reuse an existing device's state or HA token.
2. In the app Configuration tab choose tailscale, set tailscale_managed to true, leave remote_enabled false, set a unique hostname and the auth key. Save and restart. The local panel should report pairing and display the assigned endpoint. Clear the used auth key after pairing (the node state is persisted in /data/bridge-tailscale).
3. Generate a unique random Bridge Bearer token using the local Ingress UI's Generate secure token button (64 hex characters, 256 bits of entropy), or a trusted password manager. In app Configuration set remote_token and the explicit list of permitted entities. The managed node discovers its own DNS name; optionally set remote_host to that exact name. Do not enter the existing HA Control endpoint.
4. Explicitly set remote_enabled true and restart only when prepared to expose the authenticated read-only endpoint. The managed backend binds to loopback. The dedicated daemon forwards HTTPS to port 8100 only; Ingress is separate.
5. Test the public HTTPS URL ending in /mcp from a separate network. Missing/incorrect token and browser Origin must be rejected. Confirm MCP initialize/list/call with the new token and test a forbidden entity. A successful Funnel CLI command alone is not proof of public connectivity.
6. Pair the existing HA Control app with the Bridge only after adding a separate, optional Bridge adapter in HA Control. Do not replace its current upstream endpoint: the experimental Bridge exposes only three tools, not the existing HA catalog.

The UI reports progress, but does not edit Supervisor options. This is an assisted setup, not a fully automatic wizard. User-facing credential storage and rotation, install testing, platform interoperability, reconnection, backup/restore and write operations are still pending.

## Alternatives

For custom HTTPS or Cloudflare, leave tailscale_managed false and use an independently configured trusted TLS proxy; preserve the configured Host and Authorization. Only map the remote backend port if necessary, and protect it from untrusted LAN access. No change to existing Tailscale is needed. Disable remote_enabled and restart for local-only operation.

## Recovery

Treat Supervisor options and Tailscale node state as credentials. Do not publish them or copy node state between installations. Re-enroll after a clean install and rotate the Bridge token. Disable or revoke the old node as appropriate. No automated recovery export/import exists yet.

## Sources

- https://tailscale.com/docs/concepts/userspace-networking
- https://tailscale.com/docs/reference/tailscale-cli/funnel
- https://tailscale.com/docs/reference/tailscale-cli/up
- https://contributors.home-assistant.io/apps/guides/ingress/
