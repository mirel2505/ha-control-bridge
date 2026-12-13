# Unified local panel — first 0.7.0 development lot

Branch development/0.7.0; runtime version stays 0.6.0 until release packaging. This is not a published update.

- Adds persistent, optional diagnostics in admin-only Home Assistant Ingress. Five roles, local current-state probes, clearable fields; absent roles do not block transport.
- Private atomic store in /data/ha-control-panel; no changes to existing app options, credentials, permissions or transport. One-time consent nonce, revision conflict rejection, restricted file ownership/modes.
- Explicit opt-in can share the validated selection through existing authenticated Bridge status for full-read clients. No additional MCP tool, no remote mutation. Old Site ignores the extra status property.
- Existing direct HA MCP settings, site access mode and legacy approval workflow are not migrated yet. Do not remove the Site UI. Companion 3.4.0 consumes shared selection only for explicitly Bridge-primary accounts. No implicit reassignment of a direct HA connection.
- Test and upgrade in isolation before packaging. The live user installation is not touched. Remaining work includes safe explicit route/identity migration, local policy authority and legacy approval migration without silently replacing connections or reusing secrets.

## Lot 2
Local read-policy editor uses exact consent, revision fingerprint and existing write-pause transaction; does not modify credentials or write permissions. Incompatible read/write scopes and active plans block the change. New remote HTTP requests pause until Bridge restarts; requests already admitted may finish. Local history exposes only retained plan ID, category, stage and expiry from the existing journal. No new MCP tool. Revoking diagnostic sharing explicitly signals local-only rather than silently reverting to older selection.

## Lot 3
Exact selected write-entity list is editable in local Ingress using existing consent, fingerprint and pause transaction. Read-only and approved modes cannot silently alter selected list; selected mode cannot exceed read scope. A configured local diagnostic selection remains local-only when read scope is narrowed, preventing fallback to stale Site settings. No remote permission-write endpoint.

## Packaging candidate
Runtime version labels are now 0.7.0 on development/0.7.0 only. Main remains stable 0.6.0. No update offered to users until coordinated release gate passes. Do not copy any live credentials into this public repository.
