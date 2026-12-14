"""Fixed native registry lifecycle and integration enable/disable.
No raw options, arbitrary commands, integration deletion, or implicit restart.
"""
import hashlib
import json
import math
import re
from bridge import BridgeError
from extended_read import safe_text, REDACTED, SECRET

ACTIONS=("registry_create","registry_delete","integration_enable","integration_disable")
KINDS={"area_registry":"area_id","floor_registry":"floor_id","label_registry":"label_id"}
CREATE_FIELDS={"area_registry":{"icon","aliases","floor_id","labels"},"floor_registry":{"icon","aliases","level"},"label_registry":{"icon","color","description"}}
SEARCH_KINDS={"area_registry":"area","floor_registry":"floor","label_registry":"label"}
RELATED_TYPES=frozenset(("area","automation","automation_blueprint","config_entry","device","entity","floor","group","integration","label","person","scene","script","script_blueprint"))
DEPENDENCY_SCOPE="native_assignments_and_static_search"
ID=re.compile(r"[a-z0-9][a-z0-9_-]{0,119}\Z")
PROTECTED={"ha_control","ha_control_bridge","homeassistant","hassio","websocket_api","auth","http","api","network","mqtt","default_config","config","cloud","mobile_app","onboarding","ssdp","zeroconf","dhcp"}
def fail(code="INVALID_CONFIGURATION"):raise BridgeError(code)
def identity(v):return isinstance(v,str) and ID.fullmatch(v) and not SECRET.search(v)
def entry_id(v):return isinstance(v,str) and re.fullmatch(r"[A-Za-z0-9_-]{1,120}",v) and not SECRET.search(v)
def name(v):return isinstance(v,str) and 1<=len(v)<=100 and v.strip()==v and safe_text(v)!=REDACTED
def digest(v):
    try:return hashlib.sha256(json.dumps(v,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
    except (ValueError,TypeError,RecursionError):fail("INVALID_UPSTREAM_RESPONSE")
def pairs(items):
    result={}
    for k,v in items:
        if k in result:fail()
        result[k]=v
    return result
def config(op):
    try:v=json.loads(op["configuration"],object_pairs_hook=pairs)
    except (ValueError,TypeError,RecursionError):fail()
    fields=CREATE_FIELDS.get(op["target"])
    if fields is None or not isinstance(v,dict) or "name" not in v or set(v)-({"name"}|fields) or not name(v["name"]):fail()
    if "icon" in v and (not isinstance(v["icon"],str) or not re.fullmatch(r"mdi:[a-z0-9-]{1,80}",v["icon"])):fail()
    if "color" in v and (not isinstance(v["color"],str) or not re.fullmatch(r"#[a-fA-F0-9]{6}",v["color"])):fail()
    if "description" in v and (not isinstance(v["description"],str) or not 1<=len(v["description"])<=120 or v["description"].strip()!=v["description"] or safe_text(v["description"])==REDACTED):fail()
    if "level" in v and (type(v["level"]) is not int or not -100<=v["level"]<=100):fail()
    if "floor_id" in v and not identity(v["floor_id"]):fail()
    for key,validator,limit in (("aliases",name,30),("labels",identity,40)):
        if key in v:
            if not isinstance(v[key],list) or not 1<=len(v[key])<=limit or not all(validator(x) for x in v[key]) or len(set(v[key]))!=len(v[key]):fail()
            v[key]=sorted(v[key])
    return v
def parse(op):
    a=op.get("action");t=op.get("target")
    if a not in ACTIONS or not isinstance(t,str) or len(t)>120 or set(op)!={"action","target"}|({"configuration"} if a=="registry_create" else set()):fail("INVALID_ARGUMENTS")
    if a=="registry_create":
        if t not in KINDS or not isinstance(op["configuration"],str) or len(op["configuration"])>1500:fail()
        config(op)
    elif a=="registry_delete":
        d,sep,i=t.partition(".")
        if d not in KINDS or not sep or not identity(i):fail("INVALID_ARGUMENTS")
    elif not entry_id(t):fail("INVALID_ARGUMENTS")
    return dict(op)
def collection(domain,ws):
    rows=ws("config/"+domain+"/list",{})
    key=KINDS[domain]
    if not isinstance(rows,list) or len(rows)>5000:fail("INVALID_UPSTREAM_RESPONSE")
    result={}
    for row in rows:
        if not isinstance(row,dict) or not identity(row.get(key)) or row[key] in result or not isinstance(row.get("name"),str):fail("INVALID_UPSTREAM_RESPONSE")
        result[row[key]]=row
    return result
def fingerprint(rows):
    return {"count":len(rows),"identity":digest(sorted(rows))}

def create_prior(op,rows,ws):
    desired=config(op)
    if set(desired)=={"name"}:return fingerprint(rows)
    references={}
    for key,domain in (("floor_id","floor_registry"),("labels","label_registry")):
        if key not in desired:continue
        targets=[desired[key]] if key=="floor_id" else desired[key]
        available=collection(domain,ws)
        if any(id not in available for id in targets):fail("REGISTRY_ID_UNVERIFIED")
        references[domain]={id:available[id] for id in targets}
    return {"count":len(rows),"identity":digest({"rows":sorted(rows),"references":references})}

def create_metadata(op,row):
    desired=config(op)
    result={}
    for key,value in desired.items():
        if key=="name":continue
        actual=row.get(key)
        if key in ("aliases","labels"):
            if not isinstance(actual,list) or not all(isinstance(x,str) for x in actual) or len(set(actual))!=len(actual) or sorted(actual)!=value:fail("WRITE_UNVERIFIED")
        elif type(actual) is not type(value) or actual!=value:fail("WRITE_UNVERIFIED")
        result[key]=value
    return result
def dependencies(domain,id,ws):
    # Native assignments and static related-search. Dynamic/YAML references
    # cannot be proven absent; irreversible risk remains in local approval.
    for command in ("config/entity_registry/list","config/device_registry/list","config/area_registry/list"):
        rows=ws(command,{})
        if not isinstance(rows,list) or len(rows)>50000 or any(not isinstance(r,dict) for r in rows):fail("REGISTRY_ID_UNVERIFIED")
        for r in rows:
            if domain=="area_registry" and command!="config/area_registry/list":
                if "area_id" not in r:fail("REGISTRY_ID_UNVERIFIED")
                if r["area_id"]==id:fail("REGISTRY_DEPENDENCY_FOUND")
            if domain=="floor_registry" and command=="config/area_registry/list":
                if "floor_id" not in r:fail("REGISTRY_ID_UNVERIFIED")
                if r["floor_id"]==id:fail("REGISTRY_DEPENDENCY_FOUND")
            if domain=="label_registry":
                labels=r.get("labels")
                if not isinstance(labels,list) or any(not isinstance(x,str) for x in labels):fail("REGISTRY_ID_UNVERIFIED")
                if id in labels:fail("REGISTRY_DEPENDENCY_FOUND")
    related=ws("search/related",{"item_type":SEARCH_KINDS[domain],"item_id":id,"include_disabled_entities":True})
    if not isinstance(related,dict) or set(related)-RELATED_TYPES or any(not isinstance(items,list) or len(items)>50000 or any(not isinstance(item,str) or not item or len(item)>512 for item in items) for items in related.values()):fail("REGISTRY_ID_UNVERIFIED")
    if any(related.values()):fail("REGISTRY_DEPENDENCY_FOUND")
def integration(op,ws,bind=False,prepare=False):
    data=ws("config_entries/get_single",{"entry_id":op["target"]})
    r=data.get("config_entry") if isinstance(data,dict) else None
    if not isinstance(r,dict) or r.get("entry_id")!=op["target"] or not identity(r.get("domain")) or r["domain"] in PROTECTED or "ha_control" in r["domain"] or r.get("disabled_by") not in (None,"user") or "disabled_by" not in r or r.get("state") not in ("loaded","not_loaded"):fail("INTEGRATION_STATE_UNSUPPORTED")
    result={"entry_id":r["entry_id"],"domain":r["domain"],"disabled_by":r["disabled_by"],"state":r["state"]}
    if prepare and r.get("supports_unload") is not True:fail("INTEGRATION_STATE_UNSUPPORTED")
    if bind:
        created=r.get("created_at")
        if type(created) not in (int,float) or not 0<created<=1e12 or not math.isfinite(created):fail("INTEGRATION_STATE_UNSUPPORTED")
        result["identity"]=digest([r["entry_id"],r["domain"],created])
    return result
def inspect(op,ws):
    a=op["action"];target=op["target"]
    if a.startswith("integration_"):
        prior=integration(op,ws,bind=True,prepare=True)
        expected=("user","not_loaded") if a=="integration_enable" else (None,"loaded")
        if (prior["disabled_by"],prior["state"])!=expected:fail("STATE_CHANGED")
        return prior
    domain,_,id=target.partition(".")
    rows=collection(domain,ws)
    if a=="registry_create":
        if any(r["name"].casefold()==config(op)["name"].casefold() for r in rows.values()):fail("REGISTRY_NAME_EXISTS")
        return create_prior(op,rows,ws)
    row=rows.get(id)
    if row is None or not name(row["name"]):fail("NOT_FOUND")
    dependencies(domain,id,ws)
    return {"id":id,"name":row["name"],"sha256":digest(row),"dependency_scope":DEPENDENCY_SCOPE,"reversible":False}
def verify(op,prior,receipt,ws):
    a=op["action"]
    if a.startswith("integration_"):
        if receipt.get("require_restart") is not False:fail("WRITE_UNVERIFIED")
        v=integration(op,ws,bind="identity" in prior)
        wanted=(None,"loaded") if a=="integration_enable" else ("user","not_loaded")
        if (v["disabled_by"],v["state"])!=wanted or v["domain"]!=prior["domain"] or ("identity" in prior and v.get("identity")!=prior["identity"]):fail("WRITE_UNVERIFIED")
        return v
    domain,_,id=op["target"].partition(".")
    actual=receipt.get("id")
    if not identity(actual) or id and actual!=id:fail("WRITE_UNVERIFIED")
    rows=collection(domain,ws)
    if a=="registry_delete":
        if actual in rows:fail("WRITE_UNVERIFIED")
        return {"id":actual,"exists":False}
    if actual not in rows or rows[actual]["name"]!=config(op)["name"] or create_prior(op,{k:v for k,v in rows.items() if k!=actual},ws)!=prior:fail("WRITE_UNVERIFIED")
    metadata=create_metadata(op,rows[actual])
    return {"id":actual,"exists":True,"name":rows[actual]["name"],**({"metadata":metadata} if metadata else {})}
def dispatch(op,prior,ws,receipt,retry):
    if prior is None or inspect(op,ws)!=prior:fail("STATE_CHANGED")
    a=op["action"]
    if a.startswith("integration_"):
        result=ws("config_entries/disable",{"entry_id":op["target"],"disabled_by":None if a=="integration_enable" else "user"})
        if not isinstance(result,dict) or type(result.get("require_restart")) is not bool:fail("WRITE_UNVERIFIED")
        evidence={"accepted":True,"require_restart":result["require_restart"]}
        receipt(evidence)
        if result["require_restart"]:return "uncertain",None
    else:
        d,_,id=op["target"].partition(".")
        if a=="registry_create":
            result=ws("config/"+d+"/create",config(op))
            if not isinstance(result,dict) or not identity(result.get(KINDS[d])):fail("WRITE_UNVERIFIED")
            id=result[KINDS[d]]
        else:ws("config/"+d+"/delete",{KINDS[d]:id})
        evidence={"accepted":True,"id":id}
        receipt(evidence)
    return "done",retry(lambda:verify(op,prior,evidence,ws))
