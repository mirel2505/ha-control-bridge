"""Exact opt-in YAML editing for bounded non-secret files. Never follows links.
The default writer is unprivileged. An explicitly enabled local filesystem broker
may preserve foreign ownership for authorized files. Permission failures fail closed.
"""
import hashlib
import json
import math
import os
import re
import secrets
import stat
from pathlib import Path, PurePosixPath
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError, URLError
import yaml
from bridge import BridgeError, BASE, NoRedirect
from extended_read import valid_path, open_yaml, safe_text, REDACTED, SECRET, MAX_YAML
from visual_data import visual_collection, visual_block, compatible_visual_blocks, visual_yaml_path, visual_yaml_string, custom_kind, visual_leaf_value

MAX_EDIT=12000
# Point edits keep the large opaque document local; full replacements stay small.
MAX_PATCH_FILE=MAX_YAML
MAX_PATCH_TOKENS=20000
MAX_TREE_VISITS=20000
ROOT=Path("/homeassistant")
BACKUPS=Path("/data/ha-control-yaml-backups")
FILESYSTEM_BROKER=None
DANGEROUS=re.compile(r"^(?:shell_command|command_line|python_script|pyscript|rest_command|rest|notify|webhook|service_data|command|command_template|value_template|template|resource|resource_template|url|uri|headers|payload|code|pin|key|auth|ssid|username|password|mqtt|http|sql|secrets)$",re.I)
KEY=re.compile(r"[a-zA-Z0-9_.-]{1,120}\Z")
HASH=re.compile(r"[a-f0-9]{64}\Z")
BACKUP_ID=re.compile(r"[a-f0-9]{32}\Z")

def digest(data):return hashlib.sha256(data).hexdigest()

def validate_document(data):
    if not isinstance(data,bytes) or not 0<len(data)<=MAX_EDIT:
        raise BridgeError("YAML_EDIT_SIZE")
    try:
        raw=data.decode("utf-8")
        # No raw comments, includes, custom tags, templates, anchors or aliases:
        # they may disclose secrets or introduce indirect execution.
        if any(c in raw for c in ("\x00","#","{{","{%")):raise BridgeError("YAML_EDIT_UNSAFE")
        node=yaml.compose(raw,Loader=yaml.SafeLoader)
        seen=set(); budget=[1800]
        def walk(n,depth=0):
            if n is None:return
            budget[0]-=1
            if depth>16 or budget[0]<0 or id(n) in seen:raise BridgeError("YAML_EDIT_UNSAFE")
            seen.add(id(n))
            if isinstance(n,yaml.MappingNode):
                if n.tag!="tag:yaml.org,2002:map":raise BridgeError("YAML_EDIT_UNSAFE")
                keys=set()
                for k,v in n.value:
                    if not isinstance(k,yaml.ScalarNode) or k.tag!="tag:yaml.org,2002:str" or not KEY.fullmatch(k.value) or SECRET.search(k.value) or DANGEROUS.fullmatch(k.value) or k.value in keys or k.value in {"__proto__","constructor","prototype"}:
                        raise BridgeError("YAML_EDIT_UNSAFE")
                    keys.add(k.value);walk(k,depth+1);walk(v,depth+1)
            elif isinstance(n,yaml.SequenceNode):
                if n.tag!="tag:yaml.org,2002:seq":raise BridgeError("YAML_EDIT_UNSAFE")
                for v in n.value:walk(v,depth+1)
            elif isinstance(n,yaml.ScalarNode):
                if n.tag=="tag:yaml.org,2002:str":
                    if n.value and safe_text(n.value)==REDACTED:raise BridgeError("YAML_EDIT_UNSAFE")
                    if n.value.startswith(("shell_command.","rest_command.","python_script.","pyscript.","notify.")):raise BridgeError("YAML_EDIT_UNSAFE")
                elif n.tag in {"tag:yaml.org,2002:int","tag:yaml.org,2002:float"}:
                    try:
                        if not math.isfinite(float(n.value.replace("_",""))):raise ValueError()
                    except ValueError:raise BridgeError("YAML_EDIT_UNSAFE") from None
                elif n.tag not in {"tag:yaml.org,2002:bool","tag:yaml.org,2002:null"}:
                    raise BridgeError("YAML_EDIT_UNSAFE")
            else:raise BridgeError("YAML_EDIT_UNSAFE")
        if not isinstance(node,(yaml.MappingNode,yaml.SequenceNode)):raise BridgeError("YAML_EDIT_UNSAFE")
        walk(node)
        return raw
    except (UnicodeError,yaml.YAMLError,RecursionError):raise BridgeError("YAML_EDIT_UNSAFE") from None

# Opaque-file scalar patching never emits the original document. Only
# plain decimal, true/false and narrowly typed quoted strings are writable,
# with exact inverse bytes and no arbitrary string disclosure.
PATCH_KEY=re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,119}\Z")
PATCH_SCALAR=re.compile(r"-?(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,6})?\Z")
def patch_key(k):
    return isinstance(k,str) and PATCH_KEY.fullmatch(k) and not SECRET.search(k) and not DANGEROUS.fullmatch(k) and k not in {"__proto__","constructor","prototype","<<"}
LIST_ENTITY=re.compile(r"(?:sensor|binary_sensor|input_boolean|switch|light|climate|fan|cover|number|input_number|select|input_select)\.[a-z0-9_]{1,60}\Z")
def blueprint_input_path(path):
    return len(path)>=3 and path[-3:-1] in (["use_blueprint","input"],("use_blueprint","input")) and patch_key(path[-1])

def blueprint_default_path(path):
    return list(path[:2])==["blueprint","input"] and (len(path)==4 and patch_key(path[2]) and path[3]=="default" or len(path)==6 and patch_key(path[2]) and path[3]=="input" and patch_key(path[4]) and path[5]=="default")

def entity_value_path(path):
    return blueprint_input_path(path) or blueprint_default_path(path)

WEEKDAYS=frozenset(("mon","tue","wed","thu","fri","sat","sun"))

def list_member(v,weekday=False):
    return v in WEEKDAYS if weekday else bool(LIST_ENTITY.fullmatch(v) and not SECRET.search(v))

def list_tokens(tokens,weekday=False):
    if not 1<=len(tokens)<=8:return None
    ids=[]
    styles=[]
    for token in tokens:
        style=token[0] if token and token[0] in ("'",'"') else None
        if style is not None:
            if weekday or len(token)<3 or token[-1]!=style:return None
            token=token[1:-1]
        if not list_member(token,weekday):return None
        ids.append(token)
        styles.append(style)
    if len(set(ids))!=len(ids) or len(set(styles))!=1:return None
    return ids,styles[0]

def block_entity_list(v,weekday=False):
    if not isinstance(v,str) or not v.startswith("- ") or not 3<=len(v)<=512:return None
    lines=v.split("\n")
    if len(lines)>8:return None
    tokens=[]
    indent=None
    for i,line in enumerate(lines):
        match=re.fullmatch(r"([ ]{0,40})- (['\"]?[a-z0-9_.]+['\"]?)",line)
        if not match or i==0 and match[1]:return None
        if i>0:
            if indent is not None and indent!=len(match[1]):return None
            indent=len(match[1])
        tokens.append(match[2])
    parsed=list_tokens(tokens,weekday)
    return (parsed[0],indent,parsed[1]) if parsed is not None else None

def list_details(v,path):
    weekday=bool(path and path[-1]=="weekday")
    if not path or (path[-1] not in ("entity_id","entities","weekday") and not entity_value_path(path)) or not isinstance(v,str) or not 3<=len(v)<=512:return None
    if v.startswith("- "):return block_entity_list(v,weekday)
    if not v.startswith("[") or not v.endswith("]"):return None
    parsed=list_tokens([x.strip(" ") for x in v[1:-1].split(",")],weekday)
    return (parsed[0],None,parsed[1]) if parsed is not None else None

def entity_list_lexeme(v,path):
    details=list_details(v,path)
    return details[0] if details is not None else None

PACKAGE_NAME=re.compile(r"[a-z][a-z0-9_]{0,39}\Z")
PACKAGE_LABEL=re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,59}\Z")
def package_map_lexeme(v,path):
    # A self-contained, literal inline package map. Compact JSON is also
    # valid YAML flow syntax; its canonical lexical form rejects duplicates.
    # No includes, templates, execution or new filesystem permissions.
    if list(path)!=["homeassistant","packages"] or not isinstance(v,str) or not 2<=len(v)<=512 or not v.startswith("{") or not v.endswith("}"):return None
    try:obj=json.loads(v)
    except (ValueError,TypeError,RecursionError):return None
    if not isinstance(obj,dict) or len(obj)>4:return None
    try:
        if json.dumps(obj,ensure_ascii=False,separators=(",",":"),allow_nan=False)!=v:return None
    except (ValueError,TypeError,RecursionError):return None
    seen=set()
    def slug(s):return isinstance(s,str) and PACKAGE_NAME.fullmatch(s) and not SECRET.search(s) and s not in ("constructor","prototype")
    for package,domains in obj.items():
        if not slug(package) or not isinstance(domains,dict) or not 1<=len(domains)<=2 or set(domains)-{"input_boolean","input_number"}:return None
        for domain,helpers in domains.items():
            if not isinstance(helpers,dict) or not 1<=len(helpers)<=4:return None
            for key,fields in helpers.items():
                if not slug(key) or (domain,key) in seen or not isinstance(fields,dict):return None
                seen.add((domain,key))
                common={"name","icon"}
                extra={"min","max","step","mode"} if domain=="input_number" else set()
                if set(fields)-(common|extra) or not isinstance(fields.get("name"),str) or not PACKAGE_LABEL.fullmatch(fields["name"]) or SECRET.search(fields["name"]):return None
                if "icon" in fields and (not isinstance(fields["icon"],str) or not re.fullmatch(r"mdi:[a-z0-9-]{1,60}",fields["icon"])):return None
                if domain=="input_number":
                    if not all(type(fields.get(k)) is int for k in ("min","max","step")):return None
                    low,high,step=fields["min"],fields["max"],fields["step"]
                    if not -100000<=low<high<=100000 or not 1<=step<=high-low or "mode" in fields and fields["mode"] not in ("box","slider"):return None
    return obj

def patch_tag(v,path=()):
    visual=visual_collection(v,path)
    if visual is not None:return "tag:yaml.org,2002:map" if isinstance(visual,dict) else "tag:yaml.org,2002:seq"
    if visual_block(v,path) is not None:return "tag:yaml.org,2002:map"
    if package_map_lexeme(v,path) is not None:return "tag:yaml.org,2002:map"
    if entity_list_lexeme(v,path) is not None:return "tag:yaml.org,2002:seq"
    # Match the raw lexeme, including quote style, to preserve exact inverse.
    # Only time and automation/script mode keys are allowed for string patches.
    if isinstance(v,str) and len(v)>=2 and v[0] in ("'",'"') and v[-1]==v[0]:
        inner=v[1:-1]
        field=path[-1] if path else None
        if entity_value_path(path) and LIST_ENTITY.fullmatch(inner) and not SECRET.search(inner):return "tag:yaml.org,2002:str"
        if list(path)==["blueprint","name"] and PACKAGE_LABEL.fullmatch(inner) and not SECRET.search(inner):return "tag:yaml.org,2002:str"
        if field in ("at","before","after") and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9])?",inner):
            return "tag:yaml.org,2002:str"
        if field=="mode" and inner in ("single","restart","queued","parallel"):
            return "tag:yaml.org,2002:str"
        if visual_yaml_string(v,list(path)) is not None:return "tag:yaml.org,2002:str"
        return None
    if not isinstance(v,str):return None
    if v in ("true","false"):return "tag:yaml.org,2002:bool"
    if PATCH_SCALAR.fullmatch(v):return "tag:yaml.org,2002:float" if "." in v else "tag:yaml.org,2002:int"
    return None

def entry_scope(path):
    if visual_yaml_path(path) is not None:return "visual"
    if len(path)>=2 and path[-1] in ("before","after","weekday"):return "time"
    return None

def entry_lexeme(value,path,scope):
    # Empty is an explicit absence marker, not a YAML null or empty string.
    if value=="":return True
    if not isinstance(value,str) or not 1<=len(value)<=512 or any(x in value for x in ("\r","\n","\x00")):return False
    if scope=="time":
        if path[-1] in ("before","after"):
            return len(value)>=2 and value[0] in ("'",'"') and value[-1]==value[0] and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9])?",value[1:-1]) is not None
        if value.startswith("[") and list_details(value,path) is not None:return True
    try:
        item=json.loads(value)
        if json.dumps(item,ensure_ascii=True,separators=(",",":"),allow_nan=False)!=value:return False
    except (ValueError,TypeError,RecursionError):return False
    if scope=="visual":return visual_leaf_value(item)
    return path[-1]=="weekday" and isinstance(item,list) and 1<=len(item)<=7 and all(isinstance(d,str) and d in WEEKDAYS for d in item) and len(set(item))==len(item)

def valid_scalar_patch(p,receipt=False):
    fields={"node_path","value","prior"} if receipt else {"node_path","value"}
    if not isinstance(p,dict) or set(p) not in (fields,fields|{"entry_index"}):return False
    path=p["node_path"]
    if not isinstance(path,list) or not 1<=len(path)<=12 or not all(patch_key(k) or type(k) is int and 0<=k<=999 for k in path):return False
    if "entry_index" in p:
        scope=entry_scope(path)
        if scope is None or type(p["entry_index"]) is not int or not 0<=p["entry_index"]<=99 or not entry_lexeme(p["value"],path,scope):return False
        return not receipt or entry_lexeme(p["prior"],path,scope) and ((p["prior"]=="")!=(p["value"]==""))
    tag=patch_tag(p["value"],path)
    if tag is None:return False
    if not receipt:return True
    if patch_tag(p["prior"],path)!=tag or p["prior"]==p["value"] or tag=="tag:yaml.org,2002:str" and p["prior"][0]!=p["value"][0]:return False
    visual_before,visual_after=visual_collection(p["prior"],path),visual_collection(p["value"],path)
    if (visual_before is None)!=(visual_after is None):return False
    block_before,block_after=visual_block(p["prior"],path),visual_block(p["value"],path)
    if (block_before is not None or block_after is not None) and not compatible_visual_blocks(block_before,block_after):return False
    if (visual_yaml_string(p["prior"],path) is None)!=(visual_yaml_string(p["value"],path) is None):return False
    if tag=="tag:yaml.org,2002:seq":
        before_list,after_list=list_details(p["prior"],path),list_details(p["value"],path)
        if (before_list is None)!=(after_list is None) or before_list is not None and before_list[2]!=after_list[2]:return False
        before_block,after_block=p["prior"].startswith("- "),p["value"].startswith("- ")
        if before_block!=after_block:return False
        if before_block:
            before,after=block_entity_list(p["prior"],path[-1]=="weekday"),block_entity_list(p["value"],path[-1]=="weekday")
            if before is None or after is None or before[1] is not None and after[1] is not None and before[1]!=after[1]:return False
    if entity_value_path(path) and tag=="tag:yaml.org,2002:str":
        prior,value=p["prior"][1:-1],p["value"][1:-1]
        if LIST_ENTITY.fullmatch(prior) or LIST_ENTITY.fullmatch(value):
            if not LIST_ENTITY.fullmatch(prior) or not LIST_ENTITY.fullmatch(value) or prior.split(".")[0]!=value.split(".")[0]:return False
    return True

def valid_patch(p,receipt=False):
    if not isinstance(p,dict):return False
    if "edits" not in p:return valid_scalar_patch(p,receipt)
    edits=p["edits"]
    if set(p)!={"edits"} or not isinstance(edits,list) or not 2<=len(edits)<=6 or not all(valid_scalar_patch(e,receipt) and "entry_index" not in e for e in edits):return False
    paths=[tuple(e["node_path"]) for e in edits]
    return all(a[:len(b)]!=b for i,a in enumerate(paths) for j,b in enumerate(paths) if i!=j)

def patch_request(p,reverse=False):
    if not valid_patch(p,True):raise BridgeError("BACKUP_INVALID")
    def one(e):return {"node_path":e["node_path"],"value":e["prior" if reverse else "value"],**({"entry_index":e["entry_index"]} if "entry_index" in e else {})}
    return {"edits":[one(e) for e in p["edits"]]} if "edits" in p else one(p)

def inverse_receipt(p):
    if not valid_patch(p,True):raise BridgeError("BACKUP_INVALID")
    def one(e):return {"node_path":e["node_path"],"prior":e["value"],"value":e["prior"],**({"entry_index":e["entry_index"]} if "entry_index" in e else {})}
    return {"edits":[one(e) for e in p["edits"]]} if "edits" in p else one(p)

def validate_blueprint_instance(node):
    # Only existing literal input mappings. Do not edit the blueprint path,
    # load external code or resolve hidden/default inputs.
    if not isinstance(node,yaml.MappingNode) or node.tag!="tag:yaml.org,2002:map":raise BridgeError("YAML_EDIT_UNSAFE")
    fields={}
    for k,v in node.value:
        if not isinstance(k,yaml.ScalarNode) or k.tag!="tag:yaml.org,2002:str" or k.value in fields:raise BridgeError("YAML_EDIT_UNSAFE")
        fields[k.value]=v
    path=fields.get("path")
    inputs=fields.get("input")
    if set(fields)!={"path","input"} or not isinstance(path,yaml.ScalarNode) or path.tag!="tag:yaml.org,2002:str" or not valid_path(path.value) or not isinstance(inputs,yaml.MappingNode) or inputs.tag!="tag:yaml.org,2002:map":raise BridgeError("YAML_EDIT_UNSAFE")

def visual_block_matches(node,block):
    if block is None or not isinstance(node,yaml.MappingNode) or node.tag!="tag:yaml.org,2002:map" or node.flow_style is not False:return False
    values,indent=block
    if indent!=node.start_mark.column or len(node.value)!=len(values):return False
    for (key,child),(name,value) in zip(node.value,values.items()):
        if not isinstance(key,yaml.ScalarNode) or key.tag!="tag:yaml.org,2002:str" or key.style is not None or key.value!=name or key.start_mark.column!=indent:return False
        if not isinstance(child,yaml.ScalarNode):return False
        tag,style,lexeme=("bool",None,str(value).lower()) if type(value) is bool else ("int",None,str(value)) if type(value) is int else ("str",'"',value)
        if child.tag!="tag:yaml.org,2002:"+tag or child.style!=style or child.value!=lexeme:return False
    return True

def validate_visual_card(node):
    if not isinstance(node,yaml.MappingNode) or node.tag!="tag:yaml.org,2002:map":raise BridgeError("YAML_EDIT_UNSAFE")
    matches=[v for k,v in node.value if isinstance(k,yaml.ScalarNode) and k.tag=="tag:yaml.org,2002:str" and k.value=="type"]
    if len(matches)!=1 or not isinstance(matches[0],yaml.ScalarNode) or matches[0].tag!="tag:yaml.org,2002:str" or not custom_kind(matches[0].value):raise BridgeError("YAML_EDIT_UNSAFE")

def validate_blueprint_section(node):
    if not isinstance(node,yaml.MappingNode) or node.tag!="tag:yaml.org,2002:map":raise BridgeError("YAML_EDIT_UNSAFE")
    keys=[k.value for k,v in node.value if isinstance(k,yaml.ScalarNode) and k.tag=="tag:yaml.org,2002:str"]
    if len(keys)!=len(node.value) or len(set(keys))!=len(keys) or "default" in keys or "selector" in keys:raise BridgeError("YAML_EDIT_UNSAFE")
    inputs=next((v for k,v in node.value if k.value=="input"),None)
    if not isinstance(inputs,yaml.MappingNode) or inputs.tag!="tag:yaml.org,2002:map":raise BridgeError("YAML_EDIT_UNSAFE")

def validate_weekday_parent(node):
    if not isinstance(node,yaml.MappingNode) or node.tag!="tag:yaml.org,2002:map":raise BridgeError("YAML_EDIT_UNSAFE")
    keys=[k.value for k,v in node.value if isinstance(k,yaml.ScalarNode) and k.tag=="tag:yaml.org,2002:str"]
    if len(keys)!=len(node.value) or len(set(keys))!=len(keys):raise BridgeError("YAML_EDIT_UNSAFE")
    values={k.value:v for k,v in node.value}
    condition=values.get("condition")
    if not isinstance(condition,yaml.ScalarNode) or condition.tag!="tag:yaml.org,2002:str" or condition.value!="time":raise BridgeError("YAML_EDIT_UNSAFE")

def tree_counts(node):
    """Bound expanded alias traversal and reject cycles; never resolve tags."""
    counts={};remaining=MAX_TREE_VISITS
    def visit(n,active,depth):
        nonlocal remaining
        remaining-=1
        if n is None or remaining<0 or depth>64 or id(n) in active:raise BridgeError("YAML_EDIT_UNSAFE")
        ident=id(n);counts[ident]=counts.get(ident,0)+1
        active=active|{ident}
        if isinstance(n,yaml.MappingNode):
            for k,v in n.value:visit(k,active,depth+1);visit(v,active,depth+1)
        elif isinstance(n,yaml.SequenceNode):
            for v in n.value:visit(v,active,depth+1)
        elif not isinstance(n,yaml.ScalarNode):raise BridgeError("YAML_EDIT_UNSAFE")
    visit(node,frozenset(),0)
    return counts

def masked_tree_signature(node,path,strict_keys=False):
    """Compare every non-target node, including opaque tags and scalar styles."""
    def signature(n,remaining=None):
        if remaining==[]:return ("target",)
        if isinstance(n,yaml.ScalarNode):return (n.tag,n.style,n.value)
        if isinstance(n,yaml.SequenceNode):
            return (n.tag,n.flow_style,tuple(signature(v,remaining[1:] if remaining and type(remaining[0]) is int and remaining[0]==i else None) for i,v in enumerate(n.value)))
        if isinstance(n,yaml.MappingNode):
            if strict_keys:
                keys=[k.value for k,v in n.value if isinstance(k,yaml.ScalarNode) and k.tag=="tag:yaml.org,2002:str" and k.value!="<<"]
                if len(keys)!=len(n.value) or len(set(keys))!=len(keys):raise BridgeError("YAML_EDIT_UNSAFE")
            return (n.tag,n.flow_style,tuple((signature(k),signature(v,remaining[1:] if remaining and isinstance(k,yaml.ScalarNode) and k.tag=="tag:yaml.org,2002:str" and k.value==remaining[0] else None)) for k,v in n.value))
        raise BridgeError("YAML_EDIT_UNSAFE")
    return signature(node,path)

def entry_parent(tree,path,counts,scope):
    node=tree
    visual_context=visual_yaml_path(path) if scope=="visual" else None
    for pos,key in enumerate(path[:-1]):
        if counts.get(id(node))!=1:raise BridgeError("YAML_EDIT_UNSAFE")
        if visual_context is not None and pos==len(visual_context[0]):validate_visual_card(node)
        if isinstance(key,str) and isinstance(node,yaml.MappingNode) and node.tag=="tag:yaml.org,2002:map":
            matches=[v for k,v in node.value if isinstance(k,yaml.ScalarNode) and k.tag=="tag:yaml.org,2002:str" and k.value==key]
            if len(matches)!=1:raise BridgeError("YAML_EDIT_UNSAFE")
            node=matches[0]
        elif type(key) is int and isinstance(node,yaml.SequenceNode) and node.tag=="tag:yaml.org,2002:seq" and key<len(node.value):node=node.value[key]
        else:raise BridgeError("YAML_EDIT_UNSAFE")
    if counts.get(id(node))!=1 or not isinstance(node,yaml.MappingNode) or node.tag!="tag:yaml.org,2002:map" or node.flow_style is not False or not 1<=len(node.value)<=100:raise BridgeError("YAML_EDIT_UNSAFE")
    names=[k.value for k,v in node.value if isinstance(k,yaml.ScalarNode) and k.tag=="tag:yaml.org,2002:str" and k.style is None and k.value!="<<" and k.start_mark.column==node.start_mark.column]
    if len(names)!=len(node.value) or len(set(names))!=len(names) or not 0<=node.start_mark.column<=80:raise BridgeError("YAML_EDIT_UNSAFE")
    if scope=="time":
        validate_weekday_parent(node)
        fields=dict(zip(names,(v for k,v in node.value)))
        if set(fields)-{"condition","alias","enabled","before","after","weekday"} or not set(fields)&{"before","after","weekday"}:raise BridgeError("YAML_EDIT_UNSAFE")
        for field in ("before","after"):
            if field in fields:
                v=fields[field]
                if not isinstance(v,yaml.ScalarNode) or v.tag!="tag:yaml.org,2002:str" or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9])?",v.value):raise BridgeError("YAML_EDIT_UNSAFE")
        if "weekday" in fields:
            v=fields["weekday"]
            items=v.value if isinstance(v,yaml.SequenceNode) and v.tag=="tag:yaml.org,2002:seq" else [v]
            if not 1<=len(items)<=7 or any(not isinstance(x,yaml.ScalarNode) or x.tag!="tag:yaml.org,2002:str" or x.value not in WEEKDAYS for x in items) or len({x.value for x in items})!=len(items):raise BridgeError("YAML_EDIT_UNSAFE")
    return node,names

def entry_line_start(raw,key):
    start=key.start_mark.index-key.start_mark.column
    if start<0 or raw[start:key.start_mark.index]!=" "*key.start_mark.column or start and raw[start-1]!="\n":raise BridgeError("YAML_EDIT_UNSAFE")
    # Do not detach a comment from its following entry.
    previous=raw[raw.rfind("\n",0,max(0,start-1))+1:max(0,start-1)]
    if previous.lstrip().startswith("#"):raise BridgeError("YAML_EDIT_UNSAFE")
    return start

def entry_line_end(raw,key,value):
    end=value.end_mark.index
    if key.start_mark.line!=value.start_mark.line or value.start_mark.line!=value.end_mark.line or raw[end:end+1]!="\n":raise BridgeError("YAML_EDIT_UNSAFE")
    return end+1

def structural_entry_patch(data,p):
    path=p["node_path"];scope=entry_scope(path);index=p["entry_index"];name=path[-1]
    if not isinstance(data,bytes) or not 0<len(data)<=MAX_PATCH_FILE:raise BridgeError("YAML_EDIT_SIZE")
    try:
        raw=data.decode("utf-8")
        # Structural writes deliberately accept LF lines only. Scalar edits
        # and whole-document operations retain their existing behavior.
        if "\x00" in raw or "\r" in raw:raise BridgeError("YAML_EDIT_UNSAFE")
        for i,t in enumerate(yaml.scan(raw,Loader=yaml.SafeLoader)):
            if i>=MAX_PATCH_TOKENS:raise BridgeError("YAML_EDIT_UNSAFE")
        original=yaml.compose(raw,Loader=yaml.SafeLoader);counts=tree_counts(original)
        parent,names=entry_parent(original,path,counts,scope)
        indent=" "*parent.start_mark.column
        adding=p["value"]!=""
        if adding:
            if name in names or not 0<=index<=len(names) or len(names)>=100:raise BridgeError("STATE_CHANGED")
            if index<len(names):start=entry_line_start(raw,parent.value[index][0])
            else:start=entry_line_end(raw,*parent.value[-1])
            prior=""
            new_text=raw[:start]+indent+name+": "+p["value"]+"\n"+raw[start:]
        else:
            if index>=len(names) or names[index]!=name:raise BridgeError("STATE_CHANGED")
            if len(names)<=1:raise BridgeError("YAML_EDIT_UNSAFE")
            key,value=parent.value[index]
            if counts.get(id(key))!=1 or counts.get(id(value))!=1:raise BridgeError("YAML_EDIT_UNSAFE")
            start=entry_line_start(raw,key);end=entry_line_end(raw,key,value)
            prior=raw[value.start_mark.index:value.end_mark.index]
            if not prior or not entry_lexeme(prior,path,scope) or raw[start:end]!=indent+name+": "+prior+"\n":raise BridgeError("YAML_EDIT_UNSAFE")
            new_text=raw[:start]+raw[end:]
        desired=new_text.encode("utf-8")
        if len(desired)>MAX_PATCH_FILE:raise BridgeError("YAML_EDIT_SIZE")
        updated=yaml.compose(new_text,Loader=yaml.SafeLoader);new_counts=tree_counts(updated)
        new_parent,new_names=entry_parent(updated,path,new_counts,scope)
        if adding:
            if new_names!=names[:index]+[name]+names[index:]:raise BridgeError("YAML_EDIT_UNSAFE")
            k,v=new_parent.value[index]
            if new_counts.get(id(k))!=1 or new_counts.get(id(v))!=1 or masked_tree_signature(v,None)!=masked_tree_signature(yaml.compose(p["value"],Loader=yaml.SafeLoader),None):raise BridgeError("YAML_EDIT_UNSAFE")
            new_parent.value.pop(index)
        else:
            if new_names!=names[:index]+names[index+1:]:raise BridgeError("YAML_EDIT_UNSAFE")
            parent.value.pop(index)
        # Compare *every* remaining key, value, style and ordering. The
        # AST mutation above only removes the target from this proof copy.
        if masked_tree_signature(original,None)!=masked_tree_signature(updated,None):raise BridgeError("YAML_EDIT_UNSAFE")
        return desired,{"node_path":path,"entry_index":index,"prior":prior,"value":p["value"]}
    except (UnicodeError,yaml.YAMLError,RecursionError):raise BridgeError("YAML_EDIT_UNSAFE") from None

def structural_candidates(data,tree):
    """Bounded, local-only reversible entry hints. Never return prior values,
    sample values or opaque sibling names. Discovery is not authorization."""
    from extended_read import OPAQUE
    items=[];remaining=8;visited=0;limited=False
    def safe_key(k):
        return patch_key(k) and not OPAQUE.search(k)
    def walk(node,path):
        nonlocal remaining,visited,limited
        visited+=1
        if visited>2500 or len(path)>=12 or remaining<=0:
            limited=True;return
        if counts.get(id(node))!=1:return
        if isinstance(node,yaml.MappingNode):
            names=[k.value for k,v in node.value if isinstance(k,yaml.ScalarNode) and k.tag=="tag:yaml.org,2002:str"]
            time_fields=("before","after","weekday") if any(k.value=="condition" and isinstance(v,yaml.ScalarNode) and v.value=="time" for k,v in node.value if isinstance(k,yaml.ScalarNode)) else ()
            # Existing visual leaf keys first, then a small set of common missing keys.
            fields=list(dict.fromkeys([k for k in names if safe_key(k) and (visual_yaml_path(path+[k]) is not None or k in time_fields)]+list(time_fields)+[k for k in ("visible","enabled","width","height") if visual_yaml_path(path+[k]) is not None]))
            for name in fields:
                target=path+[name];scope=entry_scope(target)
                if scope is None:continue
                try:parent,keys=entry_parent(tree,target,counts,scope)
                except BridgeError:continue
                present=name in keys
                index=keys.index(name) if present else min(1,len(keys))
                sample="" if present else ('"12:00"' if name in ("before","after") else '["mon"]' if name=="weekday" else "true" if name in ("enabled","visible") else "1")
                edit={"node_path":target,"entry_index":index,"value":sample}
                if not valid_patch(edit):continue
                if remaining<=0:limited=True;break
                remaining-=1
                try:
                    desired,receipt=compound_patch(data,edit)
                    restored,_=compound_patch(desired,patch_request(receipt,True))
                    if restored!=data:continue
                except BridgeError:continue
                items.append({"node_path":target,"entry_index":index,"operation":"remove" if present else "insert"})
            for k,v in node.value:
                if remaining<=0:limited=True;break
                if isinstance(k,yaml.ScalarNode) and k.tag=="tag:yaml.org,2002:str" and safe_key(k.value):walk(v,path+[k.value])
        elif isinstance(node,yaml.SequenceNode):
            for i,v in enumerate(node.value[:1000]):
                if remaining<=0:limited=True;break
                walk(v,path+[i])
            if len(node.value)>1000:limited=True
    try:
        counts=tree_counts(tree)
        if b"\r" in data or b"\x00" in data:return {"items":[],"scan_limited":False,"native_verified":False}
        walk(tree,[])
    except (BridgeError,RecursionError):limited=True
    return {"items":items,"scan_limited":limited,"native_verified":False}


def scalar_patch(data,p):
    if not valid_scalar_patch(p):raise BridgeError("INVALID_ARGUMENTS")
    if "entry_index" in p:return structural_entry_patch(data,p)
    if not isinstance(data,bytes) or not 0<len(data)<=MAX_PATCH_FILE:raise BridgeError("YAML_EDIT_SIZE")
    try:
        raw=data.decode("utf-8")
        if "\x00" in raw:raise BridgeError("YAML_EDIT_UNSAFE")
        for i,t in enumerate(yaml.scan(raw,Loader=yaml.SafeLoader)):
            if i>=MAX_PATCH_TOKENS:raise BridgeError("YAML_EDIT_UNSAFE")
        node=yaml.compose(raw,Loader=yaml.SafeLoader)
        original_tree=node
        counts=tree_counts(node)
        path=p["node_path"]
        visual_string=visual_yaml_string(p["value"],path)
        visual_context=visual_yaml_path(path) if visual_string is not None else None
        for pos,k in enumerate(path):
            if counts.get(id(node))!=1:raise BridgeError("YAML_EDIT_UNSAFE")
            if len(path)==6 and blueprint_default_path(path) and pos==3:validate_blueprint_section(node)
            if pos==len(path)-1 and k=="weekday":validate_weekday_parent(node)
            if visual_context is not None and pos==len(visual_context[0]):validate_visual_card(node)
            if isinstance(k,str):
                if not isinstance(node,yaml.MappingNode) or node.tag!="tag:yaml.org,2002:map":raise BridgeError("YAML_EDIT_UNSAFE")
                matches=[v for key,v in node.value if isinstance(key,yaml.ScalarNode) and key.tag=="tag:yaml.org,2002:str" and key.value==k]
                if len(matches)!=1:raise BridgeError("YAML_EDIT_UNSAFE")
                node=matches[0]
                if blueprint_input_path(path) and pos==len(path)-3 and (patch_tag(p["value"],path)=="tag:yaml.org,2002:seq" or patch_tag(p["value"],path)=="tag:yaml.org,2002:str" and LIST_ENTITY.fullmatch(p["value"][1:-1])):validate_blueprint_instance(node)
            else:
                if not isinstance(node,yaml.SequenceNode) or node.tag!="tag:yaml.org,2002:seq" or k>=len(node.value):raise BridgeError("YAML_EDIT_UNSAFE")
                node=node.value[k]
        if counts.get(id(node))!=1 or not isinstance(node,(yaml.ScalarNode,yaml.SequenceNode,yaml.MappingNode)):raise BridgeError("YAML_EDIT_UNSAFE")
        start,end=node.start_mark.index,node.end_mark.index
        # The end mark of a block collection can include the indentation
        # of its following sibling. Use the last scalar's end instead.
        if isinstance(node,yaml.SequenceNode) and node.flow_style in (False,None) and node.value:
            end=node.value[-1].end_mark.index
        if isinstance(node,yaml.MappingNode) and node.flow_style is False and node.value and visual_block(p["value"],path) is not None:
            end=node.value[-1][1].end_mark.index
        prior=raw[start:end]
        path=p["node_path"]
        if patch_tag(prior,path)!=node.tag or patch_tag(p["value"],path)!=node.tag:raise BridgeError("YAML_EDIT_UNSAFE")
        if visual_context is not None and visual_yaml_string(prior,path) is None:raise BridgeError("YAML_EDIT_UNSAFE")
        visual_before,visual_after=visual_collection(prior,path),visual_collection(p["value"],path)
        if visual_before is not None or visual_after is not None:
            if visual_before is None or visual_after is None or not isinstance(node,(yaml.MappingNode,yaml.SequenceNode)) or node.flow_style is not True:raise BridgeError("YAML_EDIT_UNSAFE")
            # Compact JSON is a literal YAML flow value. Parsing the old
            # lexeme separately proves its actual data matches the contract.
            if yaml.safe_load(prior)!=visual_before or yaml.safe_load(p["value"])!=visual_after:raise BridgeError("YAML_EDIT_UNSAFE")
        elif visual_block(prior,path) is not None or visual_block(p["value"],path) is not None:
            before,after=visual_block(prior,path),visual_block(p["value"],path)
            if not compatible_visual_blocks(before,after) or not visual_block_matches(node,before):raise BridgeError("YAML_EDIT_UNSAFE")
        elif node.tag=="tag:yaml.org,2002:map":
            if not isinstance(node,yaml.MappingNode) or node.flow_style is not True or package_map_lexeme(prior,path) is None:raise BridgeError("YAML_EDIT_UNSAFE")
        elif node.tag=="tag:yaml.org,2002:seq":
            before_list,after_list=list_details(prior,path),list_details(p["value"],path)
            if not isinstance(node,yaml.SequenceNode) or before_list is None or after_list is None or before_list[2]!=after_list[2] or any(not isinstance(x,yaml.ScalarNode) or x.tag!="tag:yaml.org,2002:str" or x.style!=before_list[2] for x in node.value) or [x.value for x in node.value]!=before_list[0]:raise BridgeError("YAML_EDIT_UNSAFE")
            if node.flow_style is True:
                if not prior.startswith("[") or not p["value"].startswith("["):raise BridgeError("YAML_EDIT_UNSAFE")
            elif node.flow_style in (False,None):
                # Match original indentation and literal block style. Never
                # remove comments inside the replaced range or consume sibling keys.
                before=block_entity_list(prior,path[-1]=="weekday");after=block_entity_list(p["value"],path[-1]=="weekday")
                if before is None or after is None or any(x[1] is not None and x[1]!=node.start_mark.column for x in (before,after)):raise BridgeError("YAML_EDIT_UNSAFE")
            else:raise BridgeError("YAML_EDIT_UNSAFE")
        elif not isinstance(node,yaml.ScalarNode):raise BridgeError("YAML_EDIT_UNSAFE")
        elif node.tag=="tag:yaml.org,2002:str":
            if node.style not in ("'",'"') or prior!=node.style+node.value+node.style or p["value"][0]!=node.style:raise BridgeError("YAML_EDIT_UNSAFE")
            if entity_value_path(path) and LIST_ENTITY.fullmatch(node.value):
                if not LIST_ENTITY.fullmatch(p["value"][1:-1]) or node.value.split(".")[0]!=p["value"][1:-1].split(".")[0]:raise BridgeError("YAML_EDIT_UNSAFE")
        elif node.style is not None or prior!=node.value:raise BridgeError("YAML_EDIT_UNSAFE")
        if prior==p["value"]:raise BridgeError("CONFIG_NO_CHANGE")
        new_text=raw[:start]+p["value"]+raw[end:]
        block_after=visual_block(p["value"],path)
        # Reparse and compare the entire non-target graph for every patch,
        # not just the previously supported visual/block cases. Alias paths
        # shared with another consumer cannot be changed through this editor.
        new_tree=yaml.compose(new_text,Loader=yaml.SafeLoader)
        new_counts=tree_counts(new_tree)
        strict_keys=visual_context is not None or block_after is not None
        if masked_tree_signature(original_tree,path,strict_keys)!=masked_tree_signature(new_tree,path,strict_keys):raise BridgeError("YAML_EDIT_UNSAFE")
        check=new_tree
        for key in path:
            if new_counts.get(id(check))!=1:raise BridgeError("YAML_EDIT_UNSAFE")
            if isinstance(key,str) and isinstance(check,yaml.MappingNode):
                matches=[v for k,v in check.value if isinstance(k,yaml.ScalarNode) and k.tag=="tag:yaml.org,2002:str" and k.value==key]
                if len(matches)!=1:raise BridgeError("YAML_EDIT_UNSAFE")
                check=matches[0]
            elif type(key) is int and isinstance(check,yaml.SequenceNode) and key<len(check.value):check=check.value[key]
            else:raise BridgeError("YAML_EDIT_UNSAFE")
        if new_counts.get(id(check))!=1 or check.tag!=node.tag:raise BridgeError("YAML_EDIT_UNSAFE")
        if visual_context is not None:
            if not isinstance(check,yaml.ScalarNode) or check.tag!="tag:yaml.org,2002:str" or check.style!=node.style or check.value!=visual_string:raise BridgeError("YAML_EDIT_UNSAFE")
        elif block_after is not None:
            if not visual_block_matches(check,block_after):raise BridgeError("YAML_EDIT_UNSAFE")
        elif isinstance(node,yaml.SequenceNode) and list_details(p["value"],path) is not None:
            if not isinstance(check,yaml.SequenceNode) or check.flow_style!=node.flow_style or any(not isinstance(x,yaml.ScalarNode) or x.tag!="tag:yaml.org,2002:str" or x.style!=list_details(p["value"],path)[2] for x in check.value) or [x.value for x in check.value]!=entity_list_lexeme(p["value"],path):raise BridgeError("YAML_EDIT_UNSAFE")
        else:
            # For ordinary scalars and literal flow collections compare
            # the actual parsed target with the standalone requested value.
            requested=yaml.compose(p["value"],Loader=yaml.SafeLoader)
            if masked_tree_signature(check,None)!=masked_tree_signature(requested,None):raise BridgeError("YAML_EDIT_UNSAFE")
        desired=new_text.encode("utf-8")
        if len(desired)>MAX_PATCH_FILE:raise BridgeError("YAML_EDIT_SIZE")
        return desired,{"node_path":p["node_path"],"prior":prior,"value":p["value"]}
    except (UnicodeError,yaml.YAMLError,RecursionError):raise BridgeError("YAML_EDIT_UNSAFE") from None

def compound_patch(data,p):
    if not valid_patch(p):raise BridgeError("INVALID_ARGUMENTS")
    if "edits" not in p:return scalar_patch(data,p)
    desired=data
    receipts=[]
    for edit in p["edits"]:
        desired,receipt=scalar_patch(desired,edit)
        receipts.append(receipt)
    return desired,{"edits":receipts}

def patch_bytes(root,path,expected,p,result=None):
    data=open_yaml(root,path)
    if digest(data)!=expected:raise BridgeError("STATE_CHANGED")
    desired,receipt=compound_patch(data,p)
    inverse=patch_request(receipt,True)
    restored,_=compound_patch(desired,inverse)
    if restored!=data or result is not None and digest(desired)!=result:raise BridgeError("STATE_CHANGED")
    return desired,receipt

def patch_operation(settings,args,root=ROOT):
    if not isinstance(args,dict) or set(args)!={"path","sha256","patch"} or not valid_path(args["path"]) or not isinstance(args["sha256"],str) or not HASH.fullmatch(args["sha256"]) or not valid_patch(args["patch"]):raise BridgeError("INVALID_ARGUMENTS")
    path=args["path"];expected=args["sha256"]
    if not settings.get("writes_enabled") or path not in settings.get("yaml_write_files",()):raise BridgeError("YAML_WRITE_NOT_ALLOWED")
    try:
        desired,receipt=patch_bytes(root,path,expected,args["patch"])
        result=digest(desired)
        if FILESYSTEM_BROKER is not None and root==ROOT:FILESYSTEM_BROKER.patch_preflight(path,expected,args["patch"],result)
        else:preflight(root,path,expected,validated_patch=True)
    except OSError:raise BridgeError("YAML_WRITE_FAILED") from None
    return {"kind":"yaml","path":path,"prior_hash":expected,"desired_hash":result,"patch":receipt}

def file_scope(value):
    if not isinstance(value,list) or len(value)>30 or any(not valid_path(v) for v in value) or len(set(value))!=len(value):
        raise BridgeError("INVALID_YAML_WRITE_SCOPE")
    return frozenset(value)

def read_exact(settings,path,root=ROOT):
    explicit_read = settings.get("extended_read") and path in settings.get("yaml_raw_read_files",())
    legacy_write_read = settings.get("writes_enabled") and path in settings.get("yaml_write_files",())
    if not valid_path(path) or not (explicit_read or legacy_write_read):
        raise BridgeError("YAML_READ_NOT_ALLOWED")
    try:data=open_yaml(root,path)
    except OSError:raise BridgeError("YAML_READ_FAILED") from None
    raw=validate_document(data)
    return {"path":path,"sha256":digest(data),"content":raw,"raw_content":True,"scope":"explicit_safe_subset"}

def operation(settings,args,root=ROOT):
    if isinstance(args,dict) and "patch" in args:return patch_operation(settings,args,root)
    if not isinstance(args,dict) or set(args)!={"path","sha256","content"} or not isinstance(args["path"],str) or not isinstance(args["sha256"],str) or not HASH.fullmatch(args["sha256"]) or not isinstance(args["content"],str):
        raise BridgeError("INVALID_ARGUMENTS")
    if not settings.get("writes_enabled") or args["path"] not in settings.get("yaml_write_files",()):
        raise BridgeError("YAML_WRITE_NOT_ALLOWED")
    current=read_exact(settings,args["path"],root)
    if current["sha256"]!=args["sha256"]:raise BridgeError("STATE_CHANGED")
    desired=args["content"].encode("utf-8")
    validate_document(desired)
    new=digest(desired)
    if new==current["sha256"]:raise BridgeError("CONFIG_NO_CHANGE")
    try:
        if FILESYSTEM_BROKER is not None and root==ROOT:FILESYSTEM_BROKER.preflight(args["path"],current["sha256"])
        else:preflight(root,args["path"],current["sha256"])
    except OSError:raise BridgeError("YAML_WRITE_FAILED") from None
    return {"kind":"yaml","path":args["path"],"prior":current["content"],"desired":args["content"],"prior_hash":current["sha256"],"desired_hash":new}

def _parent(root,path):
    if not valid_path(path):raise BridgeError("YAML_WRITE_NOT_ALLOWED")
    parts=PurePosixPath(path).parts
    flags=os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY
    fd=os.open(root,flags)
    try:
        for part in parts[:-1]:
            child=os.open(part,flags,dir_fd=fd)
            os.close(fd);fd=child
        return fd,parts[-1]
    except BaseException:
        os.close(fd);raise

def parent_identity(fd):
    meta=os.fstat(fd)
    return (meta.st_dev,meta.st_ino)

def assert_parent(root,path,fd,pinned=None):
    if pinned is not None and parent_identity(fd)!=pinned:raise BridgeError("STATE_CHANGED")
    other,_=_parent(root,path)
    try:
        if parent_identity(other)!=parent_identity(fd):raise BridgeError("STATE_CHANGED")
    finally:os.close(other)

def preflight(root,path,expected,*,preserve_owner=False,pinned_parent=None,validated_patch=False):
    """Check permissions and identity without creating or changing any file."""
    fd,name=_parent(root,path)
    try:
        assert_parent(root,path,fd,pinned_parent)
        src=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        try:
            meta=os.fstat(src)
            if not stat.S_ISREG(meta.st_mode) or meta.st_nlink!=1 or (meta.st_uid!=os.geteuid() and not preserve_owner) or meta.st_size>(MAX_PATCH_FILE if validated_patch else MAX_EDIT) or meta.st_mode&0o7000:
                raise BridgeError("YAML_PERMISSION_OR_FILE_TYPE")
            if os.listxattr(src):raise BridgeError("YAML_METADATA_UNSUPPORTED")
            with os.fdopen(src,"rb",closefd=False) as stream:
                old=stream.read((MAX_PATCH_FILE if validated_patch else MAX_EDIT)+1)
        finally:os.close(src)
        if digest(old)!=expected:raise BridgeError("STATE_CHANGED")
        if preserve_owner and not validated_patch:validate_document(old)
        assert_parent(root,path,fd,pinned_parent)
        if not os.access(".",os.W_OK|os.X_OK,dir_fd=fd,effective_ids=True):
            raise BridgeError("YAML_DIRECTORY_NOT_WRITABLE")
    finally:os.close(fd)


def atomic_replace(root,path,expected,data,*,preserve_owner=False,pinned_parent=None,validated_patch=False):
    if not isinstance(data,bytes) or not 0<len(data)<=(MAX_PATCH_FILE if validated_patch else MAX_EDIT):raise BridgeError("YAML_EDIT_SIZE")
    if preserve_owner and not validated_patch:validate_document(data)
    fd,name=_parent(root,path)
    temp=".ha-control-"+secrets.token_hex(16)+".tmp"
    created=False
    try:
        assert_parent(root,path,fd,pinned_parent)
        src=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        try:
            meta=os.fstat(src)
            if not stat.S_ISREG(meta.st_mode) or meta.st_nlink!=1 or (meta.st_uid!=os.geteuid() and not preserve_owner) or meta.st_size>(MAX_PATCH_FILE if validated_patch else MAX_EDIT) or meta.st_mode&0o7000:
                raise BridgeError("YAML_PERMISSION_OR_FILE_TYPE")
            if os.listxattr(src):raise BridgeError("YAML_METADATA_UNSUPPORTED")
            with os.fdopen(src,"rb",closefd=False) as stream:old=stream.read((MAX_PATCH_FILE if validated_patch else MAX_EDIT)+1)
        finally:os.close(src)
        if digest(old)!=expected:raise BridgeError("STATE_CHANGED")
        if preserve_owner and not validated_patch:validate_document(old)
        out=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd);created=True
        try:
            with os.fdopen(out,"wb",closefd=False) as stream:
                stream.write(data);stream.flush();os.fsync(out)
            if preserve_owner:os.fchown(out,meta.st_uid,meta.st_gid)
            elif os.fstat(out).st_gid!=meta.st_gid:os.fchown(out,-1,meta.st_gid)
            os.fchmod(out,stat.S_IMODE(meta.st_mode)&0o777)
            if os.listxattr(out):raise BridgeError("YAML_METADATA_UNSUPPORTED")
            os.fsync(out)
        finally:os.close(out)
        # Recheck inode and content immediately before replace. There is no global
        # transaction with external HA file editors; do not overwrite detected changes.
        current=os.stat(name,dir_fd=fd,follow_symlinks=False)
        if (current.st_dev,current.st_ino,current.st_mtime_ns,current.st_ctime_ns,current.st_size,current.st_uid,current.st_gid,current.st_mode,current.st_nlink)!=(meta.st_dev,meta.st_ino,meta.st_mtime_ns,meta.st_ctime_ns,meta.st_size,meta.st_uid,meta.st_gid,meta.st_mode,meta.st_nlink) or digest(open_yaml(root,path))!=expected:
            raise BridgeError("STATE_CHANGED")
        assert_parent(root,path,fd,pinned_parent)
        os.replace(temp,name,src_dir_fd=fd,dst_dir_fd=fd);created=False
        os.fsync(fd)
        return old
    finally:
        if created:
            try:os.unlink(temp,dir_fd=fd)
            except OSError:pass
        os.close(fd)

def backup_record(op):
    return {k:op[k] for k in ("path","prior_hash","desired_hash",("patch" if "patch" in op else "prior"))}

def save_backup(root,id,op):
    if not BACKUP_ID.fullmatch(id):raise BridgeError("INVALID_ARGUMENTS")
    fd=os.open(root,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY)
    try:
        meta=os.fstat(fd)
        if meta.st_uid!=os.geteuid() or meta.st_mode&0o077:raise BridgeError("UNSAFE_BACKUP_DIRECTORY")
        data=json.dumps(backup_record(op),ensure_ascii=False).encode("utf-8")
        out=os.open(id+".json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
        try:
            with os.fdopen(out,"wb",closefd=False) as stream:
                stream.write(data);stream.flush();os.fsync(out)
        finally:os.close(out)
        os.fsync(fd)
    finally:os.close(fd)

def validate_backup_record(backup):
    if not isinstance(backup,dict):raise BridgeError("BACKUP_INVALID")
    fields={"path","prior_hash","desired_hash"}
    if set(backup) not in (fields|{"prior"},fields|{"patch"}):raise BridgeError("BACKUP_INVALID")
    if not isinstance(backup["path"],str) or not valid_path(backup["path"]) or not all(isinstance(backup[k],str) and HASH.fullmatch(backup[k]) for k in ("prior_hash","desired_hash")) or backup["prior_hash"]==backup["desired_hash"]:raise BridgeError("BACKUP_INVALID")
    if "patch" in backup:
        if not valid_patch(backup["patch"],True):raise BridgeError("BACKUP_INVALID")
    else:
        try:
            if not isinstance(backup["prior"],str):raise ValueError()
            data=backup["prior"].encode("utf-8")
            if digest(data)!=backup["prior_hash"]:raise ValueError()
            validate_document(data)
        except (ValueError,TypeError,BridgeError):raise BridgeError("BACKUP_INVALID") from None
    return backup

def backup_json(data):
    def unique(pairs):
        out={}
        for key,value in pairs:
            if key in out:raise ValueError("Duplicate backup key")
            out[key]=value
        return out
    if len(data)>65536:raise ValueError()
    return validate_backup_record(json.loads(data,object_pairs_hook=unique))

def load_backup(backups,id):
    if not isinstance(id,str) or not BACKUP_ID.fullmatch(id):raise BridgeError("INVALID_ARGUMENTS")
    try:
        fd=os.open(backups,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY)
        try:
            meta=os.fstat(fd)
            if meta.st_uid!=os.geteuid() or meta.st_mode&0o077:raise BridgeError("UNSAFE_BACKUP_DIRECTORY")
            src=os.open(id+".json",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
            try:
                meta=os.fstat(src)
                if not stat.S_ISREG(meta.st_mode) or meta.st_nlink!=1 or meta.st_uid!=os.geteuid() or meta.st_mode&0o077 or meta.st_size>65536:raise BridgeError("BACKUP_INVALID")
                with os.fdopen(src,"rb",closefd=False) as stream:backup=backup_json(stream.read(65537))
            finally:os.close(src)
        finally:os.close(fd)
    except (OSError,ValueError,TypeError):raise BridgeError("BACKUP_INVALID") from None
    return backup

def verified_yaml_observation(id,op,observed):
    if not isinstance(id,str) or not BACKUP_ID.fullmatch(id) or not isinstance(op,dict) or op.get("kind")!="yaml":
        return False
    desired=op.get("desired_hash")
    if not isinstance(desired,str) or not HASH.fullmatch(desired) or desired==op.get("prior_hash"):
        return False
    return (isinstance(observed,dict) and set(observed)=={"sha256","backup_id","configuration_valid","reload_required"}
            and observed["sha256"]==desired and observed["backup_id"]==id
            and observed["configuration_valid"] is True and observed["reload_required"] is True)

def verify_retained_restore(id,inverse,journal):
    # Older backups may outlive the journal. Missing/archived records are not
    # positive evidence: retain the legacy hash/inverse checks and Worker owner
    # binding, but never override contradictory retained execution evidence.
    if journal is None:return
    try:record=journal.status(id)
    except BridgeError as exc:
        if str(exc) in ("PLAN_NOT_FOUND","PLAN_ARCHIVED"):return
        raise
    original=record.get("operation")
    if (record.get("id")!=id or record.get("stage")!="done"
            or not verified_yaml_observation(id,original,record.get("observed"))
            or original.get("path")!=inverse.get("path")
            or original.get("prior_hash")!=inverse.get("desired_hash")
            or original.get("desired_hash")!=inverse.get("prior_hash")
            or ("patch" in original)!=("patch" in inverse)):
        raise BridgeError("BACKUP_INVALID")
    if "patch" in original:
        patch=original["patch"]
        if not valid_patch(patch,True) or inverse.get("patch")!=inverse_receipt(patch):
            raise BridgeError("BACKUP_INVALID")

def final_backup_check(backups,id,op):
    try:
        if load_backup(backups,id)!=backup_record(op):raise BridgeError("BACKUP_INVALID")
    except (OSError,ValueError,TypeError,BridgeError):
        # The file may already be changed. Do not retry or report success.
        raise BridgeError("WRITE_UNVERIFIED") from None

def restore_operation(settings,args,root=ROOT,backups=BACKUPS):
    if not isinstance(args,dict) or set(args)!={"backup_id"}:raise BridgeError("INVALID_ARGUMENTS")
    backup=load_backup(backups,args["backup_id"])
    if "patch" in backup:
        p=backup["patch"]
        reverse=patch_operation(settings,{"path":backup["path"],"sha256":backup["desired_hash"],"patch":patch_request(p,True)},root)
        if reverse["desired_hash"]!=backup["prior_hash"] or reverse["patch"]!=inverse_receipt(p):raise BridgeError("STATE_CHANGED")
        return reverse
    reverse=operation(settings,{"path":backup["path"],"sha256":backup["desired_hash"],"content":backup["prior"]},root)
    if reverse["desired_hash"]!=backup["prior_hash"]:raise BridgeError("STATE_CHANGED")
    return reverse

def check_config(token=None,opener=None):
    token=os.environ.get("SUPERVISOR_TOKEN") if token is None else token
    if not token:raise BridgeError("SUPERVISOR_TOKEN_MISSING")
    req=Request(BASE+"config/core/check_config",data=b"{}",method="POST",headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"})
    try:
        with (opener or build_opener(ProxyHandler({}),NoRedirect())).open(req,timeout=8) as response:
            result=json_load(response.read(65537))
            return result.get("result")=="valid"
    except (HTTPError,URLError,TimeoutError,OSError,ValueError,TypeError):raise BridgeError("CONFIG_CHECK_FAILED") from None

def json_load(data):
    import json
    if len(data)>65536:raise ValueError()
    v=json.loads(data)
    if not isinstance(v,dict):raise ValueError()
    return v

def replace_authorized(root,path,expected,data):
    if FILESYSTEM_BROKER is not None and root==ROOT:
        return FILESYSTEM_BROKER.replace(path,expected,data)
    return atomic_replace(root,path,expected,data)


def replace_patch(root,path,expected,p,result):
    if FILESYSTEM_BROKER is not None and root==ROOT:return FILESYSTEM_BROKER.patch_replace(path,expected,p,result)
    desired,_=patch_bytes(root,path,expected,p,result)
    return atomic_replace(root,path,expected,desired,validated_patch=True)

def apply_patch(settings,op,id,root,backups,check):
    p=op["patch"];request=patch_request(p)
    current=patch_operation(settings,{"path":op["path"],"sha256":op["prior_hash"],"patch":request},root)
    if current!=op:raise BridgeError("STATE_CHANGED")
    if check() is not True:raise BridgeError("INVALID_CONFIGURATION")
    try:
        save_backup(backups,id,op)
        if load_backup(backups,id)!=backup_record(op):raise BridgeError("BACKUP_FAILED")
    except (OSError,ValueError,TypeError,BridgeError):raise BridgeError("BACKUP_FAILED") from None
    try:replace_patch(root,op["path"],op["prior_hash"],request,op["desired_hash"])
    except OSError:raise BridgeError("YAML_WRITE_FAILED") from None
    try:valid=check() is True
    except BridgeError:valid=False
    if not valid:
        try:
            replace_patch(root,op["path"],op["desired_hash"],patch_request(p,True),op["prior_hash"])
            restored=check() is True and digest(open_yaml(root,op["path"]))==op["prior_hash"]
        except (OSError,BridgeError):restored=False
        raise BridgeError("YAML_ROLLED_BACK" if restored else "YAML_ROLLBACK_UNVERIFIED")
    final_backup_check(backups,id,op)
    if digest(open_yaml(root,op["path"]))!=op["desired_hash"]:raise BridgeError("WRITE_UNVERIFIED")
    return {"sha256":op["desired_hash"],"backup_id":id,"configuration_valid":True,"reload_required":True}

def apply(settings,op,id,root=ROOT,backups=BACKUPS,check=check_config):
    if "patch" in op:return apply_patch(settings,op,id,root,backups,check)
    current=operation(settings,{"path":op["path"],"sha256":op["prior_hash"],"content":op["desired"]},root)
    if current!=op:raise BridgeError("STATE_CHANGED")
    old=op["prior"].encode("utf-8");new=op["desired"].encode("utf-8")
    if check() is not True:raise BridgeError("INVALID_CONFIGURATION")
    try:
        save_backup(backups,id,op)
        expected={k:op[k] for k in ("path","prior","prior_hash","desired_hash")}
        if load_backup(backups,id)!=expected:raise BridgeError("BACKUP_FAILED")
    except (OSError,ValueError,TypeError,BridgeError):raise BridgeError("BACKUP_FAILED") from None
    try:replace_authorized(root,op["path"],op["prior_hash"],new)
    except OSError:raise BridgeError("YAML_WRITE_FAILED") from None
    try:
        valid=check() is True
    except BridgeError:valid=False
    if not valid:
        # Never roll back over someone else's concurrent changes.
        try:
            replace_authorized(root,op["path"],op["desired_hash"],old)
            restored=check() is True and digest(open_yaml(root,op["path"]))==op["prior_hash"]
        except (OSError,BridgeError):restored=False
        raise BridgeError("YAML_ROLLED_BACK" if restored else "YAML_ROLLBACK_UNVERIFIED")
    final_backup_check(backups,id,op)
    if digest(open_yaml(root,op["path"]))!=op["desired_hash"]:raise BridgeError("WRITE_UNVERIFIED")
    return {"sha256":op["desired_hash"],"backup_id":id,"configuration_valid":True,"reload_required":True}
