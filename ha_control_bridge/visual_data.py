"""Data-only presentation options, independent of custom card implementation.
No executable options, raw templates, arbitrary text, URLs or sensitive fields.
A valid data shape is not proof of a third-party plugin's semantics.
"""
import json
import re

VISUAL = re.compile(r"(?:appearance|visual_options|display_options|layout_options|chart_options|font_options|label_options|show_[a-z0-9_]+|hide_[a-z0-9_]+|(?:display|visual|font|chart|axis|label|grid|margin|padding|color|border|legend|spacing|alignment)_[a-z0-9_]+)\Z")
BLOCKED = re.compile(r"passw|token|secret|credential|cookie|authorization|webhook|key|pin|auth|cipher|mnemonic|session|code|script|command|action|service|resource|url|uri|http|html|template|payload|header|endpoint|network|permission|admin|user|account|host|path|file|image|camera|link|source|target|entity|event|data|eval|exec|plugin|install|debug|log",re.I)
INNER = frozenset(("enabled","visible","size","width","height","rows","columns","left","right","top","bottom","min","max","step","color","background","radius","padding","margin","opacity","align","position","orientation","weight","gap","spacing","labels","legend","values","ticks","scale","format","style","line","points","outline","shadow","bold","italic"))
ENUM = frozenset(("none","auto","normal","small","medium","large","horizontal","vertical","left","right","top","bottom","center","start","end","solid","dashed","dotted","linear","logarithmic","light","dark","compact","comfortable","red","green","blue","orange","yellow","purple","white","black","gray","grey","transparent"))

def visual_field(k):
    return isinstance(k,str) and 1<=len(k)<=60 and VISUAL.fullmatch(k) is not None and not BLOCKED.search(k)

def visual_value(value):
    budget=[48]
    def walk(v,depth):
        budget[0]-=1
        if budget[0]<0 or depth>3:return False
        if type(v) is bool:return True
        if type(v) is int:return -1000000<=v<=1000000
        if isinstance(v,str):
            return v in ENUM or re.fullmatch(r"#[0-9a-fA-F]{6}|(?:0|[1-9][0-9]{0,2})(?:px|%)",v) is not None
        if isinstance(v,list):return len(v)<=8 and all(walk(x,depth+1) for x in v)
        if isinstance(v,dict):
            return len(v)<=12 and all(isinstance(k,str) and (k in INNER or visual_field(k)) and not BLOCKED.search(k) and walk(x,depth+1) for k,x in v.items())
        return False
    return walk(value,0) and len(json.dumps(value,ensure_ascii=True,separators=(",",":")))<=512

def custom_kind(kind):
    return isinstance(kind,str) and re.fullmatch(r"custom:[a-z0-9][a-z0-9_-]{0,99}",kind) is not None and not BLOCKED.search(kind[7:])

def visual_collection(raw,path):
    if not path or not visual_field(path[-1]) or not isinstance(raw,str) or not 2<=len(raw)<=512 or raw[0] not in "[{":return None
    try:
        value=json.loads(raw)
        if isinstance(value,(dict,list)) and visual_value(value) and json.dumps(value,ensure_ascii=True,separators=(",",":"))==raw:return value
    except (ValueError,TypeError,RecursionError):pass
    return None


def visual_block(raw,path):
    """Flat existing presentation mapping, exact lexical shape, no opaque values."""
    if not path or not visual_field(path[-1]) or not isinstance(raw,str) or not 1<=len(raw)<=512:return None
    lines=raw.split("\n")
    if not 2<=len(lines)<=12:return None
    value={};indent=None
    for i,line in enumerate(lines):
        match=re.fullmatch(r"([ ]{0,40})([a-z][a-z0-9_]{0,59}): (.+)",line)
        if not match or i==0 and match[1]:return None
        if i>0:
            if not match[1] or indent is not None and indent!=len(match[1]):return None
            indent=len(match[1])
        key,lexeme=match[2],match[3]
        if key in value or (key not in INNER and not visual_field(key)) or BLOCKED.search(key):return None
        try:item=json.loads(lexeme)
        except (ValueError,TypeError,RecursionError):return None
        if type(item) not in (bool,int,str) or not visual_value(item) or json.dumps(item,ensure_ascii=True,separators=(",",":"))!=lexeme:return None
        value[key]=item
    return (value,indent) if visual_value(value) else None

def compatible_visual_blocks(before,after):
    if before is None or after is None:return False
    a,ai=before;b,bi=after
    return ai==bi and list(a)==list(b) and all(type(a[k]) is type(b[k]) for k in a)


# Exact leaf editing is confined to these existing presentation maps.
LEAF_ROOTS=frozenset(("appearance","visual_options","display_options","layout_options","chart_options","font_options","label_options"))
def visual_inner(k):
    return isinstance(k,str) and (k in INNER or visual_field(k)) and not BLOCKED.search(k)

def visual_leaf_path(path):
    return isinstance(path,list) and 2<=len(path)<=4 and isinstance(path[0],str) and path[0] in LEAF_ROOTS and all(visual_inner(k) for k in path[1:])

# Dashboard-only additional presentation maps. Keep YAML path grammar unchanged.
DASHBOARD_LEAF_ROOTS=LEAF_ROOTS|frozenset(("axis_options","legend_options","border_options","spacing_options","alignment_options","margin_options","padding_options","color_options"))
def dashboard_visual_leaf_root(key):
    return isinstance(key,str) and key in DASHBOARD_LEAF_ROOTS and visual_field(key)
def dashboard_visual_leaf_path(path):
    return isinstance(path,list) and 2<=len(path)<=4 and dashboard_visual_leaf_root(path[0]) and all(visual_inner(k) for k in path[1:])

def visual_leaf_value(value):
    return type(value) in (bool,int,str) and visual_value(value)

def visual_partial(value):
    """Filtered map of eligible leaves; never project opaque siblings or arrays."""
    budget=[48]
    def walk(v,depth):
        budget[0]-=1
        if budget[0]<0 or depth>3:return None
        if visual_leaf_value(v):return v
        if not isinstance(v,dict) or not 1<=len(v)<=12:return None
        result={}
        for k,x in v.items():
            if not visual_inner(k):continue
            child=walk(x,depth+1)
            if child is not None:result[k]=child
        return result or None
    if not isinstance(value,dict):return None
    result=walk(value,0)
    return result if budget[0]>=0 and result is not None and visual_value(result) else None


def visual_yaml_parent(path):
    if not isinstance(path,list) or len(path)%2 or len(path)>10 or path and path[-2] not in ("cards","badges"):return False
    return all(path[i] in ("views","cards","sections","badges") and type(path[i+1]) is int and 0<=path[i+1]<=999 for i in range(0,len(path),2))

def visual_yaml_path(path):
    """A standalone card or card reached by literal YAML Lovelace array hops."""
    if not isinstance(path,list) or not 2<=len(path)<=12:return None
    for count in range(4,1,-1):
        if len(path)>=count and visual_leaf_path(path[-count:]) and visual_yaml_parent(path[:-count]):
            return path[:-count],path[-count:]
    return None

def visual_yaml_string(raw,path):
    if visual_yaml_path(path) is None or not isinstance(raw,str) or not 2<=len(raw)<=62 or raw[0] not in ("'",'"') or raw[-1]!=raw[0]:return None
    inner=raw[1:-1]
    return inner if visual_leaf_value(inner) else None
