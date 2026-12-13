"""Admin Ingress only: edit the filtered remote read policy, not credentials.
Any change suspends new remote requests until a Bridge-only restart.
No permission elevation, implicit write-scope changes or lost pending approvals.
"""
import secrets
import threading
import time
from bridge import BridgeError, ALL_ENTITY
from setup_wizard import LOCK, request_self, stored_options
from scope_setup import fingerprint, save_with_pause
from mcp_server import validate_settings, MAX_ENTITIES
from extended_read import yaml_scope
from yaml_editor import file_scope
from bridge_actions import PLANS

NONCES={}
TTL=300
MAX_NONCES=32
PAUSED=threading.Event()

def form(request=request_self,clock=time.monotonic):
    with LOCK:
        options=stored_options(request)
        if options.get("remote_enabled") is not True or options.get("remote_extended_read") is not True:return None
        scope=options.get("remote_read_scope","selected")
        if scope not in ("selected","all"):raise BridgeError("INVALID_READ_SCOPE")
        now=clock()
        for k in list(NONCES):
            if NONCES[k][0]<=now:del NONCES[k]
        while len(NONCES)>=MAX_NONCES:del NONCES[next(iter(NONCES))]
        nonce=secrets.token_urlsafe(32)
        NONCES[nonce]=(now+TTL,fingerprint(options))
        return {"nonce":nonce,"scope":scope,"entities":list(options.get("remote_entities",[])),
                "yaml":list(yaml_scope(options.get("remote_yaml_files",[]))),"raw_yaml":sorted(file_scope(options.get("remote_yaml_raw_read_files",[]))),"paused":PAUSED.is_set()}

def lines(value):
    return [line.strip() for line in value.splitlines() if line.strip()]

def save(fields,request=request_self,plans=PLANS,clock=time.monotonic):
    required={"nonce","consent","scope","entities","yaml"}
    if (not isinstance(fields,dict) or not required<=set(fields)<=required|{"raw_yaml"}
        or any(not isinstance(v,str) for v in fields.values()) or fields["consent"]!="yes"
        or len(fields["nonce"])!=43 or fields["scope"] not in ("selected","all")
        or len(fields["entities"])>22000 or len(fields["yaml"])>52000 or len(fields.get("raw_yaml",""))>16000):
        raise BridgeError("READ_SCOPE_INVALID_FORM")
    with LOCK:
        grant=NONCES.pop(fields["nonce"],None)
        if grant is None or grant[0]<=clock():raise BridgeError("READ_SCOPE_CONFIRMATION_EXPIRED")
        options=stored_options(request)
        if fingerprint(options)!=grant[1]:raise BridgeError("SETTINGS_CONFLICT")
        if options.get("remote_enabled") is not True or options.get("remote_extended_read") is not True:raise BridgeError("INVALID_READ_SCOPE")
        entities=lines(fields["entities"])
        if len(entities)>MAX_ENTITIES or len(set(entities))!=len(entities) or any(not ALL_ENTITY.fullmatch(e) for e in entities):
            raise BridgeError("INVALID_READ_SCOPE")
        files=list(yaml_scope(lines(fields["yaml"])))
        # Retain exact write policy, even when narrowing reads. If incompatible,
        # reject and require the owner to resolve write permissions first.
        new={**options,"remote_read_scope":fields["scope"],"remote_entities":entities,"remote_yaml_files":files}
        if "raw_yaml" in fields:new["remote_yaml_raw_read_files"]=sorted(file_scope(lines(fields["raw_yaml"])))
        if new==options:raise BridgeError("CONFIG_NO_CHANGE")
        host=new.get("remote_host")
        if not host and new.get("tailscale_managed") is True and new.get("remote_provider")=="tailscale":host="bridge.example.ts.net"
        if not validate_settings({**new,"remote_host":host}).get("enabled"):raise BridgeError("READ_SCOPE_CONFLICT")
        with plans.lock:
            if PAUSED.is_set() or plans.scope_change_pending:raise BridgeError("SCOPE_RESTART_REQUIRED")
            if any(plans._row(id)["stage"] in {"pending","approved","running","uncertain"} for id in plans.rows):raise BridgeError("PLAN_BLOCKED")
            # Pause before storage mutation; on ambiguous save remain paused.
            # Requests admitted before this point may complete.
            PAUSED.set()
            save_with_pause(options,new,request,plans)
        NONCES.clear()
        return True
