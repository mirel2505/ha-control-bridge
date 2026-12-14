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
def updates(raw):
    entries=rows(raw)
    counts={"available":0,"not_available":0,"unknown":0,"unavailable":0,"other":0}
    progress={"active":0,"inactive":0,"unverified":0}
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
        attrs=row.get("attributes")
        v=attrs.get("in_progress") if isinstance(attrs,dict) else None
        if state in ("unknown","unavailable"):kind="unverified"
        elif v is True or type(v) in (int,float) and 0<v<=100:kind="active"
        elif v is False or type(v) in (int,float) and v==0:kind="inactive"
        else:kind="unverified"
        progress[kind]+=1
    return {"total":len(seen),"counts":counts,"progress":progress,"installation_verified":False}
def maintenance_read(args,ws,read):
    if set(args)!={"dataset","category"} or args["dataset"]!="maintenance_audit" or args["category"] not in ("backups","updates"):
        raise BridgeError("INVALID_ARGUMENTS")
    category=args["category"]
    result=backups(ws("backup/info",{})) if category=="backups" else updates(read("states"))
    return {"dataset":"maintenance_audit","result":{"category":category,**result},"filtered":True,"scope":"native_maintenance_metadata"}
