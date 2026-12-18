"""Opt-in broad read access. Never expose raw YAML, secrets or arbitrary paths."""
import hashlib
import json
import math
import os
import re
import stat
from pathlib import Path, PurePosixPath
import yaml
from bridge import BridgeError, read_core

ROOT = Path("/homeassistant")
ENTITY = re.compile(r"[a-z][a-z0-9_]*\.[a-z0-9_]{1,150}\Z")
DOMAIN = re.compile(r"[a-z][a-z0-9_]{0,49}\Z")
SAFE_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\Z")
SECRET = re.compile(r"passw|token|secret|credential|cookie|authorization|webhook|private.?key|api.?key|access.?key|client.?key|pin_code|alarm_code|auth.?key|encryption.?key|cipher|mnemonic|session.?id", re.I)
OPAQUE = re.compile(r"[A-Za-z0-9+/=_-]{36,}|(?:https?|wss?|mqtt|ftp)://|-----BEGIN|(?:bearer|basic)\s+|[\x00-\x1f<>@?=#\\]", re.I)
REDACTED = "[filtered]"
MAX_YAML = 262144
MAX_FILES = 4000
TEXT_KEYS = frozenset(("alias","entity_id","platform","domain","service","action","trigger","condition","mode","id","name","unit_of_measurement","device_class","state_class","state","option","options","hvac_mode","hvac_modes","friendly_name","icon","type","integration","temperature_unit","unit","time","at","before","after"))
ATTR_KEYS = TEXT_KEYS | frozenset(("min","max","step","min_temp","max_temp","target_temp_step","temperature","current_temperature","humidity","current_humidity","brightness","percentage","supported_features","current_position","current","voltage","power","energy","hvac_action","preset_mode","preset_modes","fan_mode","fan_modes","swing_mode","swing_modes","swing_horizontal_mode","swing_horizontal_modes","available_modes","min_humidity","max_humidity","target_humidity_step","volume_level","is_volume_muted","shuffle","repeat","source","source_list","sound_mode","sound_mode_list","last_reset","device_class","state_class","editable"))

def safe_text(v):
    if not isinstance(v,str) or len(v)>180 or SECRET.search(v):
        return REDACTED
    if ENTITY.fullmatch(v):
        return v
    if OPAQUE.search(v):
        return REDACTED
    return v if all(c.isalnum() or c in " ._:/°%³²µ+(),-" for c in v) else REDACTED

def valid_path(value):
    if not isinstance(value,str) or not value or len(value)>512 or "\\" in value:
        return False
    p=PurePosixPath(value)
    return (not p.is_absolute() and p.as_posix()==value and 1<=len(p.parts)<=8
        and all(SAFE_PART.fullmatch(x) and not SECRET.search(x) for x in p.parts)
        and not any(x.lower() in {"custom_components","www","ssl","backups","backup","media","deps","tts","node_modules"} for x in p.parts)
        and p.suffix.lower() in {".yaml",".yml"})

def yaml_scope(files):
    if not isinstance(files,list) or len(files)>100 or not all(isinstance(x,str) for x in files):
        raise BridgeError("INVALID_YAML_SCOPE")
    if files==["*"]:
        return ("*",)
    if any(not valid_path(x) for x in files) or len(set(files))!=len(files):
        raise BridgeError("INVALID_YAML_SCOPE")
    return tuple(files)

def page(args, extra=()):
    if not isinstance(args,dict) or set(args)-{"offset","limit",*extra}:
        raise BridgeError("INVALID_ARGUMENTS")
    offset=args.get("offset",0)
    limit=args.get("limit",50)
    if type(offset) is not int or type(limit) is not int or not 0<=offset<=1000000 or not 1<=limit<=100:
        raise BridgeError("INVALID_ARGUMENTS")
    return offset,limit

def paginate(rows, offset, limit):
    return {"items":rows[offset:offset+limit],"total":len(rows),
        "next_offset":offset+limit if offset+limit<len(rows) else None}

def allowed_entity(settings, entity):
    return isinstance(entity,str) and ENTITY.fullmatch(entity) and (settings.get("read_scope")=="all" or entity in settings.get("extended_entities",settings["entities"]))

def inventory_page(settings,args,read=read_core):
    offset,limit=page(args,("domain","catalog_sha256"))
    expected=args.get("catalog_sha256")
    if "catalog_sha256" in args and (not isinstance(expected,str) or not re.fullmatch(r"[a-f0-9]{64}",expected)):raise BridgeError("INVALID_ARGUMENTS")
    domain=args.get("domain")
    if domain is not None and (not isinstance(domain,str) or not DOMAIN.fullmatch(domain)):
        raise BridgeError("INVALID_ARGUMENTS")
    rows=read("states")
    if not isinstance(rows,list):
        raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    ids=sorted({r["entity_id"] for r in rows if isinstance(r,dict) and allowed_entity(settings,r.get("entity_id"))
        and (domain is None or r["entity_id"].startswith(domain+"."))})
    scope=settings.get("read_scope","selected")
    # Fingerprint only the authorized identifier set and its filter context,
    # not states, attributes, credentials or other raw upstream metadata.
    revision=hashlib.sha256(json.dumps([scope,domain,ids],separators=(",",":"),ensure_ascii=True).encode()).hexdigest()
    if expected is not None and revision!=expected:raise BridgeError("CATALOG_CHANGED")
    return {**paginate(ids,offset,limit),"scope":scope,"catalog_sha256":revision}

def attribute(v,depth=0):
    if depth>3: return REDACTED
    if v is None or type(v) is bool: return v
    if type(v) in (int,float): return v if math.isfinite(v) else None
    if isinstance(v,str): return safe_text(v)
    if isinstance(v,list): return [attribute(x,depth+1) for x in v[:100]]
    return REDACTED

# Full read preserves integration-specific diagnostic structure. Credential
# material, raw commands, messages, URLs and arbitrary payloads stay local.
PRIVATE_ATTRIBUTE = re.compile(r"(?:^|[_.-])(?:pin|code|key|auth|ssid|username|user_id|email|url|uri|host|ip|mac|latitude|longitude|address|headers?|payload|response|message|exception|traceback|variables|command|yaml|template|data|password|credentials?|serial)(?:$|[_.-])",re.I)
ATTRIBUTE_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\Z")
def diagnostic_attributes(attrs):
    budget=[2500]
    omitted=[0]
    def walk(v,depth=0):
        budget[0]-=1
        if budget[0]<0 or depth>12:raise BridgeError("DIAGNOSTIC_ATTRIBUTES_TOO_LARGE")
        if isinstance(v,dict):
            out={}
            for k,x in v.items():
                if not isinstance(k,str) or not ATTRIBUTE_KEY.fullmatch(k) or SECRET.search(k) or PRIVATE_ATTRIBUTE.search(k) or k in {"constructor","prototype","__proto__"}:
                    omitted[0]+=1
                    continue
                out[k]=walk(x,depth+1)
            return out
        if isinstance(v,list):
            if len(v)>500:raise BridgeError("DIAGNOSTIC_ATTRIBUTES_TOO_LARGE")
            return [walk(x,depth+1) for x in v]
        if isinstance(v,str):
            filtered=safe_text(v)
            if filtered==REDACTED:omitted[0]+=1
            return filtered
        return attribute(v)
    return walk(attrs),omitted[0]

def entity_details(settings,args,read=read_core):
    if set(args)!={"entity_id"} or not allowed_entity(settings,args["entity_id"]):
        raise BridgeError("ENTITY_NOT_ALLOWED")
    entity=args["entity_id"]
    row=read("states/"+entity)
    if not isinstance(row,dict) or row.get("entity_id")!=entity:
        raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    masked=bool(SECRET.search(entity)) or entity.split(".")[0] in {"text","input_text","conversation","event","notify","camera","image"}
    attrs=row.get("attributes",{})
    if not isinstance(attrs,dict): attrs={}
    state=REDACTED if masked else safe_text(row.get("state"))
    broad=settings.get("read_scope")=="all" and not masked
    if broad:
        projected,omitted=diagnostic_attributes(attrs)
    else:
        projected={} if masked else {k:attribute(v) for k,v in attrs.items() if k in ATTR_KEYS and not SECRET.search(k)}
        omitted=len(attrs)-len(projected)
    return {"entity_id":entity,"state":state,"attributes":projected,
        "attribute_scope":"diagnostic_filtered" if broad else "standard_filtered","attributes_redacted":omitted,
        "last_changed":safe_text(row.get("last_changed")),"last_updated":safe_text(row.get("last_updated")),"filtered":True}

def open_yaml(root, name):
    if not valid_path(name):
        raise BridgeError("YAML_PATH_NOT_ALLOWED")
    flags=os.O_RDONLY|os.O_NOFOLLOW
    fd=os.open(root,flags|os.O_DIRECTORY)
    try:
        parts=PurePosixPath(name).parts
        for part in parts[:-1]:
            child=os.open(part,flags|os.O_DIRECTORY,dir_fd=fd)
            os.close(fd);fd=child
        file_fd=os.open(parts[-1],flags|os.O_NONBLOCK,dir_fd=fd)
        try:
            meta=os.fstat(file_fd)
            if not stat.S_ISREG(meta.st_mode) or meta.st_nlink!=1 or meta.st_size>MAX_YAML:
                raise BridgeError("YAML_FILE_NOT_ALLOWED")
            with os.fdopen(file_fd,"rb",closefd=False) as f:
                data=f.read(MAX_YAML+1)
            if len(data)>MAX_YAML: raise BridgeError("YAML_FILE_TOO_LARGE")
            return data
        finally:
            os.close(file_fd)
    finally:
        os.close(fd)

def yaml_list(settings,args,root=ROOT):
    offset,limit=page(args)
    scope=settings.get("yaml_files",())
    if not scope: raise BridgeError("YAML_READ_DISABLED")
    if scope!=("*",):
        files=sorted(scope)
    else:
        files=[]
        for parent,dirs,names in os.walk(root,followlinks=False):
            rel=Path(parent).relative_to(root)
            dirs[:]=[d for d in dirs if SAFE_PART.fullmatch(d) and not SECRET.search(d) and d.lower() not in {"custom_components","www","ssl","backups","backup","media","deps","tts","node_modules"} and not (Path(parent)/d).is_symlink() and len(rel.parts)<7]
            for name in names:
                path=(rel/name).as_posix()
                if valid_path(path) and not (Path(parent)/name).is_symlink(): files.append(path)
                if len(files)>MAX_FILES: raise BridgeError("YAML_INVENTORY_TOO_LARGE")
        files=sorted(files)
    return paginate(files,offset,limit)

def project_yaml(node,scope=(),source="configuration.yaml"):
    budget=[2500]
    def walk(n,key="",depth=0,anc=frozenset()):
        budget[0]-=1
        if n is None:return None
        if budget[0]<0 or depth>16 or id(n) in anc: raise BridgeError("YAML_PROJECTION_LIMIT")
        if SECRET.search(key) or re.fullmatch(r"(?:pin|code|key|auth|ssid|username|password)",key,re.I) or n.tag=="!secret":return REDACTED
        anc=anc|{id(n)}
        if isinstance(n,yaml.ScalarNode):
            if n.tag.startswith("!"):
                resolved=(PurePosixPath(source).parent/n.value).as_posix() if n.tag in INCLUDE_TAGS and reference_path(n.value,n.tag) else None
                visible=resolved is not None and reference_path(resolved,n.tag) and (scope==("*",) or n.tag=="!include" and resolved in scope)
                return {"tag":n.tag if n.tag in INCLUDE_TAGS else "[filtered]","value":safe_text(resolved) if visible else REDACTED}
            if n.tag=="tag:yaml.org,2002:null":return None
            if n.tag=="tag:yaml.org,2002:bool":return n.value.lower() in {"true","yes","on"}
            if n.tag in {"tag:yaml.org,2002:int","tag:yaml.org,2002:float"}:
                try:
                    v=float(n.value.replace("_",""))
                    return v if math.isfinite(v) else REDACTED
                except ValueError:return REDACTED
            return safe_text(n.value) if key in TEXT_KEYS else REDACTED
        if isinstance(n,yaml.SequenceNode):return [walk(x,key,depth+1,anc) for x in n.value]
        if isinstance(n,yaml.MappingNode):
            out={}
            for k,v in n.value:
                if not isinstance(k,yaml.ScalarNode) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,120}",k.value) or SECRET.search(k.value) or OPAQUE.search(k.value) or k.value in {"__proto__","prototype","constructor"}:continue
                if k.value in out:raise BridgeError("YAML_DUPLICATE_KEY")
                out[k.value]=walk(v,k.value,depth+1,anc)
            return out
        return REDACTED
    return walk(node)

INCLUDE_TAGS={"!include","!include_dir_list","!include_dir_named","!include_dir_merge_list","!include_dir_merge_named"}
def reference_path(value,kind):
    if kind=="!include":return valid_path(value)
    if not isinstance(value,str) or not value or len(value)>512 or "\\" in value:return False
    return valid_path(value+"/placeholder.yaml")

def yaml_references(node,scope,source):
    # No filesystem traversal, no tag evaluation and no secret names.
    items=[];visited=0;truncated=False
    coverage={"visible":0,"outside_scope":0,"invalid_target":0}
    def walk(n,anc=frozenset(),depth=0):
        nonlocal visited,truncated
        if n is None:return
        if visited>=2500 or depth>16 or id(n) in anc:
            truncated=True;return
        visited+=1
        if isinstance(n,yaml.ScalarNode) and n.tag in INCLUDE_TAGS:
            if len(items)>=100:truncated=True;return
            v=n.value
            safe=reference_path(v,n.tag)
            # Includes are relative to the containing file. Never disclose a
            # target outside the read scope or claim that a reference exists.
            resolved=(PurePosixPath(source).parent/v).as_posix() if safe else None
            if resolved is not None and not reference_path(resolved,n.tag):resolved=None
            visible=resolved is not None and (scope==("*",) or (n.tag=="!include" and resolved in scope))
            coverage["visible" if visible else "outside_scope" if resolved is not None else "invalid_target"]+=1
            item={"kind":n.tag,"target":resolved if visible else None}
            if item not in items:items.append(item)
        elif isinstance(n,yaml.MappingNode):
            for k,v in n.value:
                if isinstance(k,yaml.ScalarNode) and not SECRET.search(k.value) and not re.fullmatch(r"pin|code|key|auth|ssid|username|password",k.value,re.I):
                    walk(v,anc|{id(n)},depth+1)
        elif isinstance(n,yaml.SequenceNode):
            for v in n.value:walk(v,anc|{id(n)},depth+1)
    walk(node)
    return {"scope":"literal_includes_only","items":items,"truncated":truncated,
        "coverage":{**coverage,"occurrences":sum(coverage.values()),"target_exists_verified":False}}

def literal_fields(node,limit=200):
    if not isinstance(node,yaml.MappingNode) or node.tag!="tag:yaml.org,2002:map" or len(node.value)>limit:return None
    result={}
    for key,value in node.value:
        if not isinstance(key,yaml.ScalarNode) or key.tag!="tag:yaml.org,2002:str" or key.value in result:return None
        result[key.value]=value
    return result

def blueprint_layout(node,source):
    parts=PurePosixPath(source).parts
    if len(parts)<3 or parts[0]!="blueprints" or parts[1] not in ("automation","script"):return None
    domain=parts[1]
    base={"scope":"literal_blueprint_input_metadata","domain":domain,"schema_verified":False,"effective_verified":False}
    unknown={**base,"mode":"unverified","counts":None}
    root=literal_fields(node)
    meta=literal_fields(root.get("blueprint")) if root is not None else None
    if meta is None:return unknown
    declared_domain=meta.get("domain")
    if not isinstance(declared_domain,yaml.ScalarNode) or declared_domain.tag!="tag:yaml.org,2002:str" or declared_domain.value!=domain:return unknown
    inputs=literal_fields(meta["input"]) if "input" in meta else {}
    if inputs is None:return unknown
    counts={"inputs":0,"sections":0,"with_default":0,"with_selector":0,"unclassified_entries":0}
    seen=set()
    budget=400
    def visit(entries,depth=0):
        nonlocal budget
        for name,node in entries.items():
            budget-=1
            if budget<0:return False
            if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,59}",name) or SECRET.search(name):
                counts["unclassified_entries"]+=1
                continue
            fields=literal_fields(node)
            if fields is None:
                counts["unclassified_entries"]+=1
                continue
            if "input" in fields:
                children=literal_fields(fields["input"])
                if depth or children is None or "default" in fields or "selector" in fields:
                    counts["unclassified_entries"]+=1
                    continue
                counts["sections"]+=1
                if not visit(children,depth+1):return False
            else:
                if name in seen:
                    counts["unclassified_entries"]+=1
                    continue
                seen.add(name)
                counts["inputs"]+=1
                counts["with_default"]+=int("default" in fields)
                counts["with_selector"]+=int("selector" in fields)
        return True
    if not visit(inputs):return unknown
    return {**base,"mode":"metadata","counts":counts}

def package_value_coverage(packages):
    counts={"inline_mapping":0,"literal_include":0,"unclassified_entries":0}
    for _,value in packages.value:
        if isinstance(value,yaml.MappingNode) and value.tag=="tag:yaml.org,2002:map":
            counts["inline_mapping"]+=1
        elif isinstance(value,yaml.ScalarNode) and value.tag=="!include" and reference_path(value.value,value.tag):
            counts["literal_include"]+=1
        else:counts["unclassified_entries"]+=1
    return {**counts,"effective_verified":False}

def package_layout(node,scope,source):
    # Literal homeassistant.packages declaration only. Do not evaluate
    # includes, merge package config or infer that a file is loaded.
    def member(n,key):
        if not isinstance(n,yaml.MappingNode) or n.tag!="tag:yaml.org,2002:map":return None
        values=[v for k,v in n.value if isinstance(k,yaml.ScalarNode) and k.tag=="tag:yaml.org,2002:str" and k.value==key]
        return values[0] if len(values)==1 else None
    packages=member(member(node,"homeassistant"),"packages")
    if packages is None:return None
    base={"scope":"literal_package_declaration","effective_verified":False}
    if isinstance(packages,yaml.MappingNode) and packages.tag=="tag:yaml.org,2002:map":
        names=[k.value for k,v in packages.value if isinstance(k,yaml.ScalarNode) and k.tag=="tag:yaml.org,2002:str" and re.fullmatch(r"[a-z0-9_]{1,100}",k.value) and not SECRET.search(k.value)]
        if len(names)==len(packages.value)<=1000 and len(set(names))==len(names):
            return {**base,"mode":"mapping","package_count":len(names),"kind":None,"target":None,"coverage":package_value_coverage(packages)}
    if isinstance(packages,yaml.ScalarNode) and packages.tag in ("!include","!include_dir_named","!include_dir_merge_named"):
        target=(PurePosixPath(source).parent/packages.value).as_posix() if reference_path(packages.value,packages.tag) else None
        visible=target is not None and reference_path(target,packages.tag) and (scope==("*",) or packages.tag=="!include" and target in scope)
        return {**base,"mode":"include","package_count":None,"kind":packages.tag,"target":target if visible else None}
    return {**base,"mode":"unverified","package_count":None,"kind":None,"target":None}

def yaml_read(settings,args,root=ROOT):
    if set(args)!={"path"} or not valid_path(args["path"]):
        raise BridgeError("YAML_PATH_NOT_ALLOWED")
    name=args["path"];scope=settings.get("yaml_files",())
    if scope!=("*",) and name not in scope:raise BridgeError("YAML_PATH_NOT_ALLOWED")
    try:
        data=open_yaml(root,name)
        node=yaml.compose(data.decode("utf-8"),Loader=yaml.SafeLoader)
        projection=project_yaml(node,scope,name)
        result={"path":name,"sha256":hashlib.sha256(data).hexdigest(),"projection":projection,"filtered":True,"raw_content":False,"references":yaml_references(node,scope,name)}
        layout=package_layout(node,scope,name)
        if layout is not None:result["package_layout"]=layout
        blueprint=blueprint_layout(node,name)
        if blueprint is not None:result["blueprint_layout"]=blueprint
        if settings.get("writes_enabled") and name in settings.get("yaml_write_files",()):
            from yaml_editor import structural_candidates
            result["structural_entries"]=structural_candidates(data,node)
        return result
    except (OSError,UnicodeError,yaml.YAMLError,RecursionError) as e:
        raise BridgeError("YAML_READ_FAILED") from None
