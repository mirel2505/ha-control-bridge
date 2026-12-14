"""Fresh-install-only, local Ingress setup using the app's own Supervisor API.

No remote RPC exposes these functions. No Supervisor role expansion is required.
Never copy or overwrite a configured installation's credentials.
"""
import hmac
import json
import os
import secrets
import threading
import time
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError, URLError

from bridge import BridgeError, NoRedirect
from mcp_server import TOKEN_PATTERN, validate_settings
from tailscale_provider import AUTHKEY

MAX_RESPONSE=262144
BASE="http://supervisor/addons/self/"
LOCK=threading.Lock()
NONCES={}
TTL=300
MAX_NONCES=32

def request_self(operation,payload=None,*,token=None,opener=None):
    if operation not in {"info","options","restart"} or (operation=="options")!=(payload is not None):
        raise BridgeError("SETUP_OPERATION_NOT_ALLOWED")
    token=os.environ.get("SUPERVISOR_TOKEN") if token is None else token
    if not token:raise BridgeError("SUPERVISOR_TOKEN_MISSING")
    method="GET" if operation=="info" else "POST"
    data=None if method=="GET" else json.dumps(payload if payload is not None else {},allow_nan=False).encode("utf-8")
    req=Request(BASE+operation,data=data,method=method,headers={"Authorization":"Bearer "+token,"Content-Type":"application/json","Accept":"application/json"})
    try:
        with (opener or build_opener(ProxyHandler({}),NoRedirect())).open(req,timeout=10) as response:
            raw=response.read(MAX_RESPONSE+1)
            if len(raw)>MAX_RESPONSE:raise BridgeError("SETUP_SUPERVISOR_RESPONSE_INVALID")
            result=json.loads(raw)
    except (HTTPError,URLError,TimeoutError,OSError,ValueError,TypeError):
        raise BridgeError("SETUP_SUPERVISOR_REQUEST_FAILED") from None
    if not isinstance(result,dict) or result.get("result")!="ok":
        raise BridgeError("SETUP_SUPERVISOR_REQUEST_FAILED")
    return result.get("data")

def stored_options(request=request_self):
    data=request("info")
    if not isinstance(data,dict) or not isinstance(data.get("options"),dict):
        raise BridgeError("SETUP_OPTIONS_UNAVAILABLE")
    return data["options"]

def fresh(options):
    # Unknown or previously configured options are deliberately handled by the
    # native Configuration page. Never convert an existing proxy or reset a token.
    if not isinstance(options,dict):return False
    expected={
        "remote_enabled":False,"remote_provider":"tailscale","remote_host":"",
        "remote_token":"","remote_entities":[],"remote_writes_enabled":False,
        "remote_write_scope":"selected","remote_managed_files_enabled":False,"remote_source_file_lifecycle_enabled":False,"remote_config_writes_enabled":False,"remote_system_writes_enabled":False,"remote_app_option_slugs":[],"remote_write_entities":[],
        "remote_yaml_write_files":[],"tailscale_managed":False,
        "tailscale_hostname":"ha-control-bridge","tailscale_auth_key":"",
    }
    variable={"remote_extended_read","remote_read_scope","remote_yaml_files","control_panel_url"}
    return (set(options)<=set(expected)|variable
        and all(options.get(k,v)==v for k,v in expected.items())
        and options.get("remote_extended_read",False) in (True,False)
        and options.get("remote_read_scope","selected") in ("selected","all")
        and options.get("remote_yaml_files",[]) in ([],["*"]))

def make_options(options,remote_token,auth_key,enable_write,control_panel_url=None):
    if not fresh(options):raise BridgeError("SETUP_ALREADY_CONFIGURED")
    if not isinstance(remote_token,str) or not TOKEN_PATTERN.fullmatch(remote_token):
        raise BridgeError("SETUP_INVALID_REMOTE_TOKEN")
    if not isinstance(auth_key,str) or not AUTHKEY.fullmatch(auth_key):
        raise BridgeError("SETUP_INVALID_TAILSCALE_KEY")
    if type(enable_write) is not bool:raise BridgeError("SETUP_INVALID_WRITE_MODE")
    result={**options,
        "remote_enabled":True,"remote_provider":"tailscale","remote_host":"",
        "remote_token":remote_token,"remote_entities":[],
        "remote_extended_read":True,"remote_read_scope":"all","remote_yaml_files":["*"],
        "remote_writes_enabled":enable_write,"remote_write_scope":"approved" if enable_write else "selected",
        "remote_managed_files_enabled":enable_write,"remote_config_writes_enabled":enable_write,
        "remote_write_entities":[],"remote_yaml_write_files":[],
        "tailscale_managed":True,"tailscale_hostname":"ha-control-bridge-"+secrets.token_hex(4),
        "tailscale_auth_key":auth_key}
    if control_panel_url is not None:
        from pairing import panel_url
        normalized=panel_url(control_panel_url) if control_panel_url else ""
        if normalized is None:raise BridgeError("SETUP_INVALID_PANEL_URL")
        result["control_panel_url"]=normalized
    # Validate exactly the settings the managed node will use, after discovery.
    if not validate_settings({**result,"remote_host":"bridge.example.ts.net"})["enabled"]:
        raise BridgeError("SETUP_CONFIGURATION_INVALID")
    return result

def issue_nonce(clock=time.monotonic):
    with LOCK:
        now=clock()
        for k in list(NONCES):
            if NONCES[k]<=now:del NONCES[k]
        while len(NONCES)>=MAX_NONCES:del NONCES[next(iter(NONCES))]
        nonce=secrets.token_urlsafe(32)
        NONCES[nonce]=now+TTL
        return nonce

def consume_nonce(nonce,clock=time.monotonic):
    if not isinstance(nonce,str) or len(nonce)!=43:return False
    for value,expires in list(NONCES.items()):
        if hmac.compare_digest(nonce,value):
            del NONCES[value]
            return expires>clock()
    return False

def save_fresh(fields,request=request_self):
    if (not isinstance(fields,dict) or set(fields)-{"nonce","remote_token","tailscale_auth_key","enable_write","consent","control_panel_url"}
            or not {"nonce","remote_token","tailscale_auth_key","consent"}<=set(fields)
            or any(not isinstance(v,str) for v in fields.values())
            or fields["consent"]!="yes" or fields.get("enable_write","off") not in {"on","off"}):
        raise BridgeError("SETUP_INVALID_FORM")
    with LOCK:
        if not consume_nonce(fields["nonce"]):raise BridgeError("SETUP_CONFIRMATION_EXPIRED")
        options=stored_options(request)
        new=make_options(options,fields["remote_token"],fields["tailscale_auth_key"],fields.get("enable_write")=="on",fields.get("control_panel_url"))
        request("options",{"options":new})
        # Verify the options were saved before requesting any restart. Never
        # print or return them: they contain both credentials.
        observed=stored_options(request)
        if observed!=new:raise BridgeError("SETUP_SAVE_UNVERIFIED")
        NONCES.clear()
        return True
