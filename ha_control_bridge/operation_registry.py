"""Versioned operation metadata; never an authorization grant or raw transport.
Only explicitly implemented adapters can execute. Scope and approval remain in Plans.
"""
from types import MappingProxyType
from bridge import BridgeError

REGISTRY_VERSION = 6
COVERAGE_STATUSES = ("unsupported", "discoverable", "implemented", "tested", "live_verified")
_ROWS = (
    ("backup_full", "full_access", "high", "supervisor", ()),
    ("restart_core", "full_access", "critical", "core_rest", ()),
    ("app_start", "full_access", "high", "supervisor", ("target",)),
    ("app_stop", "full_access", "high", "supervisor", ("target",)),
    ("app_restart", "full_access", "high", "supervisor", ("target",)),
    ("reload_integration", "full_access", "high", "core_ws", ("target",)),
    ("restore_full", "full_access", "critical", "supervisor", ("target", "recovery_backup",)),
    ("install_update", "full_access", "high", "core_ws", ("target", "version", "backup",)),
    ("marketplace_install", "full_access", "high", "marketplace", ("target", "version",)),
    ("marketplace_uninstall", "full_access", "high", "marketplace", ("target", "version",)),
    ("install_latest_update", "full_access", "high", "core_ws", ("target", "version", "backup",)),
    ("app_install", "full_access", "high", "supervisor", ("target", "version",)),
    ("app_uninstall", "full_access", "high", "supervisor", ("target", "version",)),
    ("dashboard_patch", "read_write", "moderate", "core_ws", ("target", "configuration",)),
    ("helper_create", "read_write", "moderate", "core_ws", ("target", "configuration",)),
    ("helper_update", "read_write", "moderate", "core_ws", ("target", "configuration",)),
    ("helper_delete", "read_write", "high", "core_ws", ("target",)),
    ("registry_create", "read_write", "moderate", "core_ws", ("target","configuration")),
    ("registry_delete", "full_access", "high", "core_ws", ("target",)),
    ("integration_enable", "full_access", "high", "core_ws", ("target",)),
    ("integration_disable", "full_access", "high", "core_ws", ("target",)),
    ("group_create", "read_write", "moderate", "core_rest", ("target","configuration")),
    ("template_create", "read_write", "moderate", "core_rest", ("target","configuration")),
    ("backup_partial", "full_access", "high", "supervisor", ("target","configuration")),
    ("skip_update", "full_access", "moderate", "core_rest", ("target","version")),
    ("clear_skipped_update", "full_access", "moderate", "core_rest", ("target","version")),
    ("native_config_patch", "read_write", "moderate", "core_rest", ("target","configuration")),
    ("ssh_maintenance", "full_access", "critical", "ssh_local", ("target",)),
)
OPERATIONS = MappingProxyType({
    name: MappingProxyType({
        "action": name, "required_access": access, "current_gate": access,
        "risk": risk, "provider": provider, "fields": fields,
        "schema_version": 1, "coverage": "implemented", "approval": "exact_local",
    }) for name, access, risk, provider, fields in _ROWS
})
ACTIONS = tuple(OPERATIONS)
CONFIG_ACTIONS = tuple(name for name in ACTIONS if OPERATIONS[name]["required_access"] == "read_write")

def operation(action):
    if not isinstance(action, str) or action not in OPERATIONS:
        raise BridgeError("INVALID_ARGUMENTS")
    return OPERATIONS[action]

def validate_operation(args, adapter):
    """Reuse the authoritative typed adapter; reject unknown operations/fields.
    The adapter is server-owned, never supplied by a caller.
    """
    if not isinstance(args, dict):
        raise BridgeError("INVALID_ARGUMENTS")
    spec = operation(args.get("action"))
    result = adapter(args)
    if (not isinstance(result, dict) or result.get("action") != spec["action"]
            or set(result) != {"action", *spec["fields"]}
            or any((type(result[k]) is not bool if k == "backup"
                    else not isinstance(result[k], str)) for k in spec["fields"])):
        raise BridgeError("INVALID_ARGUMENTS")
    return result

def capability_snapshot(available_actions):
    """An advertisement is not evidence of live success or owner consent."""
    allowed = set(available_actions)
    return {
        "schema_version": REGISTRY_VERSION,
        "available_actions": [name for name in ACTIONS if name in allowed],
    }
