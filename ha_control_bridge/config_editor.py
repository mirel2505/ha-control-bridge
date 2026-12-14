"""Reversible structured Core configuration subset, never arbitrary YAML/services."""
import copy
import json
import math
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

def invalid():
    raise BridgeError("INVALID_CONFIGURATION")

def enabled(settings):
    return settings.get("writes_enabled") is True and settings.get("read_scope")=="all" and settings.get("write_scope")=="approved" and settings.get("config_writes") is True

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
    if isinstance(v,str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d",v) and v!="00:00:00":return
    if number(v) and v==int(v) and 0<v<=86400:return
    invalid()

def action(v,depth=0):
    if not isinstance(v,dict) or depth>5:invalid()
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
    keys(v,("action","service","target","alias","data"),("target",))
    if ("action" in v)==("service" in v):invalid()
    service=v.get("action",v.get("service"))
    if not isinstance(service,str) or service not in ACTIONS|NUMERIC:invalid()
    keys(v["target"],("entity_id",),("entity_id",))
    e=v["target"]["entity_id"]
    if not entity(e) or not e.startswith(service.split(".")[0]+"."):invalid()
    if service in NUMERIC:
        keys(v.get("data"),("value",),("value",))
        if not number(v["data"]["value"]):invalid()
    elif "data" in v:invalid()
    if "alias" in v and not text(v["alias"]):invalid()

WEEKDAYS=("mon","tue","wed","thu","fri","sat","sun")
def clock(v):
    return isinstance(v,str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?",v) is not None

def clause(v,kind,depth=0):
    if not isinstance(v,dict) or depth>5:invalid()
    if kind=="condition" and v.get("condition")=="time":
        keys(v,("condition","before","after","weekday","alias"),("condition",))
        if "alias" in v and not text(v["alias"]):invalid()
        if not set(v)&{"before","after","weekday"}:invalid()
        if any(k in v and not clock(v[k]) for k in ("before","after")):invalid()
        if "weekday" in v:
            days=v["weekday"]
            if not isinstance(days,list) or not 1<=len(days)<=7 or any(d not in WEEKDAYS for d in days) or len(set(days))!=len(days):invalid()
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
    keys(v,(legacy,kind,"entity_id","from","to","state","above","below","at","alias","id","for"))
    if "for" in v:
        if kind!="trigger" or v.get(kind,v.get(legacy)) not in ("state","numeric_state"):invalid()
        duration(v["for"])
    if any(k in v and not text(v[k]) for k in ("alias","id")):invalid()
    if kind=="condition" and set(v)&{"from","to","at"} or kind=="trigger" and "state" in v:invalid()
    if kind!=legacy and kind in v and legacy in v:invalid()
    t=v.get(kind,v.get(legacy))
    if t=="time" and kind=="trigger":
        if not isinstance(v.get("at"),str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?",v["at"]) or set(v)&{"entity_id","from","to","above","below"}:invalid()
        return
    if t not in ("state","numeric_state") or not entity(v.get("entity_id")) or "at" in v:invalid()
    if t=="state":
        fields=("from","to") if kind=="trigger" else ("state",)
        if set(v)&{"above","below"} or not any(k in v for k in fields) or any(k in v and (not isinstance(v[k],str) or not STATE.fullmatch(v[k])) for k in fields):invalid()
    else:
        if set(v)&{"from","to","state"} or not set(v)&{"above","below"} or any(k in v and not number(v[k]) for k in ("above","below")):invalid()
        if "above" in v and "below" in v and v["above"]>=v["below"]:invalid()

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

def normalize(domain,id,value):
    target(domain,id)
    if domain in metadata_editor.DOMAINS:return metadata_editor.normalize(domain,id,value)
    if not isinstance(value,dict):invalid()
    v=copy.deepcopy(value)
    if "id" in v:
        if domain=="script" or v["id"]!=id:invalid()
        del v["id"]
    if domain=="automation":
        keys(v,("alias","description","trigger","triggers","condition","conditions","action","actions","mode","initial_state"),("alias",))
        array(paired(v,"trigger","triggers"),lambda x:clause(x,"trigger"),1)
        bounded_actions(paired(v,"action","actions"))
        if "condition" in v or "conditions" in v:array(paired(v,"condition","conditions"),lambda x:clause(x,"condition"))
        if "initial_state" in v and type(v["initial_state"]) is not bool:invalid()
    elif domain=="script":
        keys(v,("alias","description","sequence","mode","icon"),("alias","sequence"))
        bounded_actions(v["sequence"])
    else:
        keys(v,("name","entities","icon"),("name","entities"))
        if not isinstance(v["entities"],dict) or not 1<=len(v["entities"])<=30:invalid()
        for e,state in v["entities"].items():
            if not entity(e) or e.split(".")[0] not in ("switch","light","input_boolean","fan") or state not in ("on","off"):invalid()
    if any(k in v and not text(v[k]) for k in ("alias","name")):invalid()
    if "description" in v and v["description"]!="" and not text(v["description"],240):invalid()
    if "icon" in v and (not isinstance(v["icon"],str) or not re.fullmatch(r"mdi:[a-z0-9-]{1,80}",v["icon"])):invalid()
    if "mode" in v and v["mode"] not in ("single","restart","queued","parallel"):invalid()
    if len(json.dumps(v,ensure_ascii=False,allow_nan=False).encode())>6000:invalid()
    return v

def request(domain,id,method="GET",value=None,token=None,opener=None,prior=None):
    target(domain,id)
    if domain in metadata_editor.DOMAINS:
        if method=="GET":return metadata_editor.read(domain,id)
        if method=="VALIDATE_REFERENCES":return metadata_editor.validate_references(domain,value)
        if method=="POST" and prior is not None:return metadata_editor.update(domain,id,prior,value)
        invalid()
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
    if not enabled(settings):raise BridgeError("CONFIG_WRITES_DISABLED")
    keys(args,("domain","config_id"),("domain","config_id"))
    domain,id=args["domain"],args["config_id"]
    target(domain,id)
    if domain=="supervisor_app_options" and id not in settings.get("app_option_slugs",()):raise BridgeError("OPERATION_NOT_ALLOWED")
    result=io(domain,id)
    return {"domain":domain,"config_id":id,"configuration":None if result is None else normalize(domain,id,result),"scope":"validated_subset"}

def operation(settings,args,io=request):
    if not enabled(settings):raise BridgeError("CONFIG_WRITES_DISABLED")
    keys(args,("domain","config_id","operation","configuration"),("domain","config_id","operation"))
    domain,id,a=args["domain"],args["config_id"],args["operation"]
    target(domain,id)
    if domain in ("supervisor_app","supervisor_app_options"):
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
    if domain in ("entity_registry","device_registry") and desired.get("area_id") is not None and desired.get("area_id")!=prior.get("area_id"):
        io(domain,id,"VALIDATE_REFERENCES",desired)
    return {"kind":"configuration","domain":domain,"config_id":id,"action":a,"prior":prior,"desired":desired}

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
        return reverse
    except (OSError,ValueError,TypeError,KeyError):raise BridgeError("BACKUP_INVALID") from None

def apply(settings,op,id,io=request,backups=BACKUPS):
    a=op["action"];domain=op["domain"];key=op["config_id"]
    args={"domain":domain,"config_id":key,"operation":a,**({} if a=="delete" else {"configuration":json.dumps(op["desired"],ensure_ascii=False)})}
    if operation(settings,args,io)!=op:raise BridgeError("STATE_CHANGED")
    save_verified_record(backups,id,op)
    if domain in metadata_editor.DOMAINS:io(domain,key,"POST",op["desired"],prior=op["prior"])
    else:io(domain,key,"DELETE" if a=="delete" else "POST",op["desired"])
    from system_operations import retry_read
    def verify():
        observed=read_config(settings,{"domain":domain,"config_id":key},io)["configuration"]
        if observed!=op["desired"]:raise BridgeError("WRITE_UNVERIFIED")
        return observed
    observed=retry_read(verify)
    save_verified_record(backups,id,{"operation_digest":record_digest(op),"after":observed},True)
    return {"configuration":observed,"backup_id":id,"verified":True}
