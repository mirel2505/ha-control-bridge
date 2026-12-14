"""Fixed native registry lifecycle and integration enable/disable.
No raw options, arbitrary commands, integration deletion, or implicit restart.
"""
import hashlib
import json
import re
from bridge import BridgeError
from extended_read import safe_text, REDACTED, SECRET

ACTIONS=("registry_create","registry_delete","integration_enable","integration_disable")
KINDS={"area_registry":"area_id","floor_registry":"floor_id","label_registry":"label_id"}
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
    if not isinstance(v,dict) or set(v)!={"name"} or not name(v["name"]):fail()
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
def dependencies(domain,id,ws):
    # Native assignment relationships only. Dynamic/YAML references cannot
    # be proven absent: local approval must clearly describe irreversible risk.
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
def integration(op,ws):
    data=ws("config_entries/get_single",{"entry_id":op["target"]})
    r=data.get("config_entry") if isinstance(data,dict) else None
    if not isinstance(r,dict) or r.get("entry_id")!=op["target"] or not identity(r.get("domain")) or r["domain"] in PROTECTED or "ha_control" in r["domain"] or r.get("disabled_by") not in (None,"user") or "disabled_by" not in r or r.get("state") not in ("loaded","not_loaded"):fail("INTEGRATION_STATE_UNSUPPORTED")
    return {"entry_id":r["entry_id"],"domain":r["domain"],"disabled_by":r["disabled_by"],"state":r["state"]}
def inspect(op,ws):
    a=op["action"];target=op["target"]
    if a.startswith("integration_"):
        prior=integration(op,ws)
        expected=("user","not_loaded") if a=="integration_enable" else (None,"loaded")
        if (prior["disabled_by"],prior["state"])!=expected:fail("STATE_CHANGED")
        return prior
    domain,_,id=target.partition(".")
    rows=collection(domain,ws)
    if a=="registry_create":
        if any(r["name"].casefold()==config(op)["name"].casefold() for r in rows.values()):fail("REGISTRY_NAME_EXISTS")
        return fingerprint(rows)
    row=rows.get(id)
    if row is None or not name(row["name"]):fail("NOT_FOUND")
    dependencies(domain,id,ws)
    return {"id":id,"name":row["name"],"sha256":digest(row),"dependency_scope":"native_assignments_only","reversible":False}
def verify(op,prior,receipt,ws):
    a=op["action"]
    if a.startswith("integration_"):
        if receipt.get("require_restart") is not False:fail("WRITE_UNVERIFIED")
        v=integration(op,ws)
        wanted=(None,"loaded") if a=="integration_enable" else ("user","not_loaded")
        if (v["disabled_by"],v["state"])!=wanted or v["domain"]!=prior["domain"]:fail("WRITE_UNVERIFIED")
        return v
    domain,_,id=op["target"].partition(".")
    actual=receipt.get("id")
    if not identity(actual) or id and actual!=id:fail("WRITE_UNVERIFIED")
    rows=collection(domain,ws)
    if a=="registry_delete":
        if actual in rows:fail("WRITE_UNVERIFIED")
        return {"id":actual,"exists":False}
    if actual not in rows or rows[actual]["name"]!=config(op)["name"] or fingerprint({k:v for k,v in rows.items() if k!=actual})!=prior:fail("WRITE_UNVERIFIED")
    return {"id":actual,"exists":True,"name":rows[actual]["name"]}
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
