# Development build 0.1.0-dev.1

Do not use this app for remote access. It renders a static local status page through Home Assistant Ingress. It requests no host networking, Supervisor API, HA config folder, or published host port.

## Development installation

Use a local app copy on an isolated Home Assistant development instance. Private repository clone access from Supervisor is not assumed. The app is marked experimental and manual-start. Build and install tests on amd64/aarch64 are still pending.

Expected: Open Web UI displays the local foundation status page after starting the app. Requests to the Ingress server from addresses other than the Supervisor Ingress gateway must not return the page. No remote MCP endpoint exists.

The existing HA Control 3.0.3 connection is unaffected.
