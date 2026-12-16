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
    "automation.turn_on":"none","automation.turn_off":"none",
    "humidifier.turn_on":"none","humidifier.turn_off":"none",
    "humidifier.set_humidity":"humidity","fan.set_percentage":"percentage",
    "cover.set_cover_position":"position","cover.set_cover_tilt_position":"tilt_position",
    "climate.set_fan_mode":"fan_mode","climate.set_swing_mode":"swing_mode","climate.set_preset_mode":"preset_mode",
    "water_heater.set_temperature":"temperature","water_heater.set_operation_mode":"operation_mode",
    "fan.set_preset_mode":"preset_mode","humidifier.set_mode":"mode",
    "climate.set_swing_horizontal_mode":"swing_horizontal_mode","climate.set_humidity":"humidity",
    "media_player.volume_set":"volume_level","media_player.volume_mute":"is_volume_muted","media_player.shuffle_set":"shuffle","media_player.repeat_set":"repeat","media_player.select_source":"source","media_player.select_sound_mode":"sound_mode",
}
PERCENT_ATTRS={"humidity":"humidity","percentage":"percentage","position":"current_position","tilt_position":"current_tilt_position"}
MODE_KINDS={"option","hvac_mode","fan_mode","swing_mode","preset_mode","operation_mode","mode","swing_horizontal_mode"}
# New mode adapters require an active device and a restorable advertised prior mode.
ACTIVE_MODE_SERVICES={"fan.set_preset_mode","humidifier.set_mode","climate.set_swing_horizontal_mode"}
ACTIVE_CLIMATE_SERVICES={"climate.set_swing_horizontal_mode","climate.set_humidity"}
ACTIVE_HVAC_STATES={"heat","cool","heat_cool","auto","dry","fan_only"}
MEDIA_FEATURES={"media_player.volume_set":4,"media_player.volume_mute":8,"media_player.shuffle_set":32768,"media_player.repeat_set":262144,"media_player.select_source":2048,"media_player.select_sound_mode":65536}
MEDIA_KINDS={"volume_level","is_volume_muted","shuffle","repeat","source","sound_mode"}
MEDIA_BOOLEAN={"is_volume_muted","shuffle"}
MEDIA_STATES={"on","idle","playing","paused","buffering"}

def media_eligible(service,row):
    state=row.get("state");attrs=row.get("attributes")
    if not isinstance(state,str) or state not in MEDIA_STATES or not isinstance(attrs,dict):return False
    features=attrs.get("supported_features")
    return type(features) is int and 0<=features<2**53 and bool(features & MEDIA_FEATURES[service])

def media_prior(service,row,kind,value):
    if not media_eligible(service,row):raise BridgeError("INVALID_VALUE")
    attrs=row["attributes"];prior=attrs.get(kind)
    if kind in MEDIA_BOOLEAN:
        valid=lambda v:type(v) is bool
    elif kind=="volume_level":
        valid=lambda v:numeric(v) and 0<=v<=1 and abs(v*100-round(v*100))<=1e-6
    elif kind=="repeat":
        valid=lambda v:isinstance(v,str) and v in ("off","all","one")
    else:
        options=attrs.get(kind+"_list")
        if not isinstance(options,list) or not 1<=len(options)<=100:raise BridgeError("INVALID_VALUE")
        valid=lambda v:isinstance(v,str) and 1<=len(v)<=120 and bool(v.strip()) and safe_text(v)==v and v!=REDACTED and v in options
    if not valid(prior) or not valid(value):raise BridgeError("INVALID_VALUE")
    return prior

def active_service_state(service,row):
    state=row.get("state")
    if not isinstance(state,str):return False
    if service in ACTIVE_CLIMATE_SERVICES:return state in ACTIVE_HVAC_STATES
    return state=="on"

def active_mode_prior(row,kind,value):
    attrs=row.get("attributes",{})
    options=attrs.get({"mode":"available_modes","preset_mode":"preset_modes","swing_horizontal_mode":"swing_horizontal_modes"}[kind])
    prior=attrs.get(kind)
    if not isinstance(options,list) or not 1<=len(options)<=100:
        raise BridgeError("INVALID_VALUE")
    if not all(isinstance(v,str) and 1<=len(v)<=120 and bool(v.strip()) and safe_text(v)!=REDACTED and safe_text(v)==v for v in (prior,value)) or prior not in options or value not in options:
        raise BridgeError("INVALID_VALUE")
    return prior

def climate_humidity_prior(row,value):
    attrs=row["attributes"]
    low,high=attrs.get("min_humidity"),attrs.get("max_humidity")
    step=attrs.get("target_humidity_step")
    prior=attrs.get("humidity")
    if not numeric(low) or not numeric(high) or not 0<=low<=high<=100:
        raise BridgeError("INVALID_VALUE")
    if step is not None and (not numeric(step) or step<=0):raise BridgeError("INVALID_VALUE")
    for v in (prior,value):
        if not numeric(v) or int(v)!=v or not low<=v<=high:
            raise BridgeError("INVALID_VALUE")
        if step is not None and abs((v-low)/step-round((v-low)/step))>1e-6:
            raise BridgeError("INVALID_VALUE")
    return prior

def numeric(v):
    return type(v) in (int,float) and -1e12<=v<=1e12 and math.isfinite(v)

def observed_value(row,kind):
    attrs=row.get("attributes",{})
    if not isinstance(attrs,dict):raise BridgeError("STATE_UNAVAILABLE")
    if kind=="number":return float(row["state"])
    if kind=="temperature":return attrs.get("temperature")
    if kind in MEDIA_KINDS:return attrs.get(kind)
    if kind in PERCENT_ATTRS:return attrs.get(PERCENT_ATTRS[kind])
    if kind=="operation_mode":return attrs.get("operation_mode",row["state"])
    if kind in MODE_KINDS and kind not in {"option","hvac_mode"}:return attrs.get(kind)
    return row["state"]

ID=re.compile(r"[a-f0-9]{32}\Z")
MAX_PLANS=30
TTL=300

def write_scope(value):
    if not isinstance(value,list) or len(value)>100 or any(not isinstance(v,str) or not ALL_ENTITY.fullmatch(v) or safe_text(v)==REDACTED or not any(v.startswith(s.split(".")[0]+".") for s in RULES) for v in value) or len(set(value))!=len(value):
        raise BridgeError("INVALID_WRITE_SCOPE")
    return frozenset(value)


# These are exact native HA UI selector shapes, not new service adapters.
# The operation() path has already checked entity-specific bounds/options.
_STATE_SELECTOR_FIELDS={
    "select.select_option":("option",{"hide_states":["unavailable","unknown"]}),
    "input_select.select_option":("option",{"hide_states":["unavailable","unknown"]}),
    "climate.set_hvac_mode":("hvac_mode",{"hide_states":["unavailable","unknown"]}),
    "climate.set_fan_mode":("fan_mode",{"attribute":"fan_mode"}),
    "climate.set_swing_mode":("swing_mode",{"attribute":"swing_mode"}),
    "climate.set_swing_horizontal_mode":("swing_horizontal_mode",{"attribute":"swing_horizontal_mode"}),
    "climate.set_preset_mode":("preset_mode",{"attribute":"preset_mode"}),
    "fan.set_preset_mode":("preset_mode",{"attribute":"preset_mode"}),
    "humidifier.set_mode":("mode",{"attribute":"mode"}),
    "water_heater.set_operation_mode":("operation_mode",{"hide_states":["unavailable","unknown"]}),
    "media_player.select_source":("source",{"attribute":"source"}),
    "media_player.select_sound_mode":("sound_mode",{"attribute":"sound_mode"}),
}

def native_selector_compatibility(service,key,selector,value):
    """Recognize only documented alternate selector shapes for typed adapters."""
    if not isinstance(selector,dict) or len(selector)!=1:return None
    if service=="input_number.set_value" and key=="value":
        config=selector.get("number")
        if (isinstance(config,dict) and set(config)=={"min","max","step","mode"}
                and type(config["min"]) in (int,float) and config["min"]==0
                and type(config["max"]) in (int,float)
                and config["max"] in (9223372036854775807,float(9223372036854775807))
                and type(config["step"]) in (int,float) and config["step"]==0.001
                and config["mode"]=="box"):
            # This exact UI sentinel is not a service payload range. Native HA
            # checks the actual input_number entity limits, as operation() does.
            # NumberSelector coerces the YAML maximum to float on serialization.
            if not numeric(value):raise BridgeError("SERVICE_SCHEMA_CHANGED")
            return "input_number_int64_ui_max_v1"
    if service=="number.set_value" and key=="value" and "text" in selector:
        config=selector["text"]
        if config is None or config=={} or (isinstance(config,dict) and set(config)=={"multiline","multiple"}
                and config["multiline"] is False and config["multiple"] is False):
            if not numeric(value):raise BridgeError("SERVICE_SCHEMA_CHANGED")
            return "number_numeric_text_ui_v1"
    entry=_STATE_SELECTOR_FIELDS.get(service)
    if entry and key==entry[0]:
        config=selector.get("state")
        if isinstance(config,dict) and (config==entry[1] or
                config=={**entry[1],"multiple":False} and config.get("multiple") is False):
            if not isinstance(value,str) or not 1<=len(value)<=120 or not value.strip() or safe_text(value)!=value or value==REDACTED:
                raise BridgeError("SERVICE_SCHEMA_CHANGED")
            return "native_entity_state_ui_v1"
    return None

def ensure_service_available(read,service,data):
    # A native catalog observation is not permission or semantic validation.
    # This gate never extends RULES or exposes upstream metadata.
    if service not in RULES:raise BridgeError("OPERATION_NOT_ALLOWED")
    domain,name=service.split(".",1)
    rows=read("services")
    if not isinstance(rows,list) or len(rows)>5000:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    if any(not isinstance(row,dict) or not isinstance(row.get("domain"),str) for row in rows):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    matches=[row for row in rows if row["domain"]==domain]
    if len(matches)>1:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    if not matches:raise BridgeError("SERVICE_NOT_ADVERTISED")
    services=matches[0].get("services")
    if not isinstance(services,dict) or len(services)>2000:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    if name not in services:raise BridgeError("SERVICE_NOT_ADVERTISED")
    if not isinstance(services[name],dict):raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    from admin_reads import action_schema
    schema=action_schema(services[name])
    # Validate advertised fields against the already approved typed adapter.
    # This never registers or dispatches a previously unknown service.
    if not schema["field_listing_complete"]:raise BridgeError("SERVICE_SCHEMA_UNVERIFIED")
    fields={f["key"]:f for f in schema["fields"]}
    supplied=set(data)-{"entity_id"}
    if any(f["required"] and key not in data for key,f in fields.items()) or fields and not supplied<=set(fields):
        raise BridgeError("SERVICE_SCHEMA_CHANGED")
    if service in MEDIA_FEATURES and (not schema["fields_advertised"] or not supplied<=set(fields)):
        raise BridgeError("SERVICE_SCHEMA_UNVERIFIED")
    compatible={}
    for key in supplied&set(fields):
        field=fields[key];status=field["selector_status"];value=data[key]
        raw=services[name].get("fields",{}).get(key,{})
        if isinstance(raw,dict) and field["required"]:
            tag=native_selector_compatibility(service,key,raw.get("selector"),value)
            if tag is not None:
                compatible[key]=tag
                continue
        if status=="not_advertised":
            if service in MEDIA_FEATURES:raise BridgeError("SERVICE_SCHEMA_UNVERIFIED")
            continue
        if status!="projected":raise BridgeError("SERVICE_SCHEMA_UNVERIFIED")
        kind=field["selector_type"];limits=field["selector_constraints"]
        if kind=="number":
            lo,hi,step=limits.get("min"),limits.get("max"),limits.get("step")
            if not numeric(value) or lo is not None and value<lo or hi is not None and value>hi or numeric(lo) and numeric(step) and step>0 and abs((value-lo)/step-round((value-lo)/step))>1e-6:
                raise BridgeError("SERVICE_SCHEMA_CHANGED")
        elif kind in ("text","select"):
            if not isinstance(value,str) or limits.get("multiple") is True:raise BridgeError("SERVICE_SCHEMA_CHANGED")
        elif service in MEDIA_FEATURES and kind=="boolean" and key in MEDIA_BOOLEAN:
            if type(value) is not bool:raise BridgeError("SERVICE_SCHEMA_CHANGED")
        else:raise BridgeError("SERVICE_SCHEMA_UNVERIFIED")
    if compatible:
        from admin_reads import schema_digest
        return schema_digest({"projection":schema["native_schema_sha256"],"typed_selector_compatibility":compatible})
    return schema["native_schema_sha256"]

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
    elif service in MEDIA_FEATURES:
        prior=media_prior(service,row,kind,value)
        data[kind]=value
    elif service=="climate.set_humidity":
        if not active_service_state(service,row):raise BridgeError("INVALID_VALUE")
        prior=climate_humidity_prior(row,value)
        data[kind]=value
    elif kind in PERCENT_ATTRS:
        low=attrs.get("min_humidity") if kind=="humidity" else 0
        high=attrs.get("max_humidity") if kind=="humidity" else 100
        prior=attrs.get(PERCENT_ATTRS[kind])
        if not numeric(value) or int(value)!=value or not numeric(low) or not numeric(high) or not low<=value<=high or not numeric(prior) or not low<=prior<=high:
            raise BridgeError("INVALID_VALUE")
        step=attrs.get("percentage_step")
        if kind=="percentage" and numeric(step) and step>0 and value!=100 and abs(value/step-round(value/step))>1e-6:
            raise BridgeError("INVALID_VALUE")
        data[kind]=value
    elif service in ACTIVE_MODE_SERVICES:
        if not active_service_state(service,row):raise BridgeError("INVALID_VALUE")
        prior=active_mode_prior(row,kind,value)
        data[kind]=value
    elif kind in MODE_KINDS:
        options=attrs.get("options" if kind=="option" else "operation_list" if kind=="operation_mode" else kind+"s")
        prior=observed_value(row,kind)
        if not isinstance(value,str) or not value or len(value)>120 or not isinstance(options,list) or value not in options or safe_text(value)==REDACTED or safe_text(prior)==REDACTED:
            raise BridgeError("INVALID_VALUE")
        data[kind]=value
    else:
        if "value" in args or prior not in {"on","off"}:raise BridgeError("INVALID_VALUE")
        value="on" if service.endswith(".turn_on") else "off"
    fingerprint=ensure_service_available(read,service,data)
    return {"entity_id":entity,"service":service,"kind":kind,"prior":prior,"desired":value,"data":data,"native_schema_sha256":fingerprint}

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
        self.clock=clock; self.lock=threading.RLock(); self.rows={}; self.system_journal=None; self.scope_change_pending=False
    def _system_row(self,record):
        return {"id":record["id"],"nonce":secrets.token_urlsafe(32),"stage":record["stage"],"expires":record["expires"],
                "operation":record["operation"],**({"observed":record["observed"]} if record["observed"] is not None else {}),"_projected":True}
    def attach_system_journal(self,journal):
        # Startup only: local approvals are never persisted or replayed.
        with self.lock:
            if self.rows or self.system_journal is not None:raise BridgeError("SYSTEM_JOURNAL_UNAVAILABLE")
            journal.recover()
            recovered=[self._system_row(record) for record in journal.unresolved()]
            self.rows.update({r["id"]:r for r in recovered})
            self.system_journal=journal
    def system_enabled(self,settings):
        import system_operations
        return self.system_journal is not None and system_operations.enabled(settings)
    def configuration_action_enabled(self,settings):
        import config_editor
        return (self.system_journal is not None and settings.get("extended_read") is True
                and settings.get("core_reads") is True and config_editor.enabled(settings))
    def system_operation_enabled(self,settings,action):
        from operation_registry import CONFIG_ACTIONS, ACTIONS
        if action=="native_config_patch":return self.configuration_action_enabled(settings)
        return isinstance(action,str) and action in ACTIONS and (
            self.system_enabled(settings) or
            (action in CONFIG_ACTIONS and self.configuration_action_enabled(settings)))
    def prepare_system(self,settings,args,configuration=False):
        import system_operations
        from operation_registry import CONFIG_ACTIONS
        if configuration:
            if not self.configuration_action_enabled(settings):raise BridgeError("WRITE_DISABLED")
        elif not self.system_enabled(settings):raise BridgeError("WRITE_DISABLED")
        args=system_operations.parse(args)
        if args["action"]=="native_config_patch" and not self.configuration_action_enabled(settings):raise BridgeError("WRITE_DISABLED")
        if configuration and args["action"] not in CONFIG_ACTIONS:raise BridgeError("OPERATION_NOT_ALLOWED")
        prior=system_operations.inspect(args)
        return self._save({"kind":"system",**args,"prior":prior})
    def _row(self,id):
        if not isinstance(id,str) or not ID.fullmatch(id):raise BridgeError("PLAN_NOT_FOUND")
        if id not in self.rows:
            if self.system_journal is None:raise BridgeError("PLAN_NOT_FOUND")
            return self._system_row(self.system_journal.status(id))
        row=self.rows[id]
        if row["stage"] in {"pending","approved"} and row["expires"]<=self.clock():row["stage"]="expired"
        return row
    def _safe(self,row):
        result={k:copy.deepcopy(v) for k,v in row.items() if k not in ("nonce","_projected")}
        if row.get("_projected"):return result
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
        if restore:
            with self.lock:
                yaml_editor.verify_retained_restore(args["backup_id"],op,self.system_journal)
                return self._save(op)
        return self._save(op)
    def prepare_managed(self,settings,args,restore=False):
        import managed_files
        op=(managed_files.restore_operation if restore else managed_files.operation)(settings,args)
        with self.lock:
            if managed_files.source_kind(op["path"]) and not self.system_enabled(settings):
                raise BridgeError("SOURCE_FILE_NOT_ALLOWED")
            return self._save(op)
    def prepare_config(self,settings,args,restore=False):
        import config_editor
        op=(config_editor.restore_operation if restore else config_editor.operation)(settings,args)
        return self._save(op)
    def _save(self,op):
        with self.lock:
            if self.scope_change_pending:raise BridgeError("SCOPE_RESTART_REQUIRED")
            for id in list(self.rows):
                row=self._row(id)
                if row["stage"] in {"expired","done","failed","acknowledged_uncertain"} and row["expires"]+TTL<self.clock():del self.rows[id]
            if any(r["stage"] in {"running","uncertain"} for r in self.rows.values()):raise BridgeError("PLAN_BLOCKED")
            if len(self.rows)>=MAX_PLANS:raise BridgeError("PLAN_LIMIT")
            row={"id":secrets.token_hex(16),"nonce":secrets.token_urlsafe(32),"stage":"pending","expires":int(self.clock())+TTL,"operation":op}
            self.rows[row["id"]]=row
            return self._safe(row)
    def _sync_uncertain(self,row):
        # Caller holds the lock. Only an exited executor can have set the
        # in-memory row to uncertain; never demote a live running executor.
        if row["stage"]!="uncertain" or self.system_journal is None:return None
        id=row["id"]
        record=self.system_journal.status(id)
        if record["id"]!=id or record["expires"]!=row["expires"] or record["operation"]!=self._safe(row)["operation"]:
            raise BridgeError("STATE_CHANGED")
        if record["stage"]=="running":
            self.system_journal.mark_uncertain(id)
            record=self.system_journal.status(id)
            if record["id"]!=id or record["expires"]!=row["expires"] or record["operation"]!=self._safe(row)["operation"]:
                raise BridgeError("STATE_CHANGED")
        if record["stage"] in ("done","acknowledged_uncertain"):
            if record["stage"]=="done" and record["observed"] is None:raise BridgeError("WRITE_UNVERIFIED")
            row["stage"]=record["stage"]
            row.pop("observed",None)
            if record["observed"] is not None:row["observed"]=record["observed"]
            row["nonce"]=secrets.token_urlsafe(32)
        elif record["stage"]!="uncertain":raise BridgeError("STATE_CHANGED")
        return record
    def status(self,id,settings=None):
        with self.lock:
            row=self._row(id)
            record=self._sync_uncertain(row) if not self.scope_change_pending else None
            if settings is not None and not self.scope_change_pending and row["stage"]=="uncertain" and row["operation"].get("kind")=="system" and self.system_operation_enabled(settings,row["operation"].get("action")):
                import system_operations
                # Only durable uncertain records can be recovered. No dispatch.
                if record is not None and record["stage"]=="uncertain":
                    try:observed=system_operations.reconcile(record,self.system_journal.receipt(id))
                    except BridgeError:observed=None
                    if observed is not None:
                        self.system_journal.reconcile(id,observed)
                        row["stage"]="done";row["observed"]=observed
                        row["nonce"]=secrets.token_urlsafe(32)
            return self._safe(row)
    def local_pending(self):
        with self.lock:
            return [copy.deepcopy(r) for id in self.rows if (r:=self._row(id))["stage"] in {"pending","approved","uncertain"}]
    def local_approve_selected(self,selection):
        """Approve an explicitly selected set, not a wildcard or execution."""
        if not isinstance(selection,list) or not 2<=len(selection)<=8:raise BridgeError("INVALID_ARGUMENTS")
        with self.lock:
            if self.scope_change_pending:raise BridgeError("SCOPE_RESTART_REQUIRED")
            if any(r["stage"] in ("running","uncertain") for r in self.rows.values()):raise BridgeError("PLAN_BLOCKED")
            chosen=[];ids=set();entities=set()
            for item in selection:
                if not isinstance(item,str) or not re.fullmatch(r"[a-f0-9]{32}:[A-Za-z0-9_-]{43}",item):raise BridgeError("INVALID_ARGUMENTS")
                id,nonce=item.split(":")
                if id in ids or id not in self.rows:raise BridgeError("CONFIRMATION_REQUIRED")
                row=self._row(id)
                if row["stage"]!="pending" or not hmac.compare_digest(nonce,row["nonce"]) or not self.batch_eligible(row):raise BridgeError("CONFIRMATION_REQUIRED")
                entity=row["operation"]["entity_id"]
                if entity in entities:raise BridgeError("INVALID_ARGUMENTS")
                chosen.append(row);ids.add(id);entities.add(entity)
            # All validation and nonce allocation precede every state transition.
            # Approval is atomic in memory; each existing executor still checks
            # its own permissions, expiry and native prior state before dispatch.
            nonces=[secrets.token_urlsafe(32) for row in chosen]
            if any(row["expires"]<=self.clock() for row in chosen):raise BridgeError("CONFIRMATION_REQUIRED")
            for row,nonce in zip(chosen,nonces):
                row["stage"]="approved";row["nonce"]=nonce
            return [self._safe(row) for row in chosen]
    @staticmethod
    def batch_eligible(row):
        op=row["operation"]
        service=op.get("service")
        return (row["stage"]=="pending" and isinstance(service,str) and service in RULES
                and op.get("kind")==RULES[service] and isinstance(op.get("entity_id"),str)
                and op["entity_id"].startswith(service.split(".")[0]+"."))
    def local_decision(self,id,nonce,decision):
        with self.lock:
            row=self._row(id)
            if not isinstance(nonce,str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",nonce) or not hmac.compare_digest(nonce,row["nonce"]):raise BridgeError("CONFIRMATION_REQUIRED")
            if row["stage"]=="pending" and decision in {"approve","reject"}:
                if decision=="approve" and self.scope_change_pending:raise BridgeError("SCOPE_RESTART_REQUIRED")
                row["stage"]="approved" if decision=="approve" else "failed"
            elif row["stage"]=="approved" and decision=="reject":
                row["stage"]="failed"
            elif row["stage"]=="uncertain" and decision=="acknowledge":
                if self.system_journal is not None:
                    self._sync_uncertain(row)
                    if row["stage"]!="uncertain":raise BridgeError("PLAN_CONSUMED")
                    self.system_journal.acknowledge(id)
                elif row["operation"].get("kind")=="system":raise BridgeError("SYSTEM_JOURNAL_UNAVAILABLE")
                row["stage"]="acknowledged_uncertain"
            else:raise BridgeError("PLAN_CONSUMED")
            row["nonce"]=secrets.token_urlsafe(32)
            return self._safe(row)
    def execute(self,settings,id,read=read_core,write=write_core):
        with self.lock:
            if self.scope_change_pending:raise BridgeError("SCOPE_RESTART_REQUIRED")
            row=self._row(id)
            if row["stage"]=="done":return self._safe(row)
            if row["stage"]!="approved":raise BridgeError("CONFIRMATION_REQUIRED")
            if any(r["stage"] in {"running","uncertain"} for r in self.rows.values()):raise BridgeError("PLAN_BLOCKED")
            op=copy.deepcopy(row["operation"])
            row["stage"]="running"
        stage="failed"
        recorded=False
        def begin():
            nonlocal recorded
            if self.system_journal is not None:
                self.system_journal.begin_projected(id,self._safe(row)["operation"],row["expires"])
                recorded=True
        def finish(observed):
            if recorded:self.system_journal.finish(id,"done",observed)
        try:
            if op["kind"]=="system":
                import system_operations
                if not self.system_operation_enabled(settings,op.get("action")):raise BridgeError("WRITE_DISABLED")
                args={k:v for k,v in op.items() if k not in {"kind","prior"}}
                if system_operations.inspect(args)!=op["prior"]:raise BridgeError("STATE_CHANGED")
                if row["expires"]<=self.clock():raise BridgeError("PLAN_EXPIRED")
                self.system_journal.begin(id,args,op['prior'],row['expires'])
                recorded=True
                stage="uncertain"
                if row["expires"]<=self.clock():raise BridgeError("PLAN_EXPIRED")
                final_stage,observed=system_operations.dispatch(args,id,receipt=lambda value:self.system_journal.record_receipt(id,value),prior=op["prior"])
                self.system_journal.finish(id,final_stage,observed)
                stage=final_stage
                with self.lock:row["observed"]=observed
                return {**self._safe(row),"stage":stage}
            if op["kind"] in {"yaml","managed_file","configuration"}:
                import yaml_editor
                import managed_files
                import config_editor
                editor={"yaml":yaml_editor,"managed_file":managed_files,"configuration":config_editor}[op["kind"]]
                if op["kind"]=="managed_file" and managed_files.source_kind(op["path"]) and not self.system_enabled(settings):
                    raise BridgeError("SOURCE_FILE_NOT_ALLOWED")
                if row["expires"]<=self.clock():raise BridgeError("PLAN_EXPIRED")
                begin()
                stage="uncertain"
                if row["expires"]<=self.clock():raise BridgeError("PLAN_EXPIRED")
                observed=editor.apply(settings,op,id)
                finish(observed)
                stage="done"
                with self.lock:row["observed"]=observed
                return {**self._safe(row),"stage":stage}
            args={"entity_id":op["entity_id"],"service":op["service"]}
            if op["kind"]!="none":args["value"]=op["desired"]
            if operation(settings,args,read)!=op:raise BridgeError("STATE_CHANGED")
            if row["expires"]<=self.clock():raise BridgeError("PLAN_EXPIRED")
            begin()
            stage="uncertain"
            if row["expires"]<=self.clock():raise BridgeError("PLAN_EXPIRED")
            write(op)
            observed=read("states/"+op["entity_id"])
            if not isinstance(observed,dict) or observed.get("entity_id")!=op["entity_id"]:raise BridgeError("WRITE_UNVERIFIED")
            if op["service"] in ACTIVE_MODE_SERVICES|ACTIVE_CLIMATE_SERVICES and not active_service_state(op["service"],observed):raise BridgeError("WRITE_UNVERIFIED")
            if op["service"] in MEDIA_FEATURES and not media_eligible(op["service"],observed):raise BridgeError("WRITE_UNVERIFIED")
            try:
                value=observed_value(observed,op["kind"])
            except (KeyError,ValueError,TypeError):raise BridgeError("WRITE_UNVERIFIED") from None
            if (numeric(op["desired"]) and not numeric(value)) or (type(op["desired"]) is bool and type(value) is not bool) or value!=op["desired"]:raise BridgeError("WRITE_UNVERIFIED")
            finish(value)
            stage="done"
            with self.lock: row["observed"]=value
            return {**self._safe(row),"stage":stage,"observed":value}
        finally:
            with self.lock:
                row["stage"]=stage
                if recorded and stage=="uncertain":
                    # If the durable state cannot be updated, the running intent
                    # still survives restart and blocks further writes.
                    try:self.system_journal.mark_uncertain(id)
                    except BridgeError:pass

PLANS=Plans()
