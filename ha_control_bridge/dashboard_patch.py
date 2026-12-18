"""Exact point edits in named storage dashboards, preserving unrelated raw configuration."""
import copy
import hashlib
import json
import re
import unicodedata
from bridge import BridgeError
from extended_read import safe_text, REDACTED, SECRET, ATTR_KEYS
from helper_operations import pairs
from visual_data import visual_field, visual_value, custom_kind, dashboard_visual_leaf_path, visual_leaf_value

DISPLAY_FIELDS={
    "show_name":{"glance"},"show_icon":{"glance"},"show_state":{"glance"},
    "show_names":{"history-graph"},"label_position":{"history-graph"},
    "logarithmic_scale":{"history-graph","statistics-graph"},"fit_y_data":{"history-graph","statistics-graph"},"expand_legend":{"history-graph","statistics-graph"},
    "min_y_axis":{"history-graph","statistics-graph"},"max_y_axis":{"history-graph","statistics-graph"},
    "days_to_show":{"statistics-graph"},"chart_type":{"statistics-graph"},"period":{"statistics-graph"},"stat_types":{"statistics-graph"},"hide_legend":{"statistics-graph"},"energy_date_selection":{"statistics-graph"},
    "content":{"markdown"},"card_size":{"markdown"},"show_empty":{"markdown"},"text_only":{"markdown"},
    "hours_to_show":{"history-graph","sensor"},"detail":{"sensor"},"graph":{"sensor"},
    "min":{"gauge"},"max":{"gauge"},"needle":{"gauge"},"severity":{"gauge"},
    "limits":{"sensor"},"color":{"sensor","tile","glance","custom:mushroom-template-card"},
    "show_entity_picture":{"tile"},"hide_state":{"tile"},"vertical":{"tile","custom:mushroom-template-card"},
    "state_color":{"entity","entities"},"show_header_toggle":{"entities"},
    "primary_info":{"custom:mushroom-entity-card","custom:mushroom-light-card","custom:mushroom-climate-card","custom:mushroom-number-card","custom:mushroom-fan-card","custom:mushroom-cover-card","custom:mushroom-select-card"},"secondary_info":{"custom:mushroom-entity-card","custom:mushroom-light-card","custom:mushroom-climate-card","custom:mushroom-number-card","custom:mushroom-fan-card","custom:mushroom-cover-card","custom:mushroom-select-card"},"icon_type":{"custom:mushroom-entity-card","custom:mushroom-light-card","custom:mushroom-climate-card","custom:mushroom-number-card","custom:mushroom-fan-card","custom:mushroom-cover-card","custom:mushroom-select-card"},
    "badge_icon":{"custom:mushroom-template-card","custom:mushroom-legacy-template-card"},"badge_text":{"custom:mushroom-template-card"},"badge_color":{"custom:mushroom-template-card","custom:mushroom-legacy-template-card"},"features_position":{"custom:mushroom-template-card"},
}
FIELDS={"title","name","heading","icon","entity","primary","secondary","subtitle","alignment","icon_color","layout","fill_container","multiline_secondary","columns","square","tap_action","card_mod"}|set(DISPLAY_FIELDS)
MUSHROOM={"custom:mushroom-template-card","custom:mushroom-legacy-template-card","custom:mushroom-entity-card","custom:mushroom-light-card","custom:mushroom-climate-card","custom:mushroom-number-card","custom:mushroom-fan-card","custom:mushroom-cover-card","custom:mushroom-select-card"}
TEMPLATE_CARDS={"custom:mushroom-template-card","custom:mushroom-legacy-template-card"}
ENTITY=re.compile(r"[a-z][a-z0-9_]*\.[a-z0-9_]{1,120}\Z")
TEMPLATE=re.compile(r"\{\{\s*(states|state_attr|has_value|is_state)\(\s*'([a-z][a-z0-9_]*\.[a-z0-9_]{1,120})'\s*(?:,\s*'([A-Za-z0-9_.-]{1,50})'\s*)?\)\s*((?:\|\s*(?:float|int|round|default)\(\s*-?[0-9]{1,5}(?:\.[0-9]{1,4})?\s*\)\s*){0,3})\}\}\Z")
MASKED={"text","input_text","conversation","event","notify","camera","image"}
def fail(code="INVALID_CONFIGURATION"):raise BridgeError(code)
def entity(v):return isinstance(v,str) and ENTITY.fullmatch(v) is not None and not SECRET.search(v) and v.split(".")[0] not in MASKED
def text(v):return isinstance(v,str) and 0<len(v)<=120 and safe_text(v)!=REDACTED
def quote_form(v):
    normalized=[]
    i=0
    while i<len(v):
        quote=v[i]
        if quote not in ("'",'"'):
            normalized.append(quote)
            i+=1
            continue
        end=v.find(quote,i+1)
        if end<0:return ""
        content=v[i+1:end]
        if any(c in content for c in ("'",'"',"\\","{","}","\r","\n")):return ""
        normalized.append("'"+content+"'")
        i=end+1
    return "".join(normalized)

def template_expression(v):
    if not isinstance(v,str) or len(v)>180:return False
    m=TEMPLATE.fullmatch(quote_form(v))
    if not m or not entity(m[2]):return False
    fn,arg=m[1],m[3]
    if fn=="state_attr":return arg in ATTR_KEYS and not SECRET.search(arg)
    if fn=="is_state":return arg is not None and not SECRET.search(arg)
    return arg is None
def template_fragment(v):
    return re.fullmatch(r" *",v) is not None or card_plain(v) and not SECRET.search(v)

def template(v):
    # Compose only the existing read-only expression grammar and literal text.
    if not isinstance(v,str) or len(v)>180:return False
    end=count=0
    for m in re.finditer(r"\{\{[^{}]*\}\}",v):
        count+=1
        if count>3 or not template_fragment(v[end:m.start()]) or not template_expression(m[0]):return False
        end=m.end()
    return count>0 and template_fragment(v[end:])

# "popup" is a virtual, typed hop: only an existing Browser Mod popup
# content card, never an arbitrary object path or writable action/service.
def parent_path_valid(path):
    if not isinstance(path,list) or len(path)>14:return False
    if not path:return True
    if len(path)<2 or path[0]!="views":return False
    i=0
    while i<len(path):
        token=path[i]
        if token=="popup":
            if i<2 or not (path[i-2]=="cards" or path[i-1]=="card"):return False
            i+=1
            continue
        if token=="card":
            if i<4 or not (path[i-1] in ("card","popup") or path[i-2] in ("cards","badges")):return False
            i+=1
            continue
        if token not in (("views",) if i==0 else ("cards","sections","badges")) or i+1>=len(path) or type(path[i+1]) is not int or not 0<=path[i+1]<=999:return False
        i+=2
    return True

POPUP_OPTION_FIELDS=("title","size","initial_style","icon")
EXISTING_MUSHROOM_FIELDS={"badge_icon","badge_text","badge_color","features_position","primary_info","secondary_info","icon_type"}
NATIVE_CARD_FIELDS={"days_to_show","chart_type","period","stat_types","hide_legend","energy_date_selection","content","card_size","show_empty","text_only"}

def popup_option_path(path):
    return isinstance(path,list) and 6<=len(path)<=15 and path[-2]=="popup_options" and path[-1] in POPUP_OPTION_FIELDS and parent_path_valid(path[:-2]+["popup"])

def popup_root_path(path):
    return isinstance(path,list) and 6<=len(path)<=15 and path[-2:]==["popup_root","content"] and parent_path_valid(path[:-2]+["popup"])

def popup_option_value(field,value):
    if field=="title":return value=="" or card_plain(value)
    if field=="icon":return isinstance(value,str) and re.fullmatch(r"mdi:[a-z0-9-]{1,80}",value) is not None
    if field=="size":return isinstance(value,str) and value in ("normal","wide","fullscreen")
    if field=="initial_style":return isinstance(value,str) and value in ("normal","classic","wide","fullscreen")
    return False

def container_type_path(path):
    return isinstance(path,list) and 5<=len(path)<=15 and path[-1]=="type" and "badges" not in path and (path[-3]=="cards" or path[-2] in ("card","popup")) and parent_path_valid(path[:-1])

def layout_path(path):
    return isinstance(path,list) and bool(path) and path[-1]=="container_layout" and container_type_path(path[:-1]+["type"])

def layout_value(value):
    if not isinstance(value,dict) or not container_type_value(value.get("type")):return False
    if value["type"]!="grid":return set(value)=={"type"}
    return (not set(value)-{"type","columns","square"}
            and ("columns" not in value or type(value["columns"]) is int and 1<=value["columns"]<=12)
            and ("square" not in value or type(value["square"]) is bool))

def layout_snapshot(current):
    return {k:current[k] for k in ("type","columns","square") if k in current}

def container_type_value(value):
    return isinstance(value,str) and value in ("grid","vertical-stack","horizontal-stack")

def view_option_path(path):
    return isinstance(path,list) and len(path)==3 and path[0]=="views" and path[2] in ("subview","show_icon_and_title") and parent_path_valid(path[:2])

def view_option_value(value):
    return type(value) is bool

def requires_existing(path):
    return view_option_path(path) or container_type_path(path) or layout_path(path) or popup_root_path(path) or popup_option_path(path) or section_layout_path(path) or nested_path(path) is not None or path[-1] in ("subtitle","alignment") or path[-1] in EXISTING_MUSHROOM_FIELDS or path[-1] in NATIVE_CARD_FIELDS

def title_template_path(path):
    return len(path)>=5 and path[-1] in ("title","subtitle") and (path[-3] in ("cards","badges") or path[-2] in ("card","popup")) and parent_path_valid(path[:-1])

CHOICE_FIELDS={"icon","color","icon_color","badge_icon","badge_color","badge_text","primary","secondary","title","subtitle"}

def choice_kind(kind,field):
    if kind=="custom:mushroom-template-card":return field in ("icon","color","badge_icon","badge_color","badge_text","primary","secondary")
    if kind=="custom:mushroom-legacy-template-card":return field in ("icon","icon_color","badge_icon","badge_color","primary","secondary")
    return kind=="custom:mushroom-title-card" and field in ("title","subtitle")

def choice_path(path):
    return len(path)>=5 and path[-1] in CHOICE_FIELDS and (path[-3] in ("cards","badges") or path[-2] in ("card","popup")) and parent_path_valid(path[:-1])

def numeric_template_expression(v):
    return template_expression(v) and re.fullmatch(r"\{\{\s*(?:states\(\s*'[a-z][a-z0-9_]*\.[a-z0-9_]{1,120}'\s*\)|state_attr\(\s*'[a-z][a-z0-9_]*\.[a-z0-9_]{1,120}'\s*,\s*'(?:temperature|current_temperature|humidity|brightness|percentage|current_position|current|voltage|power|energy)'\s*\))\s*\|\s*(?:float|int)\(\s*-?[0-9]{1,5}(?:\.[0-9]{1,4})?\s*\)\s*(?:\|\s*round\(\s*[0-4]\s*\)\s*)?\}\}",quote_form(v)) is not None

def choice_template(field,value):
    if not isinstance(value,str) or len(value)>180 or "\n" in value or "\r" in value or field not in CHOICE_FIELDS:return False
    source=quote_form(value)
    def branches(values):
        return all((card_plain(x) and "://" not in x) if field in ("primary","secondary","title","subtitle") else value_valid(field,x) for x in values)
    comparison=re.fullmatch(r"\{\{ *'([^'{}]{1,80})' +if +states\( *'([a-z][a-z0-9_]*\.[a-z0-9_]{1,120})' *\) *(?:==|!=) *'([A-Za-z0-9_.-]{1,50})' +else +'([^'{}]{1,80})' *\}\}",source)
    if comparison:return entity(comparison[2]) and not SECRET.search(comparison[3]) and branches((comparison[1],comparison[4]))
    numeric=re.fullmatch(r"\{\{ *'([^'{}]{1,80})' +if +(.+?) +else +'([^'{}]{1,80})' *\}\}",source)
    if numeric:
        comparison=re.fullmatch(r"(.+?) *(>=|<=|==|!=|>|<) *(-?[0-9]{1,5}(?:\.[0-9]{1,4})?)",numeric[2])
        if comparison:
            left=comparison[1].strip()
            operand=left[1:-1] if left.startswith("(") and left.endswith(")") else left
            if numeric_template_expression("{{ "+operand+" }}"):return branches((numeric[1],numeric[3]))
    m=re.fullmatch(r"\{\{ *'([^'{}]{1,80})' +if +(not +)?(is_state|has_value)\( *'([a-z][a-z0-9_]*\.[a-z0-9_]{1,120})' *(?:, *'([A-Za-z0-9_.-]{1,50})' *)?\) +else +'([^'{}]{1,80})' *\}\}",source)
    return bool(m and entity(m[4]) and (m[5] is not None and not SECRET.search(m[5]) if m[3]=="is_state" else m[5] is None) and branches((m[1],m[6])))

def text_template_path(path):
    return choice_path(path) and path[-1] in ("primary","secondary","title","subtitle")

def patch_value(path,value):
    if view_option_path(path):return view_option_value(value)
    if layout_path(path):return layout_value(value)
    if container_type_path(path):return container_type_value(value)
    if choice_path(path) and choice_template(path[-1],value):return True
    if title_template_path(path) and template(value):return True
    if header_option_path(path):return header_option_value(path,value)
    if popup_root_path(path):return card_valid(value)
    if popup_option_path(path):return popup_option_value(path[-1],value)
    return nested_value(path,value) if nested_path(path) is not None else value_valid(path[-1],value)

def grid_leaf_path(path):
    # Existing direct cards in native sections; never infer plugin schemas.
    return (isinstance(path,list) and len(path)==8 and path[::2]==["views","sections","cards","grid_options"]
            and parent_path_valid(path[:6]) and path[-1] in ("columns","rows"))

def nested_value(path,value):
    if grid_leaf_path(path):return type(value) is int and 1<=value<=12 or value==("full" if path[-1]=="columns" else "auto")
    return visual_leaf_value(value)

def header_option_path(path):
    return isinstance(path,list) and len(path)==4 and path[0]=="views" and path[2]=="header" and path[3] in ("layout","badges_position") and parent_path_valid(path[:2])

def header_option_value(path,value):
    return value in (("start","center","responsive") if path[-1]=="layout" else ("top","bottom"))

def section_layout_path(path):
    if not isinstance(path,list) or not path:return False
    return header_option_path(path) or (len(path)==3 and path[0]=="views" and path[-1] in ("max_columns","dense_section_placement") or len(path)==5 and path[0]=="views" and path[2]=="sections" and path[-1]=="column_span") and parent_path_valid(path[:-1])

def section_layout_valid(view):
    if not isinstance(view,dict) or view.get("type")!="sections":return False
    columns=view.get("max_columns",4)
    if type(columns) is not int or not 1<=columns<=8:return False
    sections=view.get("sections")
    return isinstance(sections,list) and len(sections)<=1000 and all(isinstance(s,dict) and s.get("type")=="grid" and type(s.get("column_span",1)) is int and 1<=s.get("column_span",1)<=columns for s in sections)

def nested_path(path):
    if grid_leaf_path(path):return path[:6],path[6:]
    if not isinstance(path,list) or not 6<=len(path)<=15:return None
    for count in range(2,5):
        prefix,suffix=path[:-count],path[-count:]
        if len(prefix)>=4 and (prefix[-1] in ("popup","card") or prefix[-2] in ("cards","badges")) and parent_path_valid(prefix) and dashboard_visual_leaf_path(suffix):return prefix,suffix
    return None

def path_valid(path):
    if view_option_path(path) or container_type_path(path) or layout_path(path) or popup_root_path(path) or popup_option_path(path) or section_layout_path(path) or nested_path(path) is not None:return path
    if not isinstance(path,list) or not 3<=len(path)<=15 or not isinstance(path[-1],str) or path[-1] in ("type","container_layout","subview","show_icon_and_title") or (path[-1] not in FIELDS and not visual_field(path[-1])) or not parent_path_valid(path[:-1]):fail()
    return path

def array_path_valid(path):
    if path==["views"]:return True
    return isinstance(path,list) and 3<=len(path)<=15 and path[-1] in ("cards","sections","badges") and parent_path_valid(path[:-1])

def wrapped_reorder_path(path):
    return ("card" in path or "popup" in path) and path[-1]=="cards"

def order_valid(order):
    return isinstance(order,list) and 2<=len(order)<=100 and all(type(i) is int for i in order) and sorted(order)==list(range(len(order))) and order!=list(range(len(order)))

def inverse_order(order):
    inverse=[0]*len(order)
    for position,original in enumerate(order):inverse[original]=position
    return inverse

def safe_tap(v):
    return isinstance(v,dict) and set(v)=={"action"} and isinstance(v["action"],str) and v["action"] in ("more-info","none")

# Only literal cosmetic declarations from a bounded CSS grammar.
# Only ha-card / :host selectors, no templates, URLs, functions or nesting.
def safe_card_mod(v):
    if not isinstance(v,dict) or set(v)!={"style"} or not isinstance(v["style"],str) or not 1<=len(v["style"])<=360:return False
    style=v["style"]
    if re.search(r"[^\x20-\x7e\n\r\t]",style):return False
    pattern=re.compile(r"[ \n\r\t]*(ha-card|:host) *\{([^{}]+)\}")
    offset=0;selectors=set()
    while offset<len(style):
        if not style[offset:].strip(" \n\r\t"):break
        m=pattern.match(style,offset)
        if not m or m[1] in selectors or len(selectors)>=2:return False
        selectors.add(m[1]);offset=m.end()
        rules=m[2].strip(" \n\r\t").split(";")
        if not 2<=len(rules)<=7 or rules[-1].strip(" \n\r\t"):return False
        seen=set()
        for rule in rules[:-1]:
            k,sep,x=rule.strip(" \n\r\t").partition(":")
            k=k.strip(" ");x=x.strip(" ")
            if not sep or k in seen:return False
            if k in ("border-radius","padding"):
                if not re.fullmatch(r"(?:0|[1-9]|[1-3][0-9]|40)px",x):return False
            elif k=="border-width":
                if not re.fullmatch(r"[0-5]px",x):return False
            elif k=="border-style":
                if x not in ("solid","dashed","dotted","none"):return False
            elif k in ("border-color","background-color","color"):
                if not re.fullmatch(r"#[0-9a-fA-F]{6}",x):return False
            else:return False
            seen.add(k)
    return bool(selectors)

def markdown_literal(v):
    if not isinstance(v,str) or len(v)>240:return False
    lines=v.split("\n")
    if len(lines)>8:return False
    for line in lines:
        if line=="":continue
        body=re.sub(r"^(?:#{1,6} |[-*] )","",line)
        if not card_plain(body) or not body.strip() or re.search(r"\bwww\.",body,re.I):return False
    return True

# Numeric-only Markdown templates prevent raw state strings becoming markup.
def markdown_content(v):
    if markdown_literal(v):return True
    if not isinstance(v,str) or len(v)>240:return False
    lines=v.split("\n")
    if len(lines)>8:return False
    count=0
    for line in lines:
        if markdown_literal(line):continue
        body=re.sub(r"^(?:#{1,6} |[-*] )","",line)
        if not template(body) or re.search(r"\bwww\.",body,re.I):return False
        for m in re.finditer(r"\{\{[^{}]*\}\}",body):
            count+=1
            if count>3 or not numeric_template_expression(m[0]):return False
    return count>0

def display_value(field,v):
    if field in ("primary_info","secondary_info"):return isinstance(v,str) and v in ("name","state","last-changed","last-updated","none")
    if field=="icon_type":return isinstance(v,str) and v in ("icon","entity-picture","none")
    if field=="content":return markdown_literal(v)
    if field=="card_size":return type(v) is int and 1<=v<=20
    if field=="days_to_show":return type(v) is int and 1<=v<=365
    if field=="chart_type":return isinstance(v,str) and v in ("line","bar","line-stack","bar-stack")
    if field=="period":return isinstance(v,str) and v in ("5minute","hour","day","week","month","year","auto")
    if field=="stat_types":return isinstance(v,list) and 1<=len(v)<=6 and all(isinstance(x,str) and x in ("min","max","mean","sum","state","change") for x in v) and len(set(v))==len(v)
    if field=="badge_icon":return isinstance(v,str) and re.fullmatch(r"mdi:[a-z0-9-]{1,80}",v) is not None
    if field=="badge_text":return v=="" or card_plain(v)
    if field=="badge_color":return display_value("color",v)
    if field=="features_position":return isinstance(v,str) and v in ("bottom","inline")
    if field in ("min","max","min_y_axis","max_y_axis"):return card_numeric(v)
    if field=="hours_to_show":return type(v) is int and 1<=v<=720
    if field=="detail":return type(v) is int and v in (1,2)
    if field=="graph":return isinstance(v,str) and v in ("none","line")
    if field=="label_position":return isinstance(v,str) and v in ("side","below")
    if field=="color":return isinstance(v,str) and re.fullmatch(r"(?:#[0-9a-fA-F]{6}|[a-z][a-z0-9_-]{0,39})",v) is not None and not SECRET.search(v) and (v.startswith("#") or safe_text(v)==v)
    if field=="limits":
        return isinstance(v,dict) and bool(v) and not set(v)-{"min","max"} and all(card_numeric(x) for x in v.values()) and ("min" not in v or "max" not in v or v["min"]<v["max"])
    if field=="severity":
        return isinstance(v,dict) and set(v)=={"green","yellow","red"} and all(type(x) is int and card_numeric(x) for x in v.values()) and len(set(v.values()))==3
    return field in DISPLAY_FIELDS and type(v) is bool

def display_consistent(card,fields):
    kind=card.get("type")
    if kind=="gauge" and fields&{"min","max","severity"}:
        lo,hi=card.get("min",0),card.get("max",100)
        if not card_numeric(lo) or not card_numeric(hi) or lo>=hi:return False
        if "severity" in card:
            if "segments" in card or not display_value("severity",card["severity"]) or any(not lo<=v<=hi for v in card["severity"].values()):return False
    if kind in ("history-graph","statistics-graph") and fields&{"min_y_axis","max_y_axis","logarithmic_scale"}:
        lo,hi=card.get("min_y_axis"),card.get("max_y_axis")
        if "min_y_axis" in card and not card_numeric(lo) or "max_y_axis" in card and not card_numeric(hi):return False
        if lo is not None and hi is not None and lo>=hi:return False
        log=card.get("logarithmic_scale",False)
        if type(log) is not bool or log and any(v is not None and v<=0 for v in (lo,hi)):return False
    if kind=="statistics-graph" and fields&{"period","energy_date_selection"} and card.get("period")=="auto" and card.get("energy_date_selection") is not True:return False
    return True

def value_valid(field,v):
    if field=="content":return markdown_content(v)
    if field=="dense_section_placement":return type(v) is bool
    if field in ("max_columns","column_span"):return type(v) is int and 1<=v<=8
    if field in DISPLAY_FIELDS:return display_value(field,v)
    if field not in FIELDS and visual_field(field):return visual_value(v)
    if field=="subtitle":return v=="" or card_plain(v)
    if field=="alignment":return isinstance(v,str) and v in ("start","center","end","justify")
    if field=="card_mod":return safe_card_mod(v)
    if field=="tap_action":return safe_tap(v)
    if field in ("title","name","heading"):return text(v)
    if field in ("primary","secondary"):return card_plain(v) or template(v)
    if field=="icon":return isinstance(v,str) and re.fullmatch(r"mdi:[a-z0-9-]{1,80}",v) is not None
    if field=="entity":return entity(v)
    if field=="icon_color":return isinstance(v,str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,39}",v) is not None and not SECRET.search(v)
    if field=="layout":return v in ("horizontal","vertical") if isinstance(v,str) else False
    if field=="columns":return type(v) is int and 1<=v<=12
    return type(v) is bool
# Exact, deliberately bounded card schemas. Never project a partially
# supported card as a restorable backup; reject the whole card instead.
CARD_FIELDS={
    "vertical-stack":{"cards","title"},
    "horizontal-stack":{"cards","title"},
    "grid":{"cards","title","columns","square"},
    "entities":{"entities","title","show_header_toggle","state_color"},
    "markdown":{"content","title","card_size","show_empty","text_only"},
    "statistics-graph":{"entities","title","days_to_show","chart_type","period","stat_types","hide_legend","logarithmic_scale","min_y_axis","max_y_axis","fit_y_data","expand_legend"},
    "history-graph":{"entities","title","hours_to_show","show_names","label_position","logarithmic_scale","min_y_axis","max_y_axis","fit_y_data","expand_legend"},
    "glance":{"entities","title","show_name","show_icon","show_state","columns"},
    "gauge":{"entity","name","min","max","needle"},
    "tile":{"entity","name","icon","show_entity_picture","hide_state","vertical"},
    "entity":{"entity","name","icon","state_color"},
    "sensor":{"entity","name","icon","graph","hours_to_show","detail"},
    "heading":{"heading","icon"},
    "custom:mushroom-title-card":{"title","subtitle","alignment"},
    "custom:mushroom-legacy-template-card":{"entity","primary","secondary","icon","icon_color","layout","fill_container","multiline_secondary"},
    "custom:mushroom-entity-card":{"entity","name","icon","icon_color","layout","fill_container"},
    "custom:mushroom-template-card":{"entity","primary","secondary","icon","icon_color","layout","fill_container","multiline_secondary"},
}
CARD_BOOLEANS={"show_entity_picture","hide_state","vertical","state_color","fill_container","multiline_secondary","show_header_toggle","square"}
CARD_CONTAINERS={"vertical-stack","horizontal-stack","grid"}
# Only card types with confirmed configurable native/custom tap handlers.
TAP_CARDS={"tile","entity","custom:mushroom-entity-card","custom:mushroom-template-card","custom:mushroom-legacy-template-card"}
for kind in TAP_CARDS & CARD_FIELDS.keys():CARD_FIELDS[kind].add("tap_action")
MOD_CARDS={"tile","entity","sensor","gauge","history-graph","glance","entities","custom:mushroom-entity-card","custom:mushroom-template-card"}
for kind in MOD_CARDS: CARD_FIELDS[kind].add("card_mod")
for field,kinds in DISPLAY_FIELDS.items():
    for kind in kinds:
        if kind in CARD_FIELDS:CARD_FIELDS[kind].add(field)
CARD_LISTS={"entities","glance","history-graph","statistics-graph"}

def card_plain(v):
    return text(v) and "://" not in v and all(unicodedata.category(c)[0] in ("L","N") or c in " ._:/°%³²µ+(),-" for c in v)

def card_row_valid(row,kind):
    if entity(row):return True
    allowed={"entity","name","icon","tap_action"} if kind not in ("history-graph","statistics-graph") else {"entity","name","color"}
    if not isinstance(row,dict) or set(row)-allowed or not entity(row.get("entity")):return False
    if "tap_action" in row and not safe_tap(row["tap_action"]):return False
    if "name" in row and not card_plain(row["name"]):return False
    if "icon" in row and not value_valid("icon",row["icon"]):return False
    if "color" in row and (not isinstance(row["color"],str) or not re.fullmatch(r"(?:#[0-9a-fA-F]{6}|[a-zA-Z]{1,24})",row["color"])):return False
    return True

def card_numeric(v):
    return type(v) in (int,float) and -1000000000<=v<=1000000000

def card_valid(card,depth=0):
    if depth>3:return False
    if not isinstance(card,dict) or not isinstance(card.get("type"),str) or card["type"] not in CARD_FIELDS:return False
    kind=card["type"]
    if set(card)-({"type"}|CARD_FIELDS[kind]):return False
    if kind in CARD_CONTAINERS:
        children=card.get("cards")
        if not isinstance(children,list) or not 1<=len(children)<=8 or not all(card_valid(c,depth+1) for c in children):return False
    elif kind in CARD_LISTS:
        entities=card.get("entities")
        if not isinstance(entities,list) or not 1<=len(entities)<=(8 if kind in ("history-graph","statistics-graph") else 12) or not all(card_row_valid(e,kind) for e in entities):return False
        ids=[e if isinstance(e,str) else e["entity"] for e in entities]
        if len(set(ids))!=len(ids):return False
    elif kind=="markdown":
        if not markdown_content(card.get("content")):return False
    elif kind=="heading":
        if not card_plain(card.get("heading")):return False
    elif kind=="custom:mushroom-title-card":
        if not (card_plain(card.get("title")) or template(card.get("title")) or choice_template("title",card.get("title"))):return False
    elif kind in TEMPLATE_CARDS:
        if "primary" not in card:return False
    elif "entity" not in card:return False
    if "tap_action" in card and (kind not in TAP_CARDS or not entity(card.get("entity"))):return False
    for k,v in card.items():
        if k in ("type","cards","entities"):continue
        if choice_kind(kind,k) and choice_template(k,v):continue
        if k in ("min","max","min_y_axis","max_y_axis"):
            if not card_numeric(v):return False
        elif k=="hours_to_show":
            if type(v) is not int or not 1<=v<=720:return False
        elif k=="detail":
            if type(v) is not int or v not in (1,2):return False
        elif k=="graph":
            if not display_value(k,v):return False
        elif k=="label_position":
            if v not in ("side","below"):return False
        elif k in CARD_BOOLEANS or k in ("show_name","show_icon","show_state","show_names","logarithmic_scale","fit_y_data","expand_legend","needle"):
            if type(v) is not bool:return False
        elif k in ("title","name","heading","primary","secondary"):
            if not (card_plain(v) or (k in ("primary","secondary") or kind=="custom:mushroom-title-card" and k=="title") and template(v)):return False
        elif not (kind=="custom:mushroom-title-card" and k=="subtitle" and template(v)) and not value_valid(k,v):return False
    if not display_consistent(card,set(card)|({"min","max"} if kind=="gauge" else set())):return False
    return len(json.dumps(card,ensure_ascii=True,separators=(",",":")))<=600

def typed_display_projection(card):
    """Existing supported presentation literals; never disclose raw templates."""
    kind=card.get("type")
    if not isinstance(kind,str):return {}
    result={}
    if kind in TEMPLATE_CARDS:
        for field in ("primary","secondary"):
            if field in card and card_plain(card[field]):result[field]=card[field]
    if kind in MUSHROOM:
        for field in ("icon_color","fill_container","multiline_secondary"):
            if field in card and value_valid(field,card[field]) and (field!="icon_color" or safe_text(card[field])==card[field]):result[field]=card[field]
    if kind=="custom:mushroom-title-card":
        for field in ("subtitle","alignment"):
            if field in card and value_valid(field,card[field]):result[field]=card[field]
    if kind=="heading" and "heading" in card and card_plain(card["heading"]):result["heading"]=card["heading"]
    return result

def view_path(v):
    return isinstance(v,str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,79}",v) is not None and not SECRET.search(v)

def section_valid(v):
    if not isinstance(v,dict) or set(v)-{"type","cards","column_span"} or v.get("type")!="grid":return False
    if not isinstance(v.get("cards"),list) or len(v["cards"])>8 or not all(card_valid(c) for c in v["cards"]):return False
    if "column_span" in v and (type(v["column_span"]) is not int or not 1<=v["column_span"]<=8):return False
    return len(json.dumps(v,ensure_ascii=True,separators=(",",":")))<=900

def view_valid(v):
    if not isinstance(v,dict) or set(v)-{"type","title","path","icon","subview","show_icon_and_title","cards","sections","max_columns"}:return False
    if not card_plain(v.get("title")) or not view_path(v.get("path")) or v.get("type") not in ("masonry","panel","sidebar","sections"):return False
    if "icon" in v and not value_valid("icon",v["icon"]):return False
    if any(k in v and type(v[k]) is not bool for k in ("subview","show_icon_and_title")):return False
    if v.get("subview") is True and ("icon" in v or "show_icon_and_title" in v):return False
    if v["type"]=="sections":
        if "cards" in v or not isinstance(v.get("sections"),list) or len(v["sections"])>4 or not all(section_valid(x) for x in v["sections"]):return False
        columns=v.get("max_columns",4)
        if type(columns) is not int or not 1<=columns<=8 or any(x.get("column_span",1)>columns for x in v["sections"]):return False
    else:
        if set(v)&{"sections","max_columns"} or not isinstance(v.get("cards"),list) or len(v["cards"])>8 or not all(card_valid(c) for c in v["cards"]):return False
        if v["type"]=="panel" and len(v["cards"])!=1:return False
    return len(json.dumps(v,ensure_ascii=True,separators=(",",":")))<=900

def structural_kind(edit):
    for kind in ("card","view","section"):
        if set(edit) in ({"path","index",kind},{"path","index","delete_"+kind},{"path","index","replace_"+kind}):return kind
    return None

def structural_valid(kind,item):
    return {"card":card_valid,"view":view_valid,"section":section_valid}[kind](item)

def structural_path(kind,path):
    if not array_path_valid(path):return False
    if "card" in path or "popup" in path:return kind=="card" and path[-1]=="cards"
    if kind=="view":return path==["views"]
    if kind=="section":return len(path)==3 and path[0]=="views" and path[-1]=="sections"
    return path[-1]=="cards"

def view_shift_safe(items,index,adding,replacing):
    # Index-addressed views must not change their implicit navigation target.
    if replacing:return True
    shifted=items[index:] if adding else items[index+1:]
    return all(view_path(v.get("path")) for v in shifted)

def validate_structural_parent(raw,path,kind):
    if "card" in path or "popup" in path:
        parent=parent_node(raw,path[:-1])
        if kind!="card" or parent.get("type") not in ("grid","horizontal-stack","vertical-stack"):fail("DASHBOARD_FIELD_UNSUPPORTED")
    if kind=="section":
        parent=parent_node(raw,path[:-1])
        if parent.get("type")!="sections":fail("DASHBOARD_FIELD_UNSUPPORTED")
        columns=parent.get("max_columns",4)
        if type(columns) is not int or not 1<=columns<=8:fail("DASHBOARD_FIELD_UNSUPPORTED")
        return columns
    return None

HASH=re.compile(r"[a-f0-9]{64}\Z")

def section_move_path(path):
    return array_path_valid(path) and len(path)==3 and path[0]=="views" and path[2]=="sections"

def move_path(path):
    return section_move_path(path) or array_path_valid(path) and path[-1]=="cards" and "badges" not in path and all(v!="sections" or i==2 for i,v in enumerate(path))

def move_shape(edit):
    return isinstance(edit,dict) and set(edit)=={"path","index","move"}

def popup_context(path):
    return path[:max((i+1 for i,v in enumerate(path) if v=="popup"),default=0)]

def move_valid(edit):
    if not move_shape(edit) or not isinstance(edit["move"],dict) or set(edit["move"])!={"path","index"}:return False
    source,target=edit["path"],edit["move"]["path"]
    if not move_path(source) or not move_path(target) or any(type(i) is not int or not 0<=i<=100 for i in (edit["index"],edit["move"]["index"])):return False
    if source==target or section_move_path(source)!=section_move_path(target) or popup_context(source)!=popup_context(target):return False
    # Reject cycles: the moved item cannot contain the destination list.
    return source+[edit["index"]]!=target[:len(source)+1]

def move_after_paths(edit):
    source,target=list(edit["path"]),list(edit["move"]["path"])
    if target[:len(source)]==source and len(target)>len(source) and target[len(source)]>edit["index"]:
        target[len(source)]-=1
    if source[:len(target)]==target and len(source)>len(target) and source[len(target)]>=edit["move"]["index"]:
        source[len(target)]+=1
    return source,target

def move_parent(raw,path):
    if section_move_path(path):
        view=parent_node(raw,path[:-1])
        views=raw.get("views",[])
        if view.get("type")!="sections" or not view_path(view.get("path")) or sum(1 for v in views if isinstance(v,dict) and v.get("path")==view["path"])!=1:fail("DASHBOARD_FIELD_UNSUPPORTED")
        columns=view.get("max_columns",4)
        items=array_at(raw,path)
        if type(columns) is not int or not 1<=columns<=8 or len(items)>100:fail("DASHBOARD_FIELD_UNSUPPORTED")
        return "sections",items
    # Every traversed list has to be a native view, section or stack.
    # Virtual single-card and popup hops retain their existing typed resolver.
    for i,token in enumerate(path):
        if token=="sections":
            if i!=2 or parent_node(raw,path[:i]).get("type")!="sections":fail("DASHBOARD_FIELD_UNSUPPORTED")
        if token!="cards":continue
        parent=parent_node(raw,path[:i])
        kind=parent.get("type")
        if i==2:
            if kind not in (None,"masonry","sidebar"):fail("DASHBOARD_FIELD_UNSUPPORTED")
            context="view:"+str(kind or "masonry")
        elif i==4 and path[2]=="sections":
            if kind!="grid":fail("DASHBOARD_FIELD_UNSUPPORTED")
            context="section"
        else:
            if kind not in CARD_CONTAINERS:fail("DASHBOARD_FIELD_UNSUPPORTED")
            context="stack:"+kind
        items=array_at(raw,path[:i+1])
        if len(items)>100 or context.startswith("stack:") and not items:fail("DASHBOARD_FIELD_UNSUPPORTED")
    return context,items

def same_sections_leaf_move(raw,path,target,source_kind,target_kind,card):
    """Preserve known opaque presentation leaves across equivalent Sections contexts.
    This is not a schema or rendering attestation; the existing local approval
    explicitly reviews the move and the receipt binds the unchanged object.
    """
    if source_kind!=target_kind or source_kind not in ("section","stack:grid","stack:vertical-stack","stack:horizontal-stack"):return False
    if len(path)<5 or len(target)<5 or path[2]!="sections" or target[2]!="sections" or path[1]==target[1]:return False
    if not isinstance(card,dict) or card.get("type") not in ("custom:mushroom-template-card","custom:mushroom-legacy-template-card","custom:mushroom-title-card","custom:mushroom-entity-card","markdown","statistics-graph"):return False
    if any(k in card for k in ("cards","card","views","sections","badges","view_layout")):return False
    views=raw.get("views")
    if not isinstance(views,list) or not 0<=path[1]<len(views) or not 0<=target[1]<len(views):return False
    before,after=views[path[1]],views[target[1]]
    if any(not isinstance(v,dict) or v.get("type")!="sections" or not view_path(v.get("path")) for v in (before,after)):return False
    paths=[v.get("path") for v in views if isinstance(v,dict)]
    return paths.count(before["path"])==1 and paths.count(after["path"])==1

def cross_native_leaf_move(raw,path,target,source_kind,target_kind,card):
    """Known presentation leaves may move intact between supported native layouts.
    No rewrite of the original object, action, or template; rendering is a separate check.
    """
    contexts=("section","stack:grid","stack:vertical-stack","stack:horizontal-stack","view:masonry","view:sidebar")
    if source_kind not in contexts or target_kind not in contexts or source_kind==target_kind and path[1]==target[1]:return False
    if not isinstance(card,dict) or card.get("type") not in ("custom:mushroom-template-card","custom:mushroom-legacy-template-card","custom:mushroom-title-card","custom:mushroom-entity-card","markdown","statistics-graph","history-graph","entities"):return False
    if any(k in card for k in ("cards","card","views","sections","badges","view_layout")):return False
    if popup_context(path)!=popup_context(target):return False
    views=raw.get("views")
    if not isinstance(views,list) or not 0<=path[1]<len(views) or not 0<=target[1]<len(views):return False
    before,after=views[path[1]],views[target[1]]
    if any(not isinstance(v,dict) or not view_path(v.get("path")) or v.get("type") not in (None,"sections","masonry","sidebar") for v in (before,after)):return False
    paths=[v.get("path") for v in views if isinstance(v,dict)]
    if paths.count(before["path"])!=1 or paths.count(after["path"])!=1:return False
    if "grid_options" in card:
        options=card["grid_options"]
        if not isinstance(options,dict) or set(options)-{"columns","rows"} or not options:return False
        for key,value in options.items():
            if not (type(value) is int and 1<=value<=12 or value==("full" if key=="columns" else "auto")):return False
        # Native Sections dimensions remain attached to the card for exact restoration.
        # Do not carry layout-specific metadata into another native view family.
        if before.get("type")!="sections" or after.get("type")!="sections" or popup_context(path):return False
    return True

def cross_native_container_move(raw,path,target,source_kind,target_kind,card):
    """Validate the existing native subtree without reconstructing any child."""
    if not isinstance(card,dict) or not isinstance(card.get("type"),str) or card["type"] not in CARD_CONTAINERS:return False
    contexts=("section","stack:grid","stack:vertical-stack","stack:horizontal-stack","view:masonry","view:sidebar")
    if source_kind not in contexts or target_kind not in contexts or source_kind==target_kind and path[1]==target[1] or popup_context(path)!=popup_context(target):return False
    views=raw.get("views")
    if not isinstance(views,list) or not 0<=path[1]<len(views) or not 0<=target[1]<len(views):return False
    before,after=views[path[1]],views[target[1]]
    if any(not isinstance(v,dict) or not view_path(v.get("path")) or v.get("type") not in (None,"sections","masonry","sidebar") for v in (before,after)):return False
    paths=[v.get("path") for v in views if isinstance(v,dict)]
    if paths.count(before["path"])!=1 or paths.count(after["path"])!=1:return False
    budget=[300]
    def walk(node,depth):
        budget[0]-=1
        if budget[0]<0 or depth>8 or not isinstance(node,dict) or not isinstance(node.get("type"),str):return False
        kind=node["type"]
        if kind not in CARD_CONTAINERS:
            if any(k in node for k in ("cards","card","views","sections","badges","view_layout","column_span")):return False
            return cross_native_leaf_move(raw,path,target,source_kind,target_kind,node) or card_valid(node)
        allowed={"type","cards","title","grid_options","card_mod"}|({"columns","square"} if kind=="grid" else set())
        if set(node)-allowed:return False
        if "title" in node and (not isinstance(node["title"],str) or len(node["title"])>240):return False
        if "card_mod" in node and not safe_card_mod(node["card_mod"]):return False
        if "columns" in node and (type(node["columns"]) is not int or not 1<=node["columns"]<=12):return False
        if "square" in node and type(node["square"]) is not bool:return False
        if "grid_options" in node:
            options=node["grid_options"]
            if not isinstance(options,dict) or not options or set(options)-{"columns","rows"}:return False
            if any(not (type(v) is int and 1<=v<=12 or v==("full" if k=="columns" else "auto")) for k,v in options.items()):return False
            if before.get("type")!="sections" or after.get("type")!="sections" or popup_context(path):return False
        children=node.get("cards")
        return isinstance(children,list) and 1<=len(children)<=100 and all(walk(child,depth+1) for child in children)
    return walk(card,0)

def move_prior_desired(raw,wanted,edit):
    path,target=edit["path"],edit["move"]["path"]
    index,position=edit["index"],edit["move"]["index"]
    source_kind,source=move_parent(raw,path)
    target_kind,destination=move_parent(raw,target)
    if index>=len(source) or position>len(destination) or len(destination)>=100:fail("STATE_CHANGED")
    if source_kind.startswith("stack:") and len(source)<=1:fail("DASHBOARD_FIELD_UNSUPPORTED")
    card=source[index]
    # Cross-context moves require an exact supported card or a known leaf
    # in verified native layouts; retain the complete original object locally.
    if source_kind=="sections":
        if not isinstance(card,dict) or card.get("type")!="grid" or not isinstance(card.get("cards"),list) or len(card["cards"])>100:fail("DASHBOARD_FIELD_UNSUPPORTED")
        span=card.get("column_span",1)
        if type(span) is not int or not 1<=span<=min(parent_node(raw,path[:-1]).get("max_columns",4),parent_node(raw,target[:-1]).get("max_columns",4)):fail("DASHBOARD_FIELD_UNSUPPORTED")
    elif (path[1]!=target[1] or source_kind!=target_kind) and not card_valid(card) and not same_sections_leaf_move(raw,path,target,source_kind,target_kind,card) and not cross_native_leaf_move(raw,path,target,source_kind,target_kind,card) and not cross_native_container_move(raw,path,target,source_kind,target_kind,card):fail("DASHBOARD_FIELD_UNSUPPORTED")
    result={"path":path,"index":index,"move":edit["move"],"source_count":len(source),"target_count":len(destination),"item_sha256":digest(card)}
    # The target list is resolved before removal, not through a stale index.
    # No aliases/cycles exist in JSON configuration; move_valid excludes a
    # destination inside the moved object.
    source_list=array_at(wanted,path)
    target_list=array_at(wanted,target)
    item=source_list.pop(index)
    target_list.insert(position,item)
    after_source,after_target=move_after_paths(edit)
    _,source_check=move_parent(wanted,after_source)
    _,target_check=move_parent(wanted,after_target)
    if source_check is not source_list or target_check is not target_list or digest(target_check[position])!=result["item_sha256"]:fail("WRITE_UNVERIFIED")
    return result

def move_observed(raw,edit):
    after_source,after_target=move_after_paths(edit)
    _,source=move_parent(raw,after_source)
    _,target=move_parent(raw,after_target)
    position=edit["move"]["index"]
    if position>=len(target):fail("WRITE_UNVERIFIED")
    return {"path":edit["path"],"index":edit["index"],"move":edit["move"],"source_count":len(source),"target_count":len(target),"item_sha256":digest(target[position])}


def patch_request(op):
    try:v=json.loads(op["configuration"],object_pairs_hook=pairs)
    except (ValueError,TypeError,RecursionError):fail()
    if not isinstance(v,dict) or set(v)-{"edits","expected_sha256","result_sha256"} or "edits" not in v or not isinstance(v["edits"],list) or not 1<=len(v["edits"])<=6:fail()
    for field in ("expected_sha256","result_sha256"):
        if field in v and (not isinstance(v[field],str) or not HASH.fullmatch(v[field])):fail()
    if "result_sha256" in v and ("expected_sha256" not in v or v["result_sha256"]==v["expected_sha256"]):fail()
    seen=set()
    for edit in v["edits"]:
        if not isinstance(edit,dict):fail()
        if move_shape(edit):
            if len(v["edits"])!=1 or "expected_sha256" not in v or not move_valid(edit):fail()
            continue
        kind=structural_kind(edit)
        if kind is not None:
            if len(v["edits"])!=1 or "expected_sha256" not in v or not structural_path(kind,edit["path"]) or type(edit["index"]) is not int or not 0<=edit["index"]<=100:fail()
            if kind in edit or "replace_"+kind in edit:
                if not structural_valid(kind,edit.get(kind,edit.get("replace_"+kind))):fail()
            elif edit["delete_"+kind] is not True:fail()
            continue
        if set(edit)=={"path","order"}:
            # One reorder per plan; no ambiguous scalar/index changes in same plan.
            if len(v["edits"])!=1 or not array_path_valid(edit["path"]) or not order_valid(edit["order"]):fail()
            if ("card" in edit["path"] or "popup" in edit["path"]) and (not wrapped_reorder_path(edit["path"]) or "expected_sha256" not in v):fail()
            continue
        if set(edit) not in ({"path","value"},{"path","remove"}):fail()
        path=path_valid(edit["path"])
        if (popup_root_path(path) or container_type_path(path) or layout_path(path) or view_option_path(path)) and len(v["edits"])!=1:fail()
        nested=nested_path(path) is not None
        if (choice_path(path) and choice_template(path[-1],edit.get("value")) or text_template_path(path) and template(edit.get("value")) or requires_existing(path) or "card" in path or path[-1] in DISPLAY_FIELDS or path[-1] in ("subtitle","alignment") or visual_field(path[-1])) and "expected_sha256" not in v:fail()
        k=tuple(path)
        if any(k[:len(old)]==old or old[:len(k)]==k for old in seen):fail()
        if "remove" in edit:
            if requires_existing(path) or edit["remove"] is not True or "expected_sha256" not in v or "result_sha256" not in v:fail()
        elif not patch_value(path,edit["value"]):fail()
        seen.add(k)
    return v

def edits(op):return patch_request(op)["edits"]
def parse(op):
    if set(op)!={"action","target","configuration"} or not isinstance(op["target"],str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}",op["target"]) or "-" not in op["target"] or SECRET.search(op["target"]) or not isinstance(op["configuration"],str) or len(op["configuration"])>1500:fail("INVALID_ARGUMENTS")
    edits(op)
    return dict(op)
def load(target,ws):
    rows=ws("lovelace/dashboards/list",{})
    if not isinstance(rows,list):fail("INVALID_UPSTREAM_RESPONSE")
    matches=[r for r in rows if isinstance(r,dict) and r.get("url_path")==target]
    if len(matches)!=1 or matches[0].get("mode")!="storage":fail("DASHBOARD_STORAGE_REQUIRED")
    value=ws("lovelace/config",{"url_path":target})
    if not isinstance(value,dict) or not isinstance(value.get("views"),list):fail("INVALID_UPSTREAM_RESPONSE")
    return value
def digest(value):
    try:raw=json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
    except (TypeError,ValueError,RecursionError):fail("INVALID_UPSTREAM_RESPONSE")
    if len(raw)>1000000:fail("RESPONSE_TOO_LARGE")
    return hashlib.sha256(raw).hexdigest()
def popup_data(card):
    tap=card.get("tap_action") if isinstance(card,dict) else None
    if not isinstance(tap,dict) or tap.get("action")!="fire-dom-event":fail("DASHBOARD_PATH_UNVERIFIED")
    browser=tap.get("browser_mod")
    if not isinstance(browser,dict) or browser.get("service")!="browser_mod.popup":fail("DASHBOARD_PATH_UNVERIFIED")
    data=browser.get("data")
    content=data.get("content") if isinstance(data,dict) else None
    if not isinstance(content,dict) or not isinstance(content.get("type"),str):fail("DASHBOARD_PATH_UNVERIFIED")
    return data

def popup_content(card):
    return popup_data(card)["content"]

def popup_options(card):
    data=popup_data(card)
    result={}
    for field in POPUP_OPTION_FIELDS:
        if field in ("size","initial_style") and "size" in data and "initial_style" in data:continue
        if field in data and popup_option_value(field,data[field]):result[field]=data[field]
    return result

def single_child_card(wrapper):
    """Recognize existing typed single-card wrappers, not arbitrary map paths."""
    if not isinstance(wrapper,dict):return None
    kind=wrapper.get("type")
    if kind!="conditional" and not custom_kind(kind):return None
    child=wrapper.get("card")
    if not isinstance(child,dict):return None
    child_kind=child.get("type")
    if not isinstance(child_kind,str) or not re.fullmatch(r"(?:custom:)?[a-z][a-z0-9_-]{0,99}",child_kind) or SECRET.search(child_kind):return None
    return child

def parent_node(raw,path):
    if not parent_path_valid(path):fail("DASHBOARD_PATH_UNVERIFIED")
    current=raw
    i=0
    while i<len(path):
        if path[i]=="popup":
            current=popup_content(current)
            i+=1
        elif path[i]=="card":
            current=single_child_card(current)
            if current is None:fail("DASHBOARD_PATH_UNVERIFIED")
            i+=1
        else:
            if not isinstance(current,dict) or not isinstance(current.get(path[i]),list) or path[i+1]>=len(current[path[i]]):fail("DASHBOARD_PATH_UNVERIFIED")
            current=current[path[i]][path[i+1]]
            i+=2
    if not isinstance(current,dict):fail("DASHBOARD_PATH_UNVERIFIED")
    return current

def container_layout_valid(node):
    """Only properties common to all three native container types are eligible."""
    if not isinstance(node,dict) or not container_type_value(node.get("type")) or set(node)-{"type","cards","title","grid_options","card_mod"}:return False
    children=node.get("cards")
    if not isinstance(children,list) or not 1<=len(children)<=100 or not all(isinstance(child,dict) for child in children):return False
    if "title" in node and (not isinstance(node["title"],str) or len(node["title"])>240):return False
    if "card_mod" in node and not safe_card_mod(node["card_mod"]):return False
    if "grid_options" in node:
        options=node["grid_options"]
        if not isinstance(options,dict) or not options or set(options)-{"columns","rows"}:return False
        if any(not (type(v) is int and 1<=v<=12 or v==("full" if k=="columns" else "auto")) for k,v in options.items()):return False
    return True

def container_layout_node(raw,path):
    current=parent_node(raw,path[:-1])
    common=current
    if layout_path(path):
        if not isinstance(current,dict) or not layout_value(layout_snapshot(current)):fail("DASHBOARD_FIELD_UNSUPPORTED")
        common={k:v for k,v in current.items() if k not in ("columns","square")}
    if not container_layout_valid(common):fail("DASHBOARD_FIELD_UNSUPPORTED")
    for i,token in enumerate(path[:-1]):
        if token=="cards":move_parent(raw,path[:i+1])
        if token=="card" and parent_node(raw,path[:i]).get("type")!="conditional":fail("DASHBOARD_FIELD_UNSUPPORTED")
    if "grid_options" in current and (len(path)!=7 or path[2]!="sections" or path[4]!="cards"):fail("DASHBOARD_FIELD_UNSUPPORTED")
    return current

def view_option_node(raw,path):
    view=parent_node(raw,path[:2])
    if view.get("type") not in (None,"masonry","panel","sidebar","sections") or not view_path(view.get("path")):fail("DASHBOARD_FIELD_UNSUPPORTED")
    if sum(1 for v in raw.get("views",[]) if isinstance(v,dict) and v.get("path")==view["path"])!=1:fail("DASHBOARD_FIELD_UNSUPPORTED")
    if path[-1] not in view or not view_option_value(view[path[-1]]):fail("DASHBOARD_FIELD_UNSUPPORTED")
    if any(k in view and not view_option_value(view[k]) for k in ("subview","show_icon_and_title")):fail("DASHBOARD_FIELD_UNSUPPORTED")
    if view.get("subview") is True:
        if any(k in view for k in ("icon","show_icon_and_title")):fail("DASHBOARD_FIELD_UNSUPPORTED")
        if not any(isinstance(v,dict) and v is not view and v.get("type") in (None,"masonry","panel","sidebar","sections") and view_path(v.get("path")) and v.get("subview",False) is False and v.get("visible",True) is True and sum(1 for other in raw["views"] if isinstance(other,dict) and other.get("path")==v["path"])==1 for v in raw["views"]):fail("DASHBOARD_FIELD_UNSUPPORTED")
    return view

def node(raw,path):
    if view_option_path(path):return view_option_node(raw,path)
    if layout_path(path):return {"container_layout":layout_snapshot(container_layout_node(raw,path))}
    if container_type_path(path):return container_layout_node(raw,path)
    if popup_root_path(path):
        host=parent_node(raw,path[:-2])
        data=popup_data(host)
        if not card_valid(data["content"]):fail("DASHBOARD_FIELD_UNSUPPORTED")
        return data
    if popup_option_path(path):
        host=parent_node(raw,path[:-2])
        data=popup_data(host)
        field=path[-1]
        if field not in popup_options(host):fail("DASHBOARD_FIELD_UNSUPPORTED")
        return data
    if section_layout_path(path):
        view=parent_node(raw,path[:2])
        current=view.get("header") if header_option_path(path) else parent_node(raw,path[:-1])
        if not isinstance(current,dict) or view.get("type")!="sections" or path[-1] not in current or path[-1]=="column_span" and current.get("type")!="grid":fail("DASHBOARD_FIELD_UNSUPPORTED")
        return current
    nested=nested_path(path)
    if nested is not None:
        prefix,suffix=nested
        current=parent_node(raw,prefix)
        if grid_leaf_path(path):
            view=parent_node(raw,prefix[:2])
            section=parent_node(raw,prefix[:4])
            card_type=current.get("type")
            if view.get("type")!="sections" or section.get("type")!="grid" or not isinstance(card_type,str) or not re.fullmatch(r"(?:custom:)?[a-z][a-z0-9_-]{0,99}",card_type) or SECRET.search(card_type):fail("DASHBOARD_FIELD_UNSUPPORTED")
        elif not custom_kind(current.get("type")):fail("DASHBOARD_FIELD_UNSUPPORTED")
        for key in suffix[:-1]:
            if not isinstance(current,dict) or not isinstance(current.get(key),dict):fail("DASHBOARD_FIELD_UNSUPPORTED")
            current=current[key]
        if suffix[-1] not in current or not nested_value(path,current[suffix[-1]]):fail("DASHBOARD_FIELD_UNSUPPORTED")
        return current
    current=parent_node(raw,path[:-1])
    field=path[-1];card=current.get("type")
    if not isinstance(card,str):card=None
    # Presentation data on an existing custom card uses the common grammar.
    # Known native options keep their existing typed validators.
    if field not in FIELDS and visual_field(field):
        if not custom_kind(card):fail("DASHBOARD_FIELD_UNSUPPORTED")
        return current
    if field in DISPLAY_FIELDS and card not in DISPLAY_FIELDS[field] and not (custom_kind(card) and visual_field(field)):fail("DASHBOARD_FIELD_UNSUPPORTED")
    if choice_path(path) and choice_template(field,current.get(field)) and not choice_kind(card,field):fail("DASHBOARD_FIELD_UNSUPPORTED")
    if title_template_path(path) and template(current.get(field)) and card!="custom:mushroom-title-card":fail("DASHBOARD_FIELD_UNSUPPORTED")
    if field in ("subtitle","alignment") and (card!="custom:mushroom-title-card" or field not in current):fail("DASHBOARD_FIELD_UNSUPPORTED")
    if field in EXISTING_MUSHROOM_FIELDS and (card not in DISPLAY_FIELDS[field] or field not in current):fail("DASHBOARD_FIELD_UNSUPPORTED")
    if field in NATIVE_CARD_FIELDS and (card not in DISPLAY_FIELDS[field] or field not in current):fail("DASHBOARD_FIELD_UNSUPPORTED")
    if field in ("primary","secondary") and card not in TEMPLATE_CARDS:fail()
    if field in ("icon_color","layout","fill_container","multiline_secondary") and card not in MUSHROOM:fail()
    if field=="entity" and card not in MUSHROOM|{"entity","sensor","tile"}:fail()
    if field=="columns" and card not in ("grid","glance") or field=="square" and card!="grid":fail()
    if field=="heading" and card!="heading":fail()
    if field=="tap_action" and (card not in TAP_CARDS or not entity(current.get("entity"))):fail("DASHBOARD_FIELD_UNSUPPORTED")
    # Existing custom cards may use Card Mod's documented top-level
    # cosmetic style contract. Preserve their entire opaque configuration.
    if field=="card_mod" and card not in MOD_CARDS and not (isinstance(card,str) and re.fullmatch(r"custom:[a-z0-9][a-z0-9_-]{0,99}",card) and not SECRET.search(card)):fail("DASHBOARD_FIELD_UNSUPPORTED")
    return current
def array_at(raw,path):
    current=parent_node(raw,path[:-1])
    if not isinstance(current.get(path[-1]),list):fail("DASHBOARD_PATH_UNVERIFIED")
    items=current[path[-1]]
    if not all(isinstance(item,dict) for item in items):fail("DASHBOARD_FIELD_UNSUPPORTED")
    return items

def patch_candidates_page(raw,offset=0,limit=40):
    """Stable bounded pages of eligible existing paths, never a write grant."""
    if type(offset) is not int or not 0<=offset<=4000 or type(limit) is not int or not 1<=limit<=40:fail("INVALID_ARGUMENTS")
    items=[]
    visited=0
    eligible=0
    more=False
    scan_limited=False
    def add(path,kind):
        nonlocal eligible,more
        if more:return
        try:
            path_valid(path)
            current=node(raw,path)
            field=path[-1]
            if field not in current:return
            if not patch_value(path,current[field]):return
            if kind not in ("visual_leaf","popup_content","popup_option") and field in DISPLAY_FIELDS and not display_consistent(current,{field}):return
        except BridgeError:return
        eligible+=1
        if eligible<=offset:return
        if len(items)==limit:
            more=True
            return
        items.append({"path":path,"kind":kind})
    def walk(card,path):
        nonlocal visited,scan_limited
        if more or not isinstance(card,dict):return
        if visited>=1000 or len(path)>14:
            scan_limited=True
            return
        visited+=1
        for field in sorted(FIELDS):
            if field in card:add(path+[field],"typed_field")
        if container_type_path(path+["type"]):
            add(path+["type"],"typed_field")
            add(path+["container_layout"],"typed_field")
        if len(path)==2:
            for field in ("subview","show_icon_and_title"):
                if field in card:add(path+[field],"typed_field")
        for field in ("max_columns","column_span","dense_section_placement"):
            candidate=path+[field]
            if field in card and section_layout_path(candidate) and section_layout_valid(parent_node(raw,path[:2])):add(candidate,"section_layout")
        if len(path)==2 and card.get("type")=="sections" and section_layout_valid(card):
            for field in ("layout","badges_position"):add(path+["header",field],"section_layout")
        for field in ("columns","rows"):
            candidate=path+["grid_options",field]
            if grid_leaf_path(candidate):add(candidate,"grid_leaf")
        if custom_kind(card.get("type")):
            # Traverse only existing bounded presentation maps, not opaque
            # custom configuration or arrays.
            from visual_data import dashboard_visual_leaf_root, visual_inner
            for field in sorted(card):
                if field not in FIELDS and visual_field(field):
                    add(path+[field],"visual_field")
                    if dashboard_visual_leaf_root(field) and isinstance(card[field],dict):
                        # Discover individual safe leaves even when the map as
                        # a whole is not eligible. The actual edit still
                        # passes node(), path_valid() and nested_value().
                        budget=48
                        def leaves(value,parts):
                            nonlocal budget,scan_limited
                            if more:return
                            if budget<=0:
                                scan_limited=True;return
                            budget-=1
                            if isinstance(value,dict):
                                if len(parts)>=4:
                                    if value:scan_limited=True
                                    return
                                for key in sorted(k for k in value if visual_inner(k)):
                                    if budget<=0:
                                        scan_limited=True;break
                                    leaves(value[key],parts+[key])
                            elif len(parts)>=2 and visual_leaf_value(value):
                                add(path+parts,"visual_leaf")
                        leaves(card[field],[field])
        if len(path)>=2 and (path[-2]=="cards" or path[-1]=="card"):
            try:content=popup_content(card)
            except BridgeError:content=None
            if content is not None:
                for field in POPUP_OPTION_FIELDS:add(path+["popup_options",field],"popup_option")
                add(path+["popup_root","content"],"popup_content")
                walk(content,path+["popup"])
        child=single_child_card(card)
        if child is not None:walk(child,path+["card"])
        for key in (("views",) if not path else ("cards","sections","badges")):
            children=card.get(key)
            if isinstance(children,list):
                if len(children)>1000:scan_limited=True
                for i,child in enumerate(children[:1000]):
                    if more:break
                    if visited>=1000:
                        scan_limited=True
                        break
                    walk(child,path+[key,i])
    walk(raw,[])
    next_offset=offset+len(items) if more and offset+len(items)<=4000 else None
    if more and next_offset is None:scan_limited=True
    return ({"scope":"validated_existing_dashboard_fields","items":items,"truncated":more or scan_limited},
            {"offset":offset,"limit":limit,"next_offset":next_offset,"scan_limited":scan_limited})

# Fixed vocabulary and counts only: no raw template values, IDs or arbitrary keys.
TEMPLATE_COVERAGE_FIELDS={"custom:mushroom-template-card":["primary","secondary","icon","color","badge_icon","badge_text","badge_color"],"custom:mushroom-legacy-template-card":["primary","secondary","icon","icon_color","badge_icon","badge_color"],"custom:mushroom-title-card":["title","subtitle"],"markdown":["content"]}
def dashboard_template_coverage(raw):
    rows={}
    visited=0
    truncated=False
    def walk(card,path):
        nonlocal visited,truncated
        if not isinstance(card,dict):return
        if visited>=1000 or len(path)>14:
            truncated=True
            return
        visited+=1
        kind=card.get("type")
        for field in TEMPLATE_COVERAGE_FIELDS.get(kind,[]) if isinstance(kind,str) else []:
            if field not in card:continue
            value=card[field]
            row=rows.setdefault((kind,field),{"card_type":kind,"field":field,"literal_eligible":0,"template_eligible":0,"template_unsupported":0,"other_unsupported":0})
            templated=isinstance(value,str) and any(marker in value for marker in ("{{","{%","{#"))
            eligible=False
            candidate=path+[field]
            try:
                path_valid(candidate)
                current=node(raw,candidate)
                eligible=field in current and patch_value(candidate,current[field])
            except BridgeError:pass
            category=("template_eligible" if eligible else "template_unsupported") if templated else ("literal_eligible" if eligible else "other_unsupported")
            row[category]+=1
        if len(path)>=2 and (path[-2]=="cards" or path[-1]=="card"):
            try:content=popup_content(card)
            except BridgeError:content=None
            if content is not None:walk(content,path+["popup"])
        child=single_child_card(card)
        if child is not None:walk(child,path+["card"])
        for key in (("views",) if not path else ("cards","sections","badges")):
            children=card.get(key)
            if isinstance(children,list):
                if len(children)>1000:truncated=True
                for i,child in enumerate(children[:1000]):
                    if visited>=1000:
                        truncated=True
                        break
                    walk(child,path+[key,i])
    walk(raw,[])
    return {"scope":"known_dashboard_template_fields","visited_nodes":visited,"truncated":truncated,"items":[rows[key] for key in sorted(rows)]}

def patch_candidates(raw):
    return patch_candidates_page(raw)[0]

def prior_and_desired(op,raw):
    prior={"sha256":digest(raw),"values":[]}
    request=patch_request(op)
    if "expected_sha256" in request and request["expected_sha256"]!=prior["sha256"]:fail("STATE_CHANGED")
    wanted=copy.deepcopy(raw)
    touched={}
    layouts=set()
    for edit in request["edits"]:
        path=edit["path"]
        if move_shape(edit):
            prior["values"].append(move_prior_desired(raw,wanted,edit))
            continue
        kind=structural_kind(edit)
        if kind is not None:
            original=array_at(raw,path)
            index=edit["index"]
            count=len(original)
            adding=kind in edit
            replacing="replace_"+kind in edit
            if count>100:fail("DASHBOARD_FIELD_UNSUPPORTED")
            if kind=="card":
                parent=parent_node(raw,path[:-1])
                # Keep native panel cardinality and nonempty stack content.
                if parent.get("type")=="panel" and (count!=1 or not replacing):fail("DASHBOARD_FIELD_UNSUPPORTED")
                if parent.get("type") in ("grid","horizontal-stack","vertical-stack") and not adding and not replacing and count<=1:fail("DASHBOARD_FIELD_UNSUPPORTED")
            columns=validate_structural_parent(raw,path,kind)
            backup={"path":path,"index":index,"count":count}
            new=edit.get(kind,edit.get("replace_"+kind))
            if kind=="section" and new is not None and new.get("column_span",1)>columns:fail("DASHBOARD_FIELD_UNSUPPORTED")
            if kind=="view":
                if count==0:fail("DASHBOARD_FIELD_UNSUPPORTED")
                if not view_shift_safe(original,index,adding,replacing):fail("DASHBOARD_FIELD_UNSUPPORTED")
                if not adding and not replacing and count<=1:fail("DASHBOARD_FIELD_UNSUPPORTED")
                if new is not None and any(i!=index or not replacing for i,v in enumerate(original) if v.get("path")==new["path"]):fail("STATE_CHANGED")
            if adding:
                if index>count or count>=100:fail("STATE_CHANGED")
                array_at(wanted,path).insert(index,copy.deepcopy(new))
            else:
                if index>=count:fail("STATE_CHANGED")
                if not structural_valid(kind,original[index]):fail("DASHBOARD_FIELD_UNSUPPORTED")
                if kind=="section" and original[index].get("column_span",1)>columns:fail("DASHBOARD_FIELD_UNSUPPORTED")
                if kind=="view" and replacing and original[index]["path"]!=new["path"]:fail("DASHBOARD_FIELD_UNSUPPORTED")
                if kind=="view" and not replacing and any(i!=index and v.get("path")==original[index]["path"] for i,v in enumerate(original)):fail("DASHBOARD_FIELD_UNSUPPORTED")
                backup[kind]=copy.deepcopy(original[index])
                if replacing:array_at(wanted,path)[index]=copy.deepcopy(new)
                else:del array_at(wanted,path)[index]
            prior["values"].append(backup)
            continue
        if "order" in edit:
            if wrapped_reorder_path(path):
                parent=parent_node(raw,path[:-1])
                if parent.get("type") not in ("grid","horizontal-stack","vertical-stack"):fail("DASHBOARD_FIELD_UNSUPPORTED")
            original=array_at(raw,path)
            order=edit["order"]
            if len(original)!=len(order):fail("STATE_CHANGED")
            if path==["views"]:
                # Preserve index-derived navigation and reject ambiguous paths.
                paths=[item.get("path") for item in original]
                if any(i!=source and (not view_path(paths[source]) or paths.count(paths[source])!=1) for i,source in enumerate(order)):fail("DASHBOARD_FIELD_UNSUPPORTED")
            prior["values"].append({"path":path,"present":True,"order":inverse_order(order)})
            array_at(wanted,path)[:]=[copy.deepcopy(original[i]) for i in order]
            continue
        field=path[-1];original=node(raw,path);nested=nested_path(path) is not None
        if section_layout_path(path):layouts.add(tuple(path[:2]))
        if not nested and not popup_root_path(path) and not popup_option_path(path) and field in DISPLAY_FIELDS:touched.setdefault(tuple(path[:-1]),set()).add(field)
        present=field in original
        if choice_path(path) and (choice_template(field,original.get(field)) or choice_template(field,edit.get("value"))):
            if not choice_kind(original.get("type"),field) or not present or "expected_sha256" not in request or "remove" in edit:fail("DASHBOARD_FIELD_UNSUPPORTED")
        if text_template_path(path) and (template(original.get(field)) or template(edit.get("value"))):
            if (original.get("type") not in TEMPLATE_CARDS if field in ("primary","secondary") else original.get("type")!="custom:mushroom-title-card") or not present or "expected_sha256" not in request or "remove" in edit:fail("DASHBOARD_FIELD_UNSUPPORTED")
        if requires_existing(path) and not present or present and not patch_value(path,original[field]):fail("DASHBOARD_FIELD_UNSUPPORTED")
        if not grid_leaf_path(path) and (nested or field not in FIELDS) and present and "value" in edit and type(original[field]) is not type(edit["value"]):fail("DASHBOARD_FIELD_UNSUPPORTED")
        prior["values"].append({"path":path,"present":present,**({"value":original[field]} if present else {})})
        if "remove" in edit:
            if not present:fail("STATE_CHANGED")
            del node(wanted,path)[field]
        elif layout_path(path):
            # Replace the complete layout, preserving children and common properties.
            container=container_layout_node(wanted,path)
            container.pop("columns",None)
            container.pop("square",None)
            container.update(edit["value"])
            container_layout_node(wanted,path)
        else:node(wanted,path)[field]=edit["value"]
        if view_option_path(path):view_option_node(wanted,path)
    for path in layouts:
        if not section_layout_valid(parent_node(raw,list(path))) or not section_layout_valid(parent_node(wanted,list(path))):fail("DASHBOARD_FIELD_UNSUPPORTED")
    for path,fields in touched.items():
        if not display_consistent(parent_node(raw,list(path)),fields) or not display_consistent(parent_node(wanted,list(path)),fields):fail("DASHBOARD_FIELD_UNSUPPORTED")
    if len(json.dumps(prior,ensure_ascii=True,separators=(",",":")))>2000:fail()
    wanted_hash=digest(wanted)
    if wanted_hash==prior["sha256"]:fail("CONFIG_NO_CHANGE")
    if "result_sha256" in request and wanted_hash!=request["result_sha256"]:fail("STATE_CHANGED")
    return prior,wanted
def inspect(op,ws):
    prior,_=prior_and_desired(op,load(op["target"],ws));return prior
def verify(op,evidence,ws):
    expected=evidence.get("sha256")
    raw=load(op["target"],ws)
    request=patch_request(op)
    if not isinstance(expected,str) or digest(raw)!=expected or ("result_sha256" in request and expected!=request["result_sha256"]):fail("WRITE_UNVERIFIED")
    values=[]
    for edit in edits(op):
        path=edit["path"]
        if move_shape(edit):
            values.append(move_observed(raw,edit))
            continue
        kind=structural_kind(edit)
        if kind is not None:
            items=array_at(raw,path)
            index=edit["index"]
            value={"path":path,"index":index,"count":len(items)}
            if kind in edit or "replace_"+kind in edit:
                item=edit.get(kind,edit.get("replace_"+kind))
                if index>=len(items) or digest(items[index])!=digest(item):fail("WRITE_UNVERIFIED")
                value[kind]=item
            else:value["deleted"]=True
            values.append(value)
            continue
        if "order" in edit:
            # Whole-config digest above proves the exact permutation result.
            if len(array_at(raw,path))!=len(edit["order"]):fail("WRITE_UNVERIFIED")
            values.append({"path":path,"order":edit["order"]})
            continue
        n=node(raw,path)
        if "remove" in edit:
            if path[-1] in n:fail("WRITE_UNVERIFIED")
            values.append({"path":path,"present":False})
        else:
            if path[-1] not in n or digest(n[path[-1]])!=digest(edit["value"]):fail("WRITE_UNVERIFIED")
            values.append({"path":path,"value":n[path[-1]]})
    return {"sha256":expected,"values":values}
def dispatch(op,prior,ws,receipt,retry):
    fresh,wanted=prior_and_desired(op,load(op["target"],ws))
    if prior!=fresh:fail("STATE_CHANGED")
    expected=digest(wanted)
    ws("lovelace/config/save",{"url_path":op["target"],"config":wanted})
    evidence={"accepted":True,"sha256":expected}
    receipt(evidence)
    return "done",retry(lambda:verify(op,evidence,ws))
