"""Reversible structured Core configuration subset, never arbitrary YAML/services."""
import copy
import json
import math
import unicodedata
import os
import re
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError, URLError
from bridge import BridgeError, BASE, NoRedirect
from extended_read import safe_text, REDACTED
from managed_files import save_verified_record, load_record, record_digest
import metadata_editor

BACKUPS=Path("/data/ha-control-config-backups")
DOMAINS=("automation","script","scene",*metadata_editor.DOMAINS)
ID=re.compile(r"[a-z0-9_][a-z0-9_-]{0,119}\Z")
ENTITY=re.compile(r"[a-z][a-z0-9_]*\.[a-z0-9_]{1,120}\Z")
STATE=re.compile(r"(?:on|off|open|closed|heat|cool|idle|unknown|unavailable|home|not_home|[-+]?\d+(?:\.\d+)?)\Z")
ACTIONS={d+"."+a for d in ("switch","light","input_boolean","fan") for a in ("turn_on","turn_off")}
NUMERIC={"input_number.set_value","number.set_value"}
# Transport-level bounds only. Device-specific unit/range/feature validation
# remains Home Assistant's responsibility at runtime.
HVAC_MODES=("off","heat","cool","heat_cool","auto","dry","fan_only")
TYPED_DATA={
    "climate.set_temperature":("temperature",),
    "climate.set_hvac_mode":("hvac_mode",),
    "fan.set_percentage":("percentage",),
    "cover.set_cover_position":("position",),
    "select.select_option":("option",),
    "input_select.select_option":("option",),
}
ACTIONS.update(("cover.open_cover","cover.close_cover","cover.stop_cover","climate.turn_on","climate.turn_off"))

def integer_range(v,lo,hi):return type(v) is int and lo<=v<=hi
def temperature(v):return number(v) and -50<=v<=150
def valid_parameter(k,v):
    if k=="temperature":return temperature(v)
    if k=="hvac_mode":return isinstance(v,str) and v in HVAC_MODES
    if k in ("percentage","position","brightness_pct"):return integer_range(v,0,100)
    if k=="brightness":return integer_range(v,0,255)
    if k=="color_temp_kelvin":return integer_range(v,1000,20000)
    if k=="option":return text(v,120) and not any(x in v for x in ("{{","{%","{#","//"))
    return False

def target_entities(value,domain):
    ids=value if isinstance(value,list) else [value]
    if not 1<=len(ids)<=20 or any(not entity(e) or not e.startswith(domain+".") for e in ids) or len(set(ids))!=len(ids):invalid()

def scene_state(e,v):
    domain=e.split(".")[0]
    if isinstance(v,str):return v in (HVAC_MODES if domain=="climate" else ("on","off"))
    if not isinstance(v,dict) or "state" not in v:return False
    allowed={"light":{"brightness","color_temp_kelvin"},"fan":{"percentage"},"climate":{"temperature"},"switch":set(),"input_boolean":set()}
    if domain not in allowed or set(v)-({"state"}|allowed[domain]):return False
    if not isinstance(v["state"],str) or v["state"] not in (HVAC_MODES if domain=="climate" else ("on","off")):return False
    return all(k=="state" or valid_parameter(k,x) for k,x in v.items())

def invalid():
    raise BridgeError("INVALID_CONFIGURATION")

def enabled(settings):
    return settings.get("writes_enabled") is True and settings.get("read_scope")=="all" and settings.get("write_scope")=="approved" and settings.get("config_writes") is True

def read_enabled(settings):
    return enabled(settings) or (settings.get("extended_read") is True and settings.get("core_reads") is True and settings.get("read_scope")=="all")

def read_domains(settings):
    if not read_enabled(settings):return ()
    # The previously explicit app-options scope is not expanded by Read.
    return DOMAINS if enabled(settings) else tuple(d for d in DOMAINS if d!="supervisor_app_options")

def target(domain,id):
    if domain in metadata_editor.DOMAINS:return metadata_editor.target(domain,id)
    if domain not in DOMAINS or not isinstance(id,str) or not ID.fullmatch(id) or safe_text(id)==REDACTED:invalid()

def keys(v,allowed,required=()):
    if not isinstance(v,dict) or set(v)-set(allowed) or not set(required)<=set(v):invalid()

def text(v,limit=120):
    return isinstance(v,str) and 0<len(v)<=limit and safe_text(v)!=REDACTED

def entity(v):
    return isinstance(v,str) and ENTITY.fullmatch(v) and safe_text(v)!=REDACTED

def number(v):
    return type(v) in (float,int) and math.isfinite(v) and abs(v)<=1e12

def duration(v):
    # Literal durations only; retain the existing positive 24-hour bound.
    if isinstance(v,str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?",v,re.ASCII) and re.search(r"[1-9]",v):return
    if number(v) and v==int(v) and 0<v<=86400:return
    if isinstance(v,dict) and v:
        limits={"days":1,"hours":24,"minutes":59,"seconds":59,"milliseconds":999}
        factors={"days":86400000,"hours":3600000,"minutes":60000,"seconds":1000,"milliseconds":1}
        if set(v)<=set(limits) and all(type(x) is int and 0<=x<=limits[k] for k,x in v.items()) and 0<sum(factors[k]*x for k,x in v.items())<=86400000:return
    invalid()

def step_metadata(v,fields):
    if not isinstance(v,dict) or any(k in v and type(v[k]) is not bool for k in fields):invalid()
    return {k:x for k,x in v.items() if k not in fields}

NOTIFICATION_FIELDS=("message","title")
NOTIFICATION_SERVICES=("persistent_notification.create","notify.send_message")
def notification_text(field,v):
    return field in NOTIFICATION_FIELDS and text(v,240 if field=="message" else 120) and "://" not in v and all(unicodedata.category(c)[0] in ("L","N") or c in " ._:/°%³²µ+(),-" for c in v)

def action(v,depth=0):
    if not isinstance(v,dict) or depth>5:invalid()
    # Disabled steps are validated in full, so enabling one never reveals a
    # previously unvalidated action. Metadata remains in the original config.
    v=step_metadata(v,("enabled","continue_on_error"))
    if "repeat" in v:
        keys(v,("repeat","alias"),("repeat",))
        if "alias" in v and not text(v["alias"]):invalid()
        r=v["repeat"]
        keys(r,("count","sequence"),("count","sequence"))
        if type(r["count"]) is not int or not 1<=r["count"]<=20:invalid()
        array(r["sequence"],lambda x:action(x,depth+1),1)
        return
    if "parallel" in v or "sequence" in v:
        k="parallel" if "parallel" in v else "sequence"
        keys(v,(k,"alias"),(k,))
        if "alias" in v and not text(v["alias"]):invalid()
        array(v[k],lambda x:action(x,depth+1),1)
        return
    if "condition" in v:
        clause(v,"condition",depth+1)
        return
    if "delay" in v:
        keys(v,("delay","alias"),("delay",))
        duration(v["delay"])
        if "alias" in v and not text(v["alias"]):invalid()
        return
    if "wait_for_trigger" in v or "wait_template" in v:
        # Reuse the already validated trigger/predicate subset. No indefinite
        # wait, arbitrary template, additional service or new execution route.
        k="wait_for_trigger" if "wait_for_trigger" in v else "wait_template"
        keys(v,(k,"timeout","continue_on_timeout","alias"),(k,"timeout"))
        duration(v["timeout"])
        if "continue_on_timeout" in v and type(v["continue_on_timeout"]) is not bool:invalid()
        if "alias" in v and not text(v["alias"]):invalid()
        if k=="wait_for_trigger":
            if not isinstance(v[k],list) or not 1<=len(v[k])<=10:invalid()
            array(v[k],lambda x:clause(x,"trigger",depth+1),1)
        elif not predicate(v[k]):invalid()
        return
    if "stop" in v:
        keys(v,("stop","error","alias"),("stop",))
        reason=v["stop"]
        if not isinstance(reason,str) or len(reason)>120 or reason!="" and not text(reason) or any(x in reason for x in ("{{","{%","{#")):invalid()
        if "error" in v and type(v["error"]) is not bool:invalid()
        if "alias" in v and not text(v["alias"]):invalid()
        return
    if "choose" in v:
        keys(v,("choose","default","alias"),("choose",))
        if "alias" in v and not text(v["alias"]):invalid()
        def branch(c):
            keys(c,("conditions","sequence","alias"),("conditions","sequence"))
            if "alias" in c and not text(c["alias"]):invalid()
            array(c["conditions"],lambda x:clause(x,"condition",depth+1),1)
            array(c["sequence"],lambda x:action(x,depth+1),1)
        array(v["choose"],branch,1)
        if "default" in v:array(v["default"],lambda x:action(x,depth+1))
        return
    if "if" in v:
        keys(v,("if","then","else","alias"),("if","then"))
        if "alias" in v and not text(v["alias"]):invalid()
        array(v["if"],lambda x:clause(x,"condition",depth+1),1)
        array(v["then"],lambda x:action(x,depth+1),1)
        if "else" in v:array(v["else"],lambda x:action(x,depth+1))
        return
    keys(v,("action","service","target","alias","data"))
    if ("action" in v)==("service" in v):invalid()
    service=v.get("action",v.get("service"))
    if service in NOTIFICATION_SERVICES:
        data=v.get("data")
        keys(data,NOTIFICATION_FIELDS,("message",))
        if not all(notification_text(k,x) for k,x in data.items()) or "alias" in v and not text(v["alias"]):invalid()
        if service=="notify.send_message":
            keys(v.get("target"),("entity_id",),("entity_id",))
            target_entities(v["target"]["entity_id"],"notify")
        elif "target" in v:keys(v["target"],())
        return
    if not isinstance(service,str) or service not in ACTIONS|NUMERIC|set(TYPED_DATA):invalid()
    keys(v.get("target"),("entity_id",),("entity_id",))
    target_entities(v["target"]["entity_id"],service.split(".")[0])
    if service in TYPED_DATA:
        fields=TYPED_DATA[service]
        keys(v.get("data"),fields,fields)
        if not all(valid_parameter(k,v["data"][k]) for k in fields):invalid()
    elif service=="light.turn_on" and "data" in v:
        data=v["data"]
        keys(data,("brightness","brightness_pct","color_temp_kelvin"))
        if {"brightness","brightness_pct"}<=set(data) or not all(valid_parameter(k,x) for k,x in data.items()):invalid()
    elif service in NUMERIC:
        keys(v.get("data"),("value",),("value",))
        if not number(v["data"]["value"]):invalid()
    elif "data" in v:keys(v["data"],())
    if "alias" in v and not text(v["alias"]):invalid()

WEEKDAYS=("mon","tue","wed","thu","fri","sat","sun")
def clock(v):
    return isinstance(v,str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?",v) is not None

# Only literal, read-only state predicates. Never evaluate Jinja here or
# accept arbitrary expressions, attributes, service calls or dynamic IDs.
PREDICATE_ENTITY=r"([a-z][a-z0-9_]*\.[a-z0-9_]{1,120})"
PREDICATE_STATE=re.compile(r"\{\{\s*is_state\(\s*'"+PREDICATE_ENTITY+r"'\s*,\s*'([^']{1,40})'\s*\)\s*\}\}\Z")
PREDICATE_HAS=re.compile(r"\{\{\s*has_value\(\s*'"+PREDICATE_ENTITY+r"'\s*\)\s*\}\}\Z")
PREDICATE_NUMBER=re.compile(r"\{\{\s*states\(\s*'"+PREDICATE_ENTITY+r"'\s*\)\s*\|\s*float\(\s*(-?\d{1,5}(?:\.\d{1,4})?)\s*\)\s*(?:>=|<=|==|!=|>|<)\s*(-?\d{1,5}(?:\.\d{1,4})?)\s*\}\}\Z")
PREDICATE_MASKED={"text","input_text","conversation","event","notify","camera","image"}
def predicate(value):
    if not isinstance(value,str) or len(value)>240:return False
    for pattern in (PREDICATE_STATE,PREDICATE_HAS,PREDICATE_NUMBER):
        m=pattern.fullmatch(value)
        if not m:continue
        e=m[1]
        if not entity(e) or e.split(".")[0] in PREDICATE_MASKED:return False
        return pattern is not PREDICATE_STATE or STATE.fullmatch(m[2]) is not None
    return False

def time_pattern(v,kind):
    legacy="platform"
    keys(v,(kind,legacy,"hours","minutes","seconds","alias","id"))
    if kind in v and legacy in v or not set(v)&{"hours","minutes"}:invalid()
    if any(k in v and not text(v[k]) for k in ("alias","id")):invalid()
    # Do not introduce second-level or every-minute scheduling through this
    # adapter. Fixed hour/minute/second and selected minute divisors only.
    if "hours" in v and not (v["hours"]=="*" or type(v["hours"]) is int and 0<=v["hours"]<=23):invalid()
    if "minutes" in v and not (type(v["minutes"]) is int and 0<=v["minutes"]<=59 or v["minutes"] in ("/5","/10","/15","/20","/30")):invalid()
    if "seconds" in v and not (type(v["seconds"]) is int and 0<=v["seconds"]<=59):invalid()

def clause_entities(v):
    values=v if isinstance(v,list) else [v]
    return 1<=len(values)<=12 and all(entity(x) for x in values) and len(set(values))==len(values)

def state_values(v,allow_null=False):
    if v is None:return allow_null
    values=v if isinstance(v,list) else [v]
    return 1<=len(values)<=12 and all(isinstance(x,str) and STATE.fullmatch(x) for x in values) and len(set(values))==len(values)

def numeric_limit(v):
    return number(v) or entity(v) and v.split(".")[0] in ("sensor","number","input_number","zone")

NUMERIC_ATTRIBUTES={"current_temperature","temperature","humidity","current_humidity","brightness","percentage","current_position","current","voltage","power","energy","battery_level"}

def clause(v,kind,depth=0):
    if not isinstance(v,dict) or depth>5:invalid()
    v=step_metadata(v,("enabled",))
    legacy="platform" if kind=="trigger" else kind
    if kind=="trigger" and v.get(kind,v.get(legacy))=="time_pattern":
        time_pattern(v,kind)
        return
    if v.get(kind,v.get(legacy))=="template":
        keys(v,(kind,legacy,"value_template","alias","id","for"),("value_template",))
        if kind!=legacy and kind in v and legacy in v:invalid()
        if not predicate(v["value_template"]) or any(k in v and not text(v[k]) for k in ("alias","id")):invalid()
        if "for" in v:
            if kind!="trigger":invalid()
            duration(v["for"])
        return
    if kind=="condition" and v.get("condition")=="time":
        keys(v,("condition","before","after","weekday","alias"),("condition",))
        if "alias" in v and not text(v["alias"]):invalid()
        if not set(v)&{"before","after","weekday"}:invalid()
        if any(k in v and not clock(v[k]) for k in ("before","after")):invalid()
        if "weekday" in v:
            days=v["weekday"] if isinstance(v["weekday"],list) else [v["weekday"]]
            if not 1<=len(days)<=7 or any(not isinstance(d,str) or d not in WEEKDAYS for d in days) or len(set(days))!=len(days):invalid()
        return
    if kind=="condition" and v.get("condition")=="trigger":
        keys(v,("condition","id","alias"),("condition","id"))
        if "alias" in v and not text(v["alias"]):invalid()
        ids=v["id"] if isinstance(v["id"],list) else [v["id"]]
        if not 1<=len(ids)<=20 or any(not text(i) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}",i) for i in ids) or len(set(ids))!=len(ids):invalid()
        return
    if kind=="condition" and v.get("condition") in ("and","or","not"):
        keys(v,("condition","conditions","alias"),("condition","conditions"))
        if "alias" in v and not text(v["alias"]):invalid()
        array(v["conditions"],lambda x:clause(x,"condition",depth+1),1)
        return
    legacy="platform" if kind=="trigger" else kind
    keys(v,(legacy,kind,"entity_id","from","to","not_from","not_to","state","above","below","at","alias","id","for","match","attribute"))
    if "for" in v:
        t=v.get(kind,v.get(legacy))
        if not (t=="state" or kind=="trigger" and t=="numeric_state"):invalid()
        duration(v["for"])
    if any(k in v and not text(v[k]) for k in ("alias","id")):invalid()
    if kind=="condition" and set(v)&{"from","to","not_from","not_to","at"} or kind=="trigger" and set(v)&{"state","match"}:invalid()
    if kind!=legacy and kind in v and legacy in v:invalid()
    t=v.get(kind,v.get(legacy))
    if t=="time" and kind=="trigger":
        times=v.get("at") if isinstance(v.get("at"),list) else [v.get("at")]
        if not 1<=len(times)<=20 or any(not isinstance(x,str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?",x) for x in times) or len({x if len(x)==8 else x+":00" for x in times})!=len(times) or set(v)&{"entity_id","from","to","not_from","not_to","above","below","attribute","match"}:invalid()
        return
    if t not in ("state","numeric_state") or not clause_entities(v.get("entity_id")) or "at" in v:invalid()
    if t=="state":
        fields=("from","to","not_from","not_to") if kind=="trigger" else ("state",)
        if set(v)&{"above","below","attribute"} or not any(k in v for k in fields) or any(k in v and not state_values(v[k],k in ("from","to")) for k in fields):invalid()
        if {"from","not_from"}<=set(v) or {"to","not_to"}<=set(v):invalid()
        if "match" in v and v["match"] not in ("all","any"):invalid()
    else:
        if set(v)&{"from","to","not_from","not_to","state","match"} or not set(v)&{"above","below"} or any(k in v and not numeric_limit(v[k]) for k in ("above","below")):invalid()
        if "attribute" in v and (not isinstance(v["attribute"],str) or v["attribute"] not in NUMERIC_ATTRIBUTES):invalid()
        if "above" in v and "below" in v:
            if number(v["above"]) and number(v["below"]) and v["above"]>=v["below"] or v["above"]==v["below"]:invalid()

def array(v,fn,minimum=0):
    if not isinstance(v,list) or not minimum<=len(v)<=30:invalid()
    for x in v:fn(x)

# Upper bound on expanded action nodes, including every branch, so even
# nested count repeats cannot create an unbounded execution schedule.
def action_cost(v):
    if "repeat" in v:return 1+v["repeat"]["count"]*sum(action_cost(x) for x in v["repeat"]["sequence"])
    if "parallel" in v or "sequence" in v:return 1+sum(action_cost(x) for x in v.get("parallel",v.get("sequence")))
    if "choose" in v:return 1+sum(action_cost(x) for c in v["choose"] for x in c["sequence"])+sum(action_cost(x) for x in v.get("default",[]))
    if "if" in v:return 1+sum(action_cost(x) for k in ("then","else") for x in v.get(k,[]))
    return 1

def bounded_actions(v):
    array(v,action,1)
    if sum(action_cost(x) for x in v)>500:invalid()

def paired(v,a,b):
    if (a in v)==(b in v):invalid()
    return v.get(a,v.get(b))

BLUEPRINT_ENTITY=re.compile(r"(?:sensor|binary_sensor|input_boolean|switch|light|climate|fan|cover|number|input_number|select|input_select)\.[a-z0-9_]{1,60}\Z")
BLUEPRINT_KEY=re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_-]{0,59}\Z")
BLUEPRINT_PART=re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,99}\Z")

def blueprint_config(domain,v):
    from extended_read import SECRET
    if domain not in ("automation","script"):invalid()
    common=("alias","description","use_blueprint","mode","max","max_exceeded")
    keys(v,common+(("initial_state",) if domain=="automation" else ("icon",)),("alias","use_blueprint"))
    if not text(v["alias"]) or "initial_state" in v and type(v["initial_state"]) is not bool:invalid()
    ref=v["use_blueprint"]
    keys(ref,("path","input"),("path","input"))
    path=ref["path"]
    if not isinstance(path,str) or len(path)>240 or not path.endswith(".yaml") or SECRET.search(path) or not 1<=len(path.split("/"))<=5 or not all(BLUEPRINT_PART.fullmatch(x) for x in path.split("/")):invalid()
    inputs=ref["input"]
    if not isinstance(inputs,dict) or len(inputs)>20:invalid()
    def safe_entity(x):
        return isinstance(x,str) and BLUEPRINT_ENTITY.fullmatch(x) and not SECRET.search(x)
    for k,x in inputs.items():
        if not isinstance(k,str) or not BLUEPRINT_KEY.fullmatch(k) or SECRET.search(k) or k in ("__proto__","constructor","prototype"):invalid()
        if type(x) is bool or number(x) and abs(x)<=1000000 or safe_entity(x):continue
        if not isinstance(x,list) or not 1<=len(x)<=8 or not all(safe_entity(e) for e in x) or len(set(x))!=len(x):invalid()

def blueprint_evidence(domain,id,prior,desired,io):
    a=prior is not None and "use_blueprint" in prior
    b=desired is not None and "use_blueprint" in desired
    if not (a or b):return None
    if prior is not None and desired is not None and (not (a and b) or prior["use_blueprint"]["path"]!=desired["use_blueprint"]["path"]):invalid()
    result={}
    for k,v in (("prior",prior),("desired",desired)):
        h=None if v is None else io(domain,id,"VALIDATE_BLUEPRINT",v)
        if v is not None and (not isinstance(h,str) or not re.fullmatch(r"[a-f0-9]{64}",h)):raise BridgeError("BLUEPRINT_UNVERIFIED")
        result[k]=h
    return result

def normalize(domain,id,value):
    target(domain,id)
    if domain in metadata_editor.DOMAINS:return metadata_editor.normalize(domain,id,value)
    if not isinstance(value,dict):invalid()
    v=copy.deepcopy(value)
    if "id" in v:
        if domain=="script" or v["id"]!=id:invalid()
        del v["id"]
    if "use_blueprint" in v:
        blueprint_config(domain,v)
    elif domain=="automation":
        keys(v,("alias","description","trigger","triggers","condition","conditions","action","actions","mode","initial_state","max","max_exceeded"),("alias",))
        array(paired(v,"trigger","triggers"),lambda x:clause(x,"trigger"),1)
        bounded_actions(paired(v,"action","actions"))
        if "condition" in v or "conditions" in v:array(paired(v,"condition","conditions"),lambda x:clause(x,"condition"))
        if "initial_state" in v and type(v["initial_state"]) is not bool:invalid()
    elif domain=="script":
        keys(v,("alias","description","sequence","mode","icon","max","max_exceeded"),("alias","sequence"))
        bounded_actions(v["sequence"])
    else:
        keys(v,("name","entities","icon"),("name","entities"))
        if not isinstance(v["entities"],dict) or not 1<=len(v["entities"])<=30:invalid()
        for e,state in v["entities"].items():
            if not entity(e) or e.split(".")[0] not in ("switch","light","input_boolean","fan","climate") or not scene_state(e,state):invalid()
    if any(k in v and not text(v[k]) for k in ("alias","name")):invalid()
    if "description" in v and v["description"]!="" and not text(v["description"],240):invalid()
    if "icon" in v and (not isinstance(v["icon"],str) or not re.fullmatch(r"mdi:[a-z0-9-]{1,80}",v["icon"])):invalid()
    if "mode" in v and v["mode"] not in ("single","restart","queued","parallel"):invalid()
    if "max" in v and (v.get("mode") not in ("queued","parallel") or type(v["max"]) is not int or not 2<=v["max"]<=20):invalid()
    if "max_exceeded" in v and v["max_exceeded"] not in ("debug","info","warning","error","critical","silent"):invalid()
    if len(json.dumps(v,ensure_ascii=False,allow_nan=False).encode())>6000:invalid()
    return v

def request(domain,id,method="GET",value=None,token=None,opener=None,prior=None):
    target(domain,id)
    if domain in metadata_editor.DOMAINS:
        if method=="GET":return metadata_editor.read(domain,id)
        if method=="VALIDATE_REFERENCES":return metadata_editor.validate_references(domain,value)
        if method=="POST" and prior is not None:return metadata_editor.update(domain,id,prior,value)
        invalid()
    if method=="VALIDATE_BLUEPRINT":
        from core_reads import _exchange
        instance=normalize(domain,id,value)
        if "use_blueprint" not in instance:invalid()
        ref=instance["use_blueprint"]
        raw=_exchange("blueprint/substitute",{"domain":domain,"path":ref["path"],"input":ref["input"]},token)
        if not isinstance(raw,dict) or set(raw)!={"substituted_config"} or not isinstance(raw["substituted_config"],dict):raise BridgeError("BLUEPRINT_UNVERIFIED")
        expanded={**raw["substituted_config"],**{k:v for k,v in instance.items() if k!="use_blueprint"}}
        if "use_blueprint" in expanded:raise BridgeError("BLUEPRINT_UNVERIFIED")
        return record_digest(normalize(domain,id,expanded))
    if method not in ("GET","POST","DELETE"):invalid()
    token=os.environ.get("SUPERVISOR_TOKEN") if token is None else token
    if not token:raise BridgeError("SUPERVISOR_TOKEN_MISSING")
    if method=="POST":value=normalize(domain,id,value)
    req=Request(BASE+"config/"+domain+"/config/"+id,
                data=json.dumps(value,allow_nan=False).encode() if method=="POST" else None,
                method=method,headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"})
    try:
        with (opener or build_opener(ProxyHandler({}),NoRedirect())).open(req,timeout=12) as res:
            if method!="GET":return None
            raw=res.read(64001)
            if len(raw)>64000:invalid()
            return normalize(domain,id,json.loads(raw))
    except HTTPError as exc:
        if method=="GET" and exc.code==404:return None
        raise BridgeError("CONFIG_READ_FAILED" if method=="GET" else "WRITE_UNVERIFIED") from None
    except (URLError,OSError,TimeoutError,ValueError,TypeError,RecursionError):
        raise BridgeError("CONFIG_READ_FAILED" if method=="GET" else "WRITE_UNVERIFIED") from None

def read_config(settings,args,io=request):
    if not read_enabled(settings):raise BridgeError("CONFIG_WRITES_DISABLED")
    keys(args,("domain","config_id"),("domain","config_id"))
    domain,id=args["domain"],args["config_id"]
    target(domain,id)
    if domain not in read_domains(settings):raise BridgeError("OPERATION_NOT_ALLOWED")
    if domain=="supervisor_app_options" and id not in settings.get("app_option_slugs",()):raise BridgeError("OPERATION_NOT_ALLOWED")
    result=io(domain,id)
    return {"domain":domain,"config_id":id,"configuration":None if result is None else normalize(domain,id,result),"scope":"validated_subset"}

def operation(settings,args,io=request):
    if not enabled(settings):raise BridgeError("CONFIG_WRITES_DISABLED")
    keys(args,("domain","config_id","operation","configuration"),("domain","config_id","operation"))
    domain,id,a=args["domain"],args["config_id"],args["operation"]
    target(domain,id)
    if domain in ("supervisor_app","supervisor_app_options","supervisor_backup_policy"):
        from system_operations import enabled as system_enabled
        if not system_enabled(settings):raise BridgeError("WRITE_DISABLED")
    if a not in ("create","update","delete") or ("configuration" in args)==(a=="delete") or domain in metadata_editor.DOMAINS and a!="update":invalid()
    desired=None
    if a!="delete":
        raw=args["configuration"]
        if not isinstance(raw,str) or len(raw.encode())>6000:invalid()
        try:desired=normalize(domain,id,json.loads(raw))
        except (ValueError,TypeError,RecursionError):invalid()
    prior=read_config(settings,{"domain":domain,"config_id":id},io)["configuration"]
    if (a=="create")!=(prior is None):raise BridgeError("CONFIG_CONFLICT")
    if domain=="supervisor_app_options" and (metadata_editor.app_schema(prior)!=metadata_editor.app_schema(desired)):invalid()
    if prior==desired:raise BridgeError("CONFIG_NO_CHANGE")
    if domain in metadata_editor.REFERENCE_DOMAINS or domain in ("entity_registry","device_registry") and desired.get("area_id") is not None and desired.get("area_id")!=prior.get("area_id"):
        io(domain,id,"VALIDATE_REFERENCES",desired)
    evidence=blueprint_evidence(domain,id,prior,desired,io)
    return {"kind":"configuration","domain":domain,"config_id":id,"action":a,"prior":prior,"desired":desired,**({"blueprint_evidence":evidence} if evidence is not None else {})}

def restore_operation(settings,args,io=request,backups=BACKUPS):
    if not enabled(settings):raise BridgeError("CONFIG_WRITES_DISABLED")
    keys(args,("backup_id",),("backup_id",))
    try:
        op=load_record(backups,args["backup_id"])
        receipt=load_record(backups,args["backup_id"],True)
        if op.get("kind")!="configuration" or receipt.get("operation_digest")!=record_digest(op) or receipt.get("after")!=op["desired"]:raise BridgeError("BACKUP_INVALID")
        a="delete" if op["prior"] is None else "create" if op["desired"] is None else "update"
        reverse=operation(settings,{"domain":op["domain"],"config_id":op["config_id"],"operation":a,**({} if a=="delete" else {"configuration":json.dumps(op["prior"],ensure_ascii=False)})},io)
        if reverse["prior"]!=op["desired"]:raise BridgeError("STATE_CHANGED")
        if "blueprint_evidence" in op or "blueprint_evidence" in reverse:
            old=op.get("blueprint_evidence")
            if not isinstance(old,dict) or set(old)!={"prior","desired"} or reverse.get("blueprint_evidence")!={"prior":old["desired"],"desired":old["prior"]}:raise BridgeError("STATE_CHANGED")
            if "blueprint_digest" not in receipt or receipt["blueprint_digest"]!=old["desired"]:raise BridgeError("BACKUP_INVALID")
        return reverse
    except (OSError,ValueError,TypeError,KeyError):raise BridgeError("BACKUP_INVALID") from None

def apply(settings,op,id,io=request,backups=BACKUPS):
    a=op["action"];domain=op["domain"];key=op["config_id"]
    args={"domain":domain,"config_id":key,"operation":a,**({} if a=="delete" else {"configuration":json.dumps(op["desired"],ensure_ascii=False)})}
    if operation(settings,args,io)!=op:raise BridgeError("STATE_CHANGED")
    save_verified_record(backups,id,op)
    # Verify the expanded native configuration again after durable backup,
    # before dispatch. HA does not offer an atomic template-version pin.
    if "blueprint_evidence" in op and blueprint_evidence(domain,key,op["prior"],op["desired"],io)!=op["blueprint_evidence"]:raise BridgeError("STATE_CHANGED")
    if domain in metadata_editor.DOMAINS:io(domain,key,"POST",op["desired"],prior=op["prior"])
    else:io(domain,key,"DELETE" if a=="delete" else "POST",op["desired"])
    from system_operations import retry_read
    def verify():
        observed=read_config(settings,{"domain":domain,"config_id":key},io)["configuration"]
        if observed!=op["desired"]:raise BridgeError("WRITE_UNVERIFIED")
        if "blueprint_evidence" in op and observed is not None and io(domain,key,"VALIDATE_BLUEPRINT",observed)!=op["blueprint_evidence"]["desired"]:raise BridgeError("WRITE_UNVERIFIED")
        return observed
    observed=retry_read(verify)
    save_verified_record(backups,id,{"operation_digest":record_digest(op),"after":observed,**({"blueprint_digest":op["blueprint_evidence"]["desired"]} if "blueprint_evidence" in op else {})},True)
    return {"configuration":observed,"backup_id":id,"verified":True,**({"blueprint_digest":op["blueprint_evidence"]["desired"]} if "blueprint_evidence" in op else {})}


# Bounded partial editor for existing native automation/script records.
# Only validated changed leaves enter plans; all other fields stay local.
# The native config API performs its own whole-record validation.
PATCH_ACTION="native_config_patch"
PATCH_HASH=re.compile(r"[a-f0-9]{64}\Z")
MAX_NATIVE_PATCH_BYTES=262144

def patch_target(value):
    if not isinstance(value,str) or len(value)>120 or value.count(":")!=1:invalid()
    domain,key=value.split(":",1)
    if domain not in ("automation","script") or domain=="script" and not re.fullmatch(r"[a-z0-9_]+",key):invalid()
    target(domain,key)
    return domain,key

def patch_structural_kind(domain,path):
    if not isinstance(path,list) or not path or path[-1] not in ("entry","entries"):return None
    is_list=path[-1]=="entries"
    prefix=path[:-1]
    item=prefix+[0] if is_list else prefix
    patch_path(domain,item+["alias"])
    if len(item)<2:invalid()
    parent=item[-2]
    kind="trigger" if parent in ("trigger","triggers") else "condition" if parent in ("condition","conditions","if") else "action"
    if is_list and kind=="trigger":invalid()
    return "structural_"+kind+("s" if is_list else "")

def patch_path(domain,path):
    structural=patch_structural_kind(domain,path)
    if structural is not None:return structural
    if not isinstance(path,list):invalid()
    if len(path)==1 and (path[0] in ("alias","description") or domain=="script" and path[0]=="icon"):return "metadata"
    if len(path)==1 and path[0] in ("mode","max","max_exceeded"):return "execution_setting"
    if not 3<=len(path)<=14 or type(path[1]) is not int or not 0<=path[1]<=999:invalid()
    if domain=="automation" and path[0] in ("trigger","triggers") and len(path)==3:
        if path[2] in ("alias","enabled"):return "step_"+path[2]
        if path[2]=="value_template":return "predicate"
        if path[2]=="at":return "time"
        if path[2]=="for":return "trigger_duration"
        if path[2] in ("hours","minutes","seconds"):return "time_pattern"
        if path[2] in ("above","below"):return "trigger_threshold"
        if path[2] in ("from","to","not_from","not_to"):return "trigger_state"
    def condition_kind(start,budget):
        hops=path[start:-1]
        if len(hops)%2 or len(hops)>budget*2 or any(hops[i]!="conditions" or type(hops[i+1]) is not int or not 0<=hops[i+1]<=29 for i in range(0,len(hops),2)):invalid()
        kinds={"value_template":"predicate","above":"condition_threshold","below":"condition_threshold","before":"condition_time","after":"condition_time","weekday":"condition_weekday","for":"condition_duration","state":"condition_state","alias":"step_alias","enabled":"step_enabled"}
        if not isinstance(path[-1],str) or path[-1] not in kinds:invalid()
        return kinds[path[-1]]
    if domain=="automation" and path[0] in ("condition","conditions"):return condition_kind(2,3)
    if not (path[0] in ("action","actions") if domain=="automation" else path[0]=="sequence"):invalid()
    i=2;hops=0
    while i<len(path)-1:
        key=path[i]
        if i==len(path)-2 and key=="data" and path[i+1] in NOTIFICATION_FIELDS:return "notification_text"
        if i==len(path)-2 and key=="data" and path[i+1] in ("value","temperature","hvac_mode","percentage","position","option","brightness","brightness_pct","color_temp_kelvin"):return "action_parameter"
        if i==len(path)-2 and key=="repeat" and path[i+1]=="count":return "repeat_count"
        if key=="choose":
            if i+4>=len(path) or type(path[i+1]) is not int or not 0<=path[i+1]<=29 or path[i+2] not in ("sequence","conditions") or type(path[i+3]) is not int or not 0<=path[i+3]<=29:invalid()
            if path[i+2]=="conditions":
                if hops>=3:invalid()
                return condition_kind(i+4,2-hops)
            i+=4
        elif key=="if":
            if hops>=3 or i+2>=len(path) or type(path[i+1]) is not int or not 0<=path[i+1]<=29:invalid()
            return condition_kind(i+2,2-hops)
        elif key=="conditions":
            return condition_kind(i,3-hops)
        elif key=="repeat":
            if i+3>=len(path) or path[i+1]!="sequence" or type(path[i+2]) is not int or not 0<=path[i+2]<=29:invalid()
            i+=3
        elif key in ("default","then","else","parallel","sequence"):
            if i+2>=len(path) or type(path[i+1]) is not int or not 0<=path[i+1]<=29:invalid()
            i+=2
        else:invalid()
        hops+=1
        if hops>3:invalid()
    if path[-1] not in ("delay","timeout","wait_template","alias","enabled","continue_on_error","continue_on_timeout"):return condition_kind(i,3-hops)
    return {"wait_template":"predicate","alias":"step_alias","enabled":"step_enabled","continue_on_error":"action_continue_on_error","continue_on_timeout":"action_continue_on_timeout"}.get(path[-1],path[-1])

def patch_value(domain,path,value):
    kind=patch_path(domain,path)
    if kind.startswith("structural_"):
        try:size=len(json.dumps(value,ensure_ascii=True,separators=(",",":"),allow_nan=False))
        except (ValueError,TypeError,RecursionError):invalid()
        if size>800:invalid()
        if kind=="structural_trigger":clause(value,"trigger")
        elif kind=="structural_condition":clause(value,"condition")
        elif kind=="structural_action":bounded_actions([value])
        elif kind=="structural_conditions":array(value,lambda x:clause(x,"condition"),0 if len(path)==2 else 1)
        elif kind=="structural_actions":
            if value==[] and path[-2] in ("default","else"):return
            bounded_actions(value)
        else:invalid()
    elif kind=="predicate":
        if not predicate(value):invalid()
    elif kind=="step_alias":
        if not isinstance(value,str) or not text(value) or any(t in value for t in ("{{","{%","{#")):invalid()
    elif kind in ("step_enabled","action_continue_on_error","action_continue_on_timeout"):
        if type(value) is not bool:invalid()
    elif kind=="repeat_count":
        if not integer_range(value,1,20):invalid()
    elif kind=="notification_text":
        if not notification_text(path[-1],value):invalid()
    elif kind=="action_parameter":
        field=path[-1]
        if not (number(value) if field=="value" else valid_parameter(field,value)):invalid()
    elif kind in ("delay","timeout","trigger_duration","condition_duration"):duration(value)
    elif kind in ("trigger_threshold","condition_threshold"):
        if not number(value):invalid()
    elif kind in ("trigger_state","condition_state"):
        # Existing literal state operands only; null/wildcard and arbitrary templates excluded.
        values=value if isinstance(value,list) else [value]
        if not state_values(value) or any(len(x)>32 or safe_text(x)!=x for x in values):invalid()
    elif kind in ("condition_time","condition_weekday"):clause({"condition":"time",path[-1]:value},"condition")
    elif kind=="time":clause({"trigger":"time","at":value},"trigger")
    elif kind=="time_pattern":
        # Validate the literal against the same bounded native pattern rules.
        sample={"trigger":"time_pattern","hours":"*"}
        sample[path[2]]=value
        clause(sample,"trigger")
    elif kind=="execution_setting":
        if path[0]=="mode" and (not isinstance(value,str) or value not in ("single","restart","queued","parallel")):invalid()
        if path[0]=="max" and (type(value) is not int or not 2<=value<=30):invalid()
        if path[0]=="max_exceeded" and (not isinstance(value,str) or value not in ("debug","info","warning","error","critical","silent")):invalid()
    elif path[0]=="icon":
        if not isinstance(value,str) or not re.fullmatch(r"mdi:[a-z0-9-]{1,80}",value):invalid()
    elif not (path[0]=="description" and value=="" or text(value,240 if path[0]=="description" else 120)) or not isinstance(value,str) or any(t in value for t in ("{{","{%","{#")):invalid()

def patch_pairs(pairs):
    result={}
    for k,v in pairs:
        if k in result:invalid()
        result[k]=v
    return result

def patch_request(op):
    keys(op,("action","target","configuration"),("action","target","configuration"))
    if op["action"]!=PATCH_ACTION:invalid()
    domain,key=patch_target(op["target"])
    raw=op["configuration"]
    if not isinstance(raw,str) or len(raw)>1500:invalid()
    try:request=json.loads(raw,object_pairs_hook=patch_pairs)
    except (ValueError,TypeError,RecursionError):invalid()
    keys(request,("expected_sha256","result_sha256","edits"),("expected_sha256","edits"))
    for name in ("expected_sha256","result_sha256"):
        if name in request and (not isinstance(request[name],str) or not PATCH_HASH.fullmatch(request[name])):invalid()
    if request.get("result_sha256")==request["expected_sha256"]:invalid()
    edits=request["edits"]
    if not isinstance(edits,list) or not 1<=len(edits)<=4:invalid()
    seen=set()
    for edit in edits:
        keys(edit,("path","value"),("path","value"))
        patch_value(domain,edit["path"],edit["value"])
        if patch_path(domain,edit["path"]).startswith("structural_") and len(edits)!=1:invalid()
        identity=tuple(edit["path"])
        if identity in seen:invalid()
        seen.add(identity)
    return domain,key,request

def patch_parse(op):
    patch_request(op)
    return dict(op)

def patch_digest(domain,key,raw):
    if not isinstance(raw,dict) or "use_blueprint" in raw:invalid()
    if domain=="automation":
        if raw.get("id")!=key or ("trigger" in raw)==("triggers" in raw) or ("action" in raw)==("actions" in raw) or ("condition" in raw and "conditions" in raw):invalid()
    elif "id" in raw or "sequence" not in raw:invalid()
    try:encoded=json.dumps(raw,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
    except (ValueError,TypeError,RecursionError):invalid()
    if len(encoded)>MAX_NATIVE_PATCH_BYTES:invalid()
    from hashlib import sha256
    return sha256(encoded).hexdigest()

# An existing bounded leaf may be edited even when an unrelated sibling
# inside the same native control block is opaque. Never validate the
# opaque sibling by projecting it into the approved edit or activating it.
SCOPED_LEAF_KINDS=frozenset(("delay","timeout","action_parameter","notification_text",
    "condition_threshold","condition_time","condition_weekday","condition_duration",
    "condition_state","predicate","step_alias"))
_SAMPLE_ACTION={"delay":1}
_SAMPLE_CONDITION={"condition":"time","before":"12:00"}

def scoped_leaf_owner(top,path,kind,role):
    """Validate only the actual selected control path and its terminal owner.

    Child lists outside the selected path remain opaque. Skeletons are
    used only for validation; never written, returned or used as backups.
    Whole-block replacement, activation and execution-setting changes
    retain the original full-branch validator.
    """
    if kind not in SCOPED_LEAF_KINDS or role not in ("action","condition"):invalid()
    steps=path[2:-2] if kind in ("action_parameter","notification_text") else path[2:-1]
    if not steps:invalid()
    node=top
    def child_list(value,sample,minimum=0):
        if not isinstance(value,list) or not minimum<=len(value)<=30:invalid()
        return [sample] if value else []
    def member(value,index):
        if not isinstance(value,list) or type(index) is not int or not 0<=index<len(value):invalid()
        return value[index]
    def group_condition(value):
        if not isinstance(value,dict) or value.get("condition") not in ("and","or","not"):invalid()
        skeleton=dict(value)
        skeleton["conditions"]=child_list(value.get("conditions"),_SAMPLE_CONDITION,1)
        clause(skeleton,"condition")
    while steps:
        if not isinstance(node,dict):invalid()
        field=steps[0]
        if field=="conditions" and (role=="condition" or "condition" in node):
            if len(steps)<2:invalid()
            group_condition(node)
            node=member(node["conditions"],steps[1]);steps=steps[2:];role="condition"
            continue
        if role!="action":invalid()
        skeleton=dict(node)
        if field in ("choose","default"):
            branches=node.get("choose")
            if not isinstance(branches,list) or not 1<=len(branches)<=30:invalid()
            sanitized=[]
            for branch in branches:
                # The control envelope must be recognizable; the children
                # (including other branches) need not be supported leaves.
                keys(branch,("conditions","sequence","alias"),("conditions","sequence"))
                b=dict(branch)
                b["conditions"]=child_list(branch["conditions"],_SAMPLE_CONDITION,1)
                b["sequence"]=child_list(branch["sequence"],_SAMPLE_ACTION,1)
                sanitized.append(b)
            skeleton["choose"]=sanitized
            if "default" in node:skeleton["default"]=child_list(node["default"],_SAMPLE_ACTION)
            action(skeleton)
            if field=="choose":
                if len(steps)<4 or steps[2] not in ("conditions","sequence"):invalid()
                branch=member(branches,steps[1])
                role="condition" if steps[2]=="conditions" else "action"
                node=member(branch[steps[2]],steps[3]);steps=steps[4:]
            else:
                if len(steps)<2 or "default" not in node:invalid()
                node=member(node["default"],steps[1]);steps=steps[2:]
        elif field in ("if","then","else"):
            if len(steps)<2 or field not in node:invalid()
            skeleton["if"]=child_list(node.get("if"),_SAMPLE_CONDITION,1)
            skeleton["then"]=child_list(node.get("then"),_SAMPLE_ACTION,1)
            if "else" in node:skeleton["else"]=child_list(node["else"],_SAMPLE_ACTION)
            action(skeleton)
            role="condition" if field=="if" else "action"
            node=member(node[field],steps[1]);steps=steps[2:]
        elif field in ("parallel","sequence"):
            if len(steps)<2 or field not in node:invalid()
            skeleton[field]=child_list(node[field],_SAMPLE_ACTION,1)
            action(skeleton)
            node=member(node[field],steps[1]);steps=steps[2:]
        elif field=="repeat":
            if len(steps)<3 or steps[1]!="sequence":invalid()
            repeat=node.get("repeat")
            keys(repeat,("count","sequence"),("count","sequence"))
            skeleton["repeat"]={**repeat,"sequence":child_list(repeat["sequence"],_SAMPLE_ACTION,1)}
            action(skeleton)
            node=member(repeat["sequence"],steps[2]);steps=steps[3:]
        else:invalid()
    if role=="condition":clause(node,"condition")
    else:bounded_actions([node])
    return node

def patch_node(domain,raw,path):
    kind=patch_path(domain,path)
    if kind.startswith("structural_"):
        prefix=path[:-1]
        if len(prefix)>=2:
            root=raw.get(prefix[0])
            if not isinstance(root,list) or type(prefix[1]) is not int or prefix[1]>=len(root):invalid()
            top=root[prefix[1]]
            if prefix[0] in ("trigger","triggers"):clause(top,"trigger")
            elif prefix[0] in ("condition","conditions"):clause(top,"condition")
            else:bounded_actions([top])
        current=raw
        for step in prefix:
            if isinstance(current,dict) and isinstance(step,str) and step in current:current=current[step]
            elif isinstance(current,list) and type(step) is int and 0<=step<len(current):current=current[step]
            else:invalid()
        patch_value(domain,path,current)
        return {path[-1]:current}
    if kind in ("metadata","execution_setting"):
        if path[0] not in raw:invalid()
        if kind=="execution_setting":
            # Keep the existing execution-mode contract consistent without
            # rebuilding or interpreting unrelated complex actions.
            for field in ("mode","max","max_exceeded"):
                if field in raw:patch_value(domain,[field],raw[field])
            if "max" in raw and raw.get("mode") not in ("queued","parallel"):invalid()
        return raw
    name,index=path[:2]
    group=raw.get(name)
    if not isinstance(group,list) or index>=len(group):invalid()
    node=group[index]
    # Validate the complete touched top-level action including its branches.
    # Other top-level actions remain untouched, even when opaque.
    if name in ("trigger","triggers"):
        clause(node,"trigger")
        trigger=node.get("trigger",node.get("platform"))
        if kind=="time" and trigger!="time" or kind=="time_pattern" and trigger!="time_pattern" or kind=="trigger_duration" and trigger not in ("state","numeric_state","template") or kind=="trigger_threshold" and trigger!="numeric_state" or kind=="trigger_state" and trigger!="state":invalid()
    else:
        role="condition" if name in ("condition","conditions") else "action"
        try:
            if role=="condition":clause(node,"condition")
            else:bounded_actions([node])
        except BridgeError:
            scoped_leaf_owner(node,path,kind,role)
    for step in path[2:-1]:
        if isinstance(node,dict) and isinstance(step,str) and step in node:
            node=node[step]
        elif isinstance(node,list) and type(step) is int and 0<=step<len(node):
            node=node[step]
        else:invalid()
    if not isinstance(node,dict) or path[-1] not in node:invalid()
    # Full top-level action has already passed bounded_actions. Bind the
    # terminal parameter to its exact existing service or repeat container.
    if kind in ("action_parameter","repeat_count","notification_text"):
        owner=group[index]
        for step in path[2:-2]:owner=owner[step]
        action(owner)
        if kind=="repeat_count":
            if "repeat" not in owner or owner["repeat"] is not node:invalid()
        elif kind=="notification_text":
            service=owner.get("action",owner.get("service"))
            if service not in NOTIFICATION_SERVICES or owner.get("data") is not node or path[-1] not in NOTIFICATION_FIELDS:invalid()
        else:
            service=owner.get("action",owner.get("service"))
            fields=("value",) if service in NUMERIC else ("brightness","brightness_pct","color_temp_kelvin") if service=="light.turn_on" else TYPED_DATA.get(service,())
            if path[-1] not in fields or owner.get("data") is not node:invalid()
    if kind in ("timeout","action_continue_on_timeout") and not ("wait_for_trigger" in node or "wait_template" in node):invalid()
    if kind in ("step_alias","step_enabled","action_continue_on_error","action_continue_on_timeout"):
        if name in ("trigger","triggers"):clause(node,"trigger")
        elif name in ("condition","conditions"):clause(node,"condition")
        else:action(node)
    if kind=="predicate":
        if path[-1]=="wait_template":
            action(node)
            if "wait_template" not in node:invalid()
        elif name in ("trigger","triggers"):
            if node.get("trigger",node.get("platform"))!="template":invalid()
        elif node.get("condition")!="template":invalid()
    if kind=="condition_threshold" and node.get("condition")!="numeric_state" or kind in ("condition_time","condition_weekday") and node.get("condition")!="time" or kind in ("condition_duration","condition_state") and node.get("condition")!="state":invalid()
    return node

def patch_candidates_page(domain,raw,offset=0,limit=40):
    """Bounded stable scan of existing eligible paths; no write authorization."""
    if type(offset) is not int or not 0<=offset<=4000 or type(limit) is not int or not 1<=limit<=40:invalid()
    items=[];visited=0;eligible=0;scan_limited=False;more=False
    def add(path):
        nonlocal eligible,more
        if more:return
        try:
            kind=patch_path(domain,path)
            node=patch_node(domain,raw,path)
            patch_value(domain,path,node[path[-1]])
        except BridgeError:return
        eligible+=1
        if eligible<=offset:return
        if len(items)>=limit:more=True;return
        items.append({"path":path,"kind":kind})
    def visit():
        nonlocal visited,scan_limited
        if more:return False
        if visited>=200:
            scan_limited=True;return False
        visited+=1
        return True
    def walk(node,path,depth):
        nonlocal scan_limited
        if not visit() or not isinstance(node,dict):return
        add(path+["entry"])
        for field in ("delay","timeout","wait_template","alias","enabled","continue_on_error","continue_on_timeout"):
            if field in node:add(path+[field])
        if "condition" in node:
            for leaf in ("above","below","before","after","weekday","for","state","value_template"):
                if leaf in node:add(path+[leaf])
        repeat=node.get("repeat")
        if isinstance(repeat,dict) and "count" in repeat:add(path+["repeat","count"])
        data=node.get("data")
        if isinstance(data,dict):
            for leaf in ("value","temperature","hvac_mode","percentage","position","option","brightness","brightness_pct","color_temp_kelvin","message","title"):
                if leaf in data:add(path+["data",leaf])
        if depth>=3:
            if any(isinstance(node.get(k),list) and node[k] for k in ("default","then","else","parallel","sequence","choose","if","conditions")) or isinstance(repeat,dict) and repeat.get("sequence"):scan_limited=True
            return
        for field in ("if","conditions"):
            children=node.get(field)
            if isinstance(children,list):
                add(path+[field,"entries"])
                for i,child in enumerate(children[:30]):conditions(child,path+[field,i],depth+1)
                if len(children)>30:scan_limited=True
        for field in ("default","then","else","parallel","sequence"):
            children=node.get(field)
            if isinstance(children,list):
                add(path+[field,"entries"])
                for i,child in enumerate(children[:30]):walk(child,path+[field,i],depth+1)
                if len(children)>30:scan_limited=True
        if isinstance(repeat,dict) and isinstance(repeat.get("sequence"),list):
            add(path+["repeat","sequence","entries"])
            for i,child in enumerate(repeat["sequence"][:30]):walk(child,path+["repeat","sequence",i],depth+1)
            if len(repeat["sequence"])>30:scan_limited=True
        branches=node.get("choose")
        if isinstance(branches,list):
            for i,branch in enumerate(branches[:30]):
                if not isinstance(branch,dict) or not isinstance(branch.get("sequence"),list):continue
                guards=branch.get("conditions")
                if isinstance(guards,list):
                    add(path+["choose",i,"conditions","entries"])
                    for j,child in enumerate(guards[:30]):conditions(child,path+["choose",i,"conditions",j],depth+1)
                    if len(guards)>30:scan_limited=True
                add(path+["choose",i,"sequence","entries"])
                for j,child in enumerate(branch["sequence"][:30]):
                    walk(child,path+["choose",i,"sequence",j],depth+1)
                if len(branch["sequence"])>30:scan_limited=True
            if len(branches)>30:scan_limited=True
    for field in ("alias","description","icon","mode","max","max_exceeded"):
        if field in raw:add([field])
    def conditions(node,path,depth):
        nonlocal scan_limited
        if not visit() or not isinstance(node,dict):return
        add(path+["entry"])
        for leaf in ("above","below","before","after","weekday","for","alias","enabled","state","value_template"):
            if leaf in node:add(path+[leaf])
        children=node.get("conditions")
        if isinstance(children,list):
            if depth>=3 and children or len(children)>30:scan_limited=True
            if depth<3:
                add(path+["conditions","entries"])
                for i,child in enumerate(children[:30]):conditions(child,path+["conditions",i],depth+1)
    roots=("action","actions","trigger","triggers","condition","conditions") if domain=="automation" else ("sequence",)
    for field in roots:
        rows=raw.get(field)
        if not isinstance(rows,list):continue
        if field not in ("trigger","triggers"):add([field,"entries"])
        for i,node in enumerate(rows):
            if more:break
            if visited>=200 or i>999:
                scan_limited=True;break
            if field in ("trigger","triggers"):
                if not visit():break
                if isinstance(node,dict):
                    add([field,i,"entry"])
                    for leaf in ("at","for","hours","minutes","seconds","above","below","alias","enabled","from","to","not_from","not_to","value_template"):
                        if leaf in node:add([field,i,leaf])
            elif field in ("condition","conditions"):conditions(node,[field,i],0)
            else:walk(node,[field,i],0)
    next_offset=offset+len(items) if more and offset+len(items)<=4000 else None
    if more and next_offset is None:scan_limited=True
    return ({"scope":"validated_existing_leaves","items":items,"truncated":next_offset is not None or scan_limited},
            {"offset":offset,"limit":limit,"next_offset":next_offset,"scan_limited":scan_limited})

def patch_candidates(domain,raw):
    return patch_candidates_page(domain,raw)[0]

def patch_prior_and_desired(op,raw):
    domain,key,request=patch_request(op)
    before=patch_digest(domain,key,raw)
    if before!=request["expected_sha256"]:raise BridgeError("STATE_CHANGED")
    wanted=copy.deepcopy(raw);values=[]
    for edit in request["edits"]:
        path=edit["path"]
        node=patch_node(domain,raw,path);old=node[path[-1]]
        patch_value(domain,path,old)
        kind=patch_path(domain,path)
        if kind=="structural_trigger" and (("id" in old)!=("id" in edit["value"]) or old.get("id")!=edit["value"].get("id")):invalid()
        values.append({"path":path,"value":copy.deepcopy(old)})
        # Each path has been resolved and validated on the original object.
        # All edits replace existing, non-overlapping leaves. Validate the
        # complete touched clauses/actions on the final copy, not on transient
        # intermediate states (e.g. moving both numeric bounds together).
        changed=wanted
        actual=path[:-1] if kind.startswith("structural_") else path
        for step in actual[:-1]:changed=changed[step]
        changed[actual[-1]]=copy.deepcopy(edit["value"])
    for edit in request["edits"]:patch_node(domain,wanted,edit["path"])
    after=patch_digest(domain,key,wanted)
    if before==after:raise BridgeError("CONFIG_NO_CHANGE")
    if "result_sha256" in request and request["result_sha256"]!=after:raise BridgeError("STATE_CHANGED")
    prior={"sha256":before,"values":values}
    if len(json.dumps(prior,ensure_ascii=True,separators=(",",":")))>1800:invalid()
    return prior,wanted

def patch_load(op,read):
    domain,key,_=patch_request(op)
    return read("config/"+domain+"/config/"+key)

def patch_inspect(op,read):
    return patch_prior_and_desired(op,patch_load(op,read))[0]

def patch_verify(op,evidence,read):
    domain,key,request=patch_request(op)
    if not isinstance(evidence,dict) or evidence.get("accepted") is not True:raise BridgeError("WRITE_UNVERIFIED")
    raw=patch_load(op,read);after=patch_digest(domain,key,raw)
    if after!=evidence.get("sha256") or after==request["expected_sha256"] or "result_sha256" in request and after!=request["result_sha256"]:raise BridgeError("WRITE_UNVERIFIED")
    values=[]
    for edit in request["edits"]:
        path=edit["path"];value=patch_node(domain,raw,path)[path[-1]]
        patch_value(domain,path,value)
        if json.dumps(value,sort_keys=True,allow_nan=False)!=json.dumps(edit["value"],sort_keys=True,allow_nan=False):raise BridgeError("WRITE_UNVERIFIED")
        values.append({"path":path,"value":value})
    return {"sha256":after,"values":values}

def patch_dispatch(op,prior,read,send,receipt,retry):
    domain,key,_=patch_request(op)
    fresh,wanted=patch_prior_and_desired(op,patch_load(op,read))
    if prior!=fresh:raise BridgeError("STATE_CHANGED")
    after=patch_digest(domain,key,wanted)
    # Private fixed route. The body is a copy of the exact native record,
    # with only the approved and individually validated leaves changed.
    response=send("config/"+domain+"/config/"+key,wanted)
    if not isinstance(response,dict) or response.get("result")!="ok":raise BridgeError("WRITE_UNVERIFIED")
    evidence={"accepted":True,"sha256":after}
    receipt(evidence)
    return "done",retry(lambda:patch_verify(op,evidence,read))
