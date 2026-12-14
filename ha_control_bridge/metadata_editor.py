"""Exact, reversible metadata and storage-dashboard updates.
Only fixed, validated command shapes are passed to the private local transport.
"""
import copy
import json
import re
from bridge import BridgeError
from extended_read import safe_text, REDACTED, SECRET
from core_reads import _exchange

ID=re.compile(r"[a-z0-9][a-z0-9_-]{0,119}\Z")
ENTITY=re.compile(r"[a-z][a-z0-9_]*\.[a-z0-9_]{1,120}\Z")
RULES={
 "entity_registry":("entity_id","config/entity_registry/get","config/entity_registry/update",{"name":"nullable_text","icon":"nullable_icon","area_id":"nullable_id","disabled_by":"disabled"}),
 "device_registry":("device_id","config/device_registry/list","config/device_registry/update",{"name_by_user":"nullable_text","area_id":"nullable_id"}),
 "area_registry":("area_id","config/area_registry/list","config/area_registry/update",{"name":"text","icon":"nullable_icon"}),
 "floor_registry":("floor_id","config/floor_registry/list","config/floor_registry/update",{"name":"text","icon":"nullable_icon","level":"nullable_level"}),
 "label_registry":("label_id","config/label_registry/list","config/label_registry/update",{"name":"text","icon":"nullable_icon"}),
 "integration":("entry_id","config_entries/get_single","config_entries/update",{"title":"text","pref_disable_new_entities":"bool","pref_disable_polling":"bool"}),
}
# Separate exact relationship adapters preserve the old metadata contracts
# and old backups. Only these fields are changed, never registry identifiers.
RELATIONSHIPS=("entity_links","device_links","area_links")
RULES.update({
 "entity_links":("entity_id","config/entity_registry/get","config/entity_registry/update",{"labels":"labels","aliases":"entity_aliases","hidden_by":"disabled"}),
 "device_links":("device_id","config/device_registry/list","config/device_registry/update",{"labels":"labels"}),
 "area_links":("area_id","config/area_registry/list","config/area_registry/update",{"labels":"labels","aliases":"aliases","floor_id":"nullable_id"}),
})
REFERENCE_DOMAINS=RELATIONSHIPS+("area_sensors",)
RULES.update({
 "area_sensors":("area_id","config/area_registry/list","config/area_registry/update",{"temperature_entity_id":"nullable_sensor","humidity_entity_id":"nullable_sensor","occupancy_entity_id":"nullable_binary_sensor"}),
 "label_style":("label_id","config/label_registry/list","config/label_registry/update",{"color":"nullable_color","description":"nullable_text"}),
})
APP_FIELDS=("auto_update","boot","ingress_panel","watchdog")
DOMAINS=("dashboard",*RULES,"supervisor_app","supervisor_app_options","supervisor_backup_policy")
SAFE_LEVELS=frozenset(("info","notice","warning","warn","error","critical","fatal"))
SAFE_FORMATS=frozenset(("plain","text","json"))

def invalid():raise BridgeError("INVALID_CONFIGURATION")
def text(v):return isinstance(v,str) and 0<len(v)<=120 and safe_text(v)!=REDACTED
def icon(v):return isinstance(v,str) and re.fullmatch(r"mdi:[a-z0-9-]{1,80}",v) is not None
def entity(v):return isinstance(v,str) and ENTITY.fullmatch(v) is not None and not SECRET.search(v)
def keys(v,allowed,required=()):
    if not isinstance(v,dict) or set(v)-set(allowed) or not set(required)<=set(v):invalid()
def target(domain,id):
    if domain not in DOMAINS or not isinstance(id,str) or SECRET.search(id):invalid()
    if domain in ("entity_registry","entity_links"):
        if not entity(id):invalid()
    elif domain=="integration":
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,120}",id):invalid()
    elif not ID.fullmatch(id):invalid()
    if domain=="supervisor_backup_policy" and id!="local":invalid()
    if domain=="dashboard" and id!="default" and ("-" not in id or not text(id)):invalid()
    if domain in ("supervisor_app","supervisor_app_options") and (len(id)>80 or id=="self"):invalid()
    if domain=="supervisor_app_options" and (id=="ha_control_bridge" or id.endswith("_ha_control_bridge")):invalid()

def app_option_scope(value):
    if not isinstance(value,list) or len(value)>20:raise BridgeError("INVALID_APP_OPTION_SCOPE")
    try:
        for id in value:target("supervisor_app_options",id)
        if len(set(value))!=len(value):invalid()
    except BridgeError:raise BridgeError("INVALID_APP_OPTION_SCOPE") from None
    return frozenset(value)

def normalize_app_options(value):
    keys(value,("log_level","version","allowed_levels","log_format","allowed_formats"),("log_level","version","allowed_levels"))
    if ("log_format" in value)!=("allowed_formats" in value):invalid()
    levels=value["allowed_levels"]
    if (not text(value["version"]) or len(value["version"])>80 or not isinstance(levels,list) or not 1<=len(levels)<=len(SAFE_LEVELS)
        or any(not isinstance(x,str) or x not in SAFE_LEVELS for x in levels) or len(set(levels))!=len(levels)
        or not isinstance(value["log_level"],str) or value["log_level"] not in levels):invalid()
    result={"log_level":value["log_level"],"version":value["version"],"allowed_levels":sorted(levels)}
    if "log_format" in value:
        formats=value["allowed_formats"]
        if not isinstance(formats,list) or not 1<=len(formats)<=len(SAFE_FORMATS) or any(not isinstance(x,str) or x not in SAFE_FORMATS for x in formats) or len(set(formats))!=len(formats) or not isinstance(value["log_format"],str) or value["log_format"] not in formats:invalid()
        result.update(log_format=value["log_format"],allowed_formats=sorted(formats))
    return result

def app_schema(value):
    return {k:value[k] for k in ("version","allowed_levels","allowed_formats") if k in value}

def field(kind,v):
    if kind.startswith("nullable_"):
        return v is None or field(kind[9:],v)
    if kind=="text":return text(v)
    if kind=="icon":return icon(v)
    if kind=="id":return isinstance(v,str) and ID.fullmatch(v) is not None and not SECRET.search(v)
    if kind=="labels":return isinstance(v,list) and len(v)<=40 and all(field("id",x) for x in v) and len(set(v))==len(v)
    if kind in ("aliases","entity_aliases"):
        return isinstance(v,list) and len(v)<=30 and all((x is None and kind=="entity_aliases") or (text(x) and x==x.strip()) for x in v) and len(set(v))==len(v)
    if kind=="sensor":return entity(v) and v.startswith("sensor.")
    if kind=="binary_sensor":return entity(v) and v.startswith("binary_sensor.")
    if kind=="color":return isinstance(v,str) and re.fullmatch(r"#[a-fA-F0-9]{6}",v) is not None
    if kind=="level":return type(v) is int and -100<=v<=100
    if kind=="bool":return type(v) is bool
    if kind=="disabled":return v is None or v=="user"
    return False

def common(v):
    if any(k in v and not text(v[k]) for k in ("title","name")) or "icon" in v and not icon(v["icon"]):invalid()
def seq(v,fn,maximum,minimum=0):
    if not isinstance(v,list) or not minimum<=len(v)<=maximum:invalid()
    for x in v:fn(x)
def entity_row(v):
    if entity(v):return
    keys(v,("entity","name","icon"),("entity",))
    if not entity(v["entity"]):invalid()
    common(v)
def count(v):return type(v) is int and 1<=v<=4
def card(v,depth=0):
    if depth>4 or not isinstance(v,dict):invalid()
    t=v.get("type")
    if t=="entities":
        keys(v,("type","title","entities","show_header_toggle","state_color"),("type","entities"))
        seq(v["entities"],entity_row,40,1)
        if any(k in v and type(v[k]) is not bool for k in ("show_header_toggle","state_color")):invalid()
    elif t in ("entity","sensor","tile"):
        keys(v,("type","entity","name","icon"),("type","entity"))
        if not entity(v["entity"]):invalid()
    elif t in ("horizontal-stack","vertical-stack","grid"):
        keys(v,("type","title","cards","columns","square"),("type","cards"))
        seq(v["cards"],lambda x:card(x,depth+1),20,1)
        if "columns" in v and (t!="grid" or not count(v["columns"])):invalid()
        if "square" in v and (t!="grid" or type(v["square"]) is not bool):invalid()
    elif t=="heading":
        keys(v,("type","heading","heading_style","icon"),("type","heading"))
        if not text(v["heading"]) or "heading_style" in v and v["heading_style"] not in ("title","subtitle"):invalid()
    else:invalid()
    common(v)
def section(v):
    keys(v,("type","cards","column_span"),("type","cards"))
    if v["type"]!="grid" or "column_span" in v and not count(v["column_span"]):invalid()
    seq(v["cards"],card,40)
def view(v):
    keys(v,("title","path","icon","type","cards","sections","max_columns","badges","panel"),("title",))
    if "path" in v and (not isinstance(v["path"],str) or not ID.fullmatch(v["path"])):invalid()
    if "type" in v and v["type"] not in ("masonry","panel","sections"):invalid()
    if "panel" in v and type(v["panel"]) is not bool:invalid()
    if v.get("type")=="sections":
        if "cards" in v or "sections" not in v:invalid()
        seq(v["sections"],section,20)
        if "max_columns" in v and not count(v["max_columns"]):invalid()
    else:
        if set(v)&{"sections","max_columns"} or "cards" not in v:invalid()
        seq(v["cards"],card,40)
    if "badges" in v:seq(v["badges"],entity_row,30)
    common(v)
def normalize(domain,id,value):
    target(domain,id)
    if domain=="dashboard":
        keys(value,("title","views"),("views",))
        common(value);seq(value["views"],view,20,1)
        paths=[v["path"] for v in value["views"] if "path" in v]
        if len(set(paths))!=len(paths):invalid()
    elif domain=="supervisor_backup_policy":
        keys(value,("days_until_stale",),("days_until_stale",))
        if type(value["days_until_stale"]) is not int or not 1<=value["days_until_stale"]<=3650:invalid()
    elif domain=="supervisor_app_options":return normalize_app_options(value)
    elif domain=="supervisor_app":
        keys(value,APP_FIELDS,APP_FIELDS)
        if value["boot"] not in ("auto","manual") or type(value["auto_update"]) is not bool or type(value["watchdog"]) is not bool or value["ingress_panel"] is not None and type(value["ingress_panel"]) is not bool:invalid()
    else:
        fields=RULES[domain][3]
        keys(value,fields,fields)
        if any(not field(kind,value[k]) for k,kind in fields.items()):invalid()
    if len(json.dumps(value,ensure_ascii=False,allow_nan=False).encode())>6000:invalid()
    result=copy.deepcopy(value)
    if domain in RELATIONSHIPS:
        for k in ("labels","aliases"):
            if k in result and not (k=="aliases" and domain=="entity_links"):result[k]=sorted(result[k])
    return result

def response_data(v):
    if not isinstance(v,dict) or v.get("result")=="error":raise BridgeError("ADMIN_READ_FAILED")
    data=v.get("data",v)
    if not isinstance(data,dict):invalid()
    return data

def inspect_app_options(id,ws):
    raw=response_data(ws("supervisor/api",{"endpoint":"/addons/"+id+"/info","method":"get"}))
    if raw.get("slug")!=id or raw.get("state") not in ("started","stopped") or raw.get("system_managed") is not False or raw.get("protected") is not True:
        raise BridgeError("APP_OPTIONS_UNSUPPORTED")
    options,schema=raw.get("options"),raw.get("schema")
    # Entire current options object must consist of known safe scalars.
    # No opaque options or secret-bearing siblings may be rewritten.
    if not isinstance(options,dict) or set(options) not in ({"log_level"},{"log_level","log_format"}) or not isinstance(schema,list) or len(schema)!=len(options):
        raise BridgeError("APP_OPTIONS_UNSUPPORTED")
    result={"version":raw.get("version")};seen=set()
    for node in schema:
        if not isinstance(node,dict) or not isinstance(node.get("name"),str) or node["name"] not in options or node["name"] in seen or node.get("type")!="select" or node.get("multiple",False) is not False or "format" in node:
            raise BridgeError("APP_OPTIONS_UNSUPPORTED")
        key=node["name"];seen.add(key)
        choices=node.get("options")
        if not isinstance(choices,list) or not 1<=len(choices)<=30 or any(not isinstance(x,str) or len(x)>40 for x in choices):
            raise BridgeError("APP_OPTIONS_UNSUPPORTED")
        result[key]=options[key]
        result["allowed_levels" if key=="log_level" else "allowed_formats"]=sorted((SAFE_LEVELS if key=="log_level" else SAFE_FORMATS).intersection(choices))
    try:return normalize_app_options(result)
    except BridgeError:raise BridgeError("APP_OPTIONS_UNSUPPORTED") from None

def inspect(domain,id,ws):
    target(domain,id)
    if domain=="dashboard":
        # Named dashboards must be confirmed storage mode. For the default,
        # Core's storage save handler refuses YAML mode; never touch raw YAML.
        if id!="default":
            rows=ws("lovelace/dashboards/list",{})
            if not isinstance(rows,list):invalid()
            matches=[x for x in rows if isinstance(x,dict) and x.get("url_path")==id]
            if len(matches)!=1 or matches[0].get("mode")!="storage":invalid()
        return normalize(domain,id,ws("lovelace/config",{"url_path":None if id=="default" else id})),{}
    if domain=="supervisor_backup_policy":
        raw=response_data(ws("supervisor/api",{"endpoint":"/backups/info","method":"get"}))
        return normalize(domain,id,{"days_until_stale":raw.get("days_until_stale")}),{}
    if domain=="supervisor_app_options":
        return inspect_app_options(id,ws),{}
    if domain=="supervisor_app":
        raw=response_data(ws("supervisor/api",{"endpoint":"/addons/"+id+"/info","method":"get"}))
        if raw.get("slug")!=id or raw.get("state") not in ("started","stopped","startup","error") or raw.get("system_managed") is not False or raw.get("boot_config") not in ("auto","manual","manual_only") or type(raw.get("ingress")) is not bool:invalid()
        if not set(APP_FIELDS)<=set(raw):invalid()
        state=normalize(domain,id,{k:raw[k] for k in APP_FIELDS})
        if not raw["ingress"] and state["ingress_panel"] not in (False,None):invalid()
        return state,{"boot_config":raw["boot_config"],"ingress":raw["ingress"]}
    key,read,_,fields=RULES[domain]
    single=domain in ("entity_registry","entity_links","integration")
    raw=ws(read,{key:id} if single else {})
    if domain=="integration":raw=raw.get("config_entry") if isinstance(raw,dict) else None
    if not single:
        if not isinstance(raw,list):invalid()
        matches=[x for x in raw if isinstance(x,dict) and x.get("id" if domain in ("device_registry","device_links") else key)==id]
        if len(matches)!=1:invalid()
        raw=matches[0]
    elif not isinstance(raw,dict) or raw.get(key)!=id:invalid()
    if not set(fields)<=set(raw):invalid()
    return normalize(domain,id,{k:raw[k] for k in fields}),{}

def read(domain,id,ws=_exchange):
    return inspect(domain,id,ws)[0]

def validate_references(domain,desired,ws=_exchange):
    """Fixed read-only reference checks; never infer identity from a name."""
    if domain in ("entity_registry","device_registry") and desired.get("area_id") is not None:
        area=desired["area_id"]
        rows=ws("config/area_registry/list",{})
        if not isinstance(rows,list) or len(rows)>50000 or sum(isinstance(row,dict) and row.get("area_id")==area for row in rows)!=1:
            raise BridgeError("REGISTRY_ID_UNVERIFIED")
    if domain in RELATIONSHIPS:
        labels=desired["labels"]
        if labels:
            rows=ws("config/label_registry/list",{})
            if not isinstance(rows,list) or len(rows)>50000 or any(sum(isinstance(row,dict) and row.get("label_id")==label for row in rows)!=1 for label in labels):raise BridgeError("REGISTRY_ID_UNVERIFIED")
        if domain=="area_links" and desired["floor_id"] is not None:
            rows=ws("config/floor_registry/list",{})
            if not isinstance(rows,list) or len(rows)>50000 or sum(isinstance(row,dict) and row.get("floor_id")==desired["floor_id"] for row in rows)!=1:raise BridgeError("REGISTRY_ID_UNVERIFIED")

    if domain=="area_sensors":
        for key,expected in (("temperature_entity_id","temperature"),("humidity_entity_id","humidity"),("occupancy_entity_id","occupancy")):
            eid=desired[key]
            if eid is None:continue
            row=ws("config/entity_registry/get",{"entity_id":eid})
            if not isinstance(row,dict) or row.get("entity_id")!=eid or "disabled_by" not in row or row["disabled_by"] is not None or (row.get("device_class") or row.get("original_device_class"))!=expected:
                raise BridgeError("REGISTRY_ID_UNVERIFIED")

def update(domain,id,prior,desired,ws=_exchange):
    old=normalize(domain,id,prior);new=normalize(domain,id,desired)
    live,capabilities=inspect(domain,id,ws)
    if live!=old:raise BridgeError("STATE_CHANGED")
    if old==new:raise BridgeError("CONFIG_NO_CHANGE")
    if domain in ("entity_registry","device_registry") and old.get("area_id")!=new.get("area_id"):
        validate_references(domain,new,ws)
    if domain in REFERENCE_DOMAINS:validate_references(domain,new,ws)
    if domain=="dashboard":
        ws("lovelace/config/save",{"url_path":None if id=="default" else id,"config":new})
    elif domain=="supervisor_backup_policy":
        result=ws("supervisor/api",{"endpoint":"/backups/options","method":"post","data":new})
        if not isinstance(result,dict) or result.get("result")=="error":raise BridgeError("WRITE_UNVERIFIED")
    elif domain=="supervisor_app_options":
        if app_schema(old)!=app_schema(new):invalid()
        result=ws("supervisor/api",{"endpoint":"/addons/"+id+"/options","method":"post","data":{"options":{k:new[k] for k in ("log_level","log_format") if k in new}}})
        if isinstance(result,dict) and result.get("result")=="error":raise BridgeError("WRITE_UNVERIFIED")
    elif domain=="supervisor_app":
        changes={k:v for k,v in new.items() if old[k]!=v}
        if "boot" in changes and capabilities["boot_config"]=="manual_only" or "ingress_panel" in changes and (not capabilities["ingress"] or old["ingress_panel"] is None or type(changes["ingress_panel"]) is not bool):invalid()
        result=ws("supervisor/api",{"endpoint":"/addons/"+id+"/options","method":"post","data":changes})
        if isinstance(result,dict) and result.get("result")=="error":raise BridgeError("WRITE_UNVERIFIED")
    else:
        key,_,command,_=RULES[domain]
        changes={k:v for k,v in new.items() if old[k]!=v}
        if domain=="integration":
            from lifecycle_operations import PROTECTED
            raw=ws("config_entries/get_single",{"entry_id":id})
            row=raw.get("config_entry") if isinstance(raw,dict) else None
            if not isinstance(row,dict) or row.get("entry_id")!=id or not isinstance(row.get("domain"),str) or row["domain"] in PROTECTED or "ha_control" in row["domain"] or normalize(domain,id,{k:row.get(k) for k in RULES[domain][3]})!=old:raise BridgeError("OPERATION_NOT_ALLOWED")
            if "pref_disable_polling" in changes and (row.get("state") not in ("loaded","not_loaded") or row.get("state")=="loaded" and row.get("supports_unload") is not True):raise BridgeError("INTEGRATION_STATE_UNSUPPORTED")
            result=ws(command,{key:id,**changes})
            if not isinstance(result,dict) or result.get("require_restart") is not False:raise BridgeError("WRITE_UNVERIFIED")
            if "pref_disable_polling" in changes:
                observed=result.get("config_entry")
                if not isinstance(observed,dict) or observed.get("entry_id")!=id or observed.get("domain")!=row["domain"] or observed.get("state")!=row.get("state"):raise BridgeError("WRITE_UNVERIFIED")
        else:ws(command,{key:id,**changes})
    return read(domain,id,ws)
