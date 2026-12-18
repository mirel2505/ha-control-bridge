FROM tailscale/tailscale:v1.106.5 AS tailscale
FROM python:3.13-alpine
WORKDIR /app
COPY --from=tailscale /usr/local/bin/tailscale /usr/local/bin/tailscaled /usr/local/bin/
RUN test "$(tailscale version | head -n 1)" = "1.106.5"
RUN apk add --no-cache openssh-keygen openssh-client-default
RUN pip install --no-cache-dir PyYAML==6.0.4 websockets==15.0.1
COPY bridge.py mcp_server.py main.py tailscale_provider.py extended_read.py bridge_actions.py yaml_editor.py yaml_broker.py setup_wizard.py pairing.py scope_setup.py permission_setup.py managed_files.py source_documents.py core_reads.py admin_reads.py audit_reads.py maintenance_reads.py maintenance_panel.py supervisor_log_reads.py config_editor.py metadata_editor.py helper_operations.py lifecycle_operations.py group_operations.py template_operations.py numeric_helpers.py backup_operations.py dashboard_patch.py visual_data.py system_operations.py operation_registry.py capability_inventory.py system_journal.py panel_state.py read_scope_setup.py ssh_identity.py ssh_transport.py index.html /app/
RUN addgroup -S bridge && adduser -S -G bridge bridge
EXPOSE 8099 8100
# main.py drops root before any network listener or transport subprocess starts.
CMD ["python", "-B", "/app/main.py"]
