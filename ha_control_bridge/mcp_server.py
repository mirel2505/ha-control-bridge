"""Experimental read-only MCP 2025-03-26 endpoint, separate from Ingress."""
import hmac
import json
import re
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit
from bridge import BridgeError, ENTITY, ALL_ENTITY, Server, VERSION, connection, entity_state
from extended_read import inventory_page, entity_details, yaml_list, yaml_read, yaml_scope
from bridge_actions import PLANS, RULES, write_scope
from yaml_editor import file_scope, read_exact
import managed_files
import config_editor
from metadata_editor import app_option_scope
import system_operations
from operation_registry import CONFIG_ACTIONS, capability_snapshot
from capability_inventory import capability_inventory
from core_reads import core_read, DATASETS
from admin_reads import admin_read, DATASETS as ADMIN_DATASETS

PROTOCOL = "2025-03-26"
PORT = 8100
MAX_BODY = 32768
MAX_BATCH = 8
MAX_ENTITIES = 100
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43,128}\Z")
HOST_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::[0-9]{1,5})?\Z")
PROVIDERS = {"tailscale", "custom_https", "cloudflare"}
NO_ARGS = {"type": "object", "properties": {}, "additionalProperties": False}


def load_settings(path="/data/options.json"):
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError()
        return validate_settings(raw)
    except (OSError, ValueError, TypeError):
        return {"enabled": False, "reason": "INVALID_OR_UNREADABLE_OPTIONS"}


def validate_settings(raw):
    if raw.get("remote_enabled") is not True:
        return {"enabled": False, "reason": "LOCAL_ONLY"}
    provider = raw.get("remote_provider")
    token = raw.get("remote_token")
    host = raw.get("remote_host")
    entities = raw.get("remote_entities")
    extended = raw.get("remote_extended_read", False) is True
    scope = raw.get("remote_read_scope","selected")
    if scope not in {"selected","all"} or (scope=="all" and not extended):
        return {"enabled": False, "reason": "INVALID_READ_SCOPE"}
    try:
        files = yaml_scope(raw.get("remote_yaml_files",[])) if extended else ()
        write_entities = write_scope(raw.get("remote_write_entities",[]))
        yaml_write_files = file_scope(raw.get("remote_yaml_write_files",[]))
        yaml_raw_read_files = file_scope(raw.get("remote_yaml_raw_read_files",[]))
        if yaml_raw_read_files and (not extended or (files!=("*",) and not yaml_raw_read_files.issubset(files))):
            raise BridgeError("INVALID_YAML_SCOPE")
    except BridgeError:
        return {"enabled": False, "reason": "INVALID_YAML_SCOPE"}
    try:app_options=app_option_scope(raw.get("remote_app_option_slugs",[]))
    except BridgeError:return {"enabled":False,"reason":"INVALID_APP_OPTION_SCOPE"}
    writes = raw.get("remote_writes_enabled",False) is True
    write_mode = raw.get("remote_write_scope","selected")
    if write_mode not in {"selected","approved"} or (write_mode=="approved" and scope!="all"):
        return {"enabled":False,"reason":"INVALID_WRITE_SCOPE"}
    if writes and (not extended or not (write_entities or yaml_write_files or write_mode=="approved") or not isinstance(entities,list) or (scope=="selected" and not write_entities.issubset(e for e in entities if isinstance(e,str))) or (files!=("*",) and not yaml_write_files.issubset(files))):
        return {"enabled":False,"reason":"INVALID_WRITE_SCOPE"}
    pattern = ALL_ENTITY if extended else ENTITY
    if (provider not in PROVIDERS or not isinstance(token, str)
            or not TOKEN_PATTERN.fullmatch(token)
            or not isinstance(host, str) or not HOST_PATTERN.fullmatch(host)
            or not isinstance(entities, list) or len(entities)>MAX_ENTITIES or (scope=="selected" and not entities)
            or any(not isinstance(e, str) or not pattern.fullmatch(e) for e in entities)):
        return {"enabled": False, "reason": "REMOTE_CONFIGURATION_INVALID"}
    if provider == "tailscale" and not host.split(":")[0].endswith(".ts.net"):
        return {"enabled": False, "reason": "TAILSCALE_HOST_REQUIRED"}
    return {"enabled": True, "provider": provider, "token": token,
            "host": host, "entities": frozenset(e for e in entities if ENTITY.fullmatch(e)),
            "extended_entities": frozenset(entities), "extended_read": extended, "core_reads":extended,
            "read_scope": scope, "yaml_files": files,"writes_enabled":writes,"write_scope":write_mode,"managed_files":raw.get("remote_managed_files_enabled") is True,"source_file_lifecycle":raw.get("remote_source_file_lifecycle_enabled") is True,"config_writes":raw.get("remote_config_writes_enabled") is True,"system_writes":raw.get("remote_system_writes_enabled") is True,"app_option_slugs":app_options,"write_entities":write_entities,"yaml_write_files":yaml_write_files,"yaml_raw_read_files":yaml_raw_read_files}


def authorized(settings, authorization, host, origin):
    if not settings.get("enabled") or host != settings["host"]:
        return False
    # No browser clients, CORS or forwarded identity. Only a configured Host
    # and a non-browser request carrying the installation-specific token.
    if origin is not None:
        return False
    return isinstance(authorization, str) and hmac.compare_digest(
        authorization.encode("utf-8"), ("Bearer " + settings["token"]).encode("ascii"))


def definitions(settings=None):
    base = [
        {"name": "bridge_status", "description": "Read Bridge and Home Assistant connectivity status",
         "inputSchema": NO_ARGS, "annotations": {"readOnlyHint": True}},
        {"name": "bridge_list_entities", "description": "List explicitly allowed entity IDs",
         "inputSchema": NO_ARGS, "annotations": {"readOnlyHint": True}},
        {"name": "bridge_get_state", "description": "Read an explicitly allowed sensor or climate entity",
         "inputSchema": {"type": "object", "properties": {"entity_id": {"type": "string"}},
                         "required": ["entity_id"], "additionalProperties": False},
         "annotations": {"readOnlyHint": True}}
    ]
    if not (settings or {}).get("extended_read"):
        return base
    def tool(name,description,props,required=()):
        return {"name":name,"description":description,"inputSchema":{"type":"object","properties":props,"required":list(required),"additionalProperties":False},"annotations":{"readOnlyHint":True,"destructiveHint":False}}
    paging={"offset":{"type":"integer","minimum":0},"limit":{"type":"integer","minimum":1,"maximum":100}}
    base += [
        tool("bridge_read_capabilities","Read the locally enabled scope and supported filtered reads",{}),
        tool("bridge_inventory_page","Page authorized entity identifiers",{**paging,"domain":{"type":"string"},"catalog_sha256":{"type":"string","pattern":"^[a-f0-9]{64}$"}}),
        tool("bridge_read_entity","Read an authorized entity, including integration-specific diagnostic attributes in Full Read; sensitive values filtered",{"entity_id":{"type":"string"}},("entity_id",)),
        tool("bridge_yaml_list","List authorized non-secret YAML files",paging),
        tool("bridge_yaml_read","Read filtered YAML structure, not raw content",{"path":{"type":"string"}},("path",)),
    ]
    if (settings or {}).get("core_reads"):
        base += [tool("bridge_read_core","Read fixed Core REST and Recorder datasets, with local scope and filtered output",
            {**paging,"dataset":{"type":"string","enum":list(DATASETS)},"entity_id":{"type":"string"},"start_time":{"type":"string"},"end_time":{"type":"string"},"statistic_ids":{"type":"array","items":{"type":"string"}},"period":{"type":"string","enum":["5minute","hour","day","week","month","year"]}},("dataset",))]
    if (settings or {}).get("core_reads") and (settings or {}).get("read_scope")=="all":
        base += [tool("bridge_read_admin","Read filtered registry, dashboard, Supervisor and backup metadata",
            {**paging,"dataset":{"type":"string","enum":list(ADMIN_DATASETS)},"dashboard":{"type":"string"},"helper_type":{"type":"string"},"entity_id":{"type":"string"},"config_id":{"type":"string"},"registry_id":{"type":"string"},"domains":{"type":"array","items":{"type":"string"},"maxItems":30},"status":{"type":"string"},"severity":{"type":"string"},"include_ignored":{"type":"boolean"},"query":{"type":"string"},"catalog_sha256":{"type":"string","pattern":"^[a-f0-9]{64}$"},"include_catalog_sha256":{"type":"boolean"},"unit_class":{"type":"string"},"statistic_type":{"type":"string"},"domain":{"type":"string"},"trace_id":{"type":"string"},"level":{"type":"string"},"logger":{"type":"string"},"include_traceback":{"type":"boolean"},"path":{"type":"string"},"category":{"type":"string"},"search_type":{"type":"string"},"include_disabled":{"type":"boolean"},"name":{"type":"string"},"area":{"type":"string"},"source":{"type":"array","items":{"type":"string"},"maxItems":1},"start_time":{"type":"string"},"end_time":{"type":"string"}},("dataset",))]
    if config_editor.read_enabled(settings or {}) and not config_editor.enabled(settings or {}):
        config_read_target={"domain":{"type":"string","enum":list(config_editor.read_domains(settings))},"config_id":{"type":"string"}}
        base += [tool("bridge_read_editable_config","Read only the exact validated editable configuration subset; does not authorize writes",config_read_target,("domain","config_id"))]
    if (settings or {}).get("writes_enabled"):
        plan_id={"id":{"type":"string","pattern":"^[a-f0-9]{32}$"}}
        def write_tool(name,description,props,required,destructive=False):
            v=tool(name,description,props,required)
            v["annotations"]={"readOnlyHint":False,"destructiveHint":destructive}
            return v
        base += [write_tool("bridge_prepare_change","Prepare an explicitly allowed operation for local owner approval",{"entity_id":{"type":"string"},"service":{"type":"string","enum":list(RULES)},"value":{"anyOf":[{"type":"number"},{"type":"string"},{"type":"boolean"}]}},("entity_id","service")),
                 tool("bridge_change_status","Read exact Bridge plan status",plan_id,("id",)),
                 write_tool("bridge_execute_change","Execute a locally approved exact plan once",plan_id,("id",),True)]
        if (settings.get("yaml_write_files") or managed_files.enabled(settings)) and not settings.get("yaml_raw_read_files"):
            base += [tool("bridge_yaml_read_exact","Read exact explicitly authorized or managed safe YAML file",{"path":{"type":"string"}},("path",))]
        if settings.get("yaml_write_files"):
            scalar_patch={"type":"object","properties":{"node_path":{"type":"array","items":{"anyOf":[{"type":"string"},{"type":"integer"}]},"minItems":1,"maxItems":12},"value":{"type":"string","maxLength":512}},"required":["node_path","value"],"additionalProperties":False}
            structural_patch={**scalar_patch,"properties":{**scalar_patch["properties"],"entry_index":{"type":"integer","minimum":0,"maximum":99}},"required":[*scalar_patch["required"],"entry_index"]}
            compound_patch={"type":"object","properties":{"edits":{"type":"array","minItems":2,"maxItems":6,"items":scalar_patch}},"required":["edits"],"additionalProperties":False}
            base += [
                     write_tool("bridge_prepare_yaml_change","Prepare exact YAML replacement or 1–6 distinct existing numeric/boolean, quoted time/mode or literal flow/block entity lists (uniform quote style), weekday lists in existing time conditions / Blueprint entity input, section defaults or source metadata / compact inline helper-package map edits, or one literal visual/time mapping entry insertion/removal (entry_index zero-based, value empty means absent; standalone LF line) in one file with hash and local approval",{"path":{"type":"string"},"sha256":{"type":"string"},"content":{"type":"string"},"patch":{"anyOf":[scalar_patch,structural_patch,compound_patch]}},("path","sha256")),
                     write_tool("bridge_prepare_yaml_restore","Prepare restoration of an exact path-bound YAML backup",{"backup_id":{"type":"string"}},("backup_id",))]
        if config_editor.enabled(settings):
            config_target={"domain":{"type":"string","enum":list(config_editor.DOMAINS)},"config_id":{"type":"string"}}
            base += [tool("bridge_read_editable_config","Read only the exact validated editable configuration subset",config_target,("domain","config_id")),
                     write_tool("bridge_prepare_config_change","Prepare an exact reversible configuration change",{**config_target,"operation":{"type":"string","enum":["create","update","delete"]},"configuration":{"type":"string"}},("domain","config_id","operation")),
                     write_tool("bridge_prepare_config_restore","Prepare restoration of a verified configuration backup",{"backup_id":{"type":"string"}},("backup_id",))]
        if PLANS.configuration_action_enabled(settings):
            base += [write_tool("bridge_prepare_config_action","Prepare an exact helper or dashboard configuration operation for local owner approval",{"action":{"type":"string","enum":list(CONFIG_ACTIONS)},"target":{"type":"string"},"configuration":{"type":"string","maxLength":1500}},("action","target"),True)]
        if PLANS.system_enabled(settings):
            base += [write_tool("bridge_prepare_system_action","Prepare an exact system operation for local owner approval; interruptions require manual reconciliation",{"action":{"type":"string","enum":list(system_operations.ACTIONS)},"target":{"type":"string"},"recovery_backup":{"type":"string"},"version":{"type":"string"},"backup":{"type":"boolean"},"configuration":{"type":"string","maxLength":1500}},("action",),True)]
        if managed_files.enabled(settings):
            base += [write_tool("bridge_prepare_file_change","Prepare a managed YAML file or empty directory change, or explicitly opted-in Blueprint/Packages source file lifecycle, for exact local approval",{"action":{"type":"string","enum":list(managed_files.ACTIONS)},"path":{"type":"string"},"destination":{"type":"string"},"sha256":{"type":"string"},"content":{"type":"string"}},("action","path")),
                     write_tool("bridge_prepare_file_restore","Prepare restoration of a verified managed file backup",{"backup_id":{"type":"string"}},("backup_id",))]
    if settings.get("yaml_raw_read_files"):
        base += [tool("bridge_yaml_read_exact","Read exact explicitly authorized safe YAML file",{"path":{"type":"string"}},("path",))]
    return base


def rpc_error(identifier, code, message):
    return {"jsonrpc": "2.0", "id": identifier, "error": {"code": code, "message": message}}


def tool_result(value, error=False):
    return {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False, allow_nan=False)}],
            "isError": error}


def dispatch(message, settings, state_reader=entity_state, status_reader=connection):
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return rpc_error(None, -32600, "Invalid request")
    identifier = message.get("id")
    method = message.get("method")
    if (not isinstance(method, str) or
            ("id" in message and (not isinstance(identifier, (str, int)) or isinstance(identifier, bool)))):
        return rpc_error(None, -32600, "Invalid request")
    if "id" not in message:
        return None
    params = message.get("params", {})
    if not isinstance(params, dict):
        return rpc_error(identifier, -32602, "Invalid params")
    if method == "initialize":
        result = {"protocolVersion": PROTOCOL, "capabilities": {"tools": {}},
                  "serverInfo": {"name": "ha-control-bridge", "version": VERSION}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": definitions(settings)}
    elif method == "tools/call":
        name, args = params.get("name"), params.get("arguments", {})
        if not isinstance(args, dict):
            return rpc_error(identifier, -32602, "Invalid arguments")
        try:
            if name == "bridge_status" and not args:
                status = status_reader()
                value = {"bridge_version": VERSION, "connected": status["connected"],
                         "mode": settings["provider"], "writes_enabled": bool(settings.get("writes_enabled"))}
                from panel_state import shared
                diagnostics=shared(settings)
                if diagnostics is not None:value["local_diagnostics"]=diagnostics
                result=tool_result(value)
            elif name == "bridge_list_entities" and not args:
                result = tool_result({"entities": sorted(settings["entities"])})
            elif name == "bridge_get_state" and set(args) == {"entity_id"}:
                entity = args["entity_id"]
                if not isinstance(entity, str) or entity not in settings["entities"]:
                    raise BridgeError("ENTITY_NOT_ALLOWED")
                result = tool_result(state_reader(entity))
            elif settings.get("extended_read") and name=="bridge_read_capabilities" and not args:
                writes=bool(settings.get("writes_enabled"))
                broad=settings["read_scope"]=="all"
                managed=managed_files.enabled(settings)
                config=config_editor.enabled(settings)
                system=PLANS.system_enabled(settings)
                if not broad:level="custom"
                elif not writes:level="read"
                elif not (managed and config):level="custom"
                else:level="full_access" if settings.get("system_writes") is True else "read_write"
                tools=definitions(settings)
                result=tool_result({"read_scope":settings["read_scope"],"yaml_read":bool(settings["yaml_files"]),"yaml_raw":False,"yaml_exact_read":any(tool["name"]=="bridge_yaml_read_exact" for tool in tools),"diagnostic_attributes":broad,"writes_enabled":writes,"page_size_max":100,"local_access_level":level,"managed_ready":managed,"source_files_opt_in":system and managed_files.source_files_opt_in(settings),"config_ready":config,"system_ready":system,"exact_update_ready":system,"operation_registry":capability_snapshot(system_operations.ACTIONS if system else CONFIG_ACTIONS if PLANS.configuration_action_enabled(settings) else ()),"capability_inventory":capability_inventory(tools)})
            elif settings.get("core_reads") and settings.get("read_scope")=="all" and name=="bridge_read_admin":
                result=tool_result(admin_read(settings,args))
            elif settings.get("core_reads") and name=="bridge_read_core":
                result=tool_result(core_read(settings,args))
            elif settings.get("extended_read") and name in {"bridge_inventory_page","bridge_read_entity","bridge_yaml_list","bridge_yaml_read"}:
                fn={"bridge_inventory_page":inventory_page,"bridge_read_entity":entity_details,"bridge_yaml_list":yaml_list,"bridge_yaml_read":yaml_read}[name]
                result=tool_result(fn(settings,args))
            elif (settings.get("yaml_raw_read_files") or settings.get("writes_enabled")) and name=="bridge_yaml_read_exact" and set(args)=={"path"} and isinstance(args["path"],str):
                result=tool_result(managed_files.read_exact(settings,args) if managed_files.enabled(settings) and (args["path"].startswith(managed_files.PREFIX) or managed_files.source_read_eligible(settings,args["path"])) else read_exact(settings,args["path"]))
            elif settings.get("writes_enabled") and settings.get("yaml_write_files") and name in {"bridge_prepare_yaml_change","bridge_prepare_yaml_restore"}:
                result=tool_result(PLANS.prepare_yaml(settings,args,name=="bridge_prepare_yaml_restore"))
            elif config_editor.read_enabled(settings) and name=="bridge_read_editable_config":
                result=tool_result(config_editor.read_config(settings,args))
            elif config_editor.enabled(settings) and name in {"bridge_prepare_config_change","bridge_prepare_config_restore"}:
                result=tool_result(PLANS.prepare_config(settings,args,name=="bridge_prepare_config_restore"))
            elif PLANS.configuration_action_enabled(settings) and name=="bridge_prepare_config_action":
                result=tool_result(PLANS.prepare_system(settings,args,configuration=True))
            elif PLANS.system_enabled(settings) and name=="bridge_prepare_system_action":
                result=tool_result(PLANS.prepare_system(settings,args))
            elif managed_files.enabled(settings) and name in {"bridge_prepare_file_change","bridge_prepare_file_restore"}:
                result=tool_result(PLANS.prepare_managed(settings,args,name=="bridge_prepare_file_restore"))
            elif settings.get("writes_enabled") and name=="bridge_prepare_change":
                result=tool_result(PLANS.prepare(settings,args))
            elif settings.get("writes_enabled") and name in {"bridge_change_status","bridge_execute_change"} and set(args)=={"id"}:
                result=tool_result(PLANS.status(args["id"],settings) if name=="bridge_change_status" else PLANS.execute(settings,args["id"]))
            else:
                return rpc_error(identifier, -32602, "Unknown tool or invalid arguments")
        except BridgeError as e:
            result = tool_result({"error": str(e)}, True)
    else:
        return rpc_error(identifier, -32601, "Method not found")
    return {"jsonrpc": "2.0", "id": identifier, "result": result}


def handle_message(message, settings):
    if isinstance(message, list):
        if not 1 <= len(message) <= MAX_BATCH:
            return rpc_error(None, -32600, "Invalid batch")
        results = [dispatch(item, settings) for item in message]
        results = [item for item in results if item is not None]
        return results or None
    return dispatch(message, settings)


class RemoteHandler(BaseHTTPRequestHandler):
    server_version = "HAControlBridge"
    sys_version = ""

    def log_message(self, *args):
        pass

    def reply(self, status, value=None, extra=None):
        payload = b"" if value is None else json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        if payload:
            self.send_header("Content-Type", "application/json")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.close_connection = True
        if payload:
            self.wfile.write(payload)

    def guard(self):
        if self.path != "/mcp":
            self.reply(404)
            return False
        for name in ("Authorization", "Host", "Origin", "Content-Length"):
            if len(self.headers.get_all(name, [])) > 1:
                self.reply(400)
                return False
        if not authorized(self.server.settings, self.headers.get("Authorization"),
                          self.headers.get("Host"), self.headers.get("Origin")):
            self.reply(403)
            return False
        return True

    def do_POST(self):
        if not self.guard():
            return
        if self.headers.get("Transfer-Encoding") or self.headers.get_content_type() != "application/json":
            return self.reply(415)
        version = self.headers.get("MCP-Protocol-Version")
        if version is not None and version != PROTOCOL:
            return self.reply(400)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY:
                return self.reply(413)
            raw = self.rfile.read(size)
            if len(raw) != size:
                return self.reply(400)
            def reject_constant(_):
                raise ValueError()
            message = json.loads(raw.decode("utf-8"), parse_constant=reject_constant)
        except (ValueError, UnicodeError, TimeoutError, RecursionError):
            return self.reply(400, rpc_error(None, -32700, "Parse error"))
        try:
            from read_scope_setup import PAUSED
            if PAUSED.is_set():return self.reply(503, rpc_error(None,-32603,"Read policy restart required"))
            result = handle_message(message, self.server.settings)
            return self.reply(202 if result is None else 200, result)
        except (ValueError, TypeError, KeyError, RecursionError):
            return self.reply(500, rpc_error(None, -32603, "Internal error"))

    def reject(self):
        if self.guard():
            self.reply(405, extra={"Allow": "POST, GET"})

    do_GET = do_DELETE = do_PUT = do_PATCH = do_OPTIONS = do_HEAD = reject


class RemoteServer(Server):
    def __init__(self, address, settings):
        self.settings = settings
        self.slots = threading.BoundedSemaphore(8)
        super().__init__(address, RemoteHandler)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()
