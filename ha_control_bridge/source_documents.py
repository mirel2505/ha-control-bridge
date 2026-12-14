"""Explicitly scoped source YAML. No installation, reload, arbitrary tags or URLs."""
import json
import math
import re
from pathlib import PurePosixPath
import yaml
from bridge import BridgeError
from extended_read import valid_path, SECRET, safe_text, REDACTED
from yaml_editor import validate_document, MAX_EDIT

ENTITY=re.compile(r"(?:sensor|binary_sensor|input_boolean|switch|light|climate|fan|cover|number|input_number|select|input_select)\.[a-z0-9_]{1,60}\Z")
INPUT=re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,59}\Z")
INPUT_FIELDS={"entity_id","above","below","temperature","value","brightness","brightness_pct","percentage","position","color_temp_kelvin","delay"}

def source_kind(path):
    if not valid_path(path) or len(path)>420:return None
    parts=PurePosixPath(path).parts
    if len(parts)>=3 and parts[0]=="blueprints" and parts[1] in ("automation","script") and path.endswith(".yaml"):
        return parts[1]
    if len(parts)>=2 and parts[0]=="packages":return "packages"
    return None

def fail():raise BridgeError("SOURCE_DOCUMENT_UNSUPPORTED")

def literal(value):
    def entity(v):return isinstance(v,str) and ENTITY.fullmatch(v) is not None and not SECRET.search(v)
    return (type(value) is bool or type(value) in (int,float) and math.isfinite(value) and abs(value)<=1000000
        or entity(value) or isinstance(value,list) and 1<=len(value)<=8 and all(entity(v) for v in value) and len(set(value))==len(value))

class InputRef:
    def __init__(self,name):self.name=name

def blueprint_document(data,domain):
    if not isinstance(data,bytes) or not 0<len(data)<=MAX_EDIT:fail()
    try:
        raw=data.decode("utf-8")
        if any(c in raw for c in ("\x00","#","{{","{%")):fail()
        for i,t in enumerate(yaml.scan(raw,Loader=yaml.SafeLoader)):
            if i>=10000 or isinstance(t,(yaml.tokens.AnchorToken,yaml.tokens.AliasToken)):fail()
        node=yaml.compose(raw,Loader=yaml.SafeLoader)
        budget=[1800]
        loader=yaml.SafeLoader("")
        def walk(n,depth=0):
            budget[0]-=1
            if depth>16 or budget[0]<0:fail()
            if isinstance(n,yaml.MappingNode) and n.tag=="tag:yaml.org,2002:map":
                out={}
                for k,v in n.value:
                    if not isinstance(k,yaml.ScalarNode) or k.tag!="tag:yaml.org,2002:str" or k.value in out or not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}",k.value) or SECRET.search(k.value) or k.value in ("__proto__","constructor","prototype"):fail()
                    out[k.value]=walk(v,depth+1)
                return out
            if isinstance(n,yaml.SequenceNode) and n.tag=="tag:yaml.org,2002:seq":return [walk(x,depth+1) for x in n.value]
            if isinstance(n,yaml.ScalarNode):
                if n.tag=="!input":
                    if not INPUT.fullmatch(n.value) or SECRET.search(n.value):fail()
                    return InputRef(n.value)
                if n.tag in ("tag:yaml.org,2002:str","tag:yaml.org,2002:int","tag:yaml.org,2002:float","tag:yaml.org,2002:bool","tag:yaml.org,2002:null"):
                    return loader.construct_object(n,deep=True)
            fail()
        try:value=walk(node)
        finally:loader.dispose()
        if not isinstance(value,dict) or not isinstance(value.get("blueprint"),dict):fail()
        meta=value.pop("blueprint")
        if set(meta)-{"name","domain","description","input"} or meta.get("domain")!=domain or not isinstance(meta.get("name"),str) or not meta["name"] or safe_text(meta["name"])==REDACTED:fail()
        inputs=meta.get("input",{})
        if not isinstance(inputs,dict) or len(inputs)>20:fail()
        defaults={}
        for name,definition in inputs.items():
            if not INPUT.fullmatch(name) or not isinstance(definition,dict) or set(definition)-{"name","description","default","selector"} or "default" not in definition or not literal(definition["default"]):fail()
            for field in ("name","description"):
                if field in definition and (not isinstance(definition[field],str) or safe_text(definition[field])==REDACTED):fail()
            selector=definition.get("selector")
            if selector is not None:
                if not isinstance(selector,dict) or len(selector)!=1:fail()
                k,options=next(iter(selector.items()))
                default=definition["default"]
                if k=="boolean":
                    if options!={} or type(default) is not bool:fail()
                elif k=="number":
                    if not isinstance(options,dict) or set(options)-{"min","max","step"} or type(default) not in (int,float) or not all(type(v) in (int,float) and math.isfinite(v) for v in options.values()) or not options.get("min",-1000000)<=default<=options.get("max",1000000) or options.get("step",1)<=0:fail()
                elif k=="entity":
                    if not isinstance(options,dict) or set(options)-{"domain","multiple"} or "domain" not in options or type(options.get("multiple",False)) is not bool:fail()
                    domains=options["domain"] if isinstance(options["domain"],list) else [options["domain"]]
                    ids=default if isinstance(default,list) else [default]
                    if not domains or len(domains)>8 or any(not isinstance(d,str) or not re.fullmatch(r"[a-z_]{1,40}",d) for d in domains) or isinstance(default,list)!=options.get("multiple",False) or any(not isinstance(e,str) or not ENTITY.fullmatch(e) or e.split(".")[0] not in domains for e in ids):fail()
                else:fail()
            defaults[name]=definition["default"]
        # Metadata and the default-expanded body must pass the existing
        # non-secret document and structured configuration contracts.
        validate_document(json.dumps({"blueprint":meta},ensure_ascii=False,allow_nan=False).encode())
        def expand(v,path=()):
            if isinstance(v,InputRef):
                if not path or path[-1] not in INPUT_FIELDS or v.name not in defaults:fail()
                return defaults[v.name]
            if isinstance(v,dict):return {k:expand(x,path+(k,)) for k,x in v.items()}
            if isinstance(v,list):return [expand(x,path+(i,)) for i,x in enumerate(v)]
            return v
        body=expand(value)
        validate_document(json.dumps(body,ensure_ascii=False,allow_nan=False).encode())
        from config_editor import normalize
        normalize(domain,"fixture",{**body,"alias":body.get("alias",meta["name"])})
        return raw
    except (UnicodeError,yaml.YAMLError,ValueError,TypeError,KeyError,OverflowError,RecursionError):fail()

def validate(path,data):
    kind=source_kind(path)
    if kind in ("automation","script"):return blueprint_document(data,kind)
    raw=validate_document(data)
    if kind=="packages" and not isinstance(yaml.compose(raw,Loader=yaml.SafeLoader),yaml.MappingNode):fail()
    return raw

def delete_blueprint(path,ws=None):
    domain=source_kind(path)
    if domain not in ("automation","script"):fail()
    if ws is None:
        from core_reads import _exchange
        ws=_exchange
    # Retain Home Assistant's native in-use guard. Never unlink the source
    # directly and never retry a response whose outcome is uncertain.
    rel="/".join(PurePosixPath(path).parts[2:])
    if ws("blueprint/delete",{"domain":domain,"path":rel}) is not None:raise BridgeError("WRITE_UNVERIFIED")
