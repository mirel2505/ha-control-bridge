# Development build 0.2.0-dev.1

Local-only experimental build. The app uses Supervisor's injected SUPERVISOR_TOKEN and the fixed internal Core API proxy to issue GET requests only. The application-level allowlist is narrower than the underlying Supervisor credential; this is not a claim that the token itself is read-only. No arbitrary URLs or service calls, no config-folder mount, no host network or published host port. Do not expose the Ingress listener externally.

## Development installation

Use a local app copy on an isolated Home Assistant development instance. Private repository clone access from Supervisor is not assumed. The app is experimental and manual-start. Build and installation tests on amd64/aarch64 are pending.

Open Web UI should display connection diagnostics, Core version, entity counts and a limited sensor lookup. No remote MCP endpoint exists. Existing HA Control 3.0.3 is unaffected.
