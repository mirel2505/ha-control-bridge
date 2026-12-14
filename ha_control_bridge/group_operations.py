"""Fixed native group config flow for explicitly supported group types.
No generic flow routing, credentials, preview commands, or member hiding.
"""
import json
import re
import numeric_helpers as numeric
from bridge import BridgeError
from extended_read import SECRET
from lifecycle_operations import name, entry_id, pairs, digest

ACTION="group_create"
ALL_KINDS=("light","switch","binary_sensor")
KINDS=ALL_KINDS+("fan","cover","button","sensor","calendar","event","lock","media_player","notify","valve")
NUMERIC_DOMAINS=("sensor","number","input_number")
NUMERIC_MODES=("min","max","mean","sum","median","range","stdev","product","last","first_available")
FLOW=re.compile(r"[A-Za-z0-9_-]{1,120}\Z")
ENTITY=re.compile(r"[a-z][a-z0-9_]*\.[a-z0-9_]{1,120}\Z")
def fail(code="INVALID_CONFIGURATION"):raise BridgeError(code)
def entity(v):return isinstance(v,str) and ENTITY.fullmatch(v) and not SECRET.search(v)
def config(op):
    try:v=json.loads(op["configuration"],object_pairs_hook=pairs)
    except (ValueError,TypeError,RecursionError):fail()
    keys={"name","entities"}|({"all"} if op["target"] in ALL_KINDS else {"type"} if op["target"]=="sensor" else set())
    if not isinstance(v,dict) or set(v)!=keys or not name(v["name"]) or ("all" in keys and type(v["all"]) is not bool):fail()
    if op["target"]=="sensor" and v["type"] not in NUMERIC_MODES:fail()
    entities=v["entities"]
    domains=NUMERIC_DOMAINS if op["target"]=="sensor" else (op["target"],)
    if not isinstance(entities,list) or not 2<=len(entities)<=20 or any(not entity(e) or e.split(".",1)[0] not in domains for e in entities) or len(set(entities))!=len(entities):fail()
    return v
def parse(op):
    if set(op)!={"action","target","configuration"} or op["action"]!=ACTION or op["target"] not in KINDS or not isinstance(op["configuration"],str) or len(op["configuration"])>1500:fail()
    config(op)
    return dict(op)
def entries(ws):
    rows=ws("config_entries/get",{})
    if not isinstance(rows,list) or len(rows)>50000 or any(not isinstance(r,dict) or not isinstance(r.get("entry_id"),str) or not isinstance(r.get("domain"),str) for r in rows):fail("INVALID_UPSTREAM_RESPONSE")
    result={r["entry_id"]:r for r in rows}
    if len(result)!=len(rows):fail("INVALID_UPSTREAM_RESPONSE")
    return result
def entities(ws):
    rows=ws("config/entity_registry/list",{})
    if not isinstance(rows,list) or len(rows)>50000 or any(not isinstance(r,dict) or not isinstance(r.get("entity_id"),str) for r in rows):fail("INVALID_UPSTREAM_RESPONSE")
    result={r["entity_id"]:r for r in rows}
    if len(result)!=len(rows):fail("INVALID_UPSTREAM_RESPONSE")
    return result
def member_digest(desired,registry):
    members=[]
    for e in desired["entities"]:
        row=registry.get(e)
        if not isinstance(row,dict) or "disabled_by" not in row or row["disabled_by"] is not None or not isinstance(row.get("unique_id"),str) or not isinstance(row.get("platform"),str):fail("REGISTRY_ID_UNVERIFIED")
        members.append({"entity_id":e,"identity":digest([row["platform"],row["unique_id"],row.get("config_entry_id")])})
    return digest(members)
def inspect(op,ws,read=None):
    desired=config(op)
    all_entries=entries(ws)
    groups={k:v for k,v in all_entries.items() if v["domain"]=="group"}
    if any(not isinstance(r.get("title"),str) for r in groups.values()):fail("INVALID_UPSTREAM_RESPONSE")
    if any(r["title"].casefold()==desired["name"].casefold() for r in groups.values()):fail("REGISTRY_NAME_EXISTS")
    result={"count":len(groups),"identity":digest(sorted(groups)),"members_sha256":member_digest(desired,entities(ws))}
    if op["target"]=="sensor":
        if read is None:fail("NUMERIC_STATE_UNVERIFIED")
        unit=numeric.prepare(desired["entities"],read,desired["type"])
        result["unit_sha256"]=digest(unit)
    return result
def verify(op,prior,receipt,ws,read):
    id=receipt.get("entry_id")
    if not entry_id(id):fail("WRITE_UNVERIFIED")
    desired=config(op)
    all_entries=entries(ws)
    row=all_entries.get(id)
    groups={k:v for k,v in all_entries.items() if v["domain"]=="group" and k!=id}
    if not isinstance(row,dict) or row["domain"]!="group" or row.get("title")!=desired["name"] or row.get("state")!="loaded" or len(groups)!=prior["count"] or digest(sorted(groups))!=prior["identity"]:fail("WRITE_UNVERIFIED")
    registry=entities(ws)
    if member_digest(desired,registry)!=prior["members_sha256"]:fail("WRITE_UNVERIFIED")
    candidates=[r for r in registry.values() if r.get("config_entry_id")==id and r.get("platform")=="group" and entity(r.get("entity_id")) and r["entity_id"].startswith(op["target"]+".")]
    if len(candidates)!=1:fail("WRITE_UNVERIFIED")
    e=candidates[0]["entity_id"]
    state=read("states/"+e)
    attrs=state.get("attributes") if isinstance(state,dict) and state.get("entity_id")==e else None
    if not isinstance(attrs,dict) or attrs.get("entity_id")!=desired["entities"]:fail("WRITE_UNVERIFIED")
    if op["target"]=="sensor":
        unit,_=numeric.snapshot(desired["entities"],read)
        if digest(unit)!=prior["unit_sha256"]:fail("WRITE_UNVERIFIED")
        numeric.verify(desired["entities"],e,read,desired["type"],unit)
        return {"entry_id":id,"entity_id":e,"name":desired["name"],"entities":desired["entities"],"membership_verified":True,"numeric_observation_verified":True}
    # Native create-entry confirms exact submitted form. Runtime membership
    # readback is verified; 'all' semantics are not independently evaluated.
    return {"entry_id":id,"entity_id":e,"name":desired["name"],"entities":desired["entities"],"membership_verified":True}
def dispatch(op,prior,ws,send,read,receipt,retry):
    if prior is None or inspect(op,ws,read)!=prior:fail("STATE_CHANGED")
    desired=config(op)
    base="config/config_entries/flow"
    menu=send(base,{"handler":"group"})
    if not isinstance(menu,dict) or menu.get("type")!="menu" or menu.get("handler")!="group" or menu.get("step_id")!="user" or not isinstance(menu.get("flow_id"),str) or not FLOW.fullmatch(menu["flow_id"]) or not isinstance(menu.get("menu_options"),list) or op["target"] not in menu["menu_options"]:fail("GROUP_FLOW_UNSUPPORTED")
    path=base+"/"+menu["flow_id"]
    form=send(path,{"next_step_id":op["target"]})
    schema=form.get("data_schema") if isinstance(form,dict) else None
    fields=set(desired)|{"hide_members"}
    if not isinstance(form,dict) or form.get("flow_id")!=menu["flow_id"] or form.get("handler")!="group" or form.get("type")!="form" or form.get("step_id")!=op["target"] or form.get("errors") not in ({},None) or not isinstance(schema,list) or len(schema)!=len(fields) or any(not isinstance(v,dict) for v in schema) or {v.get("name") for v in schema}!=fields:fail("GROUP_FLOW_UNSUPPORTED")
    # Recheck original identity immediately before the final form submission.
    if inspect(op,ws,read)!=prior:fail("STATE_CHANGED")
    result=send(path,{**desired,"hide_members":False})
    entry=result.get("result") if isinstance(result,dict) else None
    if not isinstance(result,dict) or result.get("type")!="create_entry" or result.get("flow_id")!=menu["flow_id"] or not isinstance(entry,dict) or not entry_id(entry.get("entry_id")) or entry.get("domain")!="group" or entry.get("title")!=desired["name"]:fail("WRITE_UNVERIFIED")
    evidence={"accepted":True,"entry_id":entry["entry_id"]}
    receipt(evidence)
    return "done",retry(lambda:verify(op,prior,evidence,ws,read))
