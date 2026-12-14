# HA Control 4.0 — Bridge checkpoint A1
Candidate branch development/4.0, parent f972079192311241cf5d4642a4504e93a1906cdd. Bridge runtime version intentionally unchanged pending coordinated version assignment.
- Versioned 17-operation registry, required target access separated from existing gate, provider/risk/typed fields, authoritative adapter parsing preserved. All 17 still use current Full Access gate; helper/dashboard gate split is A2, not claimed fixed.
- Optional operation_registry metadata in existing capability read reports only locally advertised known action IDs; no new write routes or permission grants. Unknown operations rejected before adapter.
- Packaging includes registry. Focused contract tests added, not run; no HAOS or Actions invoked.
- Existing journal, approvals, configuration, local UI, transport and recovery untouched. No release.

## A2 — helper/dashboard authorization split
Registry protocol v2. New internal bridge_prepare_config_action exposes only dashboard_patch and three helper CRUD actions when extended/core read, broad approved config writes, and persistent journal are ready. Full administrative tool remains separately gated and preserves prior compatibility. Plan kind, nonce, journal, execution rechecks, and uncertain recovery unchanged; action-specific gate now checked on execution and reconciliation. Tests staged, not run; existing Supervisor configuration-domain classification still needs review. No deployment.

## A3 — capability inventory and Supervisor configuration policy
The existing read capability response includes a versioned projection of six enum groups derived from actual registered MCP definitions. No provider data or credentials. Supervisor app settings/options mutations (including restore/apply through operation) now require both configuration permission and Full Access; normal integration metadata remains Read/Write, integration lifecycle Full Access. Existing exact per-app scope remains. Tests staged; no HAOS or CI. Legacy direct transport policy remains Worker migration work.

## B1 — hash-bound dashboard patch and inverse
Storage dashboard point edits accept optional expected_sha256 and result_sha256, checked before dispatch. Removal of eligible scalar fields requires both hashes and prior presence, verified absence after save. Inverse restores eligible old values or removes previously absent fields only if entire resulting configuration matches expected original hash. Existing edit envelope and readback retained, no raw config exposed; no journal migration. Full-fidelity nested edits, native validation, persistent dedicated backup/restore and YAML remain open. Tests staged, not run; no deployment.

## B4 — exact structural reorder
Existing storage dashboard views/cards/sections/badges may be reordered by a bounded permutation (2–100 elements), including nested arrays. Entire opaque elements are preserved locally, including custom card fields; no raw custom card content returned. One reorder per plan, no mixed scalar edits. Full preflight hash, stale-state rejection, exact post-save hash and inverse permutation retained; existing scalar edits unchanged. This is reorder only, not arbitrary insertion/deletion or custom-card scripting. Python tests staged, not run; no publication.

## B5 — exact dashboard read fingerprint
Existing dashboard_config dataset includes optional configuration_sha256 from full raw configuration, matching the patch adapter canonical digest. Filtered projection unchanged; no raw secrets returned, no claim of Storage eligibility, older/beyond-bound data without fingerprint remains readable. Test verifies that changing an opaque field changes hash without changing projected output. Python suite staged, not run.

## B6 — bounded card insertion and removal
One card insertion or deletion per plan in an existing cards array (including nested sections/cards), exact source hash required. Strict native tile/entity/sensor and Mushroom entity/template schemas, no arbitrary actions/CSS/JS/URLs, bounded 600 ASCII-serialized characters, 100 cards. Deletion allowed only if entire old card passes exact schema, never exposes or drops opaque unsupported fields. Prior stores eligible card on deletion and array count; full result hash and count/card evidence, inverse through existing Worker rollback. Existing opaque neighbors preserved. No new tool or schema migration. Python tests staged, not executed; native frontend validation still pending.

## B7a — exact card replacement and bounded nested layouts
Hash-bound replace_card at same index, same count, requires complete old and new supported card and stores old object for inverse. Nested vertical-stack/horizontal-stack/grid and entities string-list cards supported through exact recursive schema, max depth 3, 8 children/container, 12 unique entity references, existing 600-character ASCII serialized bound. Reject unknown child/action fields and lossy backup; preserve all opaque siblings. No arbitrary CSS/JS, no claim of native frontend validation. Python tests staged, not run.

## B7b — typed Browser Mod popup content path
Dashboard scalar/structural patch paths accept virtual popup hop after an indexed card. Only existing tap_action.action=fire-dom-event and browser_mod.service=browser_mod.popup with object data.content/type qualify. Allows bounded existing scalar edits and eligible card-array operations inside popup content, retains entire opaque action/CSS/other fields and original hash/approval/rollback. No arbitrary object traversal, service rewrites, CSS/JS editing or alternative Browser Mod syntaxes. Discovery of popup content paths through read projection still pending. Python tests staged, not run.

## B7c — typed popup discovery on dashboard reads
Optional popup_layouts projection with explicit typed_tap_action_popup scope, path plus same filtered content projection, max 16 items, 1500 projection nodes, 3000 visited nodes, explicit truncated indicator. Only supported Browser Mod tap_action syntax, no raw action/CSS/secret data. Old dashboard result and full-config hash retained. Python tests staged, not run; no deployment.

## B8a — bounded complex automation/script flows
Structured adapter accepts finite repeat count 1–20, parallel and sequence blocks, standalone condition actions, time windows/weekdays and trigger-ID conditions. Existing recursive action/service allowlist, depth and size guards remain; aggregate expanded action-node budget 500 (conservative all branches). No unbounded repeat while/until, arbitrary services or templates. Exact full supported object backup/readback/restore reused. Python integration fixtures staged, not run; native HA runtime semantics still need isolated verification.

## B8b — typed device parameters and attributed scenes
Structured scripts/automations support exact single or up to 20 unique same-domain entity targets; typed climate temperature/mode, fan percentage, cover position/open/close/stop, select/input_select option and light brightness/colour-temperature data. Bounds are syntactic transport guards, not device-specific compatibility claims. Scene support includes climate state/temperature, light brightness/kelvin, fan percentage and exact supported state object. Existing scalar on/off scenes preserved. Unknown keys/templates/arbitrary service data rejected. Python regression fixtures staged, not run; native HA validation pending.

## B8c — literal read-only Jinja predicates
Automation trigger and condition (including standalone action condition) support exact literal is_state/has_value or states(... ) | float(literal) comparison with numeric literal; optional finite duration for template triggers. No actual template evaluation by Bridge, no arbitrary attributes, dynamic IDs, masked domains or arbitrary Jinja, same full supported object backup/readback/restore. Python tests staged, native HA semantics pending. No YAML file policy relaxation.

## B8d — exact opaque YAML scalar patch
Existing explicitly authorized YAML file mutation accepts alternative patch {node_path,value} (plain decimal/true/false lexeme only, same YAML type, bounded path/file). Local byte-range replacement and exact inverse round-trip preserve comments, !include/!secret references, Jinja and opaque siblings without exporting the file or resolving tags. Reject anchors/aliases, duplicate selected keys, dangerous/secret path keys, non-plain scalars and type changes. Broker independently derives bytes under pinned scope and result hash; no arbitrary broker replacement relaxation. Plan/backup carries only scalar receipt and hashes; existing full safe replacement unchanged. Native check before/after, hash-guarded automatic rollback, manual restore require exact inverse. Python tests staged; native validation and runtime integration still pending.

## B8e — separate exact configuration read gate and explicit local YAML review
Broad extended/core Read may call existing validated-subset config reader without write permission; does not add preparation/execute tools, excludes supervisor_app_options unless existing configuration-write gate and app scope apply. Narrow selected scope remains denied. Ingress explicitly displays patch file, node path, old/new scalar and hashes. Broker tests exercise pinned scope/result hash/rollback and invalid payloads. Python tests staged, not run; no live changes or release.

## B8f/C1 — scoped YAML references and storage helper expansion
Existing YAML read adds literal include reference inventory, capped 100 distinct references and 2500 visited nodes, resolves relative to containing file without opening targets, hides out-of-scope/unsafe targets and secret names. Existing projection also masks out-of-scope include paths. C1 adds input_text metadata-only with empty initial, text mode, min=0 and no regex or secret value; schedule weekly plain nonoverlapping intervals, max 24, no extra data. Native storage schemas checked in public Home Assistant core dev source; runtime version compatibility pending. Existing typed CRUD and dependency safeguards reused. Added audit_reads.py to Dockerfile COPY (previous omission breaks dependency read/delete preflight). Python tests staged, not run; no live changes or release.

## C2 — exact registry relationships
Separate entity_links, device_links, area_links structured domains preserve original metadata schema/backups. Typed label membership, entity/area aliases, user-controlled visibility, area-floor assignment; canonical set ordering, exact readback and prior, no identity changes. Recheck all referenced label/floor IDs at prepare and dispatch. Native WebSocket field names checked in HA core dev source; runtime HAOS and Python tests pending. No new access grants, no release.

C2 compatibility refinement: entity aliases are ordered native lists; preserve order including the computed-name null sentinel. Canonicalize only label membership and area aliases (native sets). No live mutation or release.

## C3/C4 — native registry lifecycle and integration enable/disable
Registry protocol v3 adds registry_create (Read/Write), registry_delete and integration_enable/disable (Full Access). Name-only creation of area/floor/label with native allocated ID and exact inventory receipt. Delete rechecks native assignment references and full row fingerprint; explicitly irreversible, dynamic references not guaranteed. Integration toggles use native config_entries/disable with protected domain denylist and exact stable state readback; restart-required is uncertain, no automatic restart. No integration removal or flow credential changes. Local approval summary and existing persistent journal reused. Native API shapes checked against HA Core dev; staged Python fixtures not run. No deployment.

## C5a — bounded native Group creation
Adds group_create (Read/Write) to unreleased v3 registry; fixed Group config flow for light/switch/binary_sensor, 2–20 distinct same-domain registered enabled members, exact name/all setting, hide_members hardcoded false. Menu/form schema checked before final submission; member stable identity and group inventory rechecked; no automatic retry or generic flow API. Native entry receipt and exact runtime membership readback; all semantics not independently evaluated. Existing group editing/deletion and Template flows remain pending. Python tests staged, no native live test. Integration entry IDs accept upper-case native slugs. No deployment.

C5a refinement: member identities compressed into one order-bound SHA-256 (no raw IDs), rechecked after creation too; keeps bounded system-journal payload compatible with existing 4096-byte limit. No live validation.
