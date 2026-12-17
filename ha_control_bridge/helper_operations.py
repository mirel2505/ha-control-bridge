"""Fixed native storage-helper CRUD; no arbitrary commands or YAML edits."""
import hashlib
import json
import math
import re
from datetime import date, time
from bridge import BridgeError
from extended_read import safe_text, REDACTED, SECRET

WEEKDAYS=("monday","tuesday","wednesday","thursday","friday","saturday","sunday")
DOMAINS=("input_number","input_boolean","input_button","input_select","input_datetime","timer","counter","input_text","schedule")
ACTIONS=("helper_create","helper_update","helper_delete")
ID=re.compile(r"[a-z0-9_]{1,120}\Z")
# These extra terms match the Worker technical-text privacy filter.
HELPER_HIDDEN=re.compile(r"wifi_key|network_key|signing|master_key|access_code|refresh.?key",re.I)
HELPER_SEGMENTED_ID=re.compile(r"[a-z0-9]{1,35}(?:_[a-z0-9]{1,35})+\Z")
def helper_object_id(value):
    """Typed native helper identity only; never use for arbitrary text."""
    if not isinstance(value,str) or not ID.fullmatch(value) or SECRET.search(value) or HELPER_HIDDEN.search(value):
        return False
    return safe_text(value)==value or (HELPER_SEGMENTED_ID.fullmatch(value) is not None
        and all(safe_text(part)==part for part in value.split("_")))
FIELDS={
    "input_number":("min","max","step","mode","initial","unit_of_measurement","device_class"),
    "input_boolean":("initial",),
    "input_button":(),
    "input_select":("options","initial"),
    "input_datetime":("has_date","has_time","initial"),
    "timer":("duration","restore"),
    "counter":("minimum","maximum","initial","step","restore"),
    "input_text":("min","max","mode","initial","unit_of_measurement"),
    "schedule":WEEKDAYS,
}
def fail(code="INVALID_CONFIGURATION"):raise BridgeError(code)
def text(v,limit=120):return isinstance(v,str) and 0<len(v)<=limit and safe_text(v)!=REDACTED
def number(v):return type(v) in (int,float) and math.isfinite(v) and abs(v)<=1e12
def integer(v):return number(v) and int(v)==v
def boolval(v):return type(v) is bool
def schedule_data(value):
    # Native schedules expose additional attributes while their slot is active.
    # Typed scalar metadata only: no arbitrary text, service, URL or secret.
    if not isinstance(value,dict) or not 1<=len(value)<=8:fail()
    limits={"temperature":(-50,100),"humidity":(0,100),"brightness":(0,255),"percentage":(0,100),"value":(-1000000,1000000)}
    for k,v in value.items():
        if k=="enabled":
            if not boolval(v):fail()
        elif k not in limits or not number(v) or not limits[k][0]<=v<=limits[k][1] or k=="brightness" and not integer(v):fail()
    return dict(value)

def normalize(domain,value):
    if domain not in DOMAINS or not isinstance(value,dict) or set(value)-{"name","icon",*FIELDS[domain]} or not text(value.get("name"),100):fail()
    v=dict(value)
    if "icon" in v and (not isinstance(v["icon"],str) or not re.fullmatch(r"mdi:[a-z0-9-]{1,80}",v["icon"])):fail()
    if domain=="input_number":
        v.setdefault("step",1);v.setdefault("mode","slider")
        if not all(number(v.get(k)) for k in ("min","max","step")) or v["min"]>=v["max"] or v["step"]<1e-9 or v["mode"] not in ("box","slider"):fail()
        if "initial" in v and (not number(v["initial"]) or not v["min"]<=v["initial"]<=v["max"]):fail()
        if "unit_of_measurement" in v and not text(v["unit_of_measurement"],40):fail()
        if "device_class" in v and (not isinstance(v["device_class"],str) or not re.fullmatch(r"[a-z_]{1,50}",v["device_class"])):fail()
    elif domain=="input_boolean":
        if "initial" in v and not boolval(v["initial"]):fail()
    elif domain=="input_select":
        options=v.get("options")
        if not isinstance(options,list) or not 1<=len(options)<=20 or not all(text(x,80) for x in options) or len(set(options))!=len(options):fail()
        if "initial" in v and v["initial"] not in options:fail()
    elif domain=="input_datetime":
        v.setdefault("has_date",False);v.setdefault("has_time",False)
        if not boolval(v["has_date"]) or not boolval(v["has_time"]) or not (v["has_date"] or v["has_time"]):fail()
        if "initial" in v:
            s=v["initial"]
            if not isinstance(s,str):fail()
            try:
                if v["has_date"] and v["has_time"]:
                    if not re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d",s):fail()
                    date.fromisoformat(s[:10]);time.fromisoformat(s[11:])
                elif v["has_date"]:
                    if not re.fullmatch(r"\d{4}-\d\d-\d\d",s):fail()
                    date.fromisoformat(s)
                else:
                    if not re.fullmatch(r"\d\d:\d\d:\d\d",s):fail()
                    time.fromisoformat(s)
            except ValueError:fail()
    elif domain=="input_text":
        # Never read or replace a stored nonempty initial value or password mode.
        for k,d in (("min",0),("max",100),("mode","text"),("initial","")):v.setdefault(k,d)
        if type(v["min"]) is not int or v["min"]!=0 or type(v["max"]) is not int or not 1<=v["max"]<=255 or v["mode"]!="text" or v["initial"]!="" or ("unit_of_measurement" in v and not text(v["unit_of_measurement"],40)):fail()
    elif domain=="schedule":
        count=0
        for day in WEEKDAYS:
            v.setdefault(day,[])
            slots=v[day]
            if not isinstance(slots,list) or len(slots)>12:fail()
            normalized=[]
            for slot in slots:
                if not isinstance(slot,dict) or set(slot) not in ({"from","to"},{"from","to","data"}):fail()
                a,b=slot["from"],slot["to"]
                if not isinstance(a,str) or not isinstance(b,str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d",a) or not re.fullmatch(r"(?:(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d|24:00:00)",b) or a>=b:fail()
                normalized.append({"from":a,"to":b,**({"data":schedule_data(slot["data"])} if "data" in slot else {})})
            normalized.sort(key=lambda slot:slot["from"])
            if any(x["to"]>y["from"] for x,y in zip(normalized,normalized[1:])):fail()
            v[day]=normalized
            count+=len(slots)
        if count>24:fail()
    elif domain=="timer":
        v.setdefault("duration","0:00:00");v.setdefault("restore",False)
        duration=v["duration"]
        if not isinstance(duration,str) or not re.fullmatch(r"\d{1,2}:[0-5]\d:[0-5]\d",duration) or not boolval(v["restore"]):fail()
        h,m,s=duration.split(":");v["duration"]=f"{int(h)}:{m}:{s}"
    elif domain=="counter":
        for k,default in (("minimum",None),("maximum",None),("initial",0),("step",1),("restore",True)):v.setdefault(k,default)
        low,high,initial,step=v["minimum"],v["maximum"],v["initial"],v["step"]
        if not integer(initial) or not integer(step) or step<=0 or not boolval(v["restore"]) or any(x is not None and not integer(x) for x in (low,high)) or (low is not None and initial<low) or (high is not None and initial>high) or (low is not None and high is not None and low>high):fail()
    if len(json.dumps(v,ensure_ascii=True,separators=(",",":"),allow_nan=False))>1400:fail()
    return v

def pairs(items):
    result={}
    for k,v in items:
        if k in result:fail()
        result[k]=v
    return result

def configuration_request(op):
    domain=op["target"].partition(".")[0]
    try:
        raw=json.loads(op["configuration"],object_pairs_hook=pairs)
        if isinstance(raw,dict) and ("expected" in raw or "changes" in raw):
            if op["action"]!="helper_update" or set(raw)!={"expected","changes"} or not isinstance(raw["expected"],dict) or not isinstance(raw["changes"],dict) or not raw["changes"]:fail()
            expected=normalize(domain,raw["expected"])
            desired=normalize(domain,{**expected,**raw["changes"]})
            if desired==expected:fail("CONFIG_NO_CHANGE")
            return expected,desired
        return None,normalize(domain,raw)
    except (ValueError,TypeError,RecursionError):fail()

def parse(args):
    a=args.get("action");t=args.get("target")
    expected={"action","target"}|({"configuration"} if a!="helper_delete" else set())
    if a not in ACTIONS or set(args)!=expected or not isinstance(t,str):fail("INVALID_ARGUMENTS")
    domain,sep,id=t.partition(".")
    if domain not in DOMAINS or len(t)>120 or (a=="helper_create" and sep) or (a!="helper_create" and (not sep or not helper_object_id(id))):fail("INVALID_ARGUMENTS")
    if a!="helper_delete":
        c=args["configuration"]
        if not isinstance(c,str) or len(c)>1500:fail()
        configuration_request(args)
    return dict(args)

def collection(domain,ws):
    rows=ws(domain+"/list",{})
    if not isinstance(rows,list) or len(rows)>5000:fail("INVALID_UPSTREAM_RESPONSE")
    result={}
    for r in rows:
        if not isinstance(r,dict) or not isinstance(r.get("id"),str) or not ID.fullmatch(r["id"]) or r["id"] in result:fail("INVALID_UPSTREAM_RESPONSE")
        result[r["id"]]={k:v for k,v in r.items() if k!="id"}
    return result

def fingerprint(rows):
    return {"count":len(rows),"identity":hashlib.sha256("\n".join(sorted(rows)).encode()).hexdigest()}

def inspect(op,ws):
    a,t=op["action"],op["target"];domain,_,id=t.partition(".")
    rows=collection(domain,ws)
    if a=="helper_create":
        desired=configuration_request(op)[1]
        if any(v.get("name")==desired["name"] for v in rows.values()):fail("HELPER_NAME_EXISTS")
        return fingerprint(rows)
    if id not in rows:fail("NOT_FOUND")
    prior=normalize(domain,rows[id])
    if a=="helper_delete":
        from audit_reads import helper_delete_preflight
        helper_delete_preflight(t,ws)
    if a=="helper_update":
        expected,desired=configuration_request(op)
        if expected is not None and prior!=expected:fail("STATE_CHANGED")
        if prior==desired:fail("CONFIG_NO_CHANGE")
    return {"id":id,"configuration":prior,"collection":fingerprint({k:v for k,v in rows.items() if k!=id})}

def verify(op,prior,receipt,ws):
    domain,_,target_id=op["target"].partition(".")
    id=receipt.get("id")
    if not helper_object_id(id) or (target_id and id!=target_id):fail("WRITE_UNVERIFIED")
    rows=collection(domain,ws)
    evidence={}
    if op["action"]!="helper_create" and "collection" in prior:
        observed_collection=fingerprint({k:v for k,v in rows.items() if k!=id})
        if observed_collection!=prior["collection"]:fail("WRITE_UNVERIFIED")
        evidence["collection"]=observed_collection
    if op["action"]=="helper_delete":
        if id in rows:fail("WRITE_UNVERIFIED")
        return {"id":id,"exists":False,**evidence}
    if id not in rows:fail("WRITE_UNVERIFIED")
    if op["action"]=="helper_create" and fingerprint({k:v for k,v in rows.items() if k!=id})!=prior:fail("WRITE_UNVERIFIED")
    observed=normalize(domain,rows[id])
    if observed!=configuration_request(op)[1]:fail("WRITE_UNVERIFIED")
    return {"id":id,"exists":True,"configuration":observed,**evidence}

def dispatch(op,prior,ws,receipt,retry):
    if prior is None:fail("STATE_CHANGED")
    a=op["action"];domain,_,id=op["target"].partition(".")
    current=inspect(op,ws)
    # Older durable full-replacement plans predate sibling identity evidence.
    # Preserve their exact approved target preflight, without claiming new evidence.
    if a!="helper_create" and "collection" not in prior:
        if a=="helper_update" and configuration_request(op)[0] is not None:fail("STATE_CHANGED")
        current.pop("collection",None)
    if current!=prior:fail("STATE_CHANGED")
    if a=="helper_create":
        raw=ws(domain+"/create",configuration_request(op)[1])
        if not isinstance(raw,dict) or not helper_object_id(raw.get("id")):fail("WRITE_UNVERIFIED")
        id=raw["id"]
    elif a=="helper_update":
        ws(domain+"/update",{domain+"_id":id,**configuration_request(op)[1]})
    else:
        ws(domain+"/delete",{domain+"_id":id})
    evidence={"accepted":True,"id":id}
    receipt(evidence)
    return "done",retry(lambda:verify(op,prior,evidence,ws))
