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


### Development candidate: reversible structured configurations

The Bridge-only connection can read an exact validated automation, script or scene configuration by its configuration ID, and prepare create, update, delete and restore operations. These are enabled only with full read, the approved write scope, and the explicit structured configuration write option. The fresh setup wizard opts in when the owner enables writing; existing installations are not silently expanded.

Only a bounded supported schema is editable: simple state, numeric state and fixed-time triggers, simple state conditions, supported switch/light/fan/boolean actions, numeric helper actions, and simple on/off scenes. Complex templates, arbitrary services, unknown fields, custom action payloads and secret-bearing objects are refused rather than silently filtered and overwritten. Use filtered administrative reads for inspection only.

Every change requires exact local approval, a fresh comparison of the current object, and an exclusive private backup before execution. Successful changes are verified by reading the configuration again; a separate receipt is required for restoration. Uncertain changes must be reconciled manually. Backups of these validated objects are not complete HA backups, and automatic rollback after an uncertain API response is not attempted. The private configuration backup directory is initialized without changing ownership of existing files. System operations and other structured domains are not yet migrated by this candidate.

Tests use synthetic configurations and mocked Core API responses. Real HAOS validation is still required before release.

### Development candidate: scoped file permissions and app options

The development branch adds atomic edits to existing safe YAML files in the dedicated `ha_control_managed/` workspace. Exact managed reads and edits do not require individual root-broker paths; the workspace remains unprivileged. Edits require the original SHA-256, local approval, configuration validation, and a verified receipt. Folder creation/deletion is limited to empty directories. Non-workspace YAML writes still require an explicit exact startup-pinned scope. The local YAML permissions form can replace that list, preserves other stored options, refuses active/unresolved plans, pauses new remote changes and requests a Bridge-only restart after saving. Do not edit the native Configuration tab concurrently. No new permission is active before restart.

The optional local `remote_app_option_slugs` list defaults to empty. The `supervisor_app_options` configuration domain supports only an eligible installed protected, non-system-managed app whose entire options object and UI schema contain one scalar `log_level` select. Accepted levels are the intersection of its schema with info, notice, warning, warn, error, critical and fatal; debug/trace and any other fields are rejected. The read returns the level, app version and allowed levels; retain the latter two unchanged. Update and restore require separate local approval and confirmed saved options. No automatic app restart occurs; options take effect on its next start. This is intentionally narrow because Supervisor exposes merged defaults and saves the options object as a whole. No other app options, credentials, protection mode, ports, arbitrary commands or role expansion are supported. These development changes are not evidence of live HAOS compatibility.

References: https://contributors.home-assistant.io/apps/supervisor-api/apps/ and https://github.com/home-assistant/supervisor/blob/3bf9627c42c1ddad42aae43ad5ed91a17cabaec1/supervisor/apps/options.py .
