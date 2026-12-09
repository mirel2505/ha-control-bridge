import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
import metadata_editor as m
import config_editor as c

SETTINGS={"writes_enabled":True,"read_scope":"all","write_scope":"approved","config_writes":True}
DASH={"title":"Demo","views":[{"title":"Main","path":"main","cards":[{"type":"entities","entities":["sensor.demo"]}]}]}
CASES=[
 ("dashboard","demo-dashboard",DASH,{**DASH,"title":"Updated"}),
 ("entity_registry","sensor.demo",{"name":None,"icon":None,"area_id":None,"disabled_by":None},{"name":"Demo","icon":"mdi:thermometer","area_id":None,"disabled_by":None}),
 ("device_registry","device_demo",{"name_by_user":None,"area_id":None},{"name_by_user":"Demo","area_id":"room"}),
 ("area_registry","room",{"name":"Room","icon":None},{"name":"Updated","icon":"mdi:home"}),
 ("integration","entry_demo",{"title":"Demo","pref_disable_new_entities":False,"pref_disable_polling":False},{"title":"Updated","pref_disable_new_entities":True,"pref_disable_polling":False}),
 ("supervisor_app","demo_app",{"auto_update":False,"boot":"manual","ingress_panel":False,"watchdog":False},{"auto_update":False,"boot":"auto","ingress_panel":True,"watchdog":True}),
]
def fixture(domain,id,state):
    live=copy.deepcopy(state)
    calls=[]
    def ws(command,args):
        nonlocal live
        calls.append((command,copy.deepcopy(args)))
        if domain=="dashboard":
            if command=="lovelace/dashboards/list":return [{"url_path":id,"mode":"storage"}]
            if command=="lovelace/config":return copy.deepcopy(live)
            if command=="lovelace/config/save":
                assert args["url_path"]==id
                live=copy.deepcopy(args["config"]);return None
        elif domain=="supervisor_app":
            assert command=="supervisor/api"
            if args["method"]=="get":
                return {"slug":id,"state":"started","system_managed":False,"boot_config":"auto","ingress":True,"options":{"token":"synthetic"} ,**live}
            assert args["endpoint"]=="/addons/"+id+"/options"
            live.update(args["data"]);return None
        else:
            key,read,write,_=m.RULES[domain]
            if command==read:
                row={("id" if domain=="device_registry" else key):id,**live,"data":{"token":"synthetic"}}
                return {"config_entry":row} if domain=="integration" else [row] if domain in ("device_registry","area_registry") else row
            if command==write:
                assert args[key]==id
                live.update({k:v for k,v in args.items() if k!=key});return None
        raise AssertionError((command,args))
    return ws,calls
class MetadataEditorTests(unittest.TestCase):
    def test_exact_updates_and_verified_backup_restores_all_six(self):
        for i,(domain,id,old,new) in enumerate(CASES):
            with self.subTest(domain=domain),tempfile.TemporaryDirectory() as tmp:
                backup=Path(tmp);backup.chmod(0o700)
                ws,calls=fixture(domain,id,old)
                def io(d,k,method="GET",value=None,prior=None):
                    if method=="GET":return m.read(d,k,ws)
                    self.assertEqual(method,"POST")
                    return m.update(d,k,prior,value,ws)
                args={"domain":domain,"config_id":id,"operation":"update","configuration":json.dumps(new)}
                op=c.operation(SETTINGS,args,io)
                self.assertEqual(op["prior"],old)
                result=c.apply(SETTINGS,op,f"{i+1:032x}",io,backup)
                self.assertEqual(result["configuration"],new)
                reverse=c.restore_operation(SETTINGS,{"backup_id":result["backup_id"]},io,backup)
                self.assertEqual(c.apply(SETTINGS,reverse,f"{i+10:032x}",io,backup)["configuration"],old)
                self.assertNotIn("synthetic",json.dumps(op))
                for operation in ("create","delete"):
                    with self.assertRaisesRegex(BridgeError,"INVALID_CONFIGURATION"):
                        c.operation(SETTINGS,{"domain":domain,"config_id":id,"operation":operation,**({"configuration":json.dumps(new)} if operation=="create" else {})},io)
    def test_unsafe_dashboard_and_stale_metadata_fail_before_mutation(self):
        with self.assertRaises(BridgeError):
            m.normalize("dashboard","demo-dashboard",{"views":[{"title":"Main","cards":[{"type":"custom:evil"}]}]})
        for d,k,old,new in CASES:
            with self.subTest(domain=d):
                with self.assertRaises(BridgeError):m.normalize(d,k,{**old,"extra":"synthetic"})
                ws,calls=fixture(d,k,new)
                with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):m.update(d,k,old,new,ws)
                self.assertFalse(any("update" in cmd or cmd.endswith("/save") or a.get("method")=="post" for cmd,a in calls))
    def test_supervisor_policy_and_yaml_dashboard_refuse(self):
        ws=Mock(return_value=[{"url_path":"demo-dashboard","mode":"yaml"}])
        with self.assertRaises(BridgeError):m.update("dashboard","demo-dashboard",DASH,{**DASH,"title":"New"},ws)
        self.assertEqual(ws.call_count,1)
        old=CASES[-1][2];new=CASES[-1][3]
        for extra in ({"system_managed":True},{"boot_config":"manual_only"},{"ingress":False}):
            ws=Mock(return_value={"slug":"demo_app","state":"started","system_managed":False,"boot_config":"auto","ingress":True,**old,**extra})
            with self.assertRaises(BridgeError):m.update("supervisor_app","demo_app",old,new,ws)
            self.assertEqual(ws.call_count,1)
        with self.assertRaises(BridgeError):m.target("supervisor_app","self")
if __name__=="__main__":unittest.main()
