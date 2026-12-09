"""Filtered administrative inventory. All commands are fixed and read-only."""
import hashlib
import json
import math
import re
from bridge import BridgeError
from extended_read import safe_text, SECRET, REDACTED, page, paginate
from core_reads import local_ws, ADMIN_COMMANDS, request
from bridge import ALL_ENTITY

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
DETAIL_DATASETS=("entities","devices","areas","floors","labels")
PRIMARY={"entities":"entity_id","devices":"id","areas":"area_id","floors":"floor_id","labels":"label_id","integrations":"entry_id","dashboards":"id","apps":"slug"}
SUPERVISOR={
    "supervisor":"/supervisor/info","os":"/os/info","hardware":"/host/info",
    "resources":"/core/stats","supervisor_resources":"/supervisor/stats","apps":"/addons",
}
SUPERVISOR_FIELDS=("version","version_latest","update_available","arch","machine","operating_system","kernel","board","boot","cpu_percent","memory_usage","memory_limit","memory_percent","network_tx","network_rx","blk_read","blk_write")
DASH_FIELDS=frozenset(("title","type","path","icon","entity","entities","cards","views","sections","badges","header","footer","name","show_name","show_icon","show_state","columns","square","max_columns","visible","state_color","layout","view_layout","grid_options","rows","column_span"))
HELPER_TYPES=("input_number","input_boolean","input_datetime","input_select","input_button","input_text","timer","counter","schedule")
HELPER_PLATFORMS=frozenset((*HELPER_TYPES,"group","template","utility_meter","integration","derivative","threshold","statistics","min_max"))
HELPER_FIELDS=("id","name","icon","min","max","step","mode","unit_of_measurement","device_class","has_date","has_time","duration","restore","initial","initial_state","options")
ENERGY_FIELDS=frozenset(("energy_sources","device_consumption","device_consumption_water","type","name","flow_from","flow_to","stat_energy_from","stat_energy_to","stat_cost","stat_compensation","stat_consumption","stat_rate","entity_energy_price","entity_energy_price_from","entity_energy_price_to","number_energy_price","number_energy_price_from","number_energy_price_to","cost_adjustment_day","config_entry_solar_forecast","included_in_stat"))
CONFIG_FIELDS=frozenset(("id","alias","mode","max","max_exceeded","initial_state","trigger","triggers","condition","conditions","action","actions","sequence","platform","entity_id","device_id","domain","type","event_type","from","to","above","below","for","hours","minutes","seconds","at","before","after","weekday","enabled","service","target","data","value","temperature","hvac_mode","brightness","percentage","option","state","delay","choose","default","if","then","else","parallel","repeat","count","while","until","name","entities"))
CONFIG_ID=re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,149}\Z")
DATASETS=tuple(REGISTRIES)+tuple(k for k in SUPERVISOR if k!="apps")+("dashboard_config","helpers","helper_configs","energy","automation_config","script_config","scene_config","catalog_snapshot")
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

def filtered_tree(value,fields,depth=0,budget=None,scene_entities=False):
    if budget is None:budget=[6000]
    budget[0]-=1
    if budget[0]<0 or depth>18:raise BridgeError("RESPONSE_TOO_LARGE")
    if isinstance(value,list):
        if len(value)>1000:raise BridgeError("RESPONSE_TOO_LARGE")
        return [filtered_tree(v,fields,depth+1,budget) for v in value]
    if isinstance(value,dict):
        if scene_entities:
            return {k:filtered_tree(v,fields,depth+1,budget) for k,v in value.items()
                    if ALL_ENTITY.fullmatch(k) and not SECRET.search(k) and k.split(".")[0] not in {"input_text","text","notify","conversation"}}
        return {k:filtered_tree(v,fields,depth+1,budget,scene_entities=k=="entities" and fields is CONFIG_FIELDS and isinstance(v,dict))
                for k,v in value.items() if k in fields}
    if isinstance(value,str) and ("{{" in value or "{%" in value or "{#" in value):return REDACTED
    return scalar(value)

def entity_configuration(dataset,entity,ws,read):
    domain=dataset.removesuffix("_config")
    if not isinstance(entity,str) or not ALL_ENTITY.fullmatch(entity) or not entity.startswith(domain+".") or SECRET.search(entity):
        raise BridgeError("INVALID_ARGUMENTS")
    entry=ws(ADMIN_COMMANDS["entity_detail"],{"entity_id":entity})
    # The registry unique ID is the configuration key, not the current
    # entity slug. In particular, renamed scripts must not use a guessed key.
    platform="homeassistant" if domain=="scene" else domain
    if not isinstance(entry,dict) or entry.get("entity_id")!=entity or entry.get("platform")!=platform:
        raise BridgeError("CONFIG_ID_UNVERIFIED")
    identifier=entry.get("unique_id")
    if not isinstance(identifier,str) or not CONFIG_ID.fullmatch(identifier) or SECRET.search(identifier):
        raise BridgeError("CONFIG_ID_UNVERIFIED")
    if domain=="script" and not re.fullmatch(r"[a-z0-9_]+",identifier):
        raise BridgeError("CONFIG_ID_UNVERIFIED")
    data=read("config/"+domain+"/config/"+identifier)
    if not isinstance(data,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    if domain in {"automation","scene"} and data.get("id")!=identifier:raise BridgeError("CONFIG_ID_UNVERIFIED")
    return {"dataset":dataset,"entity_id":entity,"config_id":identifier,"result":filtered_tree(data,CONFIG_FIELDS),"filtered":True,"editable":False}

def response_data(value):
    if not isinstance(value,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    if value.get("result")=="error":raise BridgeError("ADMIN_READ_FAILED")
    data=value.get("data",value)
    if not isinstance(data,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    return data

def catalog_snapshot(ws,read):
    """Bounded, filtered metadata snapshot. No state values or raw config hashes."""
    def digest(value):
        return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
    def identifier(value,pattern=IDENTIFIER):
        return isinstance(value,str) and pattern.fullmatch(value) and not SECRET.search(value)
    def rows(value):
        if not isinstance(value,list) or len(value)>4000 or any(not isinstance(row,dict) for row in value):
            raise BridgeError("CATALOG_SNAPSHOT_UNVERIFIED")
        return value
    def indexed(value,key,pattern=IDENTIFIER):
        out={}
        for row in rows(value):
            v=row.get(key)
            if not isinstance(v,str) or not v:raise BridgeError("CATALOG_SNAPSHOT_UNVERIFIED")
            if not identifier(v,pattern):continue
            if v in out:raise BridgeError("CATALOG_SNAPSHOT_UNVERIFIED")
            out[v]=row
        return out
    registry=indexed(ws(ADMIN_COMMANDS["entities"],{}),"entity_id",ALL_ENTITY)
    runtime=indexed(read("states"),"entity_id",ALL_ENTITY)
    devices=indexed(ws(ADMIN_COMMANDS["devices"],{}),"id")
    entries=indexed(ws(ADMIN_COMMANDS["integrations"],{}),"entry_id")
    config=read("config")
    if not isinstance(config,dict) or not isinstance(config.get("components"),list) or len(config["components"])>5000 or any(not isinstance(x,str) for x in config["components"]):
        raise BridgeError("CATALOG_SNAPSHOT_UNVERIFIED")
    result=[];seen=set()
    def add(category,key,id,name,meta):
        identity=digest([category,key])
        if identity in seen or len(result)>=3000:raise BridgeError("CATALOG_SNAPSHOT_UNVERIFIED")
        seen.add(identity)
        label=safe_text(name) if isinstance(name,str) else None
        result.append({"category":category,"key":identity,"id":id,"name":label,"metadata":digest(meta)})
    for id in sorted(set(registry)|set(runtime)):
        row=registry.get(id,{})
        attrs=runtime.get(id,{}).get("attributes",{})
        if not isinstance(attrs,dict):raise BridgeError("CATALOG_SNAPSHOT_UNVERIFIED")
        stable=row.get("id")
        key=["registry",stable] if isinstance(stable,str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,180}",stable) else ["entity",id]
        name=row.get("name") or row.get("original_name") or attrs.get("friendly_name")
        meta={**projection(row,tuple(k for k in REGISTRIES["entities"] if k not in ("entity_id","name","original_name"))),
              **projection(attrs,("device_class","state_class","unit_of_measurement","supported_features"))}
        add("entities",key,id,name,meta)
        if id.startswith("automation."):add("automations",key,id,name,meta)
    for id,row in sorted(devices.items()):
        add("devices",id,id,row.get("name_by_user") or row.get("name"),projection(row,tuple(k for k in REGISTRIES["devices"] if k not in ("id","name","name_by_user"))))
    for id,row in sorted(entries.items()):
        add("integrations",["entry",id],id,row.get("title"),projection(row,tuple(k for k in REGISTRIES["integrations"] if k not in ("entry_id","title"))))
    for component in sorted(set(config["components"])):
        if identifier(component):add("integrations",["component",component],component,component,{"kind":"loaded_component"})
    return {"dataset":"catalog_snapshot","items":result,"filtered":True,"scope":"filtered_metadata_only","automation_configs_included":False}

def admin_read(settings,args,ws=local_ws,read=request):
    if not settings.get("extended_read") or settings.get("read_scope")!="all":
        raise BridgeError("OPERATION_NOT_ALLOWED")
    if not isinstance(args,dict) or not isinstance(args.get("dataset"),str) or args["dataset"] not in DATASETS:
        raise BridgeError("INVALID_ARGUMENTS")
    dataset=args["dataset"]
    if dataset=="catalog_snapshot":
        if set(args)!={"dataset"}:raise BridgeError("INVALID_ARGUMENTS")
        return catalog_snapshot(ws,read)
    extra={"dashboard_config":("dashboard",),"helper_configs":("helper_type",),"automation_config":("entity_id",),"script_config":("entity_id",),"scene_config":("entity_id",)}
    if dataset in DETAIL_DATASETS:extra[dataset]=("registry_id",)
    offset,limit=page(args,("dataset",*extra.get(dataset,())))
    lookup=args.get("registry_id")
    if "registry_id" in args and (not isinstance(lookup,str) or not IDENTIFIER.fullmatch(lookup) or SECRET.search(lookup) or dataset=="entities" and not ALL_ENTITY.fullmatch(lookup) or "offset" in args or "limit" in args):
        raise BridgeError("INVALID_ARGUMENTS")
    if dataset in {"automation_config","script_config","scene_config"}:
        return entity_configuration(dataset,args.get("entity_id"),ws,read)
    if dataset=="energy":
        data=ws(ADMIN_COMMANDS["energy"],{})
        if not isinstance(data,dict) or not isinstance(data.get("energy_sources"),list):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        return {"dataset":dataset,"result":filtered_tree(data,ENERGY_FIELDS),"filtered":True}
    if dataset=="helper_configs":
        kind=args.get("helper_type")
        if not isinstance(kind,str) or kind not in HELPER_TYPES:raise BridgeError("INVALID_ARGUMENTS")
        data=ws(ADMIN_COMMANDS[kind+"_configs"],{})
        if not isinstance(data,list) or len(data)>50000:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        safe=[]
        for row in data:
            if not isinstance(row,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            identifier=row.get("id")
            if not isinstance(identifier,str) or not IDENTIFIER.fullmatch(identifier) or SECRET.search(identifier):continue
            fields=("id","name","min","max","mode") if kind=="input_text" else HELPER_FIELDS
            projected=projection(row,tuple(k for k in fields if k!="options"))
            if kind=="input_select" and isinstance(row.get("options"),list):
                if len(row["options"])>1000:raise BridgeError("RESPONSE_TOO_LARGE")
                projected["options"]=[scalar(x) for x in row["options"]]
            safe.append(projected)
        return {"dataset":dataset,"helper_type":kind,**paginate(safe,offset,limit),"filtered":True}
    if dataset=="helpers":
        data=ws(ADMIN_COMMANDS["entities"],{})
        if not isinstance(data,list) or len(data)>50000:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        rows=[projection(row,REGISTRIES["entities"]) for row in data if isinstance(row,dict) and (row.get("platform") in HELPER_PLATFORMS or str(row.get("entity_id","")).split(".")[0] in HELPER_PLATFORMS)]
        rows=[row for row in rows if isinstance(row.get("entity_id"),str) and ALL_ENTITY.fullmatch(row["entity_id"]) and not SECRET.search(row["entity_id"])]
        return {"dataset":dataset,**paginate(rows,offset,limit),"filtered":True}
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
        if lookup is None or identifier==lookup:safe.append(projected)
    if lookup is not None:
        if len(safe)!=1:raise BridgeError("REGISTRY_ID_UNVERIFIED")
        return {"dataset":dataset,"registry_id":lookup,"result":safe[0],"filtered":True}
    return {"dataset":dataset,**paginate(safe,offset,limit),"filtered":True}
