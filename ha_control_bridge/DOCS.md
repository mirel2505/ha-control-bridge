# HA Control Bridge 0.5.0

The local Ingress panel uses the internal Supervisor Core proxy for diagnostics. Configure the separate remote listener, allowed entities and YAML files in the add-on settings. Remote reads and writes are opt-in. Write plans require separate, local owner approval. With this release the Home Assistant configuration mount is writable by the add-on process, subject to its filesystem permissions and path checks.

Add the repository through the Home Assistant App Store using the link in the repository README. Existing installations can update the add-on from the same repository. The app starts manually. Validate installation, connectivity and allowed file permissions on your own Supervisor.

Dedicated Tailscale enrollment and Funnel are opt-in; see docs/setup.md. Startup reads options and drops root before listeners open. No kernel tunnel or host networking is requested. The Docker build passed. Live installation and restore need separate verification.

The local Ingress panel has a secure browser-side token generator and copy button. Generation does not save, rotate or enable the configured token. Paste the generated token into remote_token in Configuration and save explicitly.


## Development candidate — simplified first-time setup

For a fresh, unconfigured installation, start the app and open its local Web UI. Generate a dedicated Remote Token and keep it securely for pairing with HA Control. Use the direct Tailscale key link and enter a short-lived auth key. The wizard explicitly asks for consent to publish the token-protected MCP endpoint through Funnel. Eligible extended reading is selected automatically; Enable Write is off by default. When enabled in the wizard, supported typed entity operations require exact local approval rather than a manually maintained entity list. Raw YAML writing still requires explicit file authorization.

The wizard reads and saves only its own app options through the documented Supervisor self API, verifies the save and requests a Bridge-only restart. It does not request manager/admin role, change HA Core, or overwrite configured installations. Legacy native options remain available, including the two external proxy transports, for compatibility. No automatic migration to Tailscale is performed. The wizard is not the final unified panel; the separate HA Control pairing is still necessary.

Reference: https://contributors.home-assistant.io/apps/supervisor-api/apps/ and https://contributors.home-assistant.io/apps/guides/options/

The candidate is not yet a production release. The privileged local YAML filesystem broker has an exact startup-pinned scope and does not expose a network listener; a security review and real Supervisor validation are required. The Docker tests use synthetic files and mocked HA validation; they do not prove a live HAOS installation works.
