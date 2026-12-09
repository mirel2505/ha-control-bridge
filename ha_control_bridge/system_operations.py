"""Candidate system adapter. Fixed Core routes only; not exposed to MCP yet.
Caller must enforce local approval, expiry and scope; journal prevents replay.
No HA operations are invoked by importing this module.
"""
from datetime import datetime, timezone, timedelta
import json
import os
import re
import time
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError, URLError
from bridge import BridgeError, BASE, NoRedirect
from core_reads import _exchange
from extended_read import safe_text, REDACTED, SECRET

ACTIONS=("backup_full","restart_core","app_start","app_stop","app_restart","reload_integration","restore_full")
APP=re.compile(r"[a-z0-9][a-z0-9_-]{0,79}\Z")
SLUG=re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
ENTRY=re.compile(r"[A-Za-z0-9_-]{1,120}\Z")
PLAN=re.compile(r"[a-f0-9]{32}\Z")

def fail(code):raise BridgeError(code)

def enabled(settings):
    return settings.get("extended_read") is True and settings.get("read_scope")=="all" and settings.get("writes_enabled") is True and settings.get("write_scope")=="approved" and settings.get("system_writes") is True

def identifier(value,pattern):
    return isinstance(value,str) and pattern.fullmatch(value) is not None and not SECRET.search(value)

def parse(args):
    if not isinstance(args,dict) or not isinstance(args.get("action"),str) or args["action"] not in ACTIONS:
        fail("INVALID_ARGUMENTS")
    action=args["action"]
    app=action.startswith("app_")
    restore=action=="restore_full"
    reload=action=="reload_integration"
    expected={"action"}|({"target"} if app or restore or reload else set())|({"recovery_backup"} if restore else set())
    if set(args)!=expected:fail("INVALID_ARGUMENTS")
    if app and (not identifier(args["target"],APP) or args["target"]=="self" or args["target"]=="ha_control_bridge" or args["target"].endswith("_ha_control_bridge")):
        fail("OPERATION_NOT_ALLOWED")
    if reload and not identifier(args["target"],ENTRY):fail("INVALID_ARGUMENTS")
    if restore and (not identifier(args["target"],SLUG) or not identifier(args["recovery_backup"],SLUG) or args["target"]==args["recovery_backup"]):
        fail("INVALID_ARGUMENTS")
    return dict(args)

def post(path,data,timeout=15,token=None,opener=None):
    # Private transport: paths are generated exclusively by fixed dispatch below.
    token=os.environ.get("SUPERVISOR_TOKEN") if token is None else token
    if not token:fail("SUPERVISOR_TOKEN_MISSING")
    req=Request(BASE+path,data=json.dumps(data,allow_nan=False).encode(),method="POST",
        headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"})
    try:
        with (opener or build_opener(ProxyHandler({}),NoRedirect())).open(req,timeout=timeout) as response:
            if not 200<=response.status<300:fail("SYSTEM_REQUEST_FAILED")
            raw=response.read(65537)
            if len(raw)>65536:fail("INVALID_UPSTREAM_RESPONSE")
            return json.loads(raw) if raw else None
    except (HTTPError,URLError,OSError,TimeoutError):fail("SYSTEM_REQUEST_FAILED")
    except (ValueError,UnicodeError,RecursionError):fail("INVALID_UPSTREAM_RESPONSE")

def app_state(target,ws,*,readback=False):
    v=ws("supervisor/api",{"endpoint":"/addons/"+target+"/info","method":"get"})
    if not isinstance(v,dict) or v.get("slug")!=target or v.get("state") not in (("started","stopped","startup","stopping","error","unknown") if readback else ("started","stopped")) or v.get("system_managed") is not False or not isinstance(v.get("version"),str) or not 1<=len(v["version"])<=80 or safe_text(v["version"])==REDACTED:
        fail("STATE_UNAVAILABLE")
    return {"slug":target,"state":v["state"],"version":v["version"]}

def verify_app_state(target,expected,ws):
    # A successful service response does not imply the final app state has
    # already been published. Only reads are repeated. An actual error is
    # never accepted as success; only the requested stable state qualifies.
    for attempt in range(4):
        observed=app_state(target,ws,readback=True)
        if observed["state"]==expected:return observed
        if attempt<3:time.sleep(1)
    fail("WRITE_UNVERIFIED")

def integration_state(target,ws):
    data=ws("config_entries/get_single",{"entry_id":target})
    v=data.get("config_entry") if isinstance(data,dict) else None
    if not isinstance(v,dict) or v.get("entry_id")!=target or not identifier(v.get("domain"),re.compile(r"[a-z0-9_]{1,80}\Z")) or not identifier(v.get("state"),re.compile(r"[a-z_]{1,40}\Z")):
        fail("STATE_UNAVAILABLE")
    return {"entry_id":target,"domain":v["domain"],"state":v["state"]}

def backup_info(target,ws,now):
    v=ws("supervisor/api",{"endpoint":"/backups/"+target+"/info","method":"get"})
    if not isinstance(v,dict) or v.get("slug")!=target or v.get("type")!="full" or type(v.get("protected")) is not bool:
        fail("BACKUP_UNVERIFIED")
    try:
        date=datetime.fromisoformat(v["date"].replace("Z","+00:00"))
        if date.tzinfo is None or date>now+timedelta(seconds=60):fail("BACKUP_UNVERIFIED")
    except (KeyError,AttributeError,TypeError,ValueError,OverflowError):fail("BACKUP_UNVERIFIED")
    return {"slug":target,"type":"full","protected":v["protected"],"date":date.astimezone(timezone.utc).isoformat()}

def inspect(args,ws=_exchange,send=post,now=None):
    op=parse(args); action=op["action"]; now=now or datetime.now(timezone.utc)
    if action.startswith("app_"):
        prior=app_state(op["target"],ws)
        if action=="app_start" and prior["state"]=="started" or action=="app_stop" and prior["state"]=="stopped":fail("CONFIG_NO_CHANGE")
        if action=="app_restart" and prior["state"]!="started":fail("STATE_UNAVAILABLE")
        return prior
    if action=="reload_integration":return integration_state(op["target"],ws)
    if action=="restore_full":
        target=backup_info(op["target"],ws,now); recovery=backup_info(op["recovery_backup"],ws,now)
        if target["protected"]:fail("PROTECTED_BACKUP")
        d=datetime.fromisoformat(recovery["date"])
        if now-d>timedelta(hours=24) or d<datetime.fromisoformat(target["date"]):fail("RECOVERY_BACKUP_REQUIRED")
        return {"target":target,"recovery":recovery}
    v=send("config/core/check_config",{})
    if not isinstance(v,dict) or v.get("result")!="valid":fail("INVALID_CONFIGURATION")
    return "valid"

def dispatch(args,id,ws=_exchange,send=post,now=None):
    """Call only after durable intent and approval. Never retry transport failures."""
    op=parse(args); action=op["action"]; started=now or datetime.now(timezone.utc)
    if not identifier(id,PLAN):fail("INVALID_ARGUMENTS")
    if action=="backup_full":
        v=send("services/hassio/backup_full?return_response",{"name":"HA Control "+id},timeout=90)
        response=v.get("service_response") if isinstance(v,dict) else None
        slug=response.get("backup") if isinstance(response,dict) else None
        if not identifier(slug,SLUG):fail("BACKUP_UNVERIFIED")
        observed=backup_info(slug,ws,now or datetime.now(timezone.utc))
        if datetime.fromisoformat(observed["date"])<started-timedelta(seconds=60):fail("BACKUP_UNVERIFIED")
        return "done",{"backup":slug,"verification":"service_response_and_inventory",**observed}
    if action.startswith("app_"):
        send("services/hassio/addon_"+action[4:],{"addon":op["target"]})
        observed=verify_app_state(op["target"],"stopped" if action=="app_stop" else "started",ws)
        return ("uncertain" if action=="app_restart" else "done"),{**observed,"restart_verified":False}
    if action=="reload_integration":
        result=send("config/config_entries/entry/"+op["target"]+"/reload",{})
        observed=integration_state(op["target"],ws)
        if not isinstance(result,dict) or result.get("require_restart") is not False or observed["state"]!="loaded":fail("WRITE_UNVERIFIED")
        return "done",observed
    if action=="restore_full":
        send("services/hassio/restore_full",{"slug":op["target"]},timeout=90)
        return "uncertain",{"request_accepted":True,"restore_verified":False,"recovery_backup":op["recovery_backup"]}
    send("services/homeassistant/restart",{})
    return "uncertain",{"request_accepted":True,"restart_verified":False}
