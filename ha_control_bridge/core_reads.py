"""Bounded read-only Core REST adapter. Fixed routes; never proxy caller URLs."""
from datetime import datetime, timezone, timedelta
import json
import os
import re
from urllib.parse import quote, urlencode
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError, URLError
from bridge import BridgeError, BASE, NoRedirect, MAX_BYTES
from extended_read import allowed_entity, safe_text, SECRET, REDACTED, ATTR_KEYS, attribute, page, paginate, DOMAIN

DATASETS=("core","services","history")
ISO=re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)\Z",re.I)
MASKED={"text","input_text","conversation","event","notify","camera","image"}
ID=re.compile(r"[a-z0-9_][a-z0-9_.-]{0,150}\Z")

def instant(value):
    if not isinstance(value,str) or not ISO.fullmatch(value):raise BridgeError("INVALID_RANGE")
    try:return datetime.fromisoformat(value.replace("Z","+00:00").replace("z","+00:00")).astimezone(timezone.utc)
    except (ValueError,OverflowError):raise BridgeError("INVALID_RANGE") from None

def stamp(value):
    return value.isoformat(timespec="milliseconds").replace("+00:00","Z")

def request(path,token=None,opener=None):
    token=os.environ.get("SUPERVISOR_TOKEN") if token is None else token
    if not token:raise BridgeError("SUPERVISOR_TOKEN_MISSING")
    req=Request(BASE+path,method="GET",headers={"Authorization":"Bearer "+token,"Accept":"application/json"})
    try:
        with (opener or build_opener(ProxyHandler({}),NoRedirect())).open(req,timeout=10) as response:
            raw=response.read(MAX_BYTES+1)
            if len(raw)>MAX_BYTES:raise BridgeError("RESPONSE_TOO_LARGE")
            return json.loads(raw)
    except HTTPError as e:raise BridgeError({401:"AUTHENTICATION_FAILED",403:"PERMISSION_DENIED",404:"NOT_FOUND"}.get(e.code,"CORE_READ_FAILED")) from None
    except (URLError,OSError,TimeoutError):raise BridgeError("UPSTREAM_UNREACHABLE") from None
    except (ValueError,UnicodeError,RecursionError):raise BridgeError("INVALID_UPSTREAM_RESPONSE") from None

def history_row(row,entity):
    if not isinstance(row,dict) or row.get("entity_id")!=entity or not isinstance(row.get("state"),str):
        raise BridgeError("INVALID_HISTORY_RESPONSE")
    attrs=row.get("attributes",{})
    if not isinstance(attrs,dict):raise BridgeError("INVALID_HISTORY_RESPONSE")
    masked=bool(SECRET.search(entity)) or entity.split(".")[0] in MASKED
    def date(key):
        return stamp(instant(row[key])) if isinstance(row.get(key),str) else None
    changed,updated=date("last_changed"),date("last_updated")
    if changed is None and updated is None:raise BridgeError("INVALID_HISTORY_RESPONSE")
    return {"entity_id":entity,"state":REDACTED if masked else safe_text(row["state"]),
        "last_changed":changed,"last_updated":updated,
        "attributes":{} if masked else {k:attribute(v) for k,v in attrs.items() if k in ATTR_KEYS and not SECRET.search(k)}}

def core_read(settings,args,read=request,now=None):
    if not settings.get("extended_read"):raise BridgeError("OPERATION_NOT_ALLOWED")
    if not isinstance(args,dict) or args.get("dataset") not in DATASETS:raise BridgeError("INVALID_ARGUMENTS")
    dataset=args["dataset"]
    offset,limit=page(args,("dataset","entity_id","start_time","end_time") if dataset=="history" else ("dataset",))
    if dataset=="history":
        if not {"entity_id","start_time","end_time"}<=set(args):raise BridgeError("INVALID_ARGUMENTS")
        entity=args["entity_id"]
        if not allowed_entity(settings,entity):raise BridgeError("ENTITY_NOT_ALLOWED")
        start,end=instant(args["start_time"]),instant(args["end_time"])
        if not start<end<=start+timedelta(days=1) or end>(now or datetime.now(timezone.utc))+timedelta(seconds=60):
            raise BridgeError("INVALID_RANGE")
        path="history/period/"+quote(stamp(start),safe="")+"?"+urlencode({"filter_entity_id":entity,"end_time":stamp(end)})
        data=read(path)
        if not isinstance(data,list) or any(not isinstance(group,list) for group in data):raise BridgeError("INVALID_HISTORY_RESPONSE")
        rows=[history_row(row,entity) for group in data for row in group]
        if len(rows)>50000:raise BridgeError("RESPONSE_TOO_LARGE")
        return {"dataset":dataset,"entity_id":entity,"start_time":stamp(start),"end_time":stamp(end),**paginate(rows,offset,limit)}
    # System-wide metadata must never be exposed to a selected-entity-only client.
    if settings.get("read_scope")!="all":raise BridgeError("OPERATION_NOT_ALLOWED")
    if dataset=="core":
        if "offset" in args or "limit" in args:raise BridgeError("INVALID_ARGUMENTS")
        data=read("config")
        if not isinstance(data,dict) or not isinstance(data.get("version"),str) or not isinstance(data.get("components"),list):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        components=sorted({x for x in data["components"] if isinstance(x,str) and ID.fullmatch(x) and not SECRET.search(x)})
        if len(components)>5000:raise BridgeError("RESPONSE_TOO_LARGE")
        return {"dataset":dataset,"result":{"version":safe_text(data["version"]),"state":safe_text(data.get("state")),"time_zone":safe_text(data.get("time_zone")),"components":[{"id":x} for x in components]}}
    data=read("services")
    if not isinstance(data,list):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    rows=[]
    for row in data:
        if not isinstance(row,dict) or not isinstance(row.get("domain"),str) or not DOMAIN.fullmatch(row["domain"]) or not isinstance(row.get("services"),dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        if SECRET.search(row["domain"]):continue
        services=sorted(k for k in row["services"] if isinstance(k,str) and DOMAIN.fullmatch(k) and not SECRET.search(k))
        if len(services)>1000:raise BridgeError("RESPONSE_TOO_LARGE")
        rows.append({"domain":row["domain"],"services":[{"id":x} for x in services]})
    return {"dataset":dataset,**paginate(rows,offset,limit)}
