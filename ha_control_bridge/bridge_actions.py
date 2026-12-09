"""Opt-in local-owner-approved Bridge operations. No arbitrary service or shell."""
import copy
import hmac
import json
import math
import os
import re
import secrets
import threading
import time
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError, URLError
from bridge import BridgeError, read_core, BASE, NoRedirect, ALL_ENTITY
from extended_read import safe_text, REDACTED

RULES={
    "number.set_value":"number","input_number.set_value":"number",
    "select.select_option":"option","input_select.select_option":"option",
    "climate.set_temperature":"temperature","climate.set_hvac_mode":"hvac_mode",
    "switch.turn_on":"none","switch.turn_off":"none",
    "input_boolean.turn_on":"none","input_boolean.turn_off":"none",
    "light.turn_on":"none","light.turn_off":"none","fan.turn_on":"none","fan.turn_off":"none",
}
ID=re.compile(r"[a-f0-9]{32}\Z")
MAX_PLANS=30
TTL=300

def write_scope(value):
    if not isinstance(value,list) or len(value)>100 or any(not isinstance(v,str) or not ALL_ENTITY.fullmatch(v) or safe_text(v)==REDACTED or not any(v.startswith(s.split(".")[0]+".") for s in RULES) for v in value) or len(set(value))!=len(value):
        raise BridgeError("INVALID_WRITE_SCOPE")
    return frozenset(value)

def operation(settings,args,read=read_core):
    if not settings.get("writes_enabled"):
        raise BridgeError("WRITE_DISABLED")
    if not isinstance(args,dict) or set(args)-{"entity_id","service","value"} or not {"entity_id","service"}<=set(args):
        raise BridgeError("INVALID_ARGUMENTS")
    entity,service=args["entity_id"],args["service"]
    approved_scope = settings.get("write_scope")=="approved" and settings.get("read_scope")=="all"
    if (not isinstance(entity,str) or not ALL_ENTITY.fullmatch(entity) or safe_text(entity)==REDACTED
            or (not approved_scope and entity not in settings["write_entities"])
            or not isinstance(service,str) or service not in RULES or not entity.startswith(service.split(".")[0]+".")):
        raise BridgeError("OPERATION_NOT_ALLOWED")
    row=read("states/"+entity)
    if not isinstance(row,dict) or row.get("entity_id")!=entity or not isinstance(row.get("state"),str) or row["state"] in {"unknown","unavailable"}:
        raise BridgeError("STATE_UNAVAILABLE")
    attrs=row.get("attributes",{})
    if not isinstance(attrs,dict):
        raise BridgeError("STATE_UNAVAILABLE")
    kind=RULES[service]; value=args.get("value"); prior=row["state"];data={"entity_id":entity}
    numeric=lambda v:type(v) in (int,float) and -1e12<=v<=1e12 and math.isfinite(v)
    if kind in {"number","temperature"}:
        low=attrs.get("min_temp" if kind=="temperature" else "min")
        high=attrs.get("max_temp" if kind=="temperature" else "max")
        step=attrs.get("target_temp_step" if kind=="temperature" else "step")
        if not numeric(value) or not numeric(low) or not numeric(high) or not low<=value<=high or (numeric(step) and step>0 and abs((value-low)/step-round((value-low)/step))>1e-6):
            raise BridgeError("INVALID_VALUE")
        try: prior=attrs.get("temperature") if kind=="temperature" else float(prior)
        except (ValueError,TypeError):raise BridgeError("STATE_UNAVAILABLE") from None
        if not numeric(prior):raise BridgeError("STATE_UNAVAILABLE")
        data["temperature" if kind=="temperature" else "value"]=value
    elif kind in {"option","hvac_mode"}:
        options=attrs.get("options" if kind=="option" else "hvac_modes")
        if not isinstance(value,str) or not isinstance(options,list) or value not in options or safe_text(value)==REDACTED or safe_text(prior)==REDACTED:
            raise BridgeError("INVALID_VALUE")
        data[kind]=value
    else:
        if "value" in args or prior not in {"on","off"}:raise BridgeError("INVALID_VALUE")
        value="on" if service.endswith(".turn_on") else "off"
    return {"entity_id":entity,"service":service,"kind":kind,"prior":prior,"desired":value,"data":data}

def write_core(op,token=None,opener=None):
    service=op["service"]
    if service not in RULES:raise BridgeError("OPERATION_NOT_ALLOWED")
    token=os.environ.get("SUPERVISOR_TOKEN") if token is None else token
    if not token:raise BridgeError("SUPERVISOR_TOKEN_MISSING")
    req=Request(BASE+"services/"+service.replace(".","/"),data=json.dumps(op["data"],allow_nan=False).encode(),method="POST",
        headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"})
    opener=opener or build_opener(ProxyHandler({}),NoRedirect())
    try:
        with opener.open(req,timeout=8) as response:
            if not 200<=response.status<300:raise BridgeError("WRITE_UNVERIFIED")
    except (HTTPError,URLError,TimeoutError,OSError):
        raise BridgeError("WRITE_UNVERIFIED") from None

class Plans:
    def __init__(self,clock=time.time):
        self.clock=clock; self.lock=threading.RLock(); self.rows={}
    def _row(self,id):
        if not isinstance(id,str) or not ID.fullmatch(id) or id not in self.rows:raise BridgeError("PLAN_NOT_FOUND")
        row=self.rows[id]
        if row["stage"] in {"pending","approved"} and row["expires"]<=self.clock():row["stage"]="expired"
        return row
    def _safe(self,row):
        result={k:copy.deepcopy(v) for k,v in row.items() if k!="nonce"}
        if result["operation"].get("kind")=="yaml":
            result["operation"].pop("prior",None);result["operation"].pop("desired",None)
        elif result["operation"].get("kind")=="managed_file":
            import managed_files
            result["operation"]=managed_files.public_operation(result["operation"])
        return result
    def prepare(self,settings,args,read=read_core):
        op=operation(settings,args,read)
        return self._save(op)
    def prepare_yaml(self,settings,args,restore=False):
        import yaml_editor
        op=(yaml_editor.restore_operation if restore else yaml_editor.operation)(settings,args)
        return self._save(op)
    def prepare_managed(self,settings,args,restore=False):
        import managed_files
        op=(managed_files.restore_operation if restore else managed_files.operation)(settings,args)
        return self._save(op)
    def _save(self,op):
        with self.lock:
            for id in list(self.rows):
                row=self._row(id)
                if row["stage"] in {"expired","done","failed","acknowledged_uncertain"} and row["expires"]+TTL<self.clock():del self.rows[id]
            if any(r["stage"] in {"running","uncertain"} for r in self.rows.values()):raise BridgeError("PLAN_BLOCKED")
            if len(self.rows)>=MAX_PLANS:raise BridgeError("PLAN_LIMIT")
            row={"id":secrets.token_hex(16),"nonce":secrets.token_urlsafe(32),"stage":"pending","expires":int(self.clock())+TTL,"operation":op}
            self.rows[row["id"]]=row
            return self._safe(row)
    def status(self,id):
        with self.lock:return self._safe(self._row(id))
    def local_pending(self):
        with self.lock:
            return [copy.deepcopy(r) for id in self.rows if (r:=self._row(id))["stage"] in {"pending","uncertain"}]
    def local_decision(self,id,nonce,decision):
        with self.lock:
            row=self._row(id)
            if not isinstance(nonce,str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",nonce) or not hmac.compare_digest(nonce,row["nonce"]):raise BridgeError("CONFIRMATION_REQUIRED")
            if row["stage"]=="pending" and decision in {"approve","reject"}:
                row["stage"]="approved" if decision=="approve" else "failed"
            elif row["stage"]=="uncertain" and decision=="acknowledge":
                row["stage"]="acknowledged_uncertain"
            else:raise BridgeError("PLAN_CONSUMED")
            row["nonce"]=secrets.token_urlsafe(32)
            return self._safe(row)
    def execute(self,settings,id,read=read_core,write=write_core):
        with self.lock:
            row=self._row(id)
            if row["stage"]=="done":return self._safe(row)
            if row["stage"]!="approved":raise BridgeError("CONFIRMATION_REQUIRED")
            if any(r["stage"] in {"running","uncertain"} for r in self.rows.values()):raise BridgeError("PLAN_BLOCKED")
            op=copy.deepcopy(row["operation"])
            row["stage"]="running"
        stage="failed"
        try:
            if op["kind"] in {"yaml","managed_file"}:
                import yaml_editor
                import managed_files
                editor=yaml_editor if op["kind"]=="yaml" else managed_files
                if row["expires"]<=self.clock():raise BridgeError("PLAN_EXPIRED")
                stage="uncertain"
                observed=editor.apply(settings,op,id)
                stage="done"
                with self.lock:row["observed"]=observed
                return {**self._safe(row),"stage":stage}
            args={"entity_id":op["entity_id"],"service":op["service"]}
            if op["kind"]!="none":args["value"]=op["desired"]
            if operation(settings,args,read)!=op:raise BridgeError("STATE_CHANGED")
            if row["expires"]<=self.clock():raise BridgeError("PLAN_EXPIRED")
            stage="uncertain"
            write(op)
            observed=read("states/"+op["entity_id"])
            if not isinstance(observed,dict) or observed.get("entity_id")!=op["entity_id"]:raise BridgeError("WRITE_UNVERIFIED")
            try:
                value=float(observed["state"]) if op["kind"]=="number" else observed.get("attributes",{}).get("temperature") if op["kind"]=="temperature" else observed["state"]
            except (KeyError,ValueError,TypeError):raise BridgeError("WRITE_UNVERIFIED") from None
            if value!=op["desired"]:raise BridgeError("WRITE_UNVERIFIED")
            stage="done"
            with self.lock: row["observed"]=value
            return {**self._safe(row),"stage":stage,"observed":value}
        finally:
            with self.lock:
                row["stage"]=stage

PLANS=Plans()
