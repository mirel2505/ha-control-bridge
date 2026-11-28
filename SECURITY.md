# Security policy

Development only. Do not expose this scaffold to the internet.

## Required release gates

- Default deny: read-only until a specific operation is supported and approved.
- Separate remote MCP and local approval surfaces. Never accept remote approval as proof of local user confirmation.
- Authenticate each remote request; scope credentials to each installation; support revocation and rotation. Never store or log plaintext credentials in Git.
- No arbitrary shell, arbitrary HTTP proxy, unrestricted service invocation, unrestricted templates or unrestricted filesystem access.
- File allowlist, canonical path checks, symlink protection, size limits, redacted previews and atomic updates.
- Bind approved changes to a digest, expected prior revision and short expiry. Single-use approval, durable operation state and idempotency.
- Pre-change validation, backups, rollback and post-change checks. If execution outcome is uncertain, reconcile before retry.
- Protect secrets, audit records and backups from disclosure. Do not expose Home Assistant's UI through the Bridge.
- Test malicious inputs, authorization boundaries, concurrent confirmations, crash/restart behavior, private-installation isolation and restoration before enabling writes.
- Scan source, Git history, build artifacts and example screenshots for secrets before any public release.

Report security issues privately to the repository owner. Public security contact and license will be chosen before public release.
