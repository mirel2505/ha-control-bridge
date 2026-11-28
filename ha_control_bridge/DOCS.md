# Development build 0.4.2-dev.1

Experimental build; local-only by default. The app uses Supervisor's injected SUPERVISOR_TOKEN and the fixed internal Core API proxy to issue GET requests only. The application-level allowlist is narrower than the underlying Supervisor credential; this is not a claim that the token itself is read-only. No arbitrary URLs or service calls, no config-folder mount or host network; optional MCP host port is disabled by default. Do not expose the Ingress listener externally.

## Development installation

Add the public repository through the Home Assistant App Store (see the installation button in the root README). Prefer an isolated development instance; leave remote access disabled. The app is experimental and manual-start. Build and installation tests on amd64/aarch64 are pending.

Open Web UI should display connection diagnostics, Core version, entity counts and a limited sensor lookup. A separate experimental MCP endpoint is disabled by default; see docs/transports.md in the repository before configuring it. Existing HA Control 3.0.3 is unaffected.

Dedicated Tailscale enrollment and Funnel are opt-in; see docs/setup.md. Startup reads options and drops root before listeners open. No kernel tunnel or host networking is requested. Container and live installation tests remain pending.

The local Ingress panel has a secure browser-side token generator and copy button. Generation does not save, rotate or enable the configured token. Paste the generated token into remote_token in Configuration and save explicitly.
