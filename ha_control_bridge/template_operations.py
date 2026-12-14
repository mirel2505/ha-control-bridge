"""Fixed native Template Binary Sensor creation with generated read-only predicate.
No arbitrary Jinja, actions, credentials, device assignment or generic flow API.
"""
import json
import numeric_helpers as numeric
from bridge import BridgeError
from lifecycle_operations import name, entry_id, pairs, digest
from group_operations import FLOW, entity, entries, entities, member_digest

ACTION="template_create"
SOURCE_DOMAINS=("binary_sensor","switch","light","input_boolean")
def fail(code="INVALID_CONFIGURATION"):raise BridgeError(code)
def config(op):
    try:v=json.loads(op["configuration"],object_pairs_hook=pairs)
    except (ValueError,TypeError,RecursionError):fail()
    keys={"name","source","unit"} if op["target"]=="sensor" else {"name","source","state"}
    if not isinstance(v,dict) or set(v)!=keys or not name(v["name"]) or not entity(v["source"]):fail()
    if op["target"]=="sensor":
        if not v["source"].startswith("sensor.") or not numeric.valid_unit(v["unit"]):fail()
    elif v["source"].split(".")[0] not in SOURCE_DOMAINS or v["state"] not in ("on","off"):fail()
    return v
def parse(op):
    if set(op)!={"action","target","configuration"} or op["action"]!=ACTION or op["target"] not in ("binary_sensor","sensor") or not isinstance(op["configuration"],str) or len(op["configuration"])>1500:fail()
    config(op)
    return dict(op)
def inspect(op,ws,read=None):
    desired=config(op)
    rows={k:v for k,v in entries(ws).items() if v["domain"]=="template"}
    if any(not isinstance(v.get("title"),str) for v in rows.values()):fail("INVALID_UPSTREAM_RESPONSE")
    if any(v["title"].casefold()==desired["name"].casefold() for v in rows.values()):fail("REGISTRY_NAME_EXISTS")
    result={"count":len(rows),"identity":digest(sorted(rows)),"source_sha256":member_digest({"entities":[desired["source"]]},entities(ws))}
    if op["target"]=="sensor":
        if read is None:fail("NUMERIC_STATE_UNVERIFIED")
        unit,_=numeric.snapshot([desired["source"]],read)
        if unit!=desired["unit"]:fail("NUMERIC_UNIT_MISMATCH")
    return result
def verify(op,prior,receipt,ws,read):
    id=receipt.get("entry_id")
    if not entry_id(id):fail("WRITE_UNVERIFIED")
    desired=config(op)
    rows=entries(ws)
    row=rows.get(id)
    other={k:v for k,v in rows.items() if v["domain"]=="template" and k!=id}
    if not isinstance(row,dict) or row["domain"]!="template" or row.get("title")!=desired["name"] or row.get("state")!="loaded" or len(other)!=prior["count"] or digest(sorted(other))!=prior["identity"]:fail("WRITE_UNVERIFIED")
    registry=entities(ws)
    if member_digest({"entities":[desired["source"]]},registry)!=prior["source_sha256"]:fail("WRITE_UNVERIFIED")
    matches=[r["entity_id"] for r in registry.values() if r.get("config_entry_id")==id and r.get("platform")=="template" and entity(r.get("entity_id")) and r["entity_id"].startswith(op["target"]+".")]
    if len(matches)!=1:fail("WRITE_UNVERIFIED")
    e=matches[0]
    if op["target"]=="sensor":
        numeric.verify([desired["source"]],e,read,"mean",desired["unit"])
        return {"entry_id":id,"entity_id":e,"name":desired["name"],"source":desired["source"],"unit":desired["unit"],"numeric_observation_verified":True}
    def state(key):
        row=read("states/"+key)
        if not isinstance(row,dict) or row.get("entity_id")!=key or row.get("state") not in ("on","off"):fail("WRITE_UNVERIFIED")
        return row["state"]
    before=state(desired["source"])
    actual=state(e)
    after=state(desired["source"])
    if before!=after or actual!=("on" if before==desired["state"] else "off"):fail("WRITE_UNVERIFIED")
    return {"entry_id":id,"entity_id":e,"name":desired["name"],"source":desired["source"],"state":desired["state"],"predicate_verified":True}
def dispatch(op,prior,ws,send,read,receipt,retry):
    if prior is None or inspect(op,ws,read)!=prior:fail("STATE_CHANGED")
    desired=config(op)
    base="config/config_entries/flow"
    menu=send(base,{"handler":"template"})
    if not isinstance(menu,dict) or menu.get("type")!="menu" or menu.get("handler")!="template" or menu.get("step_id")!="user" or not isinstance(menu.get("flow_id"),str) or not FLOW.fullmatch(menu["flow_id"]) or not isinstance(menu.get("menu_options"),list) or op["target"] not in menu["menu_options"]:fail("TEMPLATE_FLOW_UNSUPPORTED")
    path=base+"/"+menu["flow_id"]
    form=send(path,{"next_step_id":op["target"]})
    schema=form.get("data_schema") if isinstance(form,dict) else None
    fields={"name","state","device_class","device_id","additional_options"}|({"state_class","unit_of_measurement"} if op["target"]=="sensor" else set())
    if not isinstance(form,dict) or form.get("flow_id")!=menu["flow_id"] or form.get("handler")!="template" or form.get("type")!="form" or form.get("step_id")!=op["target"] or form.get("errors") not in ({},None) or not isinstance(schema,list) or len(schema)!=len(fields) or any(not isinstance(v,dict) for v in schema) or {v.get("name") for v in schema}!=fields:fail("TEMPLATE_FLOW_UNSUPPORTED")
    if inspect(op,ws,read)!=prior:fail("STATE_CHANGED")
    # Entity ID and state come only from the strict grammar above.
    if op["target"]=="sensor":
        payload={"name":desired["name"],"state":"{{ states('"+desired["source"]+"') | float(none) }}"}
        if desired["unit"] is not None:payload["unit_of_measurement"]=desired["unit"]
    else:payload={"name":desired["name"],"state":"{{ is_state('"+desired["source"]+"', '"+desired["state"]+"') }}"}
    result=send(path,payload)
    row=result.get("result") if isinstance(result,dict) else None
    if not isinstance(result,dict) or result.get("type")!="create_entry" or result.get("flow_id")!=menu["flow_id"] or not isinstance(row,dict) or not entry_id(row.get("entry_id")) or row.get("domain")!="template" or row.get("title")!=desired["name"]:fail("WRITE_UNVERIFIED")
    evidence={"accepted":True,"entry_id":row["entry_id"]}
    receipt(evidence)
    return "done",retry(lambda:verify(op,prior,evidence,ws,read))
