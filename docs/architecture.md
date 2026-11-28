# Architecture and milestones

## Target topology (proposed)

ChatGPT -> HA Control -> authenticated HTTPS transport -> Bridge remote MCP interface -> constrained HA adapters.

Home Assistant Ingress -> Bridge local UI -> local authorization and explicit confirmation.

The two interfaces must be isolated. The remote transport must forward only the authenticated MCP interface, never the local authorization UI or the entire Home Assistant interface.

## Transport model

- Local only: no remote listener or tunnel.
- Tailscale Funnel: first remote provider; dedicated Bridge endpoint, separate from existing HA Control connection.
- Custom HTTPS reverse proxy: optional.
- Cloudflare Tunnel: optional; no required subscription assumption.
- Nabu Casa and OpenAI Tunnel: compatibility investigation only.
- Switching providers must not require reinstalling Bridge. Do not expose a listener before authentication is configured. Test remote reachability independently of local UI availability.

## Development stages

1. Local Ingress scaffold, least privilege, versioned metadata.
2. Read-only HA adapter and status/setup wizard; test on supported Supervisor versions and architectures.
3. Independent remote MCP server with authenticated session lifecycle and Tailscale setup, then alternative transport adapters.
4. Pair with HA Control without removing the existing direct MCP route.
5. Local approval and durable audit workflow; isolated write tests.
6. Dashboard and automation changes through supported HA APIs where possible; YAML allowlist with atomic write and backup/rollback.
7. Recovery export/import without embedding credentials; re-pair after reinstall. Validate restore in an isolated test instance.
8. Public release only after security review and explicit owner approval.

## Compatibility and installation

Initial target: Home Assistant OS/Supervised environments with Supervisor, amd64 and aarch64. Actual compatibility is unverified until image build and installation tests pass. Python standard-library local and experimental remote listeners are separate. Remote MCP is disabled by default. Transport setup and actual interoperability remain unverified.

## Non-goals

No autonomous heating/device control, unrestricted command execution, or bypass of Home Assistant permissions. No modification of existing HA Control 3.0.3 during initial development. No personal endpoint, token, device list or account data in defaults.
