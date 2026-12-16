"""Synthetic preflight matrix: no network or native HA service execution."""
import re
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from bridge_actions import (RULES, PERCENT_ATTRS, MODE_KINDS, MEDIA_FEATURES,
    MEDIA_BOOLEAN, _STATE_SELECTOR_FIELDS, operation)

def case(service,kind):
    domain,name=service.split(".")
    entity=domain+".demo"; row={"entity_id":entity,"state":"on","attributes":{}}
    attrs=row["attributes"];args={"entity_id":entity,"service":service};fields={}
    val=None
    def param(key,selector,required=True): fields[key]={"required":required,"selector":selector}
    if kind=="none":
        row["state"]="off" if name=="turn_on" else "on"
        if domain=="light":param("brightness" if name=="turn_on" else "transition",{"number":{"min":0,"max":255}},False)
        if domain=="fan" and name=="turn_on":param("percentage",{"number":{"min":0,"max":100}},False)
        if domain=="automation" and name=="turn_off":param("stop_actions",{"boolean":{}},False)
    elif kind=="number":
        row["state"]="50";attrs.update(min=-100,max=100,step=1);val=51
        param("value",{"text":{"multiline":False,"multiple":False}} if domain=="number" else {"number":{"min":0.0,"max":float(9223372036854775807),"step":.001,"mode":"box"}})
    elif kind=="temperature":
        row["state"]="heat";attrs.update(min_temp=10,max_temp=40,target_temp_step=.5,temperature=20);val=21
        param(kind,{"number":{"min":0,"max":250,"step":.5 if domain=="water_heater" else .1,"mode":"box"}},domain=="water_heater")
    elif service in MEDIA_FEATURES:
        row["state"]="playing";attrs["supported_features"]=MEDIA_FEATURES[service]
        if kind in MEDIA_BOOLEAN:attrs[kind]=False;val=True;param(kind,{"boolean":{}})
        elif kind=="volume_level":attrs[kind]=.4;val=.5;param(kind,{"number":{"min":0,"max":1,"step":.01}})
        elif kind=="repeat":attrs[kind]="off";val="all";param(kind,{"select":{"multiple":False}})
        else:attrs[kind]="A";attrs[kind+"_list"]=["A","B"];val="B";param(kind,{"state":{**_STATE_SELECTOR_FIELDS[service][1],"multiple":False}})
    elif kind in PERCENT_ATTRS:
        attrs[PERCENT_ATTRS[kind]]=50;val=60;lo=30 if service=="climate.set_humidity" else 0;hi=99 if service=="climate.set_humidity" else 100
        attrs.update(min_humidity=lo,max_humidity=hi,percentage_step=1,target_humidity_step=1)
        if domain=="climate":row["state"]="heat"
        param(kind,{"number":{"min":lo,"max":hi}})
    elif kind in MODE_KINDS:
        old,new=("heat","cool") if kind=="hvac_mode" else ("A","B");val=new
        key="options" if kind=="option" else "operation_list" if kind=="operation_mode" else "available_modes" if kind=="mode" else kind+"s"
        attrs[key]=[old,new]
        if kind in ("option","hvac_mode"):row["state"]=old
        else:attrs[kind]=old
        if service=="climate.set_swing_horizontal_mode":row["state"]="heat"
        param(kind,{"state":{**_STATE_SELECTOR_FIELDS[service][1],"multiple":False}})
    else: raise AssertionError(service)
    if kind!="none":args["value"]=val
    settings={"writes_enabled":True,"write_entities":[entity]}
    rows=[{"domain":domain,"services":{name:{"fields":fields}}}]
    def read(path):
        if path=="services":return rows
        if path=="states/"+entity:return row
        raise AssertionError("Unexpected route")
    return settings,args,row,rows,read

class DirectServicePreflightTests(unittest.TestCase):
    def test_all_37_direct_services_and_rejections(self):
        self.assertEqual(len(RULES),37)
        for service,kind in RULES.items():
            settings,args,row,rows,read=case(service,kind)
            with self.subTest(service=service):
                p=operation(settings,args,read)
                self.assertEqual(p["service"],service)
                self.assertRegex(p["native_schema_sha256"],r"^[a-f0-9]{64}$")
                for bad_settings,bad_args,expected in [
                    ({**settings,"writes_enabled":False},args,"WRITE_DISABLED"),
                    ({**settings,"write_entities":[]},args,"OPERATION_NOT_ALLOWED"),
                    (settings,{**args,"value":{"invalid":True}},"INVALID_VALUE")
                ]:
                    with self.assertRaisesRegex(BridgeError,expected):
                        operation(bad_settings,bad_args,read)
                rows[0]["services"].clear()
                with self.assertRaisesRegex(BridgeError,"SERVICE_NOT_ADVERTISED"):
                    operation(settings,args,read)

if __name__=="__main__":
    unittest.main()
