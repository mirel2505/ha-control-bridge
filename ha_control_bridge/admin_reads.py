"""Filtered administrative inventory. All commands are fixed and read-only."""
import hashlib
import json
import math
import re
from bridge import BridgeError
from extended_read import safe_text, SECRET, REDACTED, page, paginate
from core_reads import local_ws, ADMIN_COMMANDS, request, STAT_ID, MASKED, instant, stamp
from datetime import datetime, timezone, date
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from extended_read import DOMAIN, entity_details
from bridge import ALL_ENTITY
from supervisor_log_reads import read_log_sample

REGISTRIES={
    "entities":("entity_id","device_id","area_id","config_entry_id","platform","name","original_name","disabled_by","hidden_by","entity_category","icon","labels"),
    "devices":("id","name","name_by_user","manufacturer","model","sw_version","hw_version","area_id","config_entries","disabled_by","via_device_id","labels"),
    "areas":("area_id","name","floor_id","icon","labels","temperature_entity_id","humidity_entity_id","occupancy_entity_id"),
    "floors":("floor_id","name","level","icon"),
    "labels":("label_id","name","icon","color"),
    "integrations":("entry_id","domain","title","state","disabled_by","source","version","minor_version","supports_options","supports_reconfigure","supports_unload","supports_remove_device"),
    "dashboards":("id","url_path","title","icon","mode","show_in_sidebar","require_admin"),
    "apps":("slug","name","version","version_latest","update_available","state","boot","auto_update","watchdog","ingress","ingress_panel","system_managed"),
    "system_log":("name","level","count","timestamp","first_occurred","has_exception"),
    "repairs":("domain","issue_id","severity","ignored","is_fixable","breaks_in_ha_version","created"),
    "statistics_metadata":("statistic_id","name","source","unit_class","statistics_unit_of_measurement","display_unit_of_measurement","mean_type","has_mean","has_sum"),
    "blueprints":("domain","path","name","status","min_version"),
    "backups":("backup_id","slug","name","date","backup_type","type","size","size_bytes","status","state"),
}
DETAIL_DATASETS=("entities","devices","areas","floors","labels")
# Negotiated metadata: older clients keep their original response shape.
REVISION_DATASETS=frozenset((*DETAIL_DATASETS,"dashboards","apps","helpers","helper_configs","registry_search","marketplace_repositories","app_store"))
REVISION_ARGS=("include_catalog_sha256","catalog_sha256")
PRIMARY={"entities":"entity_id","devices":"id","areas":"area_id","floors":"floor_id","labels":"label_id","integrations":"entry_id","dashboards":"id","apps":"slug"}
SUPERVISOR={
    "supervisor":"/supervisor/info","os":"/os/info","hardware":"/host/info",
    "resources":"/core/stats","supervisor_resources":"/supervisor/stats","apps":"/addons",
}
SUPERVISOR_FIELDS=("version","version_latest","update_available","arch","machine","operating_system","kernel","board","boot","cpu_percent","memory_usage","memory_limit","memory_percent","network_tx","network_rx","blk_read","blk_write")
DASH_FIELDS=frozenset(("title","type","path","icon","entity","entities","cards","views","sections","badges","header","footer","name","show_name","show_icon","show_state","columns","square","max_columns","visible","state_color","layout","view_layout","grid_options","rows","column_span","subview","show_icon_and_title","hours_to_show","show_names","label_position","logarithmic_scale","min_y_axis","max_y_axis","fit_y_data","expand_legend","min","max","needle","graph","detail","color"))
HELPER_TYPES=("input_number","input_boolean","input_datetime","input_select","input_button","input_text","timer","counter","schedule")
HELPER_PLATFORMS=frozenset((*HELPER_TYPES,"group","template","utility_meter","integration","derivative","threshold","statistics","min_max"))
HELPER_FIELDS=("id","name","icon","min","max","minimum","maximum","step","mode","unit_of_measurement","device_class","has_date","has_time","duration","restore","initial","initial_state","options")
ENERGY_FIELDS=frozenset(("energy_sources","device_consumption","device_consumption_water","type","name","flow_from","flow_to","stat_energy_from","stat_energy_to","stat_cost","stat_compensation","stat_consumption","stat_rate","entity_energy_price","entity_energy_price_from","entity_energy_price_to","number_energy_price","number_energy_price_from","number_energy_price_to","cost_adjustment_day","config_entry_solar_forecast","included_in_stat"))
CONFIG_FIELDS=frozenset(("id","alias","mode","max","max_exceeded","initial_state","trigger","triggers","condition","conditions","action","actions","sequence","platform","entity_id","device_id","domain","type","event_type","from","to","not_from","not_to","above","below","attribute","match","continue_on_error","for","hours","minutes","seconds","at","before","after","weekday","enabled","service","target","data","value","temperature","hvac_mode","brightness","percentage","option","state","delay","days","milliseconds","timeout","continue_on_timeout","wait_for_trigger","stop","error","choose","default","if","then","else","parallel","repeat","count","while","until","name","entities"))
CONFIG_ID=re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,149}\Z")
DATASETS=tuple(REGISTRIES)+tuple(k for k in SUPERVISOR if k!="apps")+("dashboard_config","dashboard_resources","helpers","helper_configs","energy","automation_config","script_config","scene_config","catalog_snapshot","trace_list","trace_detail","system_health","config_flows","integration_catalog","blueprint_detail","todo_items","local_clock","registry_search","live_context","action_search","supervisor_log_sample","marketplace_repositories","app_store","supervisor_access","health_audit","entity_dependencies","dashboard_references","maintenance_audit")
DASH_ID=re.compile(r"[a-z0-9_-]{1,80}\Z")
IDENTIFIER=re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,179}\Z")

def scalar(v):
    if v is None or type(v) is bool:return v
    if type(v) in (int,float):return v if math.isfinite(v) else None
    if isinstance(v,str):return safe_text(v)
    return REDACTED

# Preserve only identities in the explicit registry schema, not arbitrary opaque strings.
NATIVE_REGISTRY_ID=re.compile(r"(?:[a-f0-9]{32}|[0-9A-HJKMNP-TV-Z]{26})\Z",re.I)
def registry_identity(value,key):
    if not isinstance(value,str) or SECRET.search(value):return None
    if key in ("entity_id","temperature_entity_id","humidity_entity_id","occupancy_entity_id"):
        return value if ALL_ENTITY.fullmatch(value) else None
    if key in ("device_id","via_device_id","config_entry_id","entry_id","config_entries"):
        return value if NATIVE_REGISTRY_ID.fullmatch(value) or IDENTIFIER.fullmatch(value) and safe_text(value)!=REDACTED else None
    if key in ("id","area_id","floor_id","label_id","labels","slug"):
        return value if NATIVE_REGISTRY_ID.fullmatch(value) or IDENTIFIER.fullmatch(value) and safe_text(value)!=REDACTED else None
    return None

def registry_projection(row,fields):
    result=projection(row,fields)
    for k in ("entity_id","temperature_entity_id","humidity_entity_id","occupancy_entity_id","device_id","via_device_id","config_entry_id","entry_id","id","area_id","floor_id","label_id","slug"):
        if k not in result:continue
        v=registry_identity(row[k],k)
        if v is not None:result[k]=v
    for k in ("labels","config_entries"):
        if k in result:result[k]=[registry_identity(x,k) or scalar(x) for x in row[k]]
    return result

def projection(row,fields):
    if not isinstance(row,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    result={}
    for key in fields:
        if key not in row:continue
        v=row[key]
        if key in {"labels","config_entries"}:
            if not isinstance(v,list) or len(v)>1000:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            result[key]=[scalar(x) for x in v]
        elif key in ("supports_options","supports_reconfigure","supports_unload","supports_remove_device"):
            if type(v) is bool:result[key]=v
        else:result[key]=scalar(v)
    return result

def dashboard_projection(value,depth=0,budget=None,coverage=None):
    if budget is None:budget=[6000]
    budget[0]-=1
    if budget[0]<0 or depth>18:raise BridgeError("RESPONSE_TOO_LARGE")
    if isinstance(value,list):
        if len(value)>1000:raise BridgeError("RESPONSE_TOO_LARGE")
        return [dashboard_projection(v,depth+1,budget,coverage) for v in value]
    if isinstance(value,dict):
        result={k:dashboard_projection(v,depth+1,budget,coverage) for k,v in value.items() if k in DASH_FIELDS}
        # Only the exact read-only card action is disclosed. Never expose
        # service data, navigation paths or custom event payloads.
        from dashboard_patch import safe_tap,safe_card_mod,DISPLAY_FIELDS,FIELDS,display_value,single_child_card,typed_display_projection
        from visual_data import visual_field,visual_value,custom_kind,dashboard_visual_leaf_root,visual_partial
        child=single_child_card(value)
        if child is not None:result["card"]=dashboard_projection(child,depth+1,budget,coverage)
        kind=value.get("type")
        if kind=="sections" and isinstance(value.get("header"),dict) and isinstance(result.get("header"),dict):
            position=value["header"].get("badges_position")
            if position in ("top","bottom"):
                budget[0]-=1
                if budget[0]<0 or depth+2>18:raise BridgeError("RESPONSE_TOO_LARGE")
                result["header"]["badges_position"]=position
        if kind=="sections" and type(value.get("dense_section_placement")) is bool:
            budget[0]-=1
            if budget[0]<0 or depth+1>18:raise BridgeError("RESPONSE_TOO_LARGE")
            result["dense_section_placement"]=value["dense_section_placement"]
        if isinstance(kind,str):
            for field,kinds in DISPLAY_FIELDS.items():
                if kind in kinds and field in value and display_value(field,value[field]):
                    cost=1+len(value[field]) if isinstance(value[field],(dict,list)) else 1
                    budget[0]-=cost
                    if budget[0]<0 or depth+(2 if isinstance(value[field],(dict,list)) else 1)>18:raise BridgeError("RESPONSE_TOO_LARGE")
                    result[field]=value[field]
        # Reuse the typed patch grammar only for bounded, literal display values.
        for field,option in typed_display_projection(value).items():
            budget[0]-=1
            if budget[0]<0 or depth+1>18:raise BridgeError("RESPONSE_TOO_LARGE")
            result[field]=option
        if custom_kind(kind):
            if coverage is not None:coverage["custom_card_nodes"]+=1
            for field,option in value.items():
                if field in result or not visual_field(field):continue
                if field in DISPLAY_FIELDS:
                    if not display_value(field,option):continue
                elif field in FIELDS:continue
                elif not visual_value(option):
                    if not dashboard_visual_leaf_root(field):continue
                    option=visual_partial(option)
                    if option is None:continue
                    if coverage is not None:coverage["partial_visual_fields"]+=1
                # The shared grammar bounds the complete or filtered subtree to 48 nodes.
                budget[0]-=48
                if budget[0]<0 or depth+4>18:raise BridgeError("RESPONSE_TOO_LARGE")
                result[field]=option
        if safe_tap(value.get("tap_action")):
            budget[0]-=2
            if budget[0]<0 or depth+2>18:raise BridgeError("RESPONSE_TOO_LARGE")
            result["tap_action"]={"action":value["tap_action"]["action"]}
        if safe_card_mod(value.get("card_mod")):
            budget[0]-=2
            if budget[0]<0 or depth+2>18:raise BridgeError("RESPONSE_TOO_LARGE")
            result["card_mod"]={"style":value["card_mod"]["style"]}
        if coverage is not None:
            coverage["omitted_fields"]+=sum(k not in result for k in value)
        return result
    projected=scalar(value)
    if coverage is not None and projected==REDACTED:coverage["filtered_markers"]+=1
    return projected

def dashboard_popup_layouts(raw):
    """Legacy shape for callers without an exact snapshot revision."""
    result=dashboard_popup_layouts_page(raw)
    result.pop("page")
    return result

def dashboard_popup_layouts_page(raw,offset=0,limit=16):
    """Page typed popup paths in deterministic order without exposing raw actions."""
    from dashboard_patch import parent_path_valid, popup_content, popup_options, single_child_card
    if type(offset) is not int or not 0<=offset<=4000 or type(limit) is not int or not 1<=limit<=16:raise BridgeError("INVALID_ARGUMENTS")
    items=[]
    budget=[1500]
    visited=eligible=0
    scan_limited=more=stop=False
    def walk(node,path):
        nonlocal visited,eligible,scan_limited,more,stop
        if stop or not isinstance(node,dict):return
        if visited>=3000 or len(path)>14:
            scan_limited=True
            return
        visited+=1
        if len(path)>=2 and (path[-2]=="cards" or path[-1]=="card"):
            try:content=popup_content(node)
            except BridgeError:content=None
            if content is not None:
                popup_path=path+["popup"]
                if not parent_path_valid(popup_path):
                    scan_limited=True
                else:
                    eligible+=1
                    if eligible>offset:
                        if len(items)>=limit:
                            more=stop=True
                            return
                        remaining=budget.copy()
                        try:
                            projected=dashboard_projection(content,budget=remaining)
                            options=popup_options(node)
                            if options:
                                remaining[0]-=len(options)+1
                                if remaining[0]<0:raise BridgeError("RESPONSE_TOO_LARGE")
                        except BridgeError:
                            # Retry the first unreturned item on the next page.
                            # An item that cannot fit alone is an explicit scan limit,
                            # not a silently skipped popup.
                            more=bool(items)
                            scan_limited=scan_limited or not more
                            stop=True
                            return
                        budget[0]=remaining[0]
                        items.append({"path":popup_path,"content":projected,**({"options":options} if options else {})})
                    # Walk skipped hosts too, so nested popup ordinals remain stable.
                    walk(content,popup_path)
        child=single_child_card(node)
        if child is not None:
            child_path=path+["card"]
            if parent_path_valid(child_path):walk(child,child_path)
            else:scan_limited=True
        for key in (("views",) if not path else ("cards","sections","badges")):
            children=node.get(key)
            if not isinstance(children,list):continue
            if len(children)>1000:scan_limited=True
            for i,child in enumerate(children[:1000]):
                if stop:break
                if visited>=3000:
                    scan_limited=True
                    break
                walk(child,path+[key,i])
    walk(raw,[])
    next_offset=offset+len(items) if more and items and offset+len(items)<=4000 else None
    if more and next_offset is None:scan_limited=True
    return {"scope":"typed_tap_action_popup","items":items,"truncated":next_offset is not None or scan_limited,
            "page":{"offset":offset,"limit":limit,"next_offset":next_offset,"scan_limited":scan_limited}}

def time_pattern_read_fields(node):
    """Native literal schedule metadata only; independent of write eligibility."""
    if not isinstance(node,dict) or ("trigger" in node)==("platform" in node) or node.get("trigger",node.get("platform"))!="time_pattern":
        return {}
    result={}
    for field,maximum in (("hours",23),("minutes",59),("seconds",59)):
        v=node.get(field)
        if type(v) is int and 0<=v<=maximum:
            result[field]=v
        elif isinstance(v,str) and (v=="*" or re.fullmatch(r"/[1-9][0-9]?",v) and int(v[1:])<=maximum):
            result[field]=v
    return result

def filtered_tree(value,fields,depth=0,budget=None,scene_entities=False,coverage=None):
    if budget is None:budget=[6000]
    budget[0]-=1
    if budget[0]<0 or depth>18:raise BridgeError("RESPONSE_TOO_LARGE")
    if isinstance(value,list):
        if len(value)>1000:raise BridgeError("RESPONSE_TOO_LARGE")
        return [filtered_tree(v,fields,depth+1,budget,coverage=coverage) for v in value]
    if isinstance(value,dict):
        if scene_entities:
            result={k:filtered_tree(v,fields,depth+1,budget,coverage=coverage) for k,v in value.items()
                    if ALL_ENTITY.fullmatch(k) and not SECRET.search(k) and k.split(".")[0] not in {"input_text","text","notify","conversation"}}
        else:
            result={k:filtered_tree(v,fields,depth+1,budget,scene_entities=k=="entities" and fields is CONFIG_FIELDS and isinstance(v,dict),coverage=coverage)
                    for k,v in value.items() if k in fields}
        if fields is CONFIG_FIELDS and not scene_entities:
            # Values already visited above; restore only the typed native
            # literal from the fixed field, not arbitrary slash-prefixed text.
            for field,option in time_pattern_read_fields(value).items():
                if field in result:
                    if coverage is not None and result[field]==REDACTED:
                        coverage["redacted_values"]-=1
                    result[field]=option
        if coverage is not None:coverage["omitted_fields"]+=len(value)-len(result)
        return result
    if isinstance(value,str) and ("{{" in value or "{%" in value or "{#" in value):result=REDACTED
    else:result=scalar(value)
    if coverage is not None and result==REDACTED:coverage["redacted_values"]+=1
    return result

def entity_configuration(dataset,entity,ws,read,candidate_args=None):
    domain=dataset.removesuffix("_config")
    if not isinstance(entity,str) or not ALL_ENTITY.fullmatch(entity) or not entity.startswith(domain+".") or SECRET.search(entity):
        raise BridgeError("INVALID_ARGUMENTS")
    entry=ws(ADMIN_COMMANDS["entity_detail"],{"entity_id":entity})
    # The registry unique ID is the configuration key, not the current
    # entity slug. In particular, renamed scripts must not use a guessed key.
    platform="homeassistant" if domain=="scene" else domain
    if not isinstance(entry,dict) or entry.get("entity_id")!=entity:
        raise BridgeError("CONFIG_ID_UNVERIFIED")
    actual_platform=entry.get("platform")
    if actual_platform!=platform:
        if safe_identifier(actual_platform,DOMAIN):raise BridgeError("CONFIG_PROVIDER_UNSUPPORTED")
        raise BridgeError("CONFIG_ID_UNVERIFIED")
    identifier=entry.get("unique_id")
    if not isinstance(identifier,str) or not CONFIG_ID.fullmatch(identifier) or SECRET.search(identifier):
        raise BridgeError("CONFIG_ID_UNVERIFIED")
    if domain=="script" and not re.fullmatch(r"[a-z0-9_]+",identifier):
        raise BridgeError("CONFIG_ID_UNVERIFIED")
    return config_projection(dataset,identifier,read("config/"+domain+"/config/"+identifier),entity,candidate_args)

def exact_config_projection(dataset,identifier,read,candidate_args=None):
    # Fixed native read route, explicitly supplied ID, never a guessed entity slug.
    domain=dataset.removesuffix("_config")
    if domain not in ("automation","script") or not isinstance(identifier,str) or not re.fullmatch(r"[a-z0-9_][a-z0-9_-]{0,119}",identifier) or SECRET.search(identifier) or (domain=="script" and not re.fullmatch(r"[a-z0-9_]+",identifier)):
        raise BridgeError("INVALID_ARGUMENTS")
    return config_projection(dataset,identifier,read("config/"+domain+"/config/"+identifier),candidate_args=candidate_args)

def config_projection(dataset,identifier,data,entity=None,candidate_args=None):
    domain=dataset.removesuffix("_config")
    if not isinstance(data,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    identity_bound=domain in {"automation","scene"}
    if identity_bound and (not isinstance(identifier,str) or not CONFIG_ID.fullmatch(identifier) or SECRET.search(identifier) or data.get("id")!=identifier):raise BridgeError("CONFIG_ID_UNVERIFIED")
    coverage={"scope":"bridge_filter_pass","omitted_fields":0,"redacted_values":0}
    # The root ID has already been checked against the exact native identity.
    # Keep it separate from generic free-text filtering; nested IDs stay filtered.
    result=filtered_tree({k:v for k,v in data.items() if k!="id"} if identity_bound else data,CONFIG_FIELDS,coverage=coverage)
    if identity_bound:result["id"]=identifier
    if domain in ("automation","script"):
        from config_editor import patch_value
        for field in ("description","icon") if domain=="script" else ("description",):
            if field not in data:continue
            try:patch_value(domain,[field],data[field])
            except BridgeError:continue
            result[field]=data[field]
            coverage["omitted_fields"]-=1
        ref=data.get("use_blueprint")
        if isinstance(ref,dict) and blueprint_path(ref.get("path")):
            inputs=ref.get("input")
            if isinstance(inputs,dict) and len(inputs)<=100:
                result["blueprint_reference"]={"path":ref["path"],"input_count":len(inputs)}
    patch_meta={}
    if domain in ("automation","script"):
        from config_editor import patch_digest,patch_target,patch_candidates_page
        reason="target_unsupported"
        try:
            patch_target(domain+":"+identifier)
            reason="blueprint_reference" if "use_blueprint" in data else "configuration_unsupported"
            revision=patch_digest(domain,identifier,data)
            reason="candidate_discovery_unverified"
            request=candidate_args or {}
            if "catalog_sha256" in request and request["catalog_sha256"]!=revision:raise BridgeError("CATALOG_CHANGED")
            candidates,candidate_page=patch_candidates_page(domain,data,request.get("offset",0),min(request.get("limit",40),40))
            reason="eligible_existing_fields" if candidates["items"] else ("discovery_truncated" if candidates["truncated"] else "no_eligible_fields")
            patch_meta={"configuration_sha256":revision,"patch_scope":"validated_existing_leaves","patch_candidates":candidates,"candidate_page":candidate_page}
        except BridgeError as e:
            if candidate_args or str(e)=="CATALOG_CHANGED":raise
        patch_meta["patch_diagnostic"]={"scope":"native_patch_eligibility","reason":reason,"authorization_checked":False}
    return {"dataset":dataset,"config_id":identifier,"result":result,"filtered":True,"editable":False,"projection_coverage":coverage,**({"entity_id":entity} if entity is not None else {"identity_source":"native_config_id","configuration_complete":False}),**patch_meta}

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
    coverage={}
    def indexed(value,key,source,pattern=IDENTIFIER):
        out={}
        data=rows(value)
        for row in data:
            v=row.get(key)
            if not isinstance(v,str) or not v:raise BridgeError("CATALOG_SNAPSHOT_UNVERIFIED")
            if not identifier(v,pattern):continue
            if v in out:raise BridgeError("CATALOG_SNAPSHOT_UNVERIFIED")
            out[v]=row
        coverage[source]={"observed":len(data),"accepted":len(out),"omitted":len(data)-len(out)}
        return out
    registry=indexed(ws(ADMIN_COMMANDS["entities"],{}),"entity_id","registry_entities",ALL_ENTITY)
    runtime=indexed(read("states"),"entity_id","runtime_entities",ALL_ENTITY)
    devices=indexed(ws(ADMIN_COMMANDS["devices"],{}),"id","devices")
    entries=indexed(ws(ADMIN_COMMANDS["integrations"],{}),"entry_id","integration_entries")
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
    identity_quality={"registry_key":0,"registry_without_key":0,"runtime_only":0}
    for id in sorted(set(registry)|set(runtime)):
        row=registry.get(id,{})
        attrs=runtime.get(id,{}).get("attributes",{})
        if not isinstance(attrs,dict):raise BridgeError("CATALOG_SNAPSHOT_UNVERIFIED")
        stable=row.get("id")
        has_stable=isinstance(stable,str) and bool(re.fullmatch(r"[a-zA-Z0-9_-]{1,180}",stable))
        key=["registry",stable] if has_stable else ["entity",id]
        identity_quality["registry_key" if has_stable else "registry_without_key" if id in registry else "runtime_only"]+=1
        name=row.get("name") or row.get("original_name") or attrs.get("friendly_name")
        meta={**projection(row,tuple(k for k in REGISTRIES["entities"] if k not in ("entity_id","name","original_name"))),
              **projection(attrs,("device_class","state_class","unit_of_measurement","supported_features"))}
        add("entities",key,id,name,meta)
        if id.startswith("automation."):add("automations",key,id,name,meta)
    for id,row in sorted(devices.items()):
        add("devices",id,id,row.get("name_by_user") or row.get("name"),projection(row,tuple(k for k in REGISTRIES["devices"] if k not in ("id","name","name_by_user"))))
    for id,row in sorted(entries.items()):
        add("integrations",["entry",id],id,row.get("title"),projection(row,tuple(k for k in REGISTRIES["integrations"] if k not in ("entry_id","title"))))
    components=set(config["components"])
    accepted=0
    for component in sorted(components):
        if identifier(component):
            add("integrations",["component",component],component,component,{"kind":"loaded_component"})
            accepted+=1
    coverage["loaded_components"]={"observed":len(components),"accepted":accepted,"omitted":len(components)-accepted}
    return {"dataset":"catalog_snapshot","items":result,"filtered":True,"scope":"filtered_metadata_only","automation_configs_included":False,"identity_coverage":{"sources":coverage,"effective_complete":False},"identity_quality":{"entities":identity_quality,"stable_rename_verified":False}}

ERROR_STATES=frozenset(("setup_error","migration_error","setup_retry","failed_unload"))
ENTRY_STATES=ERROR_STATES|{"loaded","not_loaded","setup_in_progress","unload_in_progress"}
BLUEPRINT_DOMAINS=("automation","script","template")
PATH_PART=re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}\Z")

def safe_identifier(value,pattern=IDENTIFIER):
    return isinstance(value,str) and bool(pattern.fullmatch(value)) and not SECRET.search(value) and safe_text(value)==value

def domain_filter(args):
    domains=args.get("domains")
    if "domains" in args and (not isinstance(domains,list) or not 1<=len(domains)<=30 or any(not safe_identifier(d,DOMAIN) for d in domains) or len(set(domains))!=len(domains)):
        raise BridgeError("INVALID_ARGUMENTS")
    return domains

def rows_checked(data):
    if not isinstance(data,list) or len(data)>50000 or any(not isinstance(row,dict) for row in data):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    return data

def diagnostics_list(dataset,args,ws,offset,limit):
    safe=[];seen=set()
    if dataset=="repairs":
        domains=domain_filter(args)
        severity=args.get("severity")
        ignored=args.get("include_ignored",False)
        if ("severity" in args and severity not in ("critical","error","warning")) or type(ignored) is not bool:raise BridgeError("INVALID_ARGUMENTS")
        data=ws(ADMIN_COMMANDS[dataset],{})
        if not isinstance(data,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        for row in rows_checked(data.get("issues")):
            domain,id=row.get("domain"),row.get("issue_id")
            if not safe_identifier(domain,DOMAIN) or not safe_identifier(id):continue
            if row.get("severity") not in ("critical","error","warning") or type(row.get("ignored")) is not bool or type(row.get("is_fixable")) is not bool:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            if domains and domain not in domains or severity and row["severity"]!=severity or not ignored and row["ignored"]:continue
            key=(domain,id)
            if key in seen:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            seen.add(key)
            item=projection(row,REGISTRIES[dataset])
            if "created" in item and item["created"] is not None:item["created"]=stamp(instant(item["created"]))
            safe.append(item)
        safe.sort(key=lambda r:(r["domain"],r["issue_id"]))
    elif dataset=="statistics_metadata":
        query=args.get("query","")
        unit=args.get("unit_class")
        kind=args.get("statistic_type")
        if not isinstance(query,str) or len(query)>100 or SECRET.search(query) or ("unit_class" in args and not safe_identifier(unit,DOMAIN)) or ("statistic_type" in args and kind not in ("sum","mean")):raise BridgeError("INVALID_ARGUMENTS")
        for row in rows_checked(ws(ADMIN_COMMANDS[dataset],{"statistic_type":kind} if kind else {})):
            id=row.get("statistic_id")
            if not safe_identifier(id,STAT_ID) or id.split(".")[0] in MASKED:continue
            if type(row.get("has_sum")) is not bool:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            mean=row.get("mean_type")
            if mean is None:
                if type(row.get("has_mean")) is not bool:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
                mean=1 if row["has_mean"] else 0
            if type(mean) is not int or mean not in (0,1,2):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            if kind=="sum" and not row["has_sum"] or kind=="mean" and mean==0:continue
            if unit and row.get("unit_class")!=unit:continue
            name=safe_text(row.get("name")) if isinstance(row.get("name"),str) else None
            if query.casefold() not in id.casefold() and query.casefold() not in (name or "").casefold():continue
            if id in seen:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            seen.add(id)
            item=projection(row,REGISTRIES[dataset])
            item["mean_type"]=mean
            safe.append(item)
        safe.sort(key=lambda r:r["statistic_id"])
    else:
        domain=args.get("domain","automation")
        if domain not in BLUEPRINT_DOMAINS:raise BridgeError("INVALID_ARGUMENTS")
        data=ws(ADMIN_COMMANDS[dataset],{"domain":domain})
        if not isinstance(data,dict) or len(data)>50000:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        for path,row in sorted(data.items()):
            if not isinstance(path,str) or len(path)>240 or SECRET.search(path) or not path.endswith((".yaml",".yml")) or any(not PATH_PART.fullmatch(p) or p in (".","..") for p in path.split("/")):continue
            if not isinstance(row,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            if "error" in row:
                safe.append({"domain":domain,"path":path,"status":"invalid"})
                continue
            meta=row.get("metadata")
            if not isinstance(meta,dict) or meta.get("domain")!=domain or not isinstance(meta.get("name"),str):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            item={"domain":domain,"path":path,"name":safe_text(meta["name"]),"status":"available"}
            if isinstance(meta.get("homeassistant"),dict) and isinstance(meta["homeassistant"].get("min_version"),str):
                item["min_version"]=safe_text(meta["homeassistant"]["min_version"])
            safe.append(item)
    return {"dataset":dataset,**paginate(safe,offset,limit),"filtered":True}

RUN_ID=re.compile(r"[a-f0-9]{32}\Z")
TRACE_ID=re.compile(r"((?:automation|script)\.[a-z0-9_]{1,150}):([a-f0-9]{32})\Z")
STEP_PATH=re.compile(r"[a-z0-9_]+(?:/[a-z0-9_]+){0,30}\Z")
EXECUTIONS=("finished","error","aborted","cancelled","failed_conditions","condition_failed","stopped","running","not_triggered")

def trace_path(value):
    if value is None:return None
    if isinstance(value,str) and len(value)<=240 and STEP_PATH.fullmatch(value) and not SECRET.search(value):return value
    return None

def trace_summary(row,entity,domain,item):
    if not isinstance(row,dict) or row.get("domain")!=domain or row.get("item_id")!=item or not isinstance(row.get("run_id"),str) or not RUN_ID.fullmatch(row["run_id"]):raise BridgeError("TRACE_ID_UNVERIFIED")
    ts=row.get("timestamp")
    if not isinstance(ts,dict) or not isinstance(ts.get("start"),str):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    start=instant(ts["start"])
    finish=instant(ts["finish"]) if ts.get("finish") is not None else None
    if finish is not None and finish<start:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    state=row.get("state")
    execution=row.get("script_execution")
    return {"trace_id":entity+":"+row["run_id"],"start":stamp(start),"finish":stamp(finish) if finish is not None else None,
            "state":state if state in ("running","stopped") else None,"script_execution":execution if execution in EXECUTIONS else None,
            "last_step":trace_path(row.get("last_step")),"has_error":bool(row.get("error")),"not_triggered":row.get("not_triggered") is True}

def read_trace(dataset,args,ws):
    if dataset=="trace_list":
        if set(args)!={"dataset","entity_id"}:raise BridgeError("INVALID_ARGUMENTS")
        entity=args["entity_id"]
        run=None
    else:
        if set(args)!={"dataset","trace_id"} or not isinstance(args["trace_id"],str):raise BridgeError("INVALID_ARGUMENTS")
        match=TRACE_ID.fullmatch(args["trace_id"])
        if not match:raise BridgeError("INVALID_ARGUMENTS")
        entity,run=match.groups()
    if not isinstance(entity,str) or not re.fullmatch(r"(automation|script)\.[a-z0-9_]{1,150}",entity) or SECRET.search(entity):raise BridgeError("INVALID_ARGUMENTS")
    domain=entity.split(".")[0]
    entry=ws(ADMIN_COMMANDS["entity_detail"],{"entity_id":entity})
    if not isinstance(entry,dict) or entry.get("entity_id")!=entity or entry.get("platform")!=domain or not safe_identifier(entry.get("unique_id"),CONFIG_ID):raise BridgeError("TRACE_ID_UNVERIFIED")
    item=entry["unique_id"]
    params={"domain":domain,"item_id":item}
    if run is None:
        data=rows_checked(ws(ADMIN_COMMANDS["trace_list"],params))
        if len(data)>200:raise BridgeError("RESPONSE_TOO_LARGE")
        traces=[trace_summary(r,entity,domain,item) for r in data]
        if len({r["trace_id"] for r in traces})!=len(traces):raise BridgeError("TRACE_ID_UNVERIFIED")
        return {"dataset":dataset,"entity_id":entity,"result":sorted(traces,key=lambda r:r["start"],reverse=True),"filtered":True,"scope":"trace_metadata_only"}
    raw=ws(ADMIN_COMMANDS["trace_detail"],{**params,"run_id":run})
    summary=trace_summary(raw,entity,domain,item)
    if summary["trace_id"]!=args["trace_id"]:raise BridgeError("TRACE_ID_UNVERIFIED")
    trace=raw.get("trace")
    if not isinstance(trace,dict) or len(trace)>500:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    steps=[]
    for path,elements in trace.items():
        valid=trace_path(path)
        if valid is None or not isinstance(elements,list):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        for step in elements:
            if len(steps)>=1000:raise BridgeError("RESPONSE_TOO_LARGE")
            if not isinstance(step,dict) or step.get("path")!=path or not isinstance(step.get("timestamp"),str):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            template_error=bool(step.get("template_errors"))
            steps.append({"path":valid,"timestamp":stamp(instant(step["timestamp"])),"has_error":bool(step.get("error")) or template_error,"has_result":"result" in step,"has_template_error":template_error})
    return {"dataset":dataset,"entity_id":entity,"trace_id":args["trace_id"],"result":{**summary,"steps":sorted(steps,key=lambda r:r["timestamp"])},"filtered":True,"scope":"trace_metadata_only"}

# Only the fixed terminal exception class is projected. No message, traceback,
# arguments, paths or source state are returned.
LOG_EXCEPTION_KINDS=["none","unknown","timeout","connection_refused","connection_reset","connection_error","http_error","dns_error","module_not_found","import_error","permission_error","file_not_found","json_error","template_error","config_not_ready","config_auth_failed","service_not_found","validation_error","type_error","value_error","key_error","attribute_error","runtime_error","os_error","ha_error"]
LOG_EXCEPTION_TYPES={"TimeoutError":"timeout","ConnectTimeout":"timeout","ReadTimeout":"timeout","ConnectionRefusedError":"connection_refused","ConnectionResetError":"connection_reset","ConnectionError":"connection_error","ClientConnectionError":"connection_error","ClientConnectorError":"connection_error","ClientResponseError":"http_error","HTTPError":"http_error","gaierror":"dns_error","NameResolutionError":"dns_error","ModuleNotFoundError":"module_not_found","ImportError":"import_error","PermissionError":"permission_error","FileNotFoundError":"file_not_found","JSONDecodeError":"json_error","TemplateError":"template_error","UndefinedError":"template_error","TemplateSyntaxError":"template_error","ConfigEntryNotReady":"config_not_ready","ConfigEntryAuthFailed":"config_auth_failed","ServiceNotFound":"service_not_found","ValidationError":"validation_error","TypeError":"type_error","ValueError":"value_error","KeyError":"key_error","AttributeError":"attribute_error","RuntimeError":"runtime_error","OSError":"os_error","HomeAssistantError":"ha_error"}
def log_exception_kind(value):
    if not value:return "none"
    if not isinstance(value,str) or len(value)>65536:return "unknown"
    lines=value.strip().splitlines()
    if not lines:return "unknown"
    match=re.fullmatch(r"(?:[A-Za-z_][A-Za-z0-9_]*\.)*([A-Za-z_][A-Za-z0-9_]*)(?::.*)?",lines[-1])
    return LOG_EXCEPTION_TYPES.get(match[1],"unknown") if match else "unknown"

def log_occurrence_summary(rows):
    """Counts of repeated native log entries, not an event stream or cause."""
    severity={k:0 for k in ("warning","error","critical")}
    for row in rows:
        severity[row["level"]]+=row["count"]
    total=sum(severity.values())
    if total>2**53-1:return None
    return {"scope":"filtered_log_matches","matched_rows":len(rows),
            "severity_occurrences":severity,"total_occurrences":total,
            "repeated_rows":sum(r["count"]>1 for r in rows),
            "exception_rows":sum(r["has_exception"] for r in rows),
            **({"exception_kind_counts":{k:sum(r["exception_kind"]==k for r in rows) for k in LOG_EXCEPTION_KINDS}} if all("exception_kind" in r for r in rows) else {}),
            "cause_confirmed":False,"complete":False}

def system_log(args,ws,offset,limit):
    level=args.get("level")
    logger=args.get("logger","")
    if ("level" in args and level not in ("warning","error","critical")) or not isinstance(logger,str) or len(logger)>100 or SECRET.search(logger) or ("include_traceback" in args and args["include_traceback"] is not False):raise BridgeError("INVALID_ARGUMENTS")
    safe=[]
    rows=rows_checked(ws(ADMIN_COMMANDS["system_log"],{}))
    filtered_name=0;filter_mismatch=0
    for row in rows:
        name=row.get("name")
        if not safe_identifier(name,re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,179}\Z")):
            filtered_name+=1;continue
        rowlevel=row.get("level")
        if not isinstance(rowlevel,str) or rowlevel.lower() not in ("warning","error","critical"):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        if level and rowlevel.lower()!=level or logger.casefold() not in name.casefold():
            filter_mismatch+=1;continue
        count=row.get("count")
        if type(count) is not int or count<1 or count>2**53-1:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        def log_time(v):
            if type(v) not in (int,float) or not math.isfinite(v):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            try:return datetime.fromtimestamp(v,tz=timezone.utc)
            except (ValueError,OverflowError,OSError):raise BridgeError("INVALID_UPSTREAM_RESPONSE") from None
        timestamp,first=log_time(row.get("timestamp")),log_time(row.get("first_occurred"))
        if first>timestamp:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        safe.append({"name":name,"level":rowlevel.lower(),"count":count,"timestamp":stamp(timestamp),"first_occurred":stamp(first),"has_exception":bool(row.get("exception")),"exception_kind":log_exception_kind(row.get("exception"))})
    safe.sort(key=lambda r:r["timestamp"],reverse=True)
    coverage={"source_rows":len(rows),"filtered_name":filtered_name,"filter_mismatch":filter_mismatch,"matched_rows":len(safe),"cause_confirmed":False,"complete":False}
    summary=log_occurrence_summary(safe)
    return {"dataset":"system_log",**paginate(safe,offset,limit),"filtered":True,"scope":"log_metadata_only","log_coverage":coverage,**({"occurrence_summary":summary} if summary is not None else {})}

def blueprint_path(path):
    return isinstance(path,str) and len(path)<=240 and not SECRET.search(path) and path.endswith((".yaml",".yml")) and all(PATH_PART.fullmatch(p) for p in path.split("/"))

def blueprint_detail(args,ws):
    if set(args)!={"dataset","domain","path"} or args["domain"] not in BLUEPRINT_DOMAINS or not blueprint_path(args["path"]):raise BridgeError("INVALID_ARGUMENTS")
    domain,path=args["domain"],args["path"]
    data=ws(ADMIN_COMMANDS["blueprints"],{"domain":domain})
    if not isinstance(data,dict) or len(data)>50000:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    row=data.get(path)
    if not isinstance(row,dict) or "error" in row:raise BridgeError("NOT_FOUND")
    meta=row.get("metadata")
    if not isinstance(meta,dict) or meta.get("domain")!=domain or not isinstance(meta.get("name"),str):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    inputs=meta.get("input",{})
    if not isinstance(inputs,dict) or len(inputs)>200:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    # Inspect only selector kinds and whether a default exists; no input values.
    def project_inputs(values,depth=0):
        if depth>1 or not isinstance(values,dict) or len(values)>200:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        out=[]
        for key,value in sorted(values.items()):
            if not safe_identifier(key,DOMAIN):continue
            if value is None:value={}
            if not isinstance(value,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            item={"key":key,"has_default":"default" in value}
            if isinstance(value.get("name"),str):item["name"]=safe_text(value["name"])
            selector=value.get("selector",{})
            if isinstance(selector,dict) and len(selector)==1:
                kind=next(iter(selector))
                if safe_identifier(kind,DOMAIN):item["selector_type"]=kind
            if "input" in value:item["inputs"]=project_inputs(value["input"],depth+1)
            out.append(item)
        return out
    result={"domain":domain,"path":path,"name":safe_text(meta["name"]),"inputs":project_inputs(inputs)}
    if isinstance(meta.get("homeassistant"),dict) and isinstance(meta["homeassistant"].get("min_version"),str):result["min_version"]=safe_text(meta["homeassistant"]["min_version"])
    return {"dataset":"blueprint_detail","domain":domain,"path":path,"result":result,"filtered":True,"scope":"blueprint_input_metadata"}

def config_flows(args,ws):
    offset,limit=page(args,("dataset","domain"))
    domain=args.get("domain")
    if "domain" in args and not safe_identifier(domain,DOMAIN):raise BridgeError("INVALID_ARGUMENTS")
    rows=[];seen=set()
    for row in rows_checked(ws(ADMIN_COMMANDS["config_flows"],{})):
        handler,flow=row.get("handler"),row.get("flow_id")
        if not safe_identifier(handler,DOMAIN):continue
        if domain and domain!=handler:continue
        context=row.get("context")
        if not isinstance(context,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        source=context.get("source")
        if source in ("user","reconfigure"):continue
        if not safe_identifier(source,DOMAIN) or not isinstance(flow,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}",flow):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        # No opaque flow ID, URL, context, data or credentials leave HA.
        if flow in seen:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        seen.add(flow)
        item={"domain":handler,"source":source}
        if safe_identifier(row.get("step_id"),DOMAIN):item["step_id"]=row["step_id"]
        rows.append(item)
    rows.sort(key=lambda r:(r["domain"],r["source"],r.get("step_id","")))
    return {"dataset":"config_flows",**paginate(rows,offset,limit),"filtered":True,"scope":"discovery_metadata_only"}

def catalog_revision(args,items):
    expected=args.get("catalog_sha256")
    if "catalog_sha256" in args and (not isinstance(expected,str) or not re.fullmatch(r"[a-f0-9]{64}",expected)):
        raise BridgeError("INVALID_ARGUMENTS")
    revision=schema_digest(items)
    if expected is not None and revision!=expected:raise BridgeError("CATALOG_CHANGED")
    return revision

def revision_metadata(args,items):
    if args.get("include_catalog_sha256") is True or "catalog_sha256" in args:
        return {"catalog_sha256":catalog_revision(args,items)}
    return {}

def revision_rows(args,rows,key):
    # Sort and check identities only for negotiated revision reads; keep
    # the ordering of legacy unbound pages unchanged.
    if args.get("include_catalog_sha256") is True or "catalog_sha256" in args:
        rows=sorted(rows,key=lambda row:row[key])
        if len({row[key] for row in rows})!=len(rows):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    return rows

def dashboard_resource_catalog(args,ws):
    """List only registered resource metadata; never fetch or return resource URLs."""
    offset,limit=page(args,("dataset","catalog_sha256"))
    if "catalog_sha256" in args and (not isinstance(args["catalog_sha256"],str) or not re.fullmatch(r"[a-f0-9]{64}",args["catalog_sha256"])):
        raise BridgeError("INVALID_ARGUMENTS")
    data=ws(ADMIN_COMMANDS["dashboard_resources"],{})
    if not isinstance(data,list) or len(data)>2000:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    groups={}
    for row in data:
        if not isinstance(row,dict) or not isinstance(row.get("url"),str) or not row["url"] or len(row["url"])>262144:
            raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        url=row["url"]
        kind=row.get("type")
        if not isinstance(kind,str) or not kind:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        kind=kind if kind in ("module","css","js","html") else "other"
        origin="other";package=None
        if url.startswith("/hacsfiles/"):
            origin="hacsfiles"
            match=re.match(r"^/hacsfiles/([a-zA-Z0-9][a-zA-Z0-9_-]{0,34})/[a-zA-Z0-9_-]",url)
            if match and safe_text(match[1])==match[1]:package=match[1]
        elif url.startswith("/local/"):origin="local"
        elif url.lower().startswith(("https://","http://","//")):origin="external"
        elif url.lower().startswith("data:"):origin="inline"
        key=(origin,package or "",kind)
        groups[key]=groups.get(key,0)+1
    items=[{"origin":origin,"package":package or None,"resource_type":kind,"resource_count":count}
           for (origin,package,kind),count in sorted(groups.items())]
    return {"dataset":"dashboard_resources",**paginate(items,offset,limit),"filtered":True,
            "scope":"registered_resource_metadata","catalog_sha256":catalog_revision(args,items),
            "frontend_load_verified":False}

def integration_catalog(args,ws):
    offset,limit=page(args,("dataset","query","category","catalog_sha256"))
    if "catalog_sha256" in args and (not isinstance(args["catalog_sha256"],str) or not re.fullmatch(r"[a-f0-9]{64}",args["catalog_sha256"])):
        raise BridgeError("INVALID_ARGUMENTS")
    query,category=args.get("query",""),args.get("category")
    if not isinstance(query,str) or len(query)>100 or SECRET.search(query) or ("category" in args and not safe_identifier(category,DOMAIN)) or not query.strip() and not category:raise BridgeError("INVALID_ARGUMENTS")
    data=ws(ADMIN_COMMANDS["integration_catalog"],{})
    if not isinstance(data,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    tables={}
    for section in ("core","custom"):
        group=data.get(section)
        if not isinstance(group,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        for kind in ("integration","helper"):
            entries=group.get(kind)
            if not isinstance(entries,dict) or len(entries)>10000:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            tables.setdefault(kind,{}).update(entries)
    candidates=[]
    for kind,entries in tables.items():
        for key,meta in entries.items():
            if not isinstance(meta,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            if kind=="helper" or "integration_type" in meta:candidates.append((key,meta,""))
            elif isinstance(meta.get("integrations"),dict):
                brand=safe_text(meta.get("name",key))
                candidates.extend((d,m,brand) for d,m in meta["integrations"].items())
            if len(candidates)>15000:raise BridgeError("RESPONSE_TOO_LARGE")
    matches={};words=query.casefold().replace("_"," ").split()
    for domain,meta,brand in candidates:
        if not safe_identifier(domain,DOMAIN):continue
        if not isinstance(meta,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        if meta.get("config_flow") is not True:continue
        name=safe_text(meta.get("name",domain))
        if name==REDACTED:name=domain
        categories=meta.get("categories",[])
        if not isinstance(categories,list) or len(categories)>100:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        categories=sorted(set(c for c in categories if safe_identifier(c,re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z0-9_]+){0,3}"))))
        if category and not any(c.split(".")[0]==category for c in categories):continue
        head=(domain+" "+name).casefold().replace("_"," ")
        if not all(word in head+" "+brand.casefold() for word in words):continue
        rank=0 if query.casefold() in (domain,name.casefold()) else 1 if all(w in head for w in words) else 2
        item={"domain":domain,"name":name,"categories":categories}
        if brand and brand!=REDACTED:item["brand"]=brand
        matches[domain]=(rank,name.casefold(),domain,item)
    result=[r[3] for r in sorted(matches.values(),key=lambda x:x[:3])]
    return {"dataset":"integration_catalog",**paginate(result,offset,limit),"filtered":True,"scope":"config_flow_catalog_untranslated","catalog_sha256":catalog_revision(args,result)}

def todo_items(args,ws,read):
    offset,limit=page(args,("dataset","entity_id","status"))
    entity=args.get("entity_id");status=args.get("status","needs_action")
    if not isinstance(entity,str) or not re.fullmatch(r"todo\.[a-z0-9_]{1,150}",entity) or SECRET.search(entity) or status not in ("needs_action","completed","all"):raise BridgeError("INVALID_ARGUMENTS")
    # Confirm the target exists and is available; no matching by arbitrary names.
    state=read("states/"+entity)
    if not isinstance(state,dict) or state.get("entity_id")!=entity or state.get("state") in (None,"unavailable","unknown"):raise BridgeError("ENTITY_NOT_ALLOWED")
    data=ws(ADMIN_COMMANDS["todo_items"],{"entity_id":entity})
    if not isinstance(data,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    result=[]
    for row in rows_checked(data.get("items")):
        current=row.get("status")
        if current not in ("needs_action","completed"):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        if status!="all" and status!=current:continue
        item={"status":current,"summary":safe_text(row["summary"]) if isinstance(row.get("summary"),str) else None}
        for field in ("due","completed"):
            if field not in row:continue
            v=row[field]
            if not isinstance(v,str):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            if field=="due" and re.fullmatch(r"\d{4}-\d\d-\d\d",v):
                try:item[field]=date.fromisoformat(v).isoformat()
                except ValueError:raise BridgeError("INVALID_UPSTREAM_RESPONSE") from None
            else:item[field]=stamp(instant(v))
        result.append(item)
    return {"dataset":"todo_items","entity_id":entity,**paginate(result,offset,limit),"filtered":True,"scope":"todo_summary_only"}

def local_clock(args,read,now=None):
    if set(args)!={"dataset"}:raise BridgeError("INVALID_ARGUMENTS")
    data=read("config")
    if not isinstance(data,dict) or not isinstance(data.get("time_zone"),str):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    tz=data["time_zone"]
    if len(tz)>100 or not re.fullmatch(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*",tz):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    try:local=(now or datetime.now(timezone.utc)).astimezone(ZoneInfo(tz))
    except (ZoneInfoNotFoundError,ValueError):raise BridgeError("INVALID_UPSTREAM_RESPONSE") from None
    return {"dataset":"local_clock","result":{"timestamp":local.isoformat(timespec="seconds"),"time_zone":tz},"filtered":True,"scope":"bridge_clock_ha_timezone"}

SEARCH_TYPES={"entity":"entities","device":"devices","area":"areas","floor":"floors","label":"labels","automation":"entities","script":"entities","scene":"entities"}
def search_text(value):
    return value.casefold().replace("_"," ") if isinstance(value,str) else ""

def registry_search(args,ws):
    offset,limit=page(args,("dataset","query","search_type","include_disabled",*REVISION_ARGS))
    query,kind,disabled=args.get("query"),args.get("search_type"),args.get("include_disabled",False)
    if not isinstance(query,str) or not query.strip() or len(query)>100 or SECRET.search(query) or ("search_type" in args and (not isinstance(kind,str) or kind not in SEARCH_TYPES)) or type(disabled) is not bool:raise BridgeError("INVALID_ARGUMENTS")
    wanted=[kind] if kind else ["entity","device","area","floor","label"]
    words=search_text(query).split()
    found=[];seen=set()
    for typ in wanted:
        dataset=SEARCH_TYPES[typ];key=PRIMARY[dataset]
        for row in rows_checked(ws(ADMIN_COMMANDS[dataset],{})):
            identifier=row.get(key)
            if not safe_identifier(identifier,ALL_ENTITY if dataset=="entities" else IDENTIFIER):continue
            if dataset=="entities" and typ in ("automation","script","scene") and not identifier.startswith(typ+"."):continue
            if not disabled and row.get("disabled_by") is not None:continue
            label=row.get("name_by_user") or row.get("name") or row.get("original_name")
            name=safe_text(label) if isinstance(label,str) else None
            if not all(word in search_text(identifier)+" "+search_text(name) for word in words):continue
            identity=(typ,identifier)
            if identity in seen:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            seen.add(identity)
            found.append({"type":typ,"id":identifier,"name":name,"disabled":row.get("disabled_by") is not None})
    found.sort(key=lambda r:(0 if search_text(r["id"])==search_text(query) or search_text(r["name"])==search_text(query) else 1,r["type"],r["id"]))
    return {"dataset":"registry_search",**paginate(found,offset,limit),"filtered":True,"scope":"registered_names_and_ids",**revision_metadata(args,found)}

def live_context(settings,args,ws,read):
    offset,limit=page(args,("dataset","name","domains","area"))
    if limit>50:raise BridgeError("INVALID_ARGUMENTS")
    domains=domain_filter(args)
    name,area=args.get("name"),args.get("area")
    for key,value in (("name",name),("area",area)):
        if key in args and (not isinstance(value,str) or not value.strip() or len(value)>100 or SECRET.search(value)):raise BridgeError("INVALID_ARGUMENTS")
    areas=None;entities={};devices={}
    if area is not None:
        areas=set()
        for row in rows_checked(ws(ADMIN_COMMANDS["areas"],{})):
            identifier=row.get("area_id");label=row.get("name")
            if safe_identifier(identifier) and (search_text(area)==search_text(identifier) or isinstance(label,str) and search_text(area)==search_text(safe_text(label))):areas.add(identifier)
        if len(areas)!=1:raise BridgeError("AREA_UNVERIFIED")
        for dataset,key,target in (("entities","entity_id",entities),("devices","id",devices)):
            for row in rows_checked(ws(ADMIN_COMMANDS[dataset],{})):
                identifier=row.get(key)
                if not safe_identifier(identifier,ALL_ENTITY if dataset=="entities" else IDENTIFIER):continue
                if identifier in target:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
                target[identifier]=row
    result=[];seen=set()
    for row in rows_checked(read("states")):
        identifier=row.get("entity_id")
        if not safe_identifier(identifier,ALL_ENTITY):continue
        if identifier in seen:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        seen.add(identifier)
        if domains and identifier.split(".")[0] not in domains:continue
        if areas is not None:
            reg=entities.get(identifier,{})
            area_id=reg.get("area_id") or devices.get(reg.get("device_id"),{}).get("area_id")
            if area_id not in areas:continue
        attrs=row.get("attributes",{})
        if not isinstance(attrs,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        label=safe_text(attrs.get("friendly_name"))
        if name and search_text(name) not in search_text(identifier) and search_text(name) not in search_text(label):continue
        result.append(entity_details(settings,{"entity_id":identifier},lambda _ :row))
    result.sort(key=lambda r:r["entity_id"])
    return {"dataset":"live_context",**paginate(result,offset,limit),"filtered":True,"scope":"bridge_authorized_runtime"}

def entity_filter_summary(config):
    """Bounded selector hints; never infer permission from partial filters."""
    fields=("domain","device_class","integration")
    legacy={k:config[k] for k in fields if k in config}
    if "filter" not in config and not legacy:return None
    if "filter" in config and legacy:raise ValueError("ambiguous selector filters")
    form="filter" if "filter" in config else "legacy"
    raw=config["filter"] if form=="filter" else legacy
    groups=raw if isinstance(raw,list) else [raw]
    if not 1<=len(groups)<=8 or any(not isinstance(g,dict) or len(g)>20 for g in groups):
        raise ValueError("invalid selector filters")
    complete=not any(k not in ("filter","multiple",*fields) for k in config)
    result=[]
    for group in groups:
        projected={}
        if any(k not in fields for k in group):complete=False
        for key in fields:
            if key not in group:continue
            val=group[key]
            if key=="integration":
                if not safe_identifier(val,DOMAIN):raise ValueError("invalid integration")
                projected[key]=val
            else:
                values=val if isinstance(val,list) else [val]
                if not 1<=len(values)<=8 or any(not safe_identifier(x,DOMAIN) for x in values) or len(set(values))!=len(values):
                    raise ValueError("invalid selector identifiers")
                projected[key]=values
        result.append(projected)
    return {"form":form,"groups":result,"complete":complete}

def action_selector(info):
    """Project selector metadata, never options, defaults or arbitrary values.
    Discovery is not complete validation or authorization.
    """
    if "selector" not in info:return {"selector_status":"not_advertised"}
    selector=info["selector"]
    if not isinstance(selector,dict) or len(selector)!=1:return {"selector_status":"unverified"}
    kind,config=next(iter(selector.items()))
    if not safe_identifier(kind,DOMAIN) or config is not None and not isinstance(config,dict):
        return {"selector_status":"unverified"}
    config=config or {}
    constraints={}
    if kind=="number":
        for key in ("min","max","step"):
            if key not in config:continue
            val=config[key]
            if key=="step" and val=="any":constraints[key]=val;continue
            if type(val) not in (int,float) or not -1e12<=val<=1e12 or not math.isfinite(val) or key=="step" and val<=0:
                return {"selector_status":"unverified"}
            constraints[key]=val
        if "min" in constraints and "max" in constraints and constraints["min"]>constraints["max"]:
            return {"selector_status":"unverified"}
    if kind in ("entity","device","area","floor","label","select"):
        for key in ("multiple","custom_value") if kind=="select" else ("multiple",):
            if key not in config:continue
            if type(config[key]) is not bool:return {"selector_status":"unverified"}
            constraints[key]=config[key]
    # Only fixed UI shape metadata, never raw choice values, labels, defaults,
    # text input types, filters, or arbitrary selector configuration.
    modes={"number":("box","slider"),"select":("list","dropdown","box"),"duration":("positive","signed","offset")}
    if kind in modes and "mode" in config:
        if not isinstance(config["mode"],str) or config["mode"] not in modes[kind]:
            return {"selector_status":"unverified"}
        constraints["mode"]=config["mode"]
    flags={"text":("multiline","multiple"),"duration":("enable_day","enable_second","enable_millisecond")}
    for key in flags.get(kind,()):
        if key in config:
            if type(config[key]) is not bool:return {"selector_status":"unverified"}
            constraints[key]=config[key]
    if kind=="entity":
        try:summary=entity_filter_summary(config)
        except ValueError:return {"selector_status":"unverified"}
        if summary is not None:constraints["filter_summary"]=summary
    return {"selector_status":"projected","selector_type":kind,"selector_constraints":constraints}

def action_fields(fields):
    """Project flat fields and one native presentation section, not raw schemas."""
    if not isinstance(fields,dict) or len(fields)>200:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    params=[];seen=set();omitted=0;visited=0
    def visit(items,section=None):
        nonlocal omitted,visited
        for key,info in sorted(items.items()):
            visited+=1
            if visited>400:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            if not safe_identifier(key,DOMAIN):
                omitted+=1
                continue
            if not isinstance(info,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            if "fields" in info:
                children=info["fields"]
                if section is not None or not isinstance(children,dict) or len(children)>200 or "selector" in info or "required" in info:
                    omitted+=1
                    continue
                visit(children,key)
                continue
            if key in seen or len(params)>=200:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            seen.add(key)
            params.append({"key":key,"required":info.get("required") is True,**action_selector(info),**({"section":section} if section is not None else {})})
    visit(fields)
    return params,omitted

def schema_digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode()).hexdigest()

def target_summary(target):
    """Describe entity-filter metadata only, not resolved targets or permissions."""
    summary={"entity_filter_status":"not_advertised","other_constraints_present":any(k!="entity" for k in target),"native_schema_complete":False}
    if "entity" in target:
        try:filters=entity_filter_summary({"filter":target["entity"]})
        except ValueError:summary["entity_filter_status"]="unverified"
        else:
            summary["entity_filter_status"]="projected"
            summary["entity_filter_summary"]=filters
    return summary

def action_schema(meta):
    if not isinstance(meta,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    params,omitted=action_fields(meta.get("fields",{}))
    schema={"fields":params,"has_target":isinstance(meta.get("target"),dict),"field_listing_complete":omitted==0,"omitted_field_entries":omitted,"fields_advertised":"fields" in meta}
    if schema["has_target"]:schema["target_summary"]=target_summary(meta["target"])
    return {**schema,"native_schema_sha256":schema_digest(schema)}

def action_search(args,read):
    offset,limit=page(args,("dataset","query","domain","catalog_sha256"))
    expected=args.get("catalog_sha256")
    if "catalog_sha256" in args and (not isinstance(expected,str) or not re.fullmatch(r"[a-f0-9]{64}",expected)):raise BridgeError("INVALID_ARGUMENTS")
    domain_filter=args.get("domain")
    if "domain" in args and not safe_identifier(domain_filter,DOMAIN):raise BridgeError("INVALID_ARGUMENTS")
    query=args.get("query")
    if not isinstance(query,str) or not query.strip() or len(query)>100 or SECRET.search(query) or limit>50:raise BridgeError("INVALID_ARGUMENTS")
    words=search_text(query).replace("."," ").split()
    results=[];seen=set()
    for row in rows_checked(read("services")):
        domain=row.get("domain")
        if not safe_identifier(domain,DOMAIN) or domain_filter is not None and domain!=domain_filter:continue
        services=row.get("services")
        if not isinstance(services,dict) or len(services)>2000:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        for service,meta in services.items():
            if not safe_identifier(service,DOMAIN):continue
            action=domain+"."+service
            if not isinstance(meta,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            name=safe_text(meta.get("name")) if isinstance(meta.get("name"),str) else None
            head=search_text(action).replace("."," ")+" "+search_text(name)
            if not all(w in head for w in words):continue
            if action in seen:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            seen.add(action)
            results.append({"action":action,"name":name,**action_schema(meta)})
    results.sort(key=lambda r:(0 if search_text(r["action"])==search_text(query) else 1,r["action"]))
    revision=schema_digest(results)
    if expected is not None and revision!=expected:raise BridgeError("CATALOG_CHANGED")
    return {"dataset":"action_search",**paginate(results,offset,limit),"filtered":True,"scope":"service_metadata_only","catalog_sha256":revision}

def backup_size_evidence(row):
    """Only numeric metadata; no agent names, URLs or archive access."""
    agents=row.get("agents")
    native=row.get("size_bytes")
    valid=lambda v:type(v) is int and 0<v<=2**53-1
    if "agents" in row:
        if not isinstance(agents,dict) or not agents or len(agents)>1000:
            return None,"unverified"
        sizes=[v.get("size") if isinstance(v,dict) else None for v in agents.values()]
        if not all(valid(x) and x==sizes[0] for x in sizes):
            return None,"unverified"
        if "size_bytes" in row and (not valid(native) or native!=sizes[0]):
            return None,"unverified"
        return sizes[0],"reported_destinations_agree"
    if valid(native):return native,"reported_native_size"
    return None,"unverified"

def admin_read(settings,args,ws=local_ws,read=request):
    if not settings.get("extended_read") or settings.get("read_scope")!="all":
        raise BridgeError("OPERATION_NOT_ALLOWED")
    if not isinstance(args,dict) or not isinstance(args.get("dataset"),str) or args["dataset"] not in DATASETS:
        raise BridgeError("INVALID_ARGUMENTS")
    dataset=args["dataset"]
    if "include_catalog_sha256" in args and (dataset not in REVISION_DATASETS or type(args["include_catalog_sha256"]) is not bool):raise BridgeError("INVALID_ARGUMENTS")
    if dataset in REVISION_DATASETS and "catalog_sha256" in args and (not isinstance(args["catalog_sha256"],str) or not re.fullmatch(r"[a-f0-9]{64}",args["catalog_sha256"])):raise BridgeError("INVALID_ARGUMENTS")
    if "registry_id" in args and set(args)&set(REVISION_ARGS):raise BridgeError("INVALID_ARGUMENTS")
    if dataset=="maintenance_audit":
        from maintenance_reads import maintenance_read
        return maintenance_read(args,ws,read)
    if dataset in {"health_audit","entity_dependencies","dashboard_references"}:
        from audit_reads import audit_read
        return audit_read(args,ws,read)
    if dataset=="supervisor_access":
        # Probe one fixed route per request, avoiding a long serial timeout.
        routes={**SUPERVISOR,"app_store":"/store/addons"}
        if set(args)!={"dataset","category"} or not isinstance(args["category"],str) or args["category"] not in routes:raise BridgeError("INVALID_ARGUMENTS")
        name=args["category"]
        allowed_errors={"PERMISSION_DENIED","AUTHENTICATION_FAILED","SUPERVISOR_TOKEN_MISSING","SUPERVISOR_DIRECT_AUTH_REQUIRED","SUPERVISOR_DIRECT_PERMISSION_REQUIRED","SUPERVISOR_ENDPOINT_UNAVAILABLE","SUPERVISOR_UPSTREAM_FAILED","SUPERVISOR_UNREACHABLE","ADMIN_READ_FAILED","ADMIN_READ_UNAVAILABLE","INVALID_UPSTREAM_RESPONSE","RESPONSE_TOO_LARGE"}
        try:
            raw=response_data(ws("supervisor/api",{"endpoint":routes[name],"method":"get"}))
            if name in ("apps","app_store") and not isinstance(raw.get("addons"),list):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            if name in ("supervisor","os") and not isinstance(raw.get("version"),str):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            if name in ("hardware","resources","supervisor_resources") and not any(k in raw for k in SUPERVISOR_FIELDS):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            row={"dataset":name,"status":"available","code":None}
        except BridgeError as e:
            row={"dataset":name,"status":"unavailable","code":str(e) if str(e) in allowed_errors else "ADMIN_READ_FAILED"}
        return {"dataset":dataset,"result":row,"filtered":True,"scope":"supervisor_read_probe"}
    if dataset=="supervisor_log_sample":return read_log_sample(args,ws)
    if dataset=="app_store":
        from system_operations import app_store_catalog
        offset,limit=page(args,("dataset",*REVISION_ARGS))
        rows,summary=app_store_catalog(ws,with_summary=True,with_diagnostics=True)
        return {"dataset":dataset,**paginate(rows,offset,limit),**summary,"filtered":True,"scope":"supervisor_store_catalog",**revision_metadata(args,{"items":rows,**summary})}
    if dataset=="marketplace_repositories":
        from system_operations import marketplace_catalog
        offset,limit=page(args,("dataset",*REVISION_ARGS))
        rows,summary=marketplace_catalog(ws,with_summary=True,with_diagnostics=True,with_metadata_only=True)
        metadata_only=summary.pop("metadata_only_rows")
        revision=revision_metadata(args,{"items":rows,**summary,"metadata_only_rows":metadata_only})
        return {"dataset":dataset,**paginate(rows,offset,limit),**summary,"metadata_only":{**paginate(metadata_only,offset,limit),"offset":offset,"action_eligible":False},"filtered":True,"scope":"marketplace_integration_catalog",**revision}
    if dataset=="registry_search":return registry_search(args,ws)
    if dataset=="live_context":return live_context(settings,args,ws,read)
    if dataset=="action_search":return action_search(args,read)
    if dataset=="blueprint_detail":return blueprint_detail(args,ws)
    if dataset=="config_flows":return config_flows(args,ws)
    if dataset=="integration_catalog":return integration_catalog(args,ws)
    if dataset=="dashboard_resources":return dashboard_resource_catalog(args,ws)
    if dataset=="todo_items":return todo_items(args,ws,read)
    if dataset=="local_clock":return local_clock(args,read)
    if dataset=="system_health":
        if set(args)!={"dataset"}:raise BridgeError("INVALID_ARGUMENTS")
        return {"dataset":dataset,"result":ws(ADMIN_COMMANDS[dataset],{}),"filtered":True,"scope":"health_check_availability"}
    if dataset in ("trace_list","trace_detail"):return read_trace(dataset,args,ws)
    if dataset=="catalog_snapshot":
        if set(args)!={"dataset"}:raise BridgeError("INVALID_ARGUMENTS")
        return catalog_snapshot(ws,read)
    extra={"dashboard_config":("dashboard","catalog_sha256"),"helper_configs":("helper_type",),"automation_config":("entity_id","config_id","catalog_sha256"),"script_config":("entity_id","config_id","catalog_sha256"),"scene_config":("entity_id",)}
    extra.update({"integrations":("domains","status","catalog_sha256"),"repairs":("domains","severity","include_ignored"),"statistics_metadata":("query","unit_class","statistic_type"),"blueprints":("domain",),"system_log":("level","logger","include_traceback")})
    if dataset in DETAIL_DATASETS:extra[dataset]=("registry_id",)
    offset,limit=page(args,("dataset",*extra.get(dataset,()),*(REVISION_ARGS if dataset in REVISION_DATASETS else ())))
    if dataset=="system_log":return system_log(args,ws,offset,limit)
    if dataset in {"repairs","statistics_metadata","blueprints"}:return diagnostics_list(dataset,args,ws,offset,limit)
    domains=domain_filter(args) if dataset=="integrations" else None
    if dataset=="integrations" and "catalog_sha256" in args and (not isinstance(args["catalog_sha256"],str) or not re.fullmatch(r"[a-f0-9]{64}",args["catalog_sha256"])):
        raise BridgeError("INVALID_ARGUMENTS")
    status=args.get("status")
    if dataset=="integrations" and "status" in args and status not in ("loaded","error","not_loaded"):raise BridgeError("INVALID_ARGUMENTS")
    lookup=args.get("registry_id")
    if "registry_id" in args and (not isinstance(lookup,str) or not IDENTIFIER.fullmatch(lookup) or SECRET.search(lookup) or dataset=="entities" and not ALL_ENTITY.fullmatch(lookup) or "offset" in args or "limit" in args):
        raise BridgeError("INVALID_ARGUMENTS")
    if dataset in {"automation_config","script_config","scene_config"}:
        identity="config_id" if "config_id" in args else "entity_id"
        candidate_args={k:args[k] for k in ("offset","limit","catalog_sha256") if k in args}
        if set(args)!={"dataset",identity,*candidate_args}:raise BridgeError("INVALID_ARGUMENTS")
        if candidate_args:
            offset,limit=candidate_args.get("offset",0),candidate_args.get("limit",40)
            if dataset=="scene_config" or type(offset) is not int or not 0<=offset<=4000 or type(limit) is not int or not 1<=limit<=100 or offset>0 and "catalog_sha256" not in candidate_args or "catalog_sha256" in candidate_args and (not isinstance(candidate_args["catalog_sha256"],str) or not re.fullmatch(r"[a-f0-9]{64}",candidate_args["catalog_sha256"])):raise BridgeError("INVALID_ARGUMENTS")
        if identity=="config_id":
            if not settings.get("core_reads"):raise BridgeError("INVALID_ARGUMENTS")
            return exact_config_projection(dataset,args["config_id"],read,candidate_args)
        return entity_configuration(dataset,args.get("entity_id"),ws,read,candidate_args)
    if dataset=="energy":
        try:data=ws(ADMIN_COMMANDS["energy"],{})
        except BridgeError as e:
            if str(e)!="NOT_FOUND":raise
            return {"dataset":dataset,"result":None,"configured":False,"filtered":True}
        if not isinstance(data,dict) or not isinstance(data.get("energy_sources"),list):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        return {"dataset":dataset,"result":filtered_tree(data,ENERGY_FIELDS),"configured":True,"filtered":True}
    if dataset=="helper_configs":
        kind=args.get("helper_type")
        if kind is None:raise BridgeError("HELPER_TYPE_REQUIRED")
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
            # A helper ID is a structured object slug, not a free-text value.
            # Long segmented slugs are valid; opaque unsegmented strings stay filtered.
            if projected["id"]==REDACTED and not re.fullmatch(r"[a-z0-9]{1,35}(?:_[a-z0-9]{1,35})+",identifier):
                continue
            projected["id"]=identifier
            if kind=="input_select" and isinstance(row.get("options"),list):
                if len(row["options"])>1000:raise BridgeError("RESPONSE_TOO_LARGE")
                projected["options"]=[scalar(x) for x in row["options"]]
            # The exact validated storage configuration is useful for a
            # complete update; never reconstruct it from filtered fields.
            from helper_operations import normalize, helper_object_id
            projected["update_candidate"]=None
            projected["update_candidate_status"]="identity_unsupported"
            if helper_object_id(identifier) and len(kind)+1+len(identifier)<=120:
                try: normalized=normalize(kind,{k:v for k,v in row.items() if k!="id"})
                except BridgeError:projected["update_candidate_status"]="configuration_unsupported"
                else:
                    projected["update_candidate"]={"scope":"validated_storage_configuration","configuration":normalized,"authorization_checked":False}
                    projected["update_candidate_status"]="validated"
            if kind=="schedule":
                from helper_operations import normalize, WEEKDAYS
                try: schedule=normalize("schedule",{k:v for k,v in row.items() if k!="id"})
                except BridgeError: projected["schedule_editable"]=False
                else:
                    projected["schedule_editable"]=True
                    projected["schedule"]={day:schedule[day] for day in WEEKDAYS}
            safe.append(projected)
        safe.sort(key=lambda row:row["id"])
        if len({row["id"] for row in safe})!=len(safe):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        return {"dataset":dataset,"helper_type":kind,**paginate(safe,offset,limit),"filtered":True,**revision_metadata(args,safe)}
    if dataset=="helpers":
        data=ws(ADMIN_COMMANDS["entities"],{})
        if not isinstance(data,list) or len(data)>50000:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        rows=[registry_projection(row,REGISTRIES["entities"]) for row in data if isinstance(row,dict) and (row.get("platform") in HELPER_PLATFORMS or str(row.get("entity_id","")).split(".")[0] in HELPER_PLATFORMS)]
        rows=[row for row in rows if isinstance(row.get("entity_id"),str) and ALL_ENTITY.fullmatch(row["entity_id"]) and not SECRET.search(row["entity_id"])]
        rows=revision_rows(args,rows,"entity_id")
        return {"dataset":dataset,**paginate(rows,offset,limit),"filtered":True,**revision_metadata(args,rows)}
    if dataset=="dashboard_config":
        dashboard=args.get("dashboard")
        if dashboard is not None and (not isinstance(dashboard,str) or not DASH_ID.fullmatch(dashboard) or SECRET.search(dashboard)):
            raise BridgeError("INVALID_ARGUMENTS")
        data=ws(ADMIN_COMMANDS[dataset],{"url_path":dashboard})
        if not isinstance(data,dict) or not isinstance(data.get("views"),list):
            raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        coverage={"scope":"dashboard_filter_pass","omitted_fields":0,"filtered_markers":0,"partial_visual_fields":0,"custom_card_nodes":0,"configuration_complete":False,"frontend_load_verified":False,"custom_schema_verified":False}
        projected=dashboard_projection(data,coverage=coverage)
        if coverage["omitted_fields"]>1000000:raise BridgeError("RESPONSE_TOO_LARGE")
        result={"dataset":dataset,"dashboard":dashboard,"result":projected,"filtered":True,"projection_coverage":coverage}
        # Fingerprint of the full unfiltered configuration, not the projection.
        # This is read evidence only; Storage eligibility is checked by the
        # exact mutation adapter. Preserve legacy reads if hashing is unavailable.
        from dashboard_patch import digest,patch_candidates_page,dashboard_template_coverage
        expected=args.get("catalog_sha256")
        if ("catalog_sha256" in args and (not isinstance(expected,str) or not re.fullmatch(r"[a-f0-9]{64}",expected))) or offset>4000 or (offset>0 and expected is None):raise BridgeError("INVALID_ARGUMENTS")
        try:result["configuration_sha256"]=digest(data)
        except BridgeError:
            if expected is not None or offset>0:raise
        if expected is not None and result.get("configuration_sha256")!=expected:raise BridgeError("CATALOG_CHANGED")
        if "configuration_sha256" in result:
            result["patch_candidates"],result["candidate_page"]=patch_candidates_page(data,offset,min(args.get("limit",40),40))
            if offset==0:result["template_coverage"]=dashboard_template_coverage(data)
        result["popup_layouts"]=dashboard_popup_layouts_page(data,offset,min(args.get("limit",16),16)) if "configuration_sha256" in result else dashboard_popup_layouts(data)
        return result
    if dataset in SUPERVISOR:
        data=response_data(ws("supervisor/api",{"endpoint":SUPERVISOR[dataset],"method":"get"}))
        if dataset!="apps":
            result=projection(data,SUPERVISOR_FIELDS)
            if dataset=="supervisor":
                # These are native reported system flags, not a health probe.
                for field in ("healthy","supported"):
                    value=data.get(field)
                    result[field]=value if type(value) is bool else None
            return {"dataset":dataset,"result":result}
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
        projected=registry_projection(row,REGISTRIES[dataset]) if dataset in PRIMARY else projection(row,REGISTRIES[dataset])
        if dataset=="integrations":
            if domains and row.get("domain") not in domains:continue
            if status and row.get("state") not in (ERROR_STATES if status=="error" else {"not_loaded","setup_in_progress","unload_in_progress"} if status=="not_loaded" else {status}):continue
        key=PRIMARY.get(dataset)
        if key:
            identifier=registry_identity(row.get(key),key)
            if identifier is None or projected.get(key)!=identifier:
                # Registry rows for sensitive-named identifiers are excluded.
                continue
        else:
            identifier=projected.get("backup_id") or projected.get("slug")
            if not isinstance(identifier,str) or not IDENTIFIER.fullmatch(identifier) or SECRET.search(identifier):
                continue
            # Only aggregate backup sizes; agent identifiers and URLs stay local.
            size,size_status=backup_size_evidence(row)
            projected.pop("size_bytes",None)
            if size is not None:projected["size_bytes"]=size
            projected["size_evidence"]=size_status
            projected["archive_verified"]=False
            projected["restore_verified"]=False
            failed=row.get("failed_agent_ids")
            if isinstance(failed,list) and len(failed)<=1000 and all(isinstance(x,str) for x in failed) and len(set(failed))==len(failed):
                projected["failed_destinations"]=len(failed)
        if lookup is None or identifier==lookup:safe.append(projected)
    if lookup is not None:
        if len(safe)!=1:raise BridgeError("REGISTRY_ID_UNVERIFIED")
        return {"dataset":dataset,"registry_id":lookup,"result":safe[0],"filtered":True}
    if dataset=="integrations":
        safe.sort(key=lambda row:row["entry_id"])
        if len({row["entry_id"] for row in safe})!=len(safe):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        return {"dataset":dataset,**paginate(safe,offset,limit),"filtered":True,"catalog_sha256":catalog_revision(args,safe)}
    if dataset in ("entities","dashboards"):
        # Hash the complete, sorted, filtered snapshot before slicing. No raw
        # registry metadata or secret values are included in the fingerprint.
        key="entity_id" if dataset=="entities" else "id"
        safe.sort(key=lambda row:row[key])
        if len({row[key] for row in safe})!=len(safe):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        snapshot=hashlib.sha256(json.dumps(safe,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
        return {"dataset":dataset,**paginate(safe,offset,limit),"filtered":True,"snapshot":snapshot,**revision_metadata(args,safe)}
    if dataset in REVISION_DATASETS:
        safe=revision_rows(args,safe,PRIMARY[dataset])
        return {"dataset":dataset,**paginate(safe,offset,limit),"filtered":True,**revision_metadata(args,safe)}
    return {"dataset":dataset,**paginate(safe,offset,limit),"filtered":True}
