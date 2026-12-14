"""Bounded read-only audit. No remediation, templates or raw configuration."""
import re
from bridge import BridgeError, ALL_ENTITY
from extended_read import SECRET

ENTITY_KINDS=("automation","script","scene","group","person")
PRIVATE_DOMAINS={"input_text","text","notify","conversation","camera","image","event"}
MAX_ROWS=50000
MAX_SAMPLE=100

def fail(code="INVALID_UPSTREAM_RESPONSE"):
    raise BridgeError(code)

def safe_entity(value):
    return isinstance(value,str) and ALL_ENTITY.fullmatch(value) is not None and not SECRET.search(value) and value.split(".")[0] not in PRIVATE_DOMAINS

def safe_entry(value):
    return isinstance(value,str) and re.fullmatch(r"(?:[a-f0-9]{32}|[0-9A-HJKMNP-TV-Z]{26}|[a-zA-Z0-9][a-zA-Z0-9_-]{0,35})",value,re.I) is not None and not SECRET.search(value)

def safe_domain(value):
    return isinstance(value,str) and re.fullmatch(r"[a-z][a-z0-9_]{0,49}",value) is not None and not SECRET.search(value)

def rows(value):
    if not isinstance(value,list) or len(value)>MAX_ROWS or any(not isinstance(r,dict) for r in value):
        fail()
    return value

def envelope(dataset,result,scope):
    return {"dataset":dataset,"result":result,"filtered":True,"scope":scope}

def health_audit(args,ws,read):
    if set(args)!={"dataset","category"} or args["category"] not in ("states","integrations"):
        fail("INVALID_ARGUMENTS")
    category=args["category"]
    findings=[]
    excluded=0
    seen=set()
    counts={"unavailable":0,"unknown":0} if category=="states" else {"error":0,"not_loaded":0}
    source=rows(read("states") if category=="states" else ws("config_entries/get",{}))
    for row in source:
        if category=="states":
            ident=row.get("entity_id")
            if not safe_entity(ident):
                excluded+=1;continue
            state=row.get("state")
            if not isinstance(state,str):fail()
            kind=state if state in counts else None
            item={"entity_id":ident}
        else:
            ident=row.get("entry_id")
            domain=row.get("domain")
            if not safe_entry(ident) or not safe_domain(domain):
                excluded+=1;continue
            state=row.get("state")
            if not isinstance(state,str):fail()
            # Disabled entries are not failures. Unknown states are not labelled as errors.
            if row.get("disabled_by") is not None:kind=None
            elif state in ("setup_error","setup_retry","migration_error","failed_unload"):kind="error"
            elif state=="not_loaded":kind="not_loaded"
            else:kind=None
            item={"entry_id":ident,"domain":domain}
        if ident in seen:fail()
        seen.add(ident)
        if kind is not None:
            counts[kind]+=1
            findings.append({"kind":kind,**item})
    findings.sort(key=lambda r:(r["kind"],r.get("entity_id",r.get("entry_id"))))
    return envelope("health_audit",{"category":category,"scanned":len(source),"excluded":excluded,"counts":counts,
        "findings":findings[:MAX_SAMPLE],"truncated":len(findings)>MAX_SAMPLE,"complete":False},"bounded_health_snapshot")

def entity_dependencies(args,ws):
    if set(args)!={"dataset","entity_id"} or not safe_entity(args["entity_id"]):
        fail("INVALID_ARGUMENTS")
    target=args["entity_id"]
    raw=ws("search/related",{"item_type":"entity","item_id":target,"include_disabled_entities":True})
    if not isinstance(raw,dict):fail()
    refs=[]
    excluded=0
    for kind in ENTITY_KINDS:
        values=raw.get(kind,[])
        if not isinstance(values,list) or len(values)>MAX_ROWS:fail()
        seen=set()
        for value in values:
            if not safe_entity(value) or not value.startswith(kind+".") or value==target:
                excluded+=1;continue
            if value in seen:fail()
            seen.add(value)
            refs.append({"kind":kind,"entity_id":value})
    refs.sort(key=lambda r:(r["kind"],r["entity_id"]))
    return envelope("entity_dependencies",{"entity_id":target,"total":len(refs),"excluded":excluded,"references":refs[:MAX_SAMPLE],
        "truncated":len(refs)>MAX_SAMPLE,"complete":False},"native_related_entities")

def dashboard_references(args,ws):
    if set(args)!={"dataset","entity_id","dashboard"} or not safe_entity(args["entity_id"]) or not isinstance(args["dashboard"],str) or not re.fullmatch(r"[a-z0-9_-]{1,80}",args["dashboard"]) or SECRET.search(args["dashboard"]):
        fail("INVALID_ARGUMENTS")
    target,dashboard=args["entity_id"],args["dashboard"]
    raw=ws("lovelace/config",{"url_path":dashboard})
    if not isinstance(raw,dict) or not isinstance(raw.get("views"),list) or len(raw["views"])>1000:fail()
    # Scan only explicit entity literals, including keys and literal template strings.
    # Never evaluate templates or return arbitrary configuration text.
    pattern=re.compile(r"(?<![A-Za-z0-9_.])"+re.escape(target)+r"(?![A-Za-z0-9_.])")
    remaining=50000
    def count(root):
        nonlocal remaining
        n=0
        stack=[(root,0)]
        while stack:
            value,depth=stack.pop()
            remaining-=1
            if remaining<0 or depth>40:fail("RESPONSE_TOO_LARGE")
            if isinstance(value,str):
                if len(value)>100000:fail("RESPONSE_TOO_LARGE")
                n+=len(pattern.findall(value))
            elif isinstance(value,list):
                if len(value)>remaining:fail("RESPONSE_TOO_LARGE")
                stack.extend((v,depth+1) for v in value)
            elif isinstance(value,dict):
                if len(value)*2>remaining:fail("RESPONSE_TOO_LARGE")
                stack.extend((v,depth+1) for pair in value.items() for v in pair)
            if n>100000:fail("RESPONSE_TOO_LARGE")
        return n
    views=[]
    for i,view in enumerate(raw["views"]):
        if not isinstance(view,dict):fail()
        matches=count(view)
        if matches:views.append({"view_index":i,"matches":matches})
    other=count({k:v for k,v in raw.items() if k!="views"})
    total=other+sum(v["matches"] for v in views)
    if total>100000:fail("RESPONSE_TOO_LARGE")
    return envelope("dashboard_references",{"entity_id":target,"dashboard":dashboard,"views_scanned":len(raw["views"]),
        "total":total,"other_matches":other,"views":views,"complete":False},"explicit_dashboard_literals")

def helper_delete_preflight(entity_id,ws):
    """Refuse known dependencies before a helper deletion.

    Native relationships and named storage dashboard literals are checked;
    dynamic references, generated/default dashboards and external files are
    not an exhaustive dependency graph. No write permission is granted here.
    """
    try:
        # Storage helper ID is the native unique_id, not necessarily the
        # current entity_id: a user may have renamed the entity in HA.
        domain,_,storage_id=entity_id.partition(".")
        registry=rows(ws("config/entity_registry/list",{}))
        matches=[r.get("entity_id") for r in registry if r.get("platform")==domain and r.get("unique_id")==storage_id]
        if len(matches)!=1 or not safe_entity(matches[0]) or not matches[0].startswith(domain+"."):
            fail("DEPENDENCY_UNVERIFIED")
        target=matches[0]
        native=entity_dependencies({"dataset":"entity_dependencies","entity_id":target},ws)["result"]
        if native["total"] or native["excluded"]:
            fail("HELPER_DEPENDENCY_FOUND")
        dashboards=ws("lovelace/dashboards/list",{})
        if not isinstance(dashboards,list) or len(dashboards)>4 or any(not isinstance(d,dict) for d in dashboards):
            fail("DEPENDENCY_UNVERIFIED")
        seen=set()
        for row in dashboards:
            path=row.get("url_path")
            if row.get("mode")!="storage" or not isinstance(path,str) or not re.fullmatch(r"[a-z0-9_-]{1,80}",path) or SECRET.search(path) or path in seen:
                fail("DEPENDENCY_UNVERIFIED")
            seen.add(path)
            check=dashboard_references({"dataset":"dashboard_references","entity_id":target,"dashboard":path},ws)["result"]
            if check["total"]:fail("HELPER_DEPENDENCY_FOUND")
    except BridgeError as error:
        if str(error)=="HELPER_DEPENDENCY_FOUND":raise
        fail("DEPENDENCY_UNVERIFIED")

def audit_read(args,ws,read):
    if args["dataset"]=="health_audit":return health_audit(args,ws,read)
    if args["dataset"]=="entity_dependencies":return entity_dependencies(args,ws)
    if args["dataset"]=="dashboard_references":return dashboard_references(args,ws)
    fail("INVALID_ARGUMENTS")
