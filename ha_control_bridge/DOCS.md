# HA Control Bridge 0.5.0

The local Ingress panel uses the internal Supervisor Core proxy for diagnostics. Configure the separate remote listener, allowed entities and YAML files in the add-on settings. Remote reads and writes are opt-in. Write plans require separate, local owner approval. With this release the Home Assistant configuration mount is writable by the add-on process, subject to its filesystem permissions and path checks.

Add the repository through the Home Assistant App Store using the link in the repository README. Existing installations can update the add-on from the same repository. The app starts manually. Validate installation, connectivity and allowed file permissions on your own Supervisor.

Dedicated Tailscale enrollment and Funnel are opt-in; see docs/setup.md. Startup reads options and drops root before listeners open. No kernel tunnel or host networking is requested. The Docker build passed. Live installation and restore need separate verification.

The local Ingress panel has a secure browser-side token generator and copy button. Generation does not save, rotate or enable the configured token. Paste the generated token into remote_token in Configuration and save explicitly.
