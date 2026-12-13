"""Local permission editor. Never writes credentials or changes read scope."""
import secrets
import time
from bridge import BridgeError
from bridge_actions import PLANS, write_scope
from setup_wizard import LOCK, request_self, stored_options
from scope_setup import fingerprint, save_with_pause
from mcp_server import validate_settings
from metadata_editor import app_option_scope

NONCES={}
TTL=300
MAX_NONCES=32
FLAGS={"managed":"remote_managed_files_enabled","config":"remote_config_writes_enabled","system":"remote_system_writes_enabled"}
MODES=("read_only","selected","approved")
PRESETS=("read","read_write","full_access")

def effective_preset(options):
    if options.get("remote_read_scope")!="all":return "custom"
    if not options.get("remote_writes_enabled"):return "read"
    if options.get("remote_write_scope")!="approved":return "custom"
    if not all(options.get(FLAGS[k]) is True for k in ("managed","config")):return "custom"
    return "full_access" if options.get(FLAGS["system"]) is True else "read_write"

def eligible(options):
    return options.get("remote_enabled") is True and options.get("remote_extended_read") is True and options.get("remote_read_scope") in ("selected","all")

def form(request=request_self,clock=time.monotonic):
    with LOCK:
        options=stored_options(request)
        if not eligible(options):return None
        mode=options.get("remote_write_scope","selected") if options.get("remote_writes_enabled") is True else "read_only"
        if mode not in MODES:return None
        slugs=app_option_scope(options.get("remote_app_option_slugs",[]))
        now=clock()
        for k in list(NONCES):
            if NONCES[k][0]<=now:del NONCES[k]
        while len(NONCES)>=MAX_NONCES:del NONCES[next(iter(NONCES))]
        nonce=secrets.token_urlsafe(32)
        NONCES[nonce]=(now+TTL,fingerprint(options))
        return {"nonce":nonce,"mode":mode,"preset":effective_preset(options),"read_scope":options["remote_read_scope"],"app_slugs":sorted(slugs),"write_entities":sorted(write_scope(options.get("remote_write_entities",[]))),
                **{k:options.get(v) is True for k,v in FLAGS.items()}}

def save_preset(fields,request=request_self,plans=PLANS,clock=time.monotonic):
    if not isinstance(fields,dict) or set(fields)!={"nonce","consent","preset"} or not all(isinstance(v,str) for v in fields.values()) or fields["consent"]!="yes" or len(fields["nonce"])!=43 or fields["preset"] not in PRESETS:
        raise BridgeError("PERMISSION_INVALID_FORM")
    with LOCK:
        saved=NONCES.pop(fields["nonce"],None)
        if saved is None or saved[0]<=clock():raise BridgeError("PERMISSION_CONFIRMATION_EXPIRED")
        options=stored_options(request)
        if not eligible(options) or saved[1]!=fingerprint(options):raise BridgeError("SETTINGS_CONFLICT")
        preset=fields["preset"]
        # Explicit local consent changes the eligible read/write preset.
        # Existing credentials, exact file/app scopes and selected IDs are retained.
        new={**options,"remote_read_scope":"all","remote_writes_enabled":preset!="read"}
        if preset!="read":
            new.update(remote_write_scope="approved",remote_managed_files_enabled=True,remote_config_writes_enabled=True,remote_system_writes_enabled=preset=="full_access")
        if new==options:raise BridgeError("CONFIG_NO_CHANGE")
        host=new.get("remote_host")
        if not host and new.get("tailscale_managed") is True and new.get("remote_provider")=="tailscale":host="bridge.example.ts.net"
        if not validate_settings({**new,"remote_host":host}).get("enabled"):raise BridgeError("INVALID_WRITE_SCOPE")
        save_with_pause(options,new,request,plans,disabling=preset=="read" and options.get("remote_read_scope")=="all")
        NONCES.clear()
        return True

def save(fields,request=request_self,plans=PLANS,clock=time.monotonic):
    if isinstance(fields,dict) and "preset" in fields:return save_preset(fields,request,plans,clock)
    required={"nonce","consent","mode","app_slugs"}
    if (not isinstance(fields,dict) or not required<=set(fields)<=required|set(FLAGS)|{"write_entities"}
            or not all(isinstance(v,str) for v in fields.values()) or fields["consent"]!="yes"
            or fields["mode"] not in MODES or len(fields["nonce"])!=43 or len(fields["app_slugs"])>1700
            or len(fields.get("write_entities",""))>22000
            or any(fields[k]!="on" for k in FLAGS if k in fields)):
        raise BridgeError("PERMISSION_INVALID_FORM")
    with LOCK:
        saved=NONCES.pop(fields["nonce"],None)
        if saved is None or saved[0]<=clock():raise BridgeError("PERMISSION_CONFIRMATION_EXPIRED")
        options=stored_options(request)
        if not eligible(options) or saved[1]!=fingerprint(options):raise BridgeError("SETTINGS_CONFLICT")
        mode=fields["mode"]
        new={**options,"remote_writes_enabled":mode!="read_only"}
        if mode!="read_only":new["remote_write_scope"]=mode
        if "write_entities" in fields:
            selected=write_scope([line.strip() for line in fields["write_entities"].splitlines() if line.strip()])
            previous=write_scope(options.get("remote_write_entities",[]))
            if mode!="selected" and selected!=previous:raise BridgeError("SELECTED_MODE_REQUIRED")
            if mode=="selected":new["remote_write_entities"]=sorted(selected)
        # Read-only and selected mode preserve advanced settings, but they
        # cannot enable the approved-only capabilities. In approved mode the
        # owner explicitly selects the advanced flags and exact app scope.
        if mode=="approved":
            if options["remote_read_scope"]!="all":raise BridgeError("INVALID_WRITE_SCOPE")
            new.update({v:fields.get(k)=="on" for k,v in FLAGS.items()})
            slugs=sorted(app_option_scope([line.strip() for line in fields["app_slugs"].splitlines() if line.strip()]))
            if slugs and not new["remote_config_writes_enabled"]:raise BridgeError("INVALID_APP_OPTION_SCOPE")
            new["remote_app_option_slugs"]=slugs
        else:
            # Preserve the previous advanced policy on revoke or selected mode.
            # Reject ignored modifications, so the owner is never misled.
            if any((fields.get(k)=="on")!=(options.get(v) is True) for k,v in FLAGS.items()):raise BridgeError("APPROVED_MODE_REQUIRED")
            if app_option_scope([line.strip() for line in fields["app_slugs"].splitlines() if line.strip()])!=app_option_scope(options.get("remote_app_option_slugs",[])):raise BridgeError("APPROVED_MODE_REQUIRED")
        if new==options:raise BridgeError("CONFIG_NO_CHANGE")
        # For a managed node, the actual DNS host is validated at startup.
        # This placeholder validates only the option shape, not connectivity.
        host=new.get("remote_host")
        if not host and new.get("tailscale_managed") is True and new.get("remote_provider")=="tailscale":host="bridge.example.ts.net"
        if not validate_settings({**new,"remote_host":host}).get("enabled"):raise BridgeError("INVALID_WRITE_SCOPE")
        save_with_pause(options,new,request,plans,disabling=mode=="read_only")
        NONCES.clear()
        return True
