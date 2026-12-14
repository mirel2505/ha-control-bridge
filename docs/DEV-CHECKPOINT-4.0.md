# HA Control 4.0 — Bridge checkpoint A1
Candidate branch development/4.0, parent f972079192311241cf5d4642a4504e93a1906cdd. Bridge runtime version intentionally unchanged pending coordinated version assignment.
- Versioned 17-operation registry, required target access separated from existing gate, provider/risk/typed fields, authoritative adapter parsing preserved. All 17 still use current Full Access gate; helper/dashboard gate split is A2, not claimed fixed.
- Optional operation_registry metadata in existing capability read reports only locally advertised known action IDs; no new write routes or permission grants. Unknown operations rejected before adapter.
- Packaging includes registry. Focused contract tests added, not run; no HAOS or Actions invoked.
- Existing journal, approvals, configuration, local UI, transport and recovery untouched. No release.
