"""Filtered administrative inventory. All commands are fixed and read-only."""
import math
import re
from bridge import BridgeError
from extended_read import safe_text, SECRET, REDACTED, page, paginate
from core_reads import local_ws, ADMIN_COMMANDS

REGISTRIES={
    "entities":("entity_id","device_id","area_id","config_entry_id","platform","name","original_name","disabled_by","hidden_by","entity_category","icon","labels"),
    "devices":("id","name","name_by_user","manufacturer","model","sw_version","hw_version","area_id","config_entries","disabled_by","via_device_id","labels"),
    "areas":("area_id","name","floor_id","icon","labels","temperature_entity_id","humidity_entity_id"),
    "floors":("floor_id","name","level","icon"),
    "labels":("label_id","name","icon","color"),
    "integrations":("entry_id","domain","title","state","disabled_by","source","version","minor_version"),
    "dashboards":("id","url_path","title","icon","mode","show_in_sidebar","require_admin"),
    "apps":("slug","name","version","version_latest","update_available","state","boot","auto_update","watchdog","ingress","ingress_panel","system_managed"),
    "backups":("backup_id","slug","name","date","backup_type","type","size","size_bytes","status","state"),
}
PRIMARY={"entities":"entity_id","devices":"id","areas":"area_id","floors":"floor_id","labels":"label_id","integrations":"entry_id","dashboards":"id","apps":"slug"}
SUPERVISOR={
    "supervisor":"/supervisor/info","os":"/os/info","hardware":"/host/info",
    "resources":"/core/stats","supervisor_resources":"/supervisor/stats","apps":"/addons",
}
SUPERVISOR_FIELDS=("version","version_latest","update_available","arch","machine","operating_system","kernel","board","boot","cpu_percent","memory_usage","memory_limit","memory_percent","network_tx","network_rx","blk_read","blk_write")
DASH_FIELDS=frozenset(("title","type","path","icon","entity","entities","cards","views","sections","badges","header","footer","name","show_name","show_icon","show_state","columns","square","max_columns","visible","state_color","layout","view_layout","grid_options","rows","column_span"))
DATASETS=tuple(REGISTRIES)+tuple(k for k in SUPERVISOR if k!="apps")+("dashboard_config",)
DASH_ID=re.compile(r"[a-z0-9_-]{1,80}\Z")
IDENTIFIER=re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,179}\Z")

def scalar(v):
    if v is None or type(v) is bool:return v
    if type(v) in (int,float):return v if math.isfinite(v) else None
    if isinstance(v,str):return safe_text(v)
    return REDACTED

def projection(row,fields):
    if not isinstance(row,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    result={}
    for key in fields:
        if key not in row:continue
        v=row[key]
        if key in {"labels","config_entries"}:
            if not isinstance(v,list) or len(v)>1000:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            result[key]=[scalar(x) for x in v]
        else:result[key]=scalar(v)
    return result

def dashboard_projection(value,depth=0,budget=None):
    if budget is None:budget=[6000]
    budget[0]-=1
    if budget[0]<0 or depth>18:raise BridgeError("RESPONSE_TOO_LARGE")
    if isinstance(value,list):
        if len(value)>1000:raise BridgeError("RESPONSE_TOO_LARGE")
        return [dashboard_projection(v,depth+1,budget) for v in value]
    if isinstance(value,dict):
        return {k:dashboard_projection(v,depth+1,budget) for k,v in value.items() if k in DASH_FIELDS}
    return scalar(value)

def response_data(value):
    if not isinstance(value,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    if value.get("result")=="error":raise BridgeError("ADMIN_READ_FAILED")
    data=value.get("data",value)
    if not isinstance(data,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    return data

def admin_read(settings,args,ws=local_ws):
    if not settings.get("extended_read") or settings.get("read_scope")!="all":
        raise BridgeError("OPERATION_NOT_ALLOWED")
    if not isinstance(args,dict) or not isinstance(args.get("dataset"),str) or args["dataset"] not in DATASETS:
        raise BridgeError("INVALID_ARGUMENTS")
    dataset=args["dataset"]
    offset,limit=page(args,("dataset","dashboard") if dataset=="dashboard_config" else ("dataset",))
    if dataset=="dashboard_config":
        dashboard=args.get("dashboard")
        if dashboard is not None and (not isinstance(dashboard,str) or not DASH_ID.fullmatch(dashboard) or SECRET.search(dashboard)):
            raise BridgeError("INVALID_ARGUMENTS")
        data=ws(ADMIN_COMMANDS[dataset],{"url_path":dashboard})
        if not isinstance(data,dict) or not isinstance(data.get("views"),list):
            raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        return {"dataset":dataset,"dashboard":dashboard,"result":dashboard_projection(data),"filtered":True}
    if dataset in SUPERVISOR:
        data=response_data(ws("supervisor/api",{"endpoint":SUPERVISOR[dataset],"method":"get"}))
        if dataset!="apps":
            return {"dataset":dataset,"result":projection(data,SUPERVISOR_FIELDS)}
        data=data.get("addons")
    else:
        data=ws(ADMIN_COMMANDS[dataset],{})
    if dataset=="backups":
        if not isinstance(data,dict) or not isinstance(data.get("backups"),list):
            raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        rows=data["backups"]
    else:rows=data
    if not isinstance(rows,list) or len(rows)>50000:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    safe=[]
    for row in rows:
        projected=projection(row,REGISTRIES[dataset])
        key=PRIMARY.get(dataset)
        if key:
            identifier=projected.get(key)
            if not isinstance(identifier,str) or not IDENTIFIER.fullmatch(identifier) or SECRET.search(identifier):
                # Registry rows for sensitive-named identifiers are excluded.
                continue
        else:
            identifier=projected.get("backup_id") or projected.get("slug")
            if not isinstance(identifier,str) or not IDENTIFIER.fullmatch(identifier) or SECRET.search(identifier):
                continue
            # Only aggregate backup sizes; agent identifiers and URLs stay local.
            agents=row.get("agents")
            if isinstance(agents,dict):
                sizes=[a.get("size") for a in agents.values() if isinstance(a,dict)]
                if sizes and all(type(x) is int and x>=0 and x==sizes[0] for x in sizes):
                    projected["size_bytes"]=sizes[0]
            failed=row.get("failed_agent_ids")
            if isinstance(failed,list):projected["failed_destinations"]=len(failed)
        safe.append(projected)
    return {"dataset":dataset,**paginate(safe,offset,limit),"filtered":True}
