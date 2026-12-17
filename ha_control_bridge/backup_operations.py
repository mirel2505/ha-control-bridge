"""Local native partial backup; explicit selection and exact metadata receipt.
No archive download, restore, deletion, passwords or remote destinations.
"""
from datetime import datetime, timezone, timedelta
import json
import re
from bridge import BridgeError
from extended_read import SECRET
from lifecycle_operations import pairs
ACTION="backup_partial"
SLUG=re.compile(r"[a-z0-9][a-z0-9_-]{0,79}\Z")
VERSION=re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,79}\Z")
PLAN=re.compile(r"[a-f0-9]{32}\Z")
FOLDERS=("share","media")
def fail(code="INVALID_CONFIGURATION"):raise BridgeError(code)
def valid_slug(v):return isinstance(v,str) and SLUG.fullmatch(v) is not None and not SECRET.search(v) and v!="self"
def valid_version(v):return isinstance(v,str) and VERSION.fullmatch(v) is not None and not SECRET.search(v)
def config(op):
    try:v=json.loads(op["configuration"],object_pairs_hook=pairs)
    except (ValueError,TypeError,RecursionError):fail()
    if not isinstance(v,dict) or set(v)!={"homeassistant","apps","folders"} or type(v["homeassistant"]) is not bool:fail()
    apps,folders=v["apps"],v["folders"]
    if not isinstance(apps,list) or len(apps)>8 or any(not valid_slug(x) for x in apps) or len(set(apps))!=len(apps):fail()
    if not isinstance(folders,list) or len(folders)>2 or any(x not in FOLDERS for x in folders) or len(set(folders))!=len(folders):fail()
    if not v["homeassistant"] and not apps and not folders:fail()
    return {"homeassistant":v["homeassistant"],"apps":sorted(apps),"folders":sorted(folders)}
def parse(op):
    if set(op)!={"action","target","configuration"} or op["action"]!=ACTION or op["target"]!="local" or not isinstance(op["configuration"],str) or len(op["configuration"])>1500:fail()
    config(op)
    return dict(op)
def data(ws,endpoint,method="get",payload=None):
    args={"endpoint":endpoint,"method":method}
    if method=="post":args.update(data=payload,timeout=90)
    value=ws("supervisor/api",args)
    if not isinstance(value,dict) or value.get("result")=="error":fail("BACKUP_UNVERIFIED")
    result=value.get("data",value)
    if not isinstance(result,dict):fail("BACKUP_UNVERIFIED")
    return result
def inspect(op,ws):
    desired=config(op)
    core=None
    if desired["homeassistant"]:
        core=data(ws,"/core/info").get("version")
        if not valid_version(core):fail("BACKUP_UNVERIFIED")
    apps=[]
    for slug in desired["apps"]:
        row=data(ws,"/addons/"+slug+"/info")
        if row.get("slug")!=slug or row.get("state") not in ("started","stopped") or not valid_version(row.get("version")):fail("BACKUP_UNVERIFIED")
        apps.append({"slug":slug,"version":row["version"]})
    return {"core_version":core,"apps":apps}
def local_metadata(raw,homeassistant):
    """Match native local location metadata; no archive integrity claim."""
    size=raw.get("size_bytes")
    protected=raw.get("protected")
    if type(size) is not int or not 0<size<=9007199254740991 or type(protected) is not bool:fail("BACKUP_UNVERIFIED")
    if "location" not in raw or raw["location"] not in (None,".local") or raw.get("locations") not in ([None],[".local"]):fail("BACKUP_UNVERIFIED")
    attrs=raw.get("location_attributes")
    if not isinstance(attrs,dict) or set(attrs)!={".local"} or not isinstance(attrs[".local"],dict):fail("BACKUP_UNVERIFIED")
    local=attrs[".local"]
    if type(local.get("size_bytes")) is not int or local["size_bytes"]!=size or local.get("protected") is not protected:fail("BACKUP_UNVERIFIED")
    if "homeassistant_exclude_database" not in raw or raw["homeassistant_exclude_database"] is not (False if homeassistant else None):fail("BACKUP_UNVERIFIED")
    return {"local_only":True,"database_excluded":False if homeassistant else None}

def verify(op,prior,id,receipt,ws,earliest,latest):
    slug=receipt.get("backup")
    if not valid_slug(slug):fail("BACKUP_UNVERIFIED")
    raw=data(ws,"/backups/"+slug+"/info")
    desired=config(op)
    if raw.get("slug")!=slug or raw.get("type")!="partial" or raw.get("name")!="HA Control "+id or type(raw.get("protected")) is not bool or type(raw.get("size_bytes")) is not int or raw["size_bytes"]<=0:fail("BACKUP_UNVERIFIED")
    metadata=local_metadata(raw,desired["homeassistant"])
    try:
        date=datetime.fromisoformat(raw["date"].replace("Z","+00:00"))
        if date.tzinfo is None or not earliest<=date<=latest:fail("BACKUP_UNVERIFIED")
    except (ValueError,AttributeError,KeyError,TypeError,OverflowError):fail("BACKUP_UNVERIFIED")
    apps=raw.get("addons")
    folders=raw.get("folders")
    if not isinstance(apps,list) or len(apps)!=len(prior["apps"]) or any(not isinstance(a,dict) or not valid_slug(a.get("slug")) or not valid_version(a.get("version")) for a in apps):fail("BACKUP_UNVERIFIED")
    actual=sorted(({"slug":a["slug"],"version":a["version"]} for a in apps),key=lambda a:a["slug"])
    core=raw.get("homeassistant")
    if "homeassistant" not in raw or (core not in (None,"") and not valid_version(core)) or actual!=prior["apps"] or not isinstance(folders,list) or any(f not in FOLDERS for f in folders) or sorted(folders)!=desired["folders"] or (core or None)!=prior["core_version"]:fail("BACKUP_UNVERIFIED")
    return {"backup":slug,"name":raw["name"],"type":"partial","date":date.astimezone(timezone.utc).isoformat(),"size_bytes":raw["size_bytes"],"protected":raw["protected"],"core_version":prior["core_version"],"apps":actual,"folders":desired["folders"],"verification":"native_partial_inventory_v2","archive_verified":False,"restore_verified":False,**metadata}
def dispatch(op,prior,id,ws,receipt,retry,now):
    if prior is None or inspect(op,ws)!=prior:fail("STATE_CHANGED")
    desired=config(op)
    payload={"name":"HA Control "+id,"homeassistant":desired["homeassistant"],"addons":desired["apps"],"folders":desired["folders"],"background":False,"location":[None]}
    if desired["homeassistant"]:payload["homeassistant_exclude_database"]=False
    result=data(ws,"/backups/new/partial","post",payload)
    slug=result.get("slug")
    if not valid_slug(slug):fail("BACKUP_UNVERIFIED")
    evidence={"accepted":True,"backup":slug}
    receipt(evidence)
    return "done",retry(lambda:verify(op,prior,id,evidence,ws,now-timedelta(seconds=60),datetime.now(timezone.utc)+timedelta(seconds=60)))
