"""Bounded read-only Core REST adapter. Fixed routes; never proxy caller URLs."""
from datetime import datetime, timezone, timedelta
import json
import math
import os
import re
import time
from urllib.parse import quote, urlencode
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError, URLError
from bridge import BridgeError, BASE, NoRedirect, MAX_BYTES
from extended_read import allowed_entity, safe_text, SECRET, REDACTED, ATTR_KEYS, attribute, diagnostic_attributes, page, paginate, DOMAIN

DATASETS=("core","services","history","statistics")
PERIOD_DAYS={"5minute":1,"hour":14,"day":300,"week":1500,"month":7200,"year":30000}
STAT_ID=re.compile(r"[a-z][a-z0-9_]*[.:][a-z0-9_]{1,160}\Z")
STAT_FIELDS=("start","end","mean","min","max","sum","change","state")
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

def history_row(row,entity,broad=False):
    if not isinstance(row,dict) or row.get("entity_id")!=entity or not isinstance(row.get("state"),str):
        raise BridgeError("INVALID_HISTORY_RESPONSE")
    attrs=row.get("attributes",{})
    if not isinstance(attrs,dict):raise BridgeError("INVALID_HISTORY_RESPONSE")
    masked=bool(SECRET.search(entity)) or entity.split(".")[0] in MASKED
    def date(key):
        return stamp(instant(row[key])) if isinstance(row.get(key),str) else None
    changed,updated=date("last_changed"),date("last_updated")
    if changed is None and updated is None:raise BridgeError("INVALID_HISTORY_RESPONSE")
    broad=broad and not masked
    if broad:projected,omitted=diagnostic_attributes(attrs)
    else:
        projected={} if masked else {k:attribute(v) for k,v in attrs.items() if k in ATTR_KEYS and not SECRET.search(k)}
        omitted=len(attrs)-len(projected)
    return {"entity_id":entity,"state":REDACTED if masked else safe_text(row["state"]),
        "last_changed":changed,"last_updated":updated,"attributes":projected,
        "attribute_scope":"diagnostic_filtered" if broad else "standard_filtered","attributes_redacted":omitted}

# This internal allowlist is not a remote MCP argument.
ADMIN_COMMANDS={
    "marketplace_repositories":"marketplace/repositories/list",
    "entity_dependencies":"search/related",
    "entities":"config/entity_registry/list","entity_detail":"config/entity_registry/get","devices":"config/device_registry/list",
    "areas":"config/area_registry/list","floors":"config/floor_registry/list",
    "labels":"config/label_registry/list","integrations":"config_entries/get",
    "dashboards":"lovelace/dashboards/list","dashboard_config":"lovelace/config","dashboard_resources":"lovelace/resources/list",
    "backups":"backup/info","backup_retention":"backup/config/info",
    "energy":"energy/get_prefs",
    "repairs":"repairs/list_issues","statistics_metadata":"recorder/list_statistic_ids","blueprints":"blueprint/list","trace_list":"trace/list","trace_detail":"trace/get","system_log":"system_log/list","system_health":"system_health/info","config_flows":"config_entries/flow/progress","integration_catalog":"integration/descriptions","todo_items":"todo/item/list",
    **{kind+"_configs":kind+"/list" for kind in ("input_number","input_boolean","input_datetime","input_select","input_button","input_text","timer","counter","schedule")},
}
SUPERVISOR_READ_PATHS=frozenset(("/supervisor/info","/os/info","/host/info","/core/stats","/supervisor/stats","/addons","/store/addons"))

def _supervisor_native(endpoint,method,token=None,opener=None,data=None,timeout=8):
    """Private native transport. Only validated fixed-route adapters call this."""
    token=os.environ.get("SUPERVISOR_TOKEN") if token is None else token
    if not token:raise BridgeError("SUPERVISOR_TOKEN_MISSING")
    headers={"Authorization":"Bearer "+token,"Accept":"application/json"}
    body=None
    if method=="POST":
        headers["Content-Type"]="application/json"
        body=json.dumps(data,allow_nan=False).encode("utf-8")
    req=Request("http://supervisor"+endpoint,method=method,headers=headers,data=body)
    try:
        with (opener or build_opener(ProxyHandler({}),NoRedirect())).open(req,timeout=timeout) as response:
            raw=response.read(MAX_BYTES+1)
            if len(raw)>MAX_BYTES:raise BridgeError("RESPONSE_TOO_LARGE")
            value=json.loads(raw)
    except HTTPError as e:
        raise BridgeError({401:"SUPERVISOR_DIRECT_AUTH_REQUIRED",403:"SUPERVISOR_DIRECT_PERMISSION_REQUIRED",404:"SUPERVISOR_ENDPOINT_UNAVAILABLE",405:"SUPERVISOR_ENDPOINT_UNAVAILABLE"}.get(e.code,"SUPERVISOR_UPSTREAM_FAILED")) from None
    except (OSError,URLError,TimeoutError):raise BridgeError("SUPERVISOR_UNREACHABLE") from None
    except (ValueError,TypeError,UnicodeError,RecursionError):raise BridgeError("INVALID_UPSTREAM_RESPONSE") from None
    if not isinstance(value,dict) or value.get("result")!="ok":raise BridgeError("SUPERVISOR_UPSTREAM_FAILED")
    result=value.get("data")
    if result is None and method=="POST":return {}
    if not isinstance(result,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    return result

def supervisor_direct_read(endpoint,token=None,opener=None):
    if not isinstance(endpoint,str) or endpoint not in SUPERVISOR_READ_PATHS:raise BridgeError("OPERATION_NOT_ALLOWED")
    return _supervisor_native(endpoint,"GET",token,opener)

def supervisor_read(endpoint,token=None,connect=None,direct=supervisor_direct_read,exchange=None):
    """Native API is the primary authorized path. Core's app WS proxy refuses
    supervisor/* by design; do not retry an authorization denial elsewhere."""
    if not isinstance(endpoint,str) or endpoint not in SUPERVISOR_READ_PATHS:raise BridgeError("OPERATION_NOT_ALLOWED")
    return direct(endpoint,token)

def supervisor_system_request(parameters,token=None,opener=None):
    """Private adapter for validated plans, not a remote proxy.
    Local plan gates remain mandatory; exact routes and payloads are rechecked
    here. No arbitrary headers, URLs, security settings or self modification.
    """
    if not isinstance(parameters,dict):raise BridgeError("INVALID_ARGUMENTS")
    endpoint=parameters.get("endpoint");method=parameters.get("method")
    if not isinstance(endpoint,str) or SECRET.search(endpoint):raise BridgeError("OPERATION_NOT_ALLOWED")
    slug=r"[a-z0-9][a-z0-9_-]{0,79}"
    if method=="get" and set(parameters)=={"endpoint","method"}:
        if endpoint in SUPERVISOR_READ_PATHS:return supervisor_direct_read(endpoint,token,opener)
        if endpoint in ("/core/info","/backups/info"):return _supervisor_native(endpoint,"GET",token,opener)
        match=re.fullmatch(r"/(?:addons/("+slug+r")/info|store/addons/("+slug+r")/availability|backups/([A-Za-z0-9_-]{1,80})/info)",endpoint)
        if not match or "self" in match.groups():raise BridgeError("OPERATION_NOT_ALLOWED")
        return _supervisor_native(endpoint,"GET",token,opener)
    if method!="post" or set(parameters) not in ({"endpoint","method","data"},{"endpoint","method","data","timeout"}):raise BridgeError("OPERATION_NOT_ALLOWED")
    if endpoint=="/backups/options":
        data=parameters.get("data")
        if set(parameters)!={"endpoint","method","data"} or not isinstance(data,dict) or set(data)!={"days_until_stale"} or type(data["days_until_stale"]) is not int or not 1<=data["days_until_stale"]<=3650:raise BridgeError("OPERATION_NOT_ALLOWED")
        return _supervisor_native(endpoint,"POST",token,opener,data,8)
    if endpoint=="/backups/new/partial":
        from backup_operations import config as backup_selection, PLAN
        data=parameters.get("data")
        fields={"name","homeassistant","addons","folders","background","location"}
        if not isinstance(data,dict) or type(data.get("homeassistant")) is not bool:raise BridgeError("OPERATION_NOT_ALLOWED")
        if data["homeassistant"]:
            fields.add("homeassistant_exclude_database")
            if data.get("homeassistant_exclude_database") is not False:raise BridgeError("OPERATION_NOT_ALLOWED")
        if parameters.get("timeout")!=90 or set(data)!=fields or data["background"] is not False or data["location"]!=[None] or not isinstance(data["name"],str) or not data["name"].startswith("HA Control ") or not PLAN.fullmatch(data["name"][11:]):raise BridgeError("OPERATION_NOT_ALLOWED")
        selection=backup_selection({"configuration":json.dumps({"homeassistant":data["homeassistant"],"apps":data["addons"],"folders":data["folders"]})})
        if selection["apps"]!=data["addons"] or selection["folders"]!=data["folders"]:raise BridgeError("OPERATION_NOT_ALLOWED")
        return _supervisor_native(endpoint,"POST",token,opener,data,90)
    match=re.fullmatch(r"/(?:store/addons/("+slug+r")/install|addons/("+slug+r")/(uninstall|options))",endpoint)
    if not match:raise BridgeError("OPERATION_NOT_ALLOWED")
    install,app,action=match.groups()
    target=install or app
    if target=="self" or "ha_control_bridge" in target:raise BridgeError("OPERATION_NOT_ALLOWED")
    data=parameters.get("data");timeout=8
    if not isinstance(data,dict):raise BridgeError("INVALID_ARGUMENTS")
    if install:
        if set(parameters)!={"endpoint","method","data"} or set(data)!={"background"} or data["background"] is not True:raise BridgeError("OPERATION_NOT_ALLOWED")
    elif action=="uninstall":
        if parameters.get("timeout")!=60 or set(data)!={"remove_config"} or data["remove_config"] is not False:raise BridgeError("OPERATION_NOT_ALLOWED")
        timeout=60
    elif action=="options":
        if set(parameters)!={"endpoint","method","data"} or not data:raise BridgeError("OPERATION_NOT_ALLOWED")
        if set(data)=={"options"}:
            values=data["options"]
            if not isinstance(values,dict) or set(values) not in ({"log_level"},{"log_level","log_format"}) or not isinstance(values["log_level"],str) or values["log_level"] not in ("info","notice","warning","warn","error","critical","fatal") or ("log_format" in values and (not isinstance(values["log_format"],str) or values["log_format"] not in ("plain","text","json"))):raise BridgeError("OPERATION_NOT_ALLOWED")
        elif set(data)-{"auto_update","boot","ingress_panel","watchdog"} or any((not isinstance(v,str) or v not in ("auto","manual")) if k=="boot" else type(v) is not bool for k,v in data.items()):raise BridgeError("OPERATION_NOT_ALLOWED")
    return _supervisor_native(endpoint,"POST",token,opener,data,timeout)

def local_ws(command,parameters,token=None,connect=None):
    if command not in {*ADMIN_COMMANDS.values(),"recorder/statistics_during_period","supervisor/api"}:
        raise BridgeError("OPERATION_NOT_ALLOWED")
    if not isinstance(parameters,dict) or set(parameters)&{"type","id","access_token"}:
        raise BridgeError("INVALID_ARGUMENTS")
    if command=="supervisor/api":
        if set(parameters)!={"endpoint","method"} or parameters.get("method")!="get" or not isinstance(parameters.get("endpoint"),str) or parameters["endpoint"] not in SUPERVISOR_READ_PATHS:
            raise BridgeError("OPERATION_NOT_ALLOWED")
        return supervisor_read(parameters["endpoint"],token,connect)
    if command in ADMIN_COMMANDS.values():
        if command=="marketplace/repositories/list":
            if parameters!={"categories":["integration"]}:raise BridgeError("INVALID_ARGUMENTS")
        elif command=="search/related":
            if set(parameters)!={"item_type","item_id","include_disabled_entities"} or parameters["item_type"]!="entity" or parameters["include_disabled_entities"] is not True or not isinstance(parameters["item_id"],str) or not re.fullmatch(r"[a-z][a-z0-9_]*\.[a-z0-9_]{1,150}",parameters["item_id"]) or SECRET.search(parameters["item_id"]):raise BridgeError("INVALID_ARGUMENTS")
        elif command=="config/entity_registry/get":
            if set(parameters)!={"entity_id"} or not isinstance(parameters["entity_id"],str) or not re.fullmatch(r"(automation|script|scene)\.[a-z0-9_]{1,150}",parameters["entity_id"]) or SECRET.search(parameters["entity_id"]):
                raise BridgeError("INVALID_ARGUMENTS")
        elif command=="lovelace/config":
            if set(parameters)!={"url_path"} or (parameters["url_path"] is not None and (not isinstance(parameters["url_path"],str) or not re.fullmatch(r"[a-z0-9_-]{1,80}",parameters["url_path"]) or SECRET.search(parameters["url_path"]))):
                raise BridgeError("INVALID_ARGUMENTS")
        elif command in ("trace/list","trace/get"):
            expected={"domain","item_id"}|({"run_id"} if command=="trace/get" else set())
            if set(parameters)!=expected or parameters["domain"] not in ("automation","script") or not isinstance(parameters["item_id"],str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,149}",parameters["item_id"]) or SECRET.search(parameters["item_id"]) or (command=="trace/get" and (not isinstance(parameters["run_id"],str) or not re.fullmatch(r"[a-f0-9]{32}",parameters["run_id"]))):
                raise BridgeError("INVALID_ARGUMENTS")
        elif command=="recorder/list_statistic_ids":
            if parameters and (set(parameters)!={"statistic_type"} or parameters["statistic_type"] not in ("mean","sum")):raise BridgeError("INVALID_ARGUMENTS")
        elif command=="todo/item/list":
            if set(parameters)!={"entity_id"} or not isinstance(parameters["entity_id"],str) or not re.fullmatch(r"todo\.[a-z0-9_]{1,150}",parameters["entity_id"]) or SECRET.search(parameters["entity_id"]):raise BridgeError("INVALID_ARGUMENTS")
        elif command=="blueprint/list":
            if set(parameters)!={"domain"} or parameters["domain"] not in ("automation","script","template"):raise BridgeError("INVALID_ARGUMENTS")
        elif parameters:raise BridgeError("INVALID_ARGUMENTS")
    return _exchange(command,parameters,token,connect)

HEALTH_FIELDS={"version","installation_type","dev","hassio","docker","container_arch","virtualenv","python_version","os_name","os_version","arch","timezone"}

def health_events(message):
    """Consume only the fixed HA system_health/info subscription to finish.
    Report availability of checks, not a claim that the system is healthy.
    """
    domains=None
    checks={}
    core={}
    def classify(value):
        if isinstance(value,dict) and value.get("type") in ("pending","failed"):return value["type"]
        return "available"
    def fact(domain,key,value):
        if domain!="homeassistant" or key not in HEALTH_FIELDS:return
        if type(value) is bool:core[key]=value
        elif isinstance(value,str):
            filtered=safe_text(value)
            if isinstance(filtered,str) and len(filtered)<=150 and filtered!=REDACTED:core[key]=filtered
    for _ in range(5002):
        event=message()
        if event.get("type")!="event" or event.get("id")!=1 or not isinstance(event.get("event"),dict):raise BridgeError("HEALTH_UNVERIFIED")
        body=event["event"]
        kind=body.get("type")
        if kind=="initial" and domains is None:
            data=body.get("data")
            if not isinstance(data,dict) or len(data)>200:raise BridgeError("HEALTH_UNVERIFIED")
            domains=set()
            for domain,entry in data.items():
                if not isinstance(domain,str) or not DOMAIN.fullmatch(domain) or not isinstance(entry,dict) or not isinstance(entry.get("info"),dict):raise BridgeError("HEALTH_UNVERIFIED")
                if SECRET.search(domain):continue
                domains.add(domain)
                for key,value in entry["info"].items():
                    if not isinstance(key,str) or len(key)>250 or len(checks)>=5000:raise BridgeError("HEALTH_UNVERIFIED")
                    if SECRET.search(key):continue
                    checks[domain,key]=classify(value)
                    fact(domain,key,value)
        elif kind=="update" and domains is not None:
            domain,key=body.get("domain"),body.get("key")
            if not isinstance(domain,str) or not isinstance(key,str) or type(body.get("success")) is not bool:raise BridgeError("HEALTH_UNVERIFIED")
            if SECRET.search(domain) or SECRET.search(key):continue
            if checks.get((domain,key))!="pending":raise BridgeError("HEALTH_UNVERIFIED")
            value=body.get("data") if body["success"] else {"type":"failed"}
            state=classify(value)
            if state=="pending":raise BridgeError("HEALTH_UNVERIFIED")
            checks[domain,key]=state
            fact(domain,key,value)
        elif kind=="finish" and domains is not None:
            if "pending" in checks.values():raise BridgeError("HEALTH_UNVERIFIED")
            result=[]
            for domain in sorted(domains):
                states=[v for (d,k),v in checks.items() if d==domain]
                result.append({"domain":domain,"available":states.count("available"),"failed":states.count("failed")})
            return {"domains":result,"core":core,"completed":True}
        else:raise BridgeError("HEALTH_UNVERIFIED")
    raise BridgeError("RESPONSE_TOO_LARGE")

def _exchange(command,parameters,token=None,connect=None):
    """Private transport. Call only from independently validated local adapters."""
    if command=="supervisor/api":return supervisor_system_request(parameters,token)
    from websockets.sync.client import connect as ws_connect
    from websockets.exceptions import WebSocketException
    token=os.environ.get("SUPERVISOR_TOKEN") if token is None else token
    if not token:raise BridgeError("SUPERVISOR_TOKEN_MISSING")
    deadline=time.monotonic()+12 if command=="system_health/info" else None
    def message(ws,wait=8):
        timeout=wait if deadline is None else min(wait,deadline-time.monotonic())
        if timeout<=0:raise BridgeError("HEALTH_UNVERIFIED")
        raw=ws.recv(timeout=timeout)
        if not isinstance(raw,str):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        obj=json.loads(raw)
        if not isinstance(obj,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        return obj
    try:
        # A redirect could disclose credentials to another server, even on an
        # internal network. websockets.sync.connect does not follow redirects.
        with (connect or ws_connect)("ws://supervisor/core/websocket",proxy=None,
                open_timeout=5,close_timeout=1,max_size=MAX_BYTES) as ws:
            if message(ws).get("type")!="auth_required":raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            ws.send(json.dumps({"type":"auth","access_token":token}))
            auth=message(ws)
            if auth.get("type")!="auth_ok":raise BridgeError("AUTHENTICATION_FAILED")
            ws.send(json.dumps({"id":1,"type":command,**parameters},allow_nan=False))
            result=message(ws)
            if result.get("type")!="result" or result.get("id")!=1:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            if result.get("success") is not True:
                error=result.get("error")
                code=error.get("code") if isinstance(error,dict) else None
                # Only known protocol codes, never free-text upstream messages.
                codes={"unauthorized":"PERMISSION_DENIED","not_allowed":"PERMISSION_DENIED","not_found":"NOT_FOUND","unknown_command":"ADMIN_READ_UNAVAILABLE","invalid_format":"INVALID_UPSTREAM_RESPONSE","repository_in_use":"MARKETPLACE_REPOSITORY_IN_USE","repository_not_found":"MARKETPLACE_REPOSITORY_UNVERIFIED","warning_not_accepted":"MARKETPLACE_LOCAL_WARNING_REQUIRED","replaces_built_in":"MARKETPLACE_BUILTIN_REPLACEMENT_DENIED","repository_busy":"MARKETPLACE_BUSY"}
                fallback="RECORDER_READ_FAILED" if command=="recorder/statistics_during_period" else "SUPERVISOR_UPSTREAM_FAILED" if command=="supervisor/api" else "ADMIN_READ_FAILED"
                raise BridgeError(codes.get(code,fallback) if isinstance(code,str) else fallback)
            if command=="system_health/info":return health_events(lambda:message(ws))
            return result.get("result")
    except (OSError,TimeoutError,WebSocketException):raise BridgeError("RECORDER_UNAVAILABLE" if command=="recorder/statistics_during_period" else "ADMIN_READ_UNAVAILABLE") from None
    except (ValueError,TypeError,RecursionError):raise BridgeError("INVALID_UPSTREAM_RESPONSE") from None

def recorder_request(parameters,token=None,connect=None):
    return local_ws("recorder/statistics_during_period",parameters,token,connect)


def statistics_read(settings,args,ws=recorder_request,now=None):
    if set(args)!={"dataset","statistic_ids","period","start_time","end_time"}:raise BridgeError("INVALID_ARGUMENTS")
    ids,period=args["statistic_ids"],args["period"]
    if (not isinstance(ids,list) or not 1<=len(ids)<=12 or
        any(not isinstance(i,str) or not STAT_ID.fullmatch(i) or SECRET.search(i) or i.split(".")[0] in MASKED for i in ids) or
        len(set(ids))!=len(ids) or not isinstance(period,str) or period not in PERIOD_DAYS):
        raise BridgeError("INVALID_STATISTICS")
    if settings.get("read_scope")!="all" and any(not allowed_entity(settings,i) for i in ids):
        raise BridgeError("ENTITY_NOT_ALLOWED")
    start,end=instant(args["start_time"]),instant(args["end_time"])
    if not start<end or end>(now or datetime.now(timezone.utc))+timedelta(seconds=60):raise BridgeError("INVALID_RANGE")
    # Keep one response bounded; align with the existing period windows.
    until=min(end,start+timedelta(days=PERIOD_DAYS[period]))
    data=ws({"statistic_ids":ids,"period":period,"start_time":stamp(start),"end_time":stamp(until),"types":list(STAT_FIELDS[2:])})
    if not isinstance(data,dict) or any(k not in ids for k in data):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    series={}
    for id in ids:
        rows=data.get(id,[])
        if not isinstance(rows,list) or len(rows)>1500:raise BridgeError("RESPONSE_TOO_LARGE")
        safe=[]
        for row in rows:
            if not isinstance(row,dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            projected={k:row.get(k) if type(row.get(k)) in (int,float) and math.isfinite(row[k]) else None for k in STAT_FIELDS}
            if projected["start"] is None or projected["end"] is None or projected["start"]>=projected["end"]:
                raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            if safe and projected["start"]<safe[-1]["start"]:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            safe.append(projected)
        series[id]=safe
    return {"dataset":"statistics","period":period,"series":series,"start_time":stamp(start),"window_end":stamp(until),"end_time":stamp(end)}

def core_read(settings,args,read=request,now=None,ws=recorder_request):
    if not settings.get("extended_read"):raise BridgeError("OPERATION_NOT_ALLOWED")
    if not isinstance(args,dict) or args.get("dataset") not in DATASETS:raise BridgeError("INVALID_ARGUMENTS")
    dataset=args["dataset"]
    if dataset=="statistics":return statistics_read(settings,args,ws,now)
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
        rows=[row for group in data for row in group]
        if len(rows)>50000:raise BridgeError("RESPONSE_TOO_LARGE")
        # Validate the identity of every raw row, but project only the requested page.
        if any(not isinstance(row,dict) or row.get("entity_id")!=entity for row in rows):raise BridgeError("INVALID_HISTORY_RESPONSE")
        p=paginate(rows,offset,limit)
        p["items"]=[history_row(row,entity,settings.get("read_scope")=="all") for row in p["items"]]
        return {"dataset":dataset,"entity_id":entity,"start_time":stamp(start),"end_time":stamp(end),**p}
    # System-wide metadata must never be exposed to a selected-entity-only client.
    if settings.get("read_scope")!="all":raise BridgeError("OPERATION_NOT_ALLOWED")
    if dataset=="core":
        data=read("config")
        if not isinstance(data,dict) or not isinstance(data.get("version"),str) or not isinstance(data.get("components"),list):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        components=sorted({x for x in data["components"] if isinstance(x,str) and ID.fullmatch(x) and not SECRET.search(x)})
        if len(components)>5000:raise BridgeError("RESPONSE_TOO_LARGE")
        return {"dataset":dataset,"result":{"version":safe_text(data["version"]),"state":safe_text(data.get("state")),"time_zone":safe_text(data.get("time_zone")),"components":[{"id":x} for x in components]}}
    data=read("services")
    if not isinstance(data,list):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    rows=[]
    seen=set()
    for row in data:
        if not isinstance(row,dict) or not isinstance(row.get("domain"),str) or not DOMAIN.fullmatch(row["domain"]) or not isinstance(row.get("services"),dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        if SECRET.search(row["domain"]):continue
        if row["domain"] in seen:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        seen.add(row["domain"])
        services=sorted(k for k in row["services"] if isinstance(k,str) and DOMAIN.fullmatch(k) and not SECRET.search(k))
        if len(services)>1000:raise BridgeError("RESPONSE_TOO_LARGE")
        rows.append({"domain":row["domain"],"services":[{"id":x} for x in services]})
    return {"dataset":dataset,**paginate(rows,offset,limit)}
