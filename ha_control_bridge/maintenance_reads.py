"""Read-only maintenance summary; no raw backup, agent or entity data."""
from datetime import datetime, timezone
import math
import re
from bridge import BridgeError

LIMIT=50000
def fail():raise BridgeError("INVALID_UPSTREAM_RESPONSE")
def stamp(value):
    if not isinstance(value,str) or len(value)>40 or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)",value):return None
    try:return datetime.fromisoformat(value.replace("Z","+00:00")).astimezone(timezone.utc).isoformat()
    except (ValueError,OverflowError):return None
def rows(value):
    if not isinstance(value,list) or len(value)>LIMIT or any(not isinstance(r,dict) for r in value):fail()
    return value
def latest(a,b):
    if a is None:return b
    if b is None:return a
    return max(a,b,key=datetime.fromisoformat)
def backups(raw):
    if not isinstance(raw,dict):fail()
    entries=rows(raw.get("backups"))
    counts={"reported_stored":0,"reported_destination_failure":0,"unverified_metadata":0}
    seen=set()
    latest_stored=None
    for row in entries:
        ident=row.get("backup_id",row.get("slug"))
        if not isinstance(ident,str) or not 1<=len(ident)<=180 or ident in seen:fail()
        seen.add(ident)
        failed=row.get("failed_agent_ids")
        agents=row.get("agents")
        date=stamp(row.get("date"))
        if isinstance(failed,list) and len(failed)<=100 and failed and all(isinstance(v,str) for v in failed):
            kind="reported_destination_failure"
        elif failed==[] and isinstance(agents,dict) and 1<=len(agents)<=100 and all(isinstance(v,dict) and type(v.get("size")) is int and v["size"]>0 for v in agents.values()) and date is not None:
            kind="reported_stored"
            latest_stored=latest(latest_stored,date)
        else:kind="unverified_metadata"
        counts[kind]+=1
    errors=raw.get("agent_errors")
    error_count=len(errors) if isinstance(errors,dict) and len(errors)<=100 else None
    return {"total":len(entries),"counts":counts,"latest_reported_stored":latest_stored,
        "agent_error_count":error_count,
        **{k:stamp(raw.get(k)) for k in ("last_attempted_automatic_backup","last_completed_automatic_backup","next_automatic_backup","next_automatic_backup_additional")},
        "archive_verified":False,"restore_verified":False}
def update_details(state,attrs):
    # Core exposes a bool and optional percentage; legacy integer progress
    # (including 0) represents an active operation, not a completed install.
    if state not in ("on","off") or not isinstance(attrs,dict):
        return "unverified","unverified","unverified"
    v=attrs.get("in_progress")
    pct=attrs.get("update_percentage")
    valid_pct=pct is None or type(pct) in (int,float) and math.isfinite(pct) and 0<=pct<=100
    if not valid_pct:progress="unverified"
    elif v is True:progress="active"
    elif v is False:progress="inactive" if pct is None else "unverified"
    elif type(v) is int and 0<=v<=100 and (pct is None or pct==v):progress="active"
    else:progress="unverified"
    auto=attrs.get("auto_update")
    automatic="automatic" if auto is True else "manual" if auto is False else "unverified"
    installed=attrs.get("installed_version");latest_version=attrs.get("latest_version");skipped=attrs.get("skipped_version")
    versions=all(isinstance(x,str) and 1<=len(x)<=120 for x in (installed,latest_version))
    if not versions or "skipped_version" not in attrs:marker="unverified"
    elif skipped is None:marker="not_skipped"
    elif isinstance(skipped,str) and skipped==latest_version and skipped!=installed and state=="off":marker="skipped"
    else:marker="unverified"
    return progress,automatic,marker

def updates(raw):
    entries=rows(raw)
    counts={"available":0,"not_available":0,"unknown":0,"unavailable":0,"other":0}
    progress={"active":0,"inactive":0,"unverified":0}
    policy={k:0 for k in ("automatic","manual","unverified")}
    markers={k:0 for k in ("skipped","not_skipped","unverified")}
    seen=set()
    for row in entries:
        ident=row.get("entity_id")
        if not isinstance(ident,str):fail()
        if not ident.startswith("update."):continue
        if not re.fullmatch(r"update\.[a-z0-9_]{1,150}",ident) or ident in seen:fail()
        seen.add(ident)
        state=row.get("state")
        if not isinstance(state,str):fail()
        counts[{"on":"available","off":"not_available","unknown":"unknown","unavailable":"unavailable"}.get(state,"other")]+=1
        kind,automatic,marker=update_details(state,row.get("attributes"))
        progress[kind]+=1
        policy[automatic]+=1
        markers[marker]+=1
    return {"total":len(seen),"counts":counts,"progress":progress,"policy":policy,"markers":markers,"installation_verified":False}
def apps(raw):
    # Supervisor v1 /addons returns installed entries, not the store catalog.
    # The native transport already unwraps the envelope; also accept an
    # explicit successful legacy envelope, never a failed or ambiguous one.
    if not isinstance(raw,dict):fail()
    if "result" in raw:
        if raw["result"]!="ok" or not isinstance(raw.get("data"),dict):fail()
        raw=raw["data"]
    entries=rows(raw.get("addons"))
    counts={k:0 for k in ("started","stopped","transitioning","error","unverified")}
    updates={k:0 for k in ("available","not_available","unverified")}
    management={k:0 for k in ("system_managed","user_managed","unverified")}
    catalog={k:0 for k in ("available","unavailable","unverified")}
    attachment={k:0 for k in ("attached","detached","unverified")}
    seen=set()
    for row in entries:
        slug=row.get("slug")
        if not isinstance(slug,str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}",slug) or slug in seen:fail()
        seen.add(slug)
        state=row.get("state")
        if state in ("started","stopped","error"):kind=state
        elif state in ("startup","stopping"):kind="transitioning"
        else:kind="unverified"
        counts[kind]+=1
        value=row.get("update_available")
        updates["available" if value is True else "not_available" if value is False else "unverified"]+=1
        value=row.get("system_managed")
        management["system_managed" if value is True else "user_managed" if value is False else "unverified"]+=1
        value=row.get("available")
        catalog["available" if value is True else "unavailable" if value is False else "unverified"]+=1
        value=row.get("detached")
        attachment["detached" if value is True else "attached" if value is False else "unverified"]+=1
    return {"total":len(entries),"counts":counts,"updates":updates,"management":management,
            "catalog":catalog,"attachment":attachment,"health_verified":False,"operation_verified":False}

def retention_config(raw):
    # Core backup/config/info includes private creation settings (including
    # credentials in some versions). Project only explicit policy metadata.
    if not isinstance(raw,dict) or not isinstance(raw.get("config"),dict):fail()
    config=raw["config"]
    def retention(value):
        if not isinstance(value,dict) or set(value)!={"copies","days"}:fail()
        if any(v is not None and (type(v) is not int or not 1<=v<=2147483647) for v in value.values()):fail()
        return {"copies":value["copies"],"days":value["days"]}
    global_policy=retention(config.get("retention"))
    agents=config.get("agents")
    create=config.get("create_backup")
    automatic=config.get("automatic_backups_configured")
    if not isinstance(agents,dict) or len(agents)>100 or not isinstance(create,dict) or type(automatic) is not bool:fail()
    enabled=create.get("agent_ids")
    if not isinstance(enabled,list) or len(enabled)>100 or any(not isinstance(a,str) or not 1<=len(a)<=180 for a in enabled) or len(set(enabled))!=len(enabled):fail()
    counts={"inherits_global":0,"custom_limited":0,"custom_unlimited":0,"unverified":0}
    for agent in enabled:
        row=agents.get(agent)
        if not isinstance(row,dict) or "retention" not in row:
            counts["unverified"]+=1
        elif row["retention"] is None:counts["inherits_global"]+=1
        else:
            policy=retention(row["retention"])
            counts["custom_unlimited" if all(v is None for v in policy.values()) else "custom_limited"]+=1
    return {"total":len(enabled),"counts":counts,"global_retention":global_policy,
            "automatic_backups_configured":automatic,"deletion_verified":False}

def maintenance_read(args,ws,read):
    if set(args)!={"dataset","category"} or args["dataset"]!="maintenance_audit" or args["category"] not in ("backups","updates","apps","backup_retention"):
        raise BridgeError("INVALID_ARGUMENTS")
    category=args["category"]
    if category=="backups":result=backups(ws("backup/info",{}))
    elif category=="updates":result=updates(read("states"))
    elif category=="apps":result=apps(ws("supervisor/api",{"endpoint":"/addons","method":"get"}))
    else:result=retention_config(ws("backup/config/info",{}))
    return {"dataset":"maintenance_audit","result":{"category":category,**result},"filtered":True,"scope":"native_maintenance_metadata"}
