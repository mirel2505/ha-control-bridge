# Connection setup — 0.6.0 development candidate

See the [bilingual installation guide](../README.md). No Tailscale node or public endpoint is created on installation by default. The release is not published on main.

## First-time guided setup

1. Start the app and open local admin Ingress. Confirm local Core connectivity. Keep any existing HA Control connection unchanged.
2. Use your own Tailscale account. Enable HTTPS and authorize Funnel under the tailnet policy for a dedicated node. Create a short-lived auth key in the [Tailscale console](https://login.tailscale.com/admin/settings/keys).
3. Generate a dedicated Bridge token in the local panel, keep it private, enter the auth key and explicitly authorize publication of the token-protected MCP route. Read access is selected for eligible data; Enable Write is initially off. The wizard saves its own options and requests a Bridge-only restart. Never reuse an existing device identity or HA credential.
4. Verify the assigned HTTPS endpoint ending in /mcp from an independent network. A successful Funnel CLI command alone is not proof of connectivity. Missing/incorrect bearer and browser Origin must be denied.
5. Export the private connection bundle in Ingress after consent; paste it into your authenticated HA Control panel, then test connectivity. The token is persistent; clear the clipboard and do not share the bundle. The personal plugin is not a public catalog listing.
6. If needed, separately enable supported write permissions and Site access mode. Approve every exact operation locally. Existing YAML paths outside the managed workspace must be individually authorized. Do not replay an uncertain write.

## Existing installations and alternatives

Retain the installed identity, credentials and options when updating. No migration to managed Tailscale is automatic. Native Configuration remains supported; do not edit it concurrently with local permission forms. For custom HTTPS or Cloudflare, leave tailscale_managed false and use a trusted TLS proxy preserving the configured Host and Authorization. Never publish raw HTTP directly. Disable remote_enabled and restart for local-only operation.

## Recovery and evidence

Keep Supervisor options and Tailscale node state private. Re-enrollment or token rotation must be deliberate. Never reset working credentials to troubleshoot an unrelated error. Inspect actual state before acknowledging an uncertain operation. Isolated HAOS installation, upgrade, full restore, Site–Bridge MCP and non-admin Ingress have passed; public transport and physical devices still require validation. See [app docs](../ha_control_bridge/DOCS.md).

References: [Tailscale Funnel](https://tailscale.com/docs/reference/tailscale-cli/funnel), [Tailscale userspace networking](https://tailscale.com/docs/concepts/userspace-networking), [Home Assistant Ingress](https://developers.home-assistant.io/docs/apps/presentation/).
