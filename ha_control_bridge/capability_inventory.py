"""Bounded read-only capability projection from the actual registered MCP schemas.
No provider credentials, URLs, argument values, or arbitrary dispatch.
"""
from types import MappingProxyType
from bridge import BridgeError

INVENTORY_VERSION = 2
GROUPS = MappingProxyType({
    "core_datasets": ("bridge_read_core", "dataset"),
    "admin_datasets": ("bridge_read_admin", "dataset"),
    "services": ("bridge_prepare_change", "service"),
    "configuration_domains": ("bridge_prepare_config_change", "domain"),
    "readable_configuration_domains": ("bridge_read_editable_config", "domain"),
    "configuration_operations": ("bridge_prepare_config_change", "operation"),
    "managed_file_actions": ("bridge_prepare_file_change", "action"),
})

def capability_inventory(tools):
    by_name = {tool["name"]: tool for tool in tools}
    if len(by_name) != len(tools):
        raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    groups = {}
    for group, (tool, field) in GROUPS.items():
        values = by_name[tool]["inputSchema"]["properties"][field]["enum"] if tool in by_name else []
        if (not isinstance(values, list) or len(values) > 256 or
            any(not isinstance(value, str) or not 1 <= len(value) <= 120 for value in values)
            or len(set(values)) != len(values)):
            raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        groups[group] = list(values)
    return {"schema_version": INVENTORY_VERSION, "groups": groups}
