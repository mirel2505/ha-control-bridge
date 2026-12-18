## 0.7.5 — candidate, not published
- Hybrid native API, bounded local YAML and fixed SSH maintenance adapters, exact approval, inverse and backup checks.
- Repair Marketplace metadata-only discovery and App Store unsupported-row handling.
- Native acceptance and release gates remain pending.

## 0.7.4 — post-release candidate (not published)
- Dynamic catalogs, structured configuration and dashboard patches, typed service adapters, log/trace diagnostics, bounded inventory and YAML recovery improvements accumulated in development/4.0.
- Reject duplicate Core service domains before pagination. Keep exact local authorization, review and rollback gates; no new default privileges or data migration.
- Candidate for HA Control 4.0.1. Full non-HA regression and package validation required; native acceptance in the owner's installation after coordinated update.

- Local history now shows safe operation labels, eligible targets, prior/requested/verified scalar values and expandable IDs. Uncertain results are never displayed as verified. No storage schema change.
## 0.7.3 (candidate)
- Bounded read-only installation health audit and native entity dependency lookup; explicit literal references in one dashboard. No claim of exhaustive dependency coverage.
- Helper deletion preflight refuses known native dependencies, literal references in listed storage dashboards, or an unverified bounded scan. Rechecked at execution. Generated/default dashboards, dynamic and external references remain outside the guarantee.
- Compact responsive local dashboard: removed sticky section shortcuts, three explicit access cards, collapsible activity, direct settings control, visible approvals. No authorization/transport/journal behavior changed.
- Marketplace catalog projection: isolate unsupported/duplicate/protected identities, align typed metadata with hosted validation, expose bounded omission counts; ambiguous targets remain ineligible for mutations.
- Candidate only; no release or live mutation.

# 0.7.2 — isolated QA candidate, not published

- Three local access presets, exact approval summaries and expanded diagnostics.
- Native eligible helper, dashboard field, Marketplace and application lifecycle adapters.
- Native Supervisor manager API grant, with fixed read and approved-plan routes, no arbitrary proxy or Core Supervisor WebSocket fallback. The manager grant is an app privilege independent of the remote access preset; remote scope and local approval gates remain mandatory. No root, Docker socket or protection-mode changes. Validation pending.
- Preserve existing options, credentials, local history and approval policy. Upgrade, native authorization and coordinated live publication gates remain open.

# 0.7.1

- Exact Core backup inventory verification and durable receipt recovery; no replay.
- Read-only bounded retries for app/integration/configuration checks; restart and restore remain uncertain without decisive evidence.
- Preserve local approval and journal; no permission or transport changes.

# Changelog

## 0.7.0 — release candidate, not published

- Local optional diagnostics, read policy and selected write targets in Home Assistant Ingress.
- Retained execution history and opt-in diagnostic sharing with HA Control 3.4.0.
- Existing credentials and transport options preserved; no new remote approval tool.
- Candidate requires coordinated private Site update and isolated/live upgrade verification before promotion to main. Not yet available in the HA update channel.

## 0.6.0 — 9 December 2026

- Guided initial setup, dedicated connection pairing and explicit local permission management; existing connections and options remain separate.
- Expanded eligible inventory, history, statistics, Core and administrative reads.
- Supported typed entity changes, bounded structured configuration edits and restores, scoped YAML replacement and managed YAML workspace operations. Exact local approval and readback are required.
- Supported Supervisor app lifecycle and backup/restore plans, bounded verification, durable completion and manual reconciliation of uncertain operations. No automatic replay. Protected backups require local restoration.
- Fresh installation, 0.5.0 upgrade, option preservation, isolated full restoration, real MCP client/Bridge communication and non-admin Ingress denial were verified in disposable HAOS 18.4 / Core 2026.12.1 / Supervisor 2026.12.0. Live private deployment later confirmed both connections and Bridge 0.6.0. Independent security review and physical-device coverage remain incomplete. File Editor stop returned Supervisor error in one isolated test and remains an unresolved compatibility limitation.
- Remote access and write permissions remain disabled by default. No automatic elevation or changes to existing tokens.

## 0.5.0

- Adds opt-in extended and scoped YAML reads for HA Control 3.2.0.
- Adds allowlisted entity and YAML change plans with local Ingress approval. YAML changes use local backups and validation.
- Keeps remote access and writes disabled by default.

## 0.4.2-dev.1
- Local Ingress token generator using browser cryptographic randomness (256 bits).
- Copy button with manual selection fallback; no token transmission, persistence or automatic activation.
- Per-response CSP script nonce.

## 0.4.1-dev.1
- Report fixed, stage-specific Tailscale errors without exposing credentials or raw subprocess output.
- Accept valid pre-login status JSON even when the CLI returns nonzero.
- Use dedicated Funnel reset before enabling the backend; distinguish device approval from authentication.
- Pairing and public connectivity still require live validation.

## 0.4.0-dev.1
- Optional dedicated Tailscale userspace daemon and assisted pairing.
- Separate explicit Funnel activation, loopback-only MCP backend for managed Tailscale.
- Local remote-status and assigned endpoint display, alternative providers retained.
- Startup privilege drop; transport subprocesses do not receive the Supervisor token.
- Development tests added; actual enrollment, Funnel and HA Control pairing pending.

## 0.3.0-dev.1
- Separate experimental read-only MCP endpoint, disabled by default.
- Dedicated token, exact Host, deny browser Origin, explicit entity allowlist.
- Provider-neutral transport configuration and setup documentation.
- MCP tests added; installation and real TLS proxy interoperability pending.

## 0.2.0-dev.1
- Local Ingress connection diagnostics using the fixed Supervisor Core API proxy.
- Limited state reading and inventory counts, no write operations.
- Local setup checklist; remote transports explicitly disabled.
- Unit tests and CI image-build workflow.
- Installation validation pending.

## 0.1.0-dev.1
- Initial experimental Ingress scaffold.
