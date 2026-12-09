"""Local-only exact YAML scope settings. No remote tool may change authorization."""
import hashlib
import json
import secrets
import time
from pathlib import Path
from bridge import BridgeError
from bridge_actions import PLANS
from setup_wizard import LOCK, request_self, stored_options
from extended_read import yaml_scope, open_yaml
from yaml_editor import file_scope, validate_document, ROOT

NONCES={}
TTL=300
MAX_NONCES=32

def fingerprint(options):
    return hashlib.sha256(json.dumps(options,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def eligible(options):
    if not isinstance(options,dict) or not all(options.get(k) is True for k in ("remote_enabled","remote_extended_read","remote_writes_enabled")):
        return False
    return options.get("remote_read_scope") in ("selected","all")

def scope_form(request=request_self,clock=time.monotonic):
    with LOCK:
        options=stored_options(request)
        if not eligible(options):return None
        current=file_scope(options.get("remote_yaml_write_files",[]))
        now=clock()
        for k in list(NONCES):
            if NONCES[k][0]<=now:del NONCES[k]
        while len(NONCES)>=MAX_NONCES:del NONCES[next(iter(NONCES))]
        nonce=secrets.token_urlsafe(32)
        NONCES[nonce]=(now+TTL,fingerprint(options))
        return {"paths":sorted(current),"nonce":nonce}

def save_scope(fields,request=request_self,plans=PLANS,root=ROOT,clock=time.monotonic):
    if not isinstance(fields,dict) or set(fields)!={"nonce","paths","consent"} or fields.get("consent")!="yes" or not all(isinstance(v,str) for v in fields.values()) or len(fields["nonce"])!=43 or len(fields["paths"])>16000:
        raise BridgeError("YAML_SCOPE_INVALID_FORM")
    with LOCK:
        saved=NONCES.pop(fields["nonce"],None)
        if saved is None or saved[0]<=clock():raise BridgeError("YAML_SCOPE_CONFIRMATION_EXPIRED")
        options=stored_options(request)
        if not eligible(options) or saved[1]!=fingerprint(options):raise BridgeError("SETTINGS_CONFLICT")
        paths=[line.strip() for line in fields["paths"].splitlines() if line.strip()]
        wanted=file_scope(paths)
        current=file_scope(options.get("remote_yaml_write_files",[]))
        read=yaml_scope(options.get("remote_yaml_files",[]))
        if read!=("*",) and not wanted.issubset(read):raise BridgeError("YAML_WRITE_NOT_ALLOWED")
        if wanted==current:raise BridgeError("CONFIG_NO_CHANGE")
        # No wildcard or authorization for unsafe/nonexistent files. Existing
        # entries may be removed even when their content has changed.
        for path in sorted(wanted-current):
            try:validate_document(open_yaml(Path(root),path))
            except OSError:raise BridgeError("YAML_READ_FAILED") from None
        if not wanted and options.get("remote_write_scope","selected")=="selected" and not options.get("remote_write_entities"):
            raise BridgeError("INVALID_WRITE_SCOPE")
        new={**options,"remote_yaml_write_files":sorted(wanted)}
        save_with_pause(options,new,request,plans)
        NONCES.clear()
        return True

def save_with_pause(options,new,request,plans,*,disabling=False):
    """Caller holds the shared local settings lock. No remote permission API."""
    with plans.lock:
        if plans.scope_change_pending:raise BridgeError("SCOPE_RESTART_REQUIRED")
        active={"running","uncertain"} if disabling else {"pending","approved","running","uncertain"}
        if any(plans._row(id)["stage"] in active for id in plans.rows):raise BridgeError("PLAN_BLOCKED")
        if fingerprint(stored_options(request))!=fingerprint(options):raise BridgeError("SETTINGS_CONFLICT")
        # Freeze new and approved writes before saving. For revocation, queued
        # pending/approved requests cannot execute; in-flight ones cannot be undone.
        plans.scope_change_pending=True
        request("options",{"options":new})
        if stored_options(request)!=new:raise BridgeError("SETUP_SAVE_UNVERIFIED")
        return True
