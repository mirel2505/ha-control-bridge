"""Candidate system adapter. Fixed Core routes only; not exposed to MCP yet.
Caller must enforce local approval, expiry and scope; journal prevents replay.
No HA operations are invoked by importing this module.
"""
from datetime import datetime, timezone, timedelta
import hashlib
import helper_operations
import lifecycle_operations
import group_operations
import template_operations
import backup_operations
import dashboard_patch
import json
import os
import re
import time
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError, URLError
from bridge import BridgeError, BASE, NoRedirect, read_core
from core_reads import _exchange
from extended_read import safe_text, REDACTED, SECRET

# Bounded read-only retries; never retry the dispatch or treat a failed read as success.
TRANSIENT_READ={"CONFIG_READ_FAILED","ADMIN_READ_FAILED","ADMIN_READ_UNAVAILABLE","STATE_UNAVAILABLE","BACKUP_UNVERIFIED","WRITE_UNVERIFIED"}
def retry_read(probe,attempts=4):
    for i in range(attempts):
        try:return probe()
        except BridgeError as e:
            if str(e) not in TRANSIENT_READ or i==attempts-1:raise
            time.sleep(1)

def supervisor_data(value):
    if not isinstance(value,dict) or value.get("result")=="error":fail("ADMIN_READ_FAILED")
    data=value.get("data",value)
    if not isinstance(data,dict):fail("INVALID_UPSTREAM_RESPONSE")
    return data

from operation_registry import ACTIONS, validate_operation
APP=re.compile(r"[a-z0-9][a-z0-9_-]{0,79}\Z")
SLUG=re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
ENTRY=re.compile(r"[A-Za-z0-9_-]{1,120}\Z")
PLAN=re.compile(r"[a-f0-9]{32}\Z")
UPDATE_ENTITY=re.compile(r"update\.[a-z0-9_]{1,120}\Z")
VERSION=re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,79}\Z")
UPDATE_PLATFORMS={"hassio","marketplace"}
# Core 2026.12 UpdateEntityFeature: INSTALL=1, SPECIFIC_VERSION=2, BACKUP=8.
UPDATE_INSTALL=1
UPDATE_SPECIFIC_VERSION=2
UPDATE_BACKUP=8
UPDATE_MARKER_ACTIONS=("skip_update","clear_skipped_update")

def fail(code):raise BridgeError(code)

def enabled(settings):
    return settings.get("extended_read") is True and settings.get("read_scope")=="all" and settings.get("writes_enabled") is True and settings.get("write_scope")=="approved" and settings.get("system_writes") is True

def identifier(value,pattern):
    return isinstance(value,str) and pattern.fullmatch(value) is not None and not SECRET.search(value)

def _parse_adapter(args):
    if not isinstance(args,dict) or not isinstance(args.get("action"),str) or args["action"] not in ACTIONS:
        fail("INVALID_ARGUMENTS")
    action=args["action"]
    if action=="ssh_maintenance":
        if set(args)!={"action","target"} or args["target"]!="core_restart":fail("INVALID_ARGUMENTS")
        return dict(args)
    if action==backup_operations.ACTION:return backup_operations.parse(args)
    if action==template_operations.ACTION:return template_operations.parse(args)
    if action==group_operations.ACTION:return group_operations.parse(args)
    if action in lifecycle_operations.ACTIONS:return lifecycle_operations.parse(args)
    if action in helper_operations.ACTIONS:return helper_operations.parse(args)
    if action=="dashboard_patch":return dashboard_patch.parse(args)
    if action=="native_config_patch":
        import config_editor
        return config_editor.patch_parse(args)
    if action in ("app_install","app_uninstall"):
        if set(args)!={"action","target","version"} or not identifier(args["target"],APP) or not identifier(args["version"],VERSION):fail("INVALID_ARGUMENTS")
        if args["target"]=="self" or "ha_control_bridge" in args["target"]:fail("OPERATION_NOT_ALLOWED")
        return dict(args)
    if action in ("marketplace_install","marketplace_uninstall"):
        if set(args)!={"action","target","version"} or not isinstance(args["target"],str) or args["target"]=="0" or not re.fullmatch(r"[0-9]{1,20}",args["target"]) or not identifier(args["version"],VERSION):
            fail("INVALID_ARGUMENTS")
        return dict(args)
    if action in UPDATE_MARKER_ACTIONS:
        if set(args)!={"action","target","version"} or not identifier(args["target"],UPDATE_ENTITY) or not identifier(args["version"],VERSION):
            fail("INVALID_ARGUMENTS")
        if "ha_control_bridge" in args["target"]:fail("OPERATION_NOT_ALLOWED")
        return dict(args)
    if action in ("install_update","install_latest_update"):
        if set(args)!={"action","target","version","backup"} or not identifier(args["target"],UPDATE_ENTITY) or not identifier(args["version"],VERSION) or type(args["backup"]) is not bool:
            fail("INVALID_ARGUMENTS")
        if "ha_control_bridge" in args["target"]:fail("OPERATION_NOT_ALLOWED")
        return dict(args)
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

def parse(args):
    return validate_operation(args, _parse_adapter)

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

# Match the stricter Worker technicalText restrictions on these typed fields.
STORE_HIDDEN=re.compile(r"pin_code|alarm_code|client_secret|wifi_key|network_key|mnemonic|signing|master_key|access_code|token|passw|api.?key|private.?key|secret|cookie|authorization|credential|cipher|webhook|refresh.?key|access.?key|session.?id|auth.?key|client.?key|encryption.?key",re.I)
STORE_OPAQUE=re.compile(r"[A-Za-z0-9+/=_-]{36,}|(?:\d{1,3}\.){3}\d{1,3}")
def store_identifier(value,pattern):
    return identifier(value,pattern) and not STORE_HIDDEN.search(value) and not STORE_OPAQUE.search(value)

def repository_name_reason(value):
    """Classify rejected names locally, without returning the rejected value."""
    if value is None or value=="":return "missing"
    if not isinstance(value,str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}",value):return "shape"
    if SECRET.search(value) or STORE_HIDDEN.search(value):return "sensitive_filter"
    if STORE_OPAQUE.search(value):return "opaque_filter"
    return "accepted"

def metadata_rejection(counts,field,value,empty_missing=False):
    key="missing" if value is None or empty_missing and value=="" else "invalid"
    counts[field][key]+=1

def store_coverage(rejected,rows,version_fields):
    return {"unsupported_fields":rejected,"eligible_missing_version":{k:sum(r.get(k) in (None,"") for r in rows) for k in version_fields},
            "authorization_verified":False,"effective_complete":False}

def app_store_catalog(ws,*,with_summary=False,with_diagnostics=False):
    """Project eligible entries; one unsupported row must not hide the store.
    Duplicate identity is never eligible for a write. No raw fields or
    rejected identifiers leave this adapter.
    """
    data=supervisor_data(ws("supervisor/api",{"endpoint":"/store/addons","method":"get"}))
    rows=data.get("addons")
    if not isinstance(rows,list) or len(rows)>10000:fail("INVALID_UPSTREAM_RESPONSE")
    counts={}
    for r in rows:
        if isinstance(r,dict) and isinstance(r.get("slug"),str):
            target=r["slug"]
            counts[target]=counts.get(target,0)+1
    result=[]
    omitted={"unsupported_identity":0,"duplicate_identity":0,"protected":0,"unsupported_metadata":0}
    rejected={k:{"missing":0,"invalid":0} for k in ("repository","available_version","flags","installed_version")}
    for r in rows:
        if not isinstance(r,dict) or not store_identifier(r.get("slug"),APP):
            omitted["unsupported_identity"]+=1;continue
        target=r["slug"]
        if counts[target]!=1:
            omitted["duplicate_identity"]+=1;continue
        if target=="self" or "ha_control_bridge" in target:
            omitted["protected"]+=1;continue
        problem=None
        if not store_identifier(r.get("repository"),APP):problem=("repository",r.get("repository"),True)
        elif not store_identifier(r.get("version_latest"),VERSION):problem=("available_version",r.get("version_latest"),True)
        elif type(r.get("installed")) is not bool or type(r.get("available")) is not bool:
            problem=("flags",None if r.get("installed") is None or r.get("available") is None else False,False)
        elif r["installed"] and not store_identifier(r.get("version"),VERSION):problem=("installed_version",r.get("version"),True)
        if problem is not None:
            # Keep valid, non-protected domain discovery even when the name is
            # unavailable or filtered. Never disclose that name or grant a write.
            if (with_metadata_only and problem[0]=="repository_name"
                and store_identifier(domain,re.compile(r"[a-z0-9_]{1,80}\Z"))
                and domain not in ("ha_control","ha_control_bridge","marketplace","homeassistant","hassio","websocket_api","auth")
                and not (isinstance(name,str) and ("ha-control" in name.lower() or "ha_control" in name.lower()))
                and all(type(r.get(k)) is bool for k in ("installed","can_install","custom"))
                and all(marketplace_version_kind(r.get(k)) is not None for k in ("installed_version","available_version"))):
                metadata_only.append({"id":target,"full_name":None,"domain":domain,"metadata_status":"repository_name_filtered","action_eligible":False})
            omitted["unsupported_metadata"]+=1
            metadata_rejection(rejected,*problem)
            continue
        result.append({"slug":target,"repository":r["repository"],"version":r["version"] if r["installed"] else None,"version_latest":r["version_latest"],"installed":r["installed"],"available":r["available"]})
    result.sort(key=lambda r:r["slug"])
    if with_summary:
        summary={"source_total":len(rows),"omitted":omitted}
        if with_diagnostics:summary["metadata_coverage"]=store_coverage(rejected,result,("version","version_latest"))
        return result,summary
    return result

def app_store_state(target,ws):
    rows=[r for r in app_store_catalog(ws) if r["slug"]==target]
    if len(rows)!=1:fail("APP_STORE_UNVERIFIED")
    return rows[0]

def inspect_app_lifecycle(op,ws):
    prior=app_store_state(op["target"],ws)
    if op["action"]=="app_install":
        if prior["installed"] or not prior["available"] or prior["version_latest"]!=op["version"]:fail("STATE_CHANGED")
        # A successful availability response is required, not inferred from metadata alone.
        supervisor_data(ws("supervisor/api",{"endpoint":"/store/addons/"+op["target"]+"/availability","method":"get"}))
    else:
        if not prior["installed"] or prior["version"]!=op["version"]:fail("STATE_CHANGED")
        installed=app_state(op["target"],ws)
        if installed["state"]!="stopped" or installed["version"]!=op["version"]:fail("APP_STOP_REQUIRED")
        prior={**prior,"state":"stopped"}
    return prior

def verify_app_lifecycle(op,prior,ws):
    observed=app_store_state(op["target"],ws)
    if observed["repository"]!=prior["repository"]:fail("WRITE_UNVERIFIED")
    if op["action"]=="app_install":
        if not observed["installed"] or observed["version"]!=op["version"]:fail("WRITE_UNVERIFIED")
    elif observed["installed"]:fail("WRITE_UNVERIFIED")
    return observed

def app_state(target,ws,*,readback=False):
    v=supervisor_data(ws("supervisor/api",{"endpoint":"/addons/"+target+"/info","method":"get"}))
    if not isinstance(v,dict) or v.get("slug")!=target or v.get("state") not in (("started","stopped","startup","stopping","error","unknown") if readback else ("started","stopped")) or v.get("system_managed") is not False or not isinstance(v.get("version"),str) or not 1<=len(v["version"])<=80 or safe_text(v["version"])==REDACTED:
        fail("STATE_UNAVAILABLE")
    return {"slug":target,"state":v["state"],"version":v["version"]}

def verify_app_state(target,expected,ws):
    # A successful service response does not imply the final app state has
    # already been published. Only reads are repeated. An actual error is
    # never accepted as success; only the requested stable state qualifies.
    for attempt in range(4):
        try:observed=app_state(target,ws,readback=True)
        except BridgeError as e:
            if str(e) not in {"ADMIN_READ_FAILED","ADMIN_READ_UNAVAILABLE"} or attempt==3:raise
        else:
            if observed["state"]==expected:return observed
        if attempt<3:time.sleep(1)
    fail("WRITE_UNVERIFIED")

def integration_state(target,ws):
    try:
        data=ws("config_entries/get_single",{"entry_id":target})
        v=data.get("config_entry") if isinstance(data,dict) else None
    except BridgeError as e:
        if str(e)!="ADMIN_READ_FAILED":raise
        rows=ws("config_entries/get",{})
        if not isinstance(rows,list) or len(rows)>50000:fail("INVALID_UPSTREAM_RESPONSE")
        matches=[r for r in rows if isinstance(r,dict) and r.get("entry_id")==target]
        if len(matches)!=1:fail("STATE_UNAVAILABLE")
        v=matches[0]
    if not isinstance(v,dict) or v.get("entry_id")!=target or not identifier(v.get("domain"),re.compile(r"[a-z0-9_]{1,80}\Z")) or not identifier(v.get("state"),re.compile(r"[a-z_]{1,40}\Z")):
        fail("STATE_UNAVAILABLE")
    return {"entry_id":target,"domain":v["domain"],"state":v["state"]}

def reload_state(target,ws,*,prepare=False):
    # Reuse the native entry identity contract from C11. No fallback to a
    # list response for new approvals; missing evidence is not permission.
    try:
        row=lifecycle_operations.integration({"target":target},ws,bind=True,prepare=prepare)
    except BridgeError as exc:
        if not prepare and str(exc)=="INTEGRATION_STATE_UNSUPPORTED":fail("WRITE_UNVERIFIED")
        raise
    if row["disabled_by"] is not None or row["state"]!="loaded":
        fail("INTEGRATION_STATE_UNSUPPORTED" if prepare else "WRITE_UNVERIFIED")
    return {k:row[k] for k in ("entry_id","domain","state","identity")}

def backup_info(target,ws,now):
    v=supervisor_data(ws("supervisor/api",{"endpoint":"/backups/"+target+"/info","method":"get"}))
    if not isinstance(v,dict) or v.get("slug")!=target or v.get("type")!="full" or type(v.get("protected")) is not bool:
        fail("BACKUP_UNVERIFIED")
    try:
        date=datetime.fromisoformat(v["date"].replace("Z","+00:00"))
        if date.tzinfo is None or date>now+timedelta(seconds=60):fail("BACKUP_UNVERIFIED")
    except (KeyError,AttributeError,TypeError,ValueError,OverflowError):fail("BACKUP_UNVERIFIED")
    return {"slug":target,"type":"full","protected":v["protected"],"date":date.astimezone(timezone.utc).isoformat()}

def restore_backup_info(target,ws,now):
    # Supervisor metadata only: no archive download, password or integrity claim.
    raw=supervisor_data(ws("supervisor/api",{"endpoint":"/backups/"+target+"/info","method":"get"}))
    prior=backup_info(target,lambda *_:raw,now)
    if prior["protected"]:fail("PROTECTED_BACKUP")
    size=raw.get("size_bytes")
    core=raw.get("homeassistant")
    local=raw.get("location_attributes")
    if (type(size) is not int or not 0<size<=9007199254740991 or not identifier(core,VERSION)
            or raw.get("homeassistant_exclude_database") is not False
            or "location" not in raw or raw["location"] not in (None,".local")
            or raw.get("locations") not in ([None],[".local"])
            or not isinstance(local,dict) or set(local)!={".local"}
            or not isinstance(local[".local"],dict)
            or local[".local"].get("protected") is not False
            or type(local[".local"].get("size_bytes")) is not int
            or local[".local"]["size_bytes"]!=size):
        fail("BACKUP_UNVERIFIED")
    return {**prior,"size_bytes":size,"core_version":core,"local_only":True,"database_excluded":False}

def inspect_restore(op,ws,now):
    target=restore_backup_info(op["target"],ws,now)
    recovery=restore_backup_info(op["recovery_backup"],ws,now)
    date=datetime.fromisoformat(recovery["date"])
    if date>now or now-date>timedelta(hours=24) or date<=datetime.fromisoformat(target["date"]):
        fail("RECOVERY_BACKUP_REQUIRED")
    return {"target":target,"recovery":recovery,"metadata_version":1}

def marketplace_version_kind(value):
    if value=="" or store_identifier(value,VERSION):return "version"
    # Core display versions may fall back to a Git commit. Never emit this
    # opaque value or admit it into the strict lifecycle catalog.
    if isinstance(value,str) and re.fullmatch(r"[0-9a-fA-F]{40}",value):return "commit"
    return None

def marketplace_catalog(ws,*,with_summary=False,with_diagnostics=False,with_metadata_only=False):
    """Eligible native Marketplace projection; ambiguous IDs never writable."""
    data=ws("marketplace/repositories/list",{"categories":["integration"]})
    if not isinstance(data,list) or len(data)>20000:fail("INVALID_UPSTREAM_RESPONSE")
    rows=[];counts={};metadata_only=[]
    name_rejections={k:0 for k in ("missing","shape","sensitive_filter","opaque_filter")}
    omitted={"unsupported_identity":0,"duplicate_identity":0,"protected":0,"unsupported_metadata":0}
    rejected={k:{"missing":0,"invalid":0} for k in ("category","repository_name","domain","flags","installed_version","available_version")}
    for r in data:
        if isinstance(r,dict) and isinstance(r.get("id"),str):
            counts[r["id"]]=counts.get(r["id"],0)+1
    for r in data:
        if not isinstance(r,dict) or not isinstance(r.get("id"),str) or r["id"]=="0" or not re.fullmatch(r"[0-9]{1,20}",r["id"]):
            omitted["unsupported_identity"]+=1;continue
        target=r["id"]
        if counts[target]!=1:
            omitted["duplicate_identity"]+=1;continue
        name=r.get("full_name");domain=r.get("domain")
        problem=None
        if r.get("category")!="integration":problem=("category",r.get("category"),True)
        elif not store_identifier(name,re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}\Z")):problem=("repository_name",name,True)
        elif not store_identifier(domain,re.compile(r"[a-z0-9_]{1,80}\Z")):problem=("domain",domain,True)
        elif any(type(r.get(k)) is not bool for k in ("installed","can_install","custom")):
            problem=("flags",None if any(r.get(k) is None for k in ("installed","can_install","custom")) else False,False)
        if problem is not None:
            # Core Marketplace lists integration repositories before their domain
            # is resolved. Preserve the legacy strict catalog and expose only a
            # separate read-only projection of this documented native shape.
            if (with_metadata_only and problem[0]=="domain" and "domain" in r and domain is None
                and "ha-control" not in name.lower()
                and r.get("installed") is False
                and all(type(r.get(k)) is bool for k in ("installed","can_install","custom"))
                and all(marketplace_version_kind(r.get(k)) is not None for k in ("installed_version","available_version"))):
                metadata_only.append({"id":target,"full_name":name,"domain":None,"metadata_status":"domain_unresolved","action_eligible":False})
            omitted["unsupported_metadata"]+=1
            metadata_rejection(rejected,*problem)
            if problem[0]=="repository_name":
                reason=repository_name_reason(name)
                if reason=="accepted":fail("INVALID_UPSTREAM_RESPONSE")
                name_rejections[reason]+=1
            continue
        if domain in ("ha_control","ha_control_bridge","marketplace","homeassistant","hassio","websocket_api","auth") or "ha-control" in name.lower():
            omitted["protected"]+=1;continue
        installed,latest=r.get("installed_version"),r.get("available_version")
        problem=None
        if installed!="" and not store_identifier(installed,VERSION):problem=("installed_version",installed)
        elif latest!="" and not store_identifier(latest,VERSION):problem=("available_version",latest)
        if problem is not None:
            kinds=[marketplace_version_kind(v) for v in (installed,latest)]
            if with_metadata_only and None not in kinds and "commit" in kinds:
                metadata_only.append({"id":target,"full_name":name,"domain":domain,"metadata_status":"commit_reference","action_eligible":False})
            omitted["unsupported_metadata"]+=1
            metadata_rejection(rejected,*problem)
            continue
        rows.append({"id":target,"full_name":name,"domain":domain,"installed":r["installed"],"can_install":r["can_install"],"custom":r["custom"],"installed_version":installed,"available_version":latest})
    rows.sort(key=lambda x:x["id"])
    if with_summary:
        summary={"source_total":len(data),"omitted":omitted}
        if with_diagnostics:summary["metadata_coverage"]=store_coverage(rejected,rows,("installed_version","available_version"))
        if with_diagnostics:summary["repository_name_rejections"]=name_rejections
        if with_metadata_only:summary["metadata_only_rows"]=sorted(metadata_only,key=lambda r:r["id"])
        return rows,summary
    return rows

def marketplace_state(target,ws):
    rows=[r for r in marketplace_catalog(ws) if r["id"]==target]
    if len(rows)!=1:fail("MARKETPLACE_REPOSITORY_UNVERIFIED")
    return rows[0]

def verify_marketplace(op,prior,ws):
    observed=marketplace_state(op["target"],ws)
    if any(observed[k]!=prior[k] for k in ("id","full_name","domain","custom")):fail("WRITE_UNVERIFIED")
    if op["action"]=="marketplace_install":
        if not observed["installed"] or observed["installed_version"]!=op["version"]:fail("WRITE_UNVERIFIED")
    elif observed["installed"]:fail("WRITE_UNVERIFIED")
    return observed

def update_state(target,ws,read,marker=False):
    registry=ws("config/entity_registry/get",{"entity_id":target})
    if not isinstance(registry,dict) or registry.get("entity_id")!=target or registry.get("platform") not in UPDATE_PLATFORMS or registry.get("disabled_by") is not None:
        fail("UPDATE_PROVIDER_UNSUPPORTED")
    uid=registry.get("unique_id")
    if not isinstance(uid,str) or not 1<=len(uid)<=512 or "ha_control_bridge" in uid.lower():
        fail("OPERATION_NOT_ALLOWED")
    row=read("states/"+target)
    if not isinstance(row,dict) or row.get("entity_id")!=target or row.get("state") not in ("on","off") or not isinstance(row.get("attributes"),dict):
        fail("STATE_UNAVAILABLE")
    a=row["attributes"]
    installed,latest,features=a.get("installed_version"),a.get("latest_version"),a.get("supported_features")
    if not identifier(installed,VERSION) or not identifier(latest,VERSION) or type(features) is not int or not 0<=features<=65535 or a.get("in_progress") is not False:
        fail("STATE_UNAVAILABLE")
    fingerprint=hashlib.sha256((registry["platform"]+"\0"+uid).encode()).hexdigest()
    result={"entity_id":target,"provider":registry["platform"],"identity":fingerprint,"installed_version":installed,"latest_version":latest,"supported_features":features,"state":row["state"]}
    if marker:
        # A missing marker is not a null marker. Automatic updates or unknown
        # attributes are not eligible for this narrowly scoped operation.
        if "skipped_version" not in a or a.get("auto_update") is not False:
            fail("UPDATE_FEATURE_UNSUPPORTED")
        skipped=a["skipped_version"]
        if skipped is not None and (not identifier(skipped,VERSION) or skipped!=latest or skipped==installed):
            fail("STATE_UNAVAILABLE")
        result.update(skipped_version=skipped,auto_update=False)
    return result

def verify_update(op,prior,ws,read):
    observed=update_state(op["target"],ws,read)
    if observed["identity"]!=prior["identity"] or observed["provider"]!=prior["provider"] or observed["installed_version"]!=op["version"]:
        fail("WRITE_UNVERIFIED")
    return observed

def inspect_update_marker(op,ws,read):
    prior=update_state(op["target"],ws,read,marker=True)
    if prior["latest_version"]!=op["version"] or prior["installed_version"]==op["version"]:
        fail("STATE_CHANGED")
    if op["action"]=="skip_update":
        if prior["state"]!="on" or prior["skipped_version"] is not None:fail("STATE_CHANGED")
    elif prior["state"]!="off" or prior["skipped_version"]!=op["version"]:fail("STATE_CHANGED")
    return prior

def verify_update_marker(op,prior,ws,read):
    if not isinstance(prior,dict):fail("WRITE_UNVERIFIED")
    observed=update_state(op["target"],ws,read,marker=True)
    expected={**prior,"state":"off" if op["action"]=="skip_update" else "on",
              "skipped_version":op["version"] if op["action"]=="skip_update" else None}
    if observed!=expected:fail("WRITE_UNVERIFIED")
    return observed

def inspect(args,ws=_exchange,send=post,now=None,read=None):
    op=parse(args); action=op["action"]; now=now or datetime.now(timezone.utc)
    if action=="ssh_maintenance":
        from ssh_transport import maintenance_prior
        prior=maintenance_prior(op["target"])
        checked=send("config/core/check_config",{})
        if not isinstance(checked,dict) or checked.get("result")!="valid":fail("INVALID_CONFIGURATION")
        return prior
    if action==backup_operations.ACTION:return backup_operations.inspect(op,ws)
    if action==template_operations.ACTION:return template_operations.inspect(op,ws,read or read_core)
    if action==group_operations.ACTION:return group_operations.inspect(op,ws,read or read_core)
    if action in lifecycle_operations.ACTIONS:return lifecycle_operations.inspect(op,ws)
    if action in helper_operations.ACTIONS:return helper_operations.inspect(op,ws)
    if action=="dashboard_patch":return dashboard_patch.inspect(op,ws)
    if action=="native_config_patch":
        import config_editor
        from core_reads import request
        return config_editor.patch_inspect(op,read or request)
    if action in ("app_install","app_uninstall"):return inspect_app_lifecycle(op,ws)
    if action in ("marketplace_install","marketplace_uninstall"):
        prior=marketplace_state(op["target"],ws)
        if action=="marketplace_install":
            if prior["installed"] or not prior["can_install"] or prior["available_version"]!=op["version"]:fail("STATE_CHANGED")
        else:
            if not prior["installed"] or prior["installed_version"]!=op["version"]:fail("STATE_CHANGED")
            entries=ws("config_entries/get",{})
            if not isinstance(entries,list) or any(not isinstance(e,dict) or not isinstance(e.get("domain"),str) for e in entries):fail("INVALID_UPSTREAM_RESPONSE")
            if any(e["domain"]==prior["domain"] for e in entries):fail("MARKETPLACE_REPOSITORY_IN_USE")
        return prior
    if action in UPDATE_MARKER_ACTIONS:return inspect_update_marker(op,ws,read or read_core)
    if action in ("install_update","install_latest_update"):
        prior=update_state(op["target"],ws,read or read_core)
        if prior["state"]!="on" or prior["installed_version"]==op["version"] or prior["latest_version"]!=op["version"]:fail("STATE_CHANGED")
        features=prior["supported_features"]
        if not features&UPDATE_INSTALL or op["backup"] and not features&UPDATE_BACKUP:
            fail("UPDATE_FEATURE_UNSUPPORTED")
        if action=="install_update" and not features&UPDATE_SPECIFIC_VERSION:fail("UPDATE_FEATURE_UNSUPPORTED")
        if action=="install_latest_update" and (prior["provider"]!="hassio" or features&UPDATE_SPECIFIC_VERSION):fail("UPDATE_FEATURE_UNSUPPORTED")
        return prior
    if action.startswith("app_"):
        prior=app_state(op["target"],ws)
        if action=="app_start" and prior["state"]=="started" or action=="app_stop" and prior["state"]=="stopped":fail("CONFIG_NO_CHANGE")
        if action=="app_restart" and prior["state"]!="started":fail("STATE_UNAVAILABLE")
        return prior
    if action=="reload_integration":return reload_state(op["target"],ws,prepare=True)
    if action=="restore_full":return inspect_restore(op,ws,now)
    v=send("config/core/check_config",{})
    if not isinstance(v,dict) or v.get("result")!="valid":fail("INVALID_CONFIGURATION")
    return "valid"

def named_backup(id,ws,earliest,latest,expected=None):
    """Use Core's actual backup inventory, not Supervisor detail API.
    Exact random request name, unique ID, positive stored size and zero failures.
    Never infer protection, full/partial metadata or restorability from inventory."""
    data=ws("backup/info",{})
    rows=data.get("backups") if isinstance(data,dict) else None
    if not isinstance(rows,list) or len(rows)>50000:fail("INVALID_UPSTREAM_RESPONSE")
    name="HA Control "+id
    matches=[r for r in rows if isinstance(r,dict) and r.get("name")==name]
    if len(matches)!=1:fail("BACKUP_UNVERIFIED")
    r=matches[0]; slug=r.get("backup_id") or r.get("slug")
    if not identifier(slug,SLUG) or (expected is not None and slug!=expected):fail("BACKUP_UNVERIFIED")
    if sum(1 for x in rows if isinstance(x,dict) and (x.get("backup_id") or x.get("slug"))==slug)!=1:fail("BACKUP_UNVERIFIED")
    failed=r.get("failed_agent_ids"); agents=r.get("agents")
    if failed!=[] or not isinstance(agents,dict) or not agents:fail("BACKUP_UNVERIFIED")
    sizes=[v.get("size") if isinstance(v,dict) else None for v in agents.values()]
    if not all(type(v) is int and 0<v<=2**53-1 and v==sizes[0] for v in sizes):fail("BACKUP_UNVERIFIED")
    if "size_bytes" in r and (type(r["size_bytes"]) is not int or r["size_bytes"]!=sizes[0]):fail("BACKUP_UNVERIFIED")
    try:
        date=datetime.fromisoformat(r["date"].replace("Z","+00:00"))
        if date.tzinfo is None or not earliest<=date<=latest:fail("BACKUP_UNVERIFIED")
    except (KeyError,AttributeError,TypeError,ValueError,OverflowError):fail("BACKUP_UNVERIFIED")
    if r.get("type",r.get("backup_type","full")) not in ("full",None):fail("BACKUP_UNVERIFIED")
    return {"backup":slug,"verification":"exact_request_inventory","name":name,"date":date.astimezone(timezone.utc).isoformat(),"size_bytes":sizes[0],"failed_destinations":0,"archive_verified":False,"restore_verified":False}

def verify_reload(target,ws,prior):
    def check():
        observed=reload_state(target,ws)
        if observed!=prior:fail("WRITE_UNVERIFIED")
        return observed
    return retry_read(check)

def reconcile(record,receipt,ws=None,now=None,read=None):
    """Reconcile only an already durable uncertain intent. No write transport."""
    ws=ws or _exchange; now=now or datetime.now(timezone.utc)
    op=record["operation"]; action=op["action"]; id=record["id"]
    if action=="backup_full":
        # Old versions did not retain the service response. Exact random name,
        # bounded plan window and inventory evidence allow recovery nevertheless.
        expiry=datetime.fromtimestamp(record["expires"],timezone.utc)
        expected=receipt.get("backup") if isinstance(receipt,dict) else None
        return named_backup(id,ws,expiry-timedelta(seconds=360),min(now+timedelta(seconds=60),expiry+timedelta(minutes=10)),expected)
    if not isinstance(receipt,dict) or receipt.get("accepted") is not True:return None
    if action==backup_operations.ACTION:
        expiry=datetime.fromtimestamp(record["expires"],timezone.utc)
        return backup_operations.verify(op,op["prior"],id,receipt,ws,expiry-timedelta(seconds=360),min(now+timedelta(seconds=60),expiry+timedelta(minutes=10)))
    if action==template_operations.ACTION:return template_operations.verify(op,op["prior"],receipt,ws,read or read_core)
    if action==group_operations.ACTION:return group_operations.verify(op,op["prior"],receipt,ws,read or read_core)
    if action in lifecycle_operations.ACTIONS:return lifecycle_operations.verify(op,op["prior"],receipt,ws)
    if action in helper_operations.ACTIONS:return helper_operations.verify(op,op["prior"],receipt,ws)
    if action=="dashboard_patch":return dashboard_patch.verify(op,receipt,ws)
    if action=="native_config_patch":
        import config_editor
        from core_reads import request
        return config_editor.patch_verify(op,receipt,read or request)
    if action in ("app_install","app_uninstall"):return verify_app_lifecycle(op,op["prior"],ws)
    if action in ("marketplace_install","marketplace_uninstall"):
        return verify_marketplace(op,op["prior"],ws)
    if action in UPDATE_MARKER_ACTIONS:return verify_update_marker(op,op["prior"],ws,read or read_core)
    if action in ("install_update","install_latest_update"):
        return verify_update(op,op["prior"],ws,read or read_core)
    if action in ("app_start","app_stop"):
        a=app_state(op["target"],ws,readback=True)
        if a["state"]!=("started" if action=="app_start" else "stopped") or a["version"]!=op["prior"]["version"]:return None
        return {**a,"restart_verified":False}
    if action=="reload_integration" and receipt.get("require_restart") is False:
        prior=op.get("prior")
        if not isinstance(prior,dict):return None
        if "identity" in prior:
            a=reload_state(op["target"],ws)
            return a if a==prior else None
        # Older accepted receipts retain their original weaker readback.
        # They cannot authorize a fresh reload under the new contract.
        a=integration_state(op["target"],ws)
        if a["state"]!="loaded" or a["domain"]!=prior.get("domain"):return None
        return a
    # Stable state alone cannot establish that a restart/restore actually happened.
    return None

def dispatch(args,id,ws=_exchange,send=post,now=None,receipt=lambda value:None,prior=None,read=None):
    """Call only after durable intent and approval. Never retry transport failures."""
    op=parse(args); action=op["action"]; started=now or datetime.now(timezone.utc)
    if not identifier(id,PLAN):fail("INVALID_ARGUMENTS")
    if action=="ssh_maintenance":
        from ssh_transport import run_maintenance
        if prior is None or inspect(op,ws,send,now,read)!=prior:fail("STATE_CHANGED")
        observed=run_maintenance(op["target"],prior)
        receipt({"accepted":True,"transport":"ssh"})
        return "uncertain",observed
    if action==backup_operations.ACTION:return backup_operations.dispatch(op,prior,id,ws,receipt,retry_read,started)
    if action==template_operations.ACTION:return template_operations.dispatch(op,prior,ws,send,read or read_core,receipt,retry_read)
    if action==group_operations.ACTION:return group_operations.dispatch(op,prior,ws,send,read or read_core,receipt,retry_read)
    if action in lifecycle_operations.ACTIONS:return lifecycle_operations.dispatch(op,prior,ws,receipt,retry_read)
    if action in helper_operations.ACTIONS:return helper_operations.dispatch(op,prior,ws,receipt,retry_read)
    if action=="dashboard_patch":return dashboard_patch.dispatch(op,prior,ws,receipt,retry_read)
    if action=="native_config_patch":
        import config_editor
        from core_reads import request
        return config_editor.patch_dispatch(op,prior,read or request,send,receipt,retry_read)
    if action in ("app_install","app_uninstall"):
        if prior is None or inspect_app_lifecycle(op,ws)!=prior:fail("STATE_CHANGED")
        if action=="app_install":
            result=supervisor_data(ws("supervisor/api",{"endpoint":"/store/addons/"+op["target"]+"/install","method":"post","data":{"background":True}}))
            job=result.get("job_id")
            if not isinstance(job,str) or not PLAN.fullmatch(job):fail("WRITE_UNVERIFIED")
            receipt({"accepted":True,"job_id":job})
        else:
            ws("supervisor/api",{"endpoint":"/addons/"+op["target"]+"/uninstall","method":"post","data":{"remove_config":False},"timeout":60})
            receipt({"accepted":True})
        return "done",retry_read(lambda:verify_app_lifecycle(op,prior,ws))
    if action in ("marketplace_install","marketplace_uninstall"):
        if prior is None or inspect(op,ws,send,now,read)!=prior:fail("STATE_CHANGED")
        if action=="marketplace_install":
            ws("marketplace/repository/install",{"repository":op["target"],"version":op["version"],"confirm_replace_built_in":False})
        else:
            ws("marketplace/repository/uninstall",{"repository":op["target"]})
        receipt({"accepted":True})
        return "done",retry_read(lambda:verify_marketplace(op,prior,ws))
    if action in UPDATE_MARKER_ACTIONS:
        if prior is None or inspect_update_marker(op,ws,read or read_core)!=prior:fail("STATE_CHANGED")
        # Native services do not accept a version pin. Recheck immediately
        # before dispatch and verify exact identity/versions/marker afterward.
        service="skip" if action=="skip_update" else "clear_skipped"
        send("services/update/"+service,{"entity_id":op["target"]})
        receipt({"accepted":True})
        return "done",retry_read(lambda:verify_update_marker(op,prior,ws,read or read_core))
    if action in ("install_update","install_latest_update"):
        # Latest-only mode is a separate explicitly approved operation, not
        # an automatic fallback. The version is an expectation, not a pin.
        if prior is None or inspect(op,ws,send,now,read)!=prior:fail("STATE_CHANGED")
        payload={"entity_id":op["target"]}
        if action=="install_update":payload["version"]=op["version"]
        if op["backup"]:payload["backup"]=True
        send("services/update/install",payload,timeout=90)
        receipt({"accepted":True})
        return "done",retry_read(lambda:verify_update(op,prior,ws,read or read_core))
    if action=="backup_full":
        if prior!="valid" or inspect(op,ws,send,now,read)!=prior:fail("STATE_CHANGED")
        v=send("services/hassio/backup_full?return_response",{"name":"HA Control "+id},timeout=90)
        response=v.get("service_response") if isinstance(v,dict) else None
        slug=response.get("backup") if isinstance(response,dict) else None
        if not identifier(slug,SLUG):fail("BACKUP_UNVERIFIED")
        receipt({"accepted":True,"backup":slug})
        return "done",retry_read(lambda:named_backup(id,ws,started-timedelta(seconds=60),(now or datetime.now(timezone.utc))+timedelta(seconds=60),slug))
    if action.startswith("app_"):
        if prior is None or inspect(op,ws,send,now,read)!=prior:fail("STATE_CHANGED")
        send("services/hassio/addon_"+action[4:],{"addon":op["target"]})
        receipt({"accepted":True})
        observed=verify_app_state(op["target"],"stopped" if action=="app_stop" else "started",ws)
        if prior is not None and observed["version"]!=prior["version"]:fail("WRITE_UNVERIFIED")
        return ("uncertain" if action=="app_restart" else "done"),{**observed,"restart_verified":False}
    if action=="reload_integration":
        if prior is None or inspect(op,ws,send,now,read)!=prior:fail("STATE_CHANGED")
        result=send("config/config_entries/entry/"+op["target"]+"/reload",{})
        if not isinstance(result,dict) or type(result.get("require_restart")) is not bool:fail("WRITE_UNVERIFIED")
        evidence={"accepted":True,"require_restart":result["require_restart"]}
        receipt(evidence)
        if evidence["require_restart"]:return "uncertain",None
        return "done",verify_reload(op["target"],ws,prior)
    if action=="restore_full":
        # Recheck both exact metadata snapshots after the journal intent is saved.
        # Old pending plans without this evidence must be prepared and approved anew.
        if prior is None or inspect_restore(op,ws,now or datetime.now(timezone.utc))!=prior:fail("STATE_CHANGED")
        send("services/hassio/restore_full",{"slug":op["target"]},timeout=90)
        receipt({"accepted":True})
        return "uncertain",{"request_accepted":True,"restore_verified":False,"recovery_backup":op["recovery_backup"]}
    if prior!="valid" or inspect(op,ws,send,now,read)!=prior:fail("STATE_CHANGED")
    send("services/homeassistant/restart",{})
    receipt({"accepted":True})
    return "uncertain",{"request_accepted":True,"restart_verified":False}
