import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
import lifecycle_operations as l

class LifecycleTests(unittest.TestCase):
    def test_create_and_delete_guarded(self):
        rows={}
        refs=[]
        writes=[]
        def ws(cmd,args):
            if cmd=="config/area_registry/list":return list(rows.values())
            if cmd=="config/entity_registry/list":return refs
            if cmd=="config/device_registry/list":return []
            if cmd=="search/related":return {}
            if cmd=="config/area_registry/create":
                writes.append(cmd);rows["room"]={"area_id":"room","name":args["name"]};return rows["room"]
            if cmd=="config/area_registry/delete":
                writes.append(cmd);del rows[args["area_id"]];return None
            raise AssertionError(cmd)
        add=l.parse({"action":"registry_create","target":"area_registry","configuration":'{"name":"Room"}'})
        prior=l.inspect(add,ws)
        receipt=[]
        self.assertEqual(l.dispatch(add,prior,ws,receipt.append,lambda f:f())[1],{"id":"room","exists":True,"name":"Room"})
        delete=l.parse({"action":"registry_delete","target":"area_registry.room"})
        prior=l.inspect(delete,ws)
        refs.append({"area_id":"room"})
        with self.assertRaisesRegex(BridgeError,"REGISTRY_DEPENDENCY_FOUND"):l.dispatch(delete,prior,ws,receipt.append,lambda f:f())
        refs.clear()
        self.assertEqual(l.dispatch(delete,prior,ws,receipt.append,lambda f:f())[1],{"id":"room","exists":False})
        self.assertEqual(len(writes),2)
    def test_integration_enable_disable_and_restart_required(self):
        row={"entry_id":"fixture","domain":"demo","state":"loaded","disabled_by":None,"supports_unload":True,"created_at":1.0}
        restart=False
        def ws(cmd,args):
            if cmd=="config_entries/get_single":return {"config_entry":dict(row)}
            if cmd=="config_entries/disable":
                row.update(disabled_by=args["disabled_by"],state="not_loaded" if args["disabled_by"] else "loaded")
                return {"require_restart":restart}
            raise AssertionError(cmd)
        for action in ("integration_disable","integration_enable"):
            op=l.parse({"action":action,"target":"fixture"})
            self.assertEqual(l.dispatch(op,l.inspect(op,ws),ws,lambda r:None,lambda f:f())[0],"done")
        restart=True
        op={"action":"integration_disable","target":"fixture"}
        self.assertEqual(l.dispatch(op,l.inspect(op,ws),ws,lambda r:None,lambda f:f()),("uncertain",None))
        row.update(domain="http",state="loaded",disabled_by=None)
        with self.assertRaises(BridgeError):l.inspect(op,ws)


    def test_registry_create_metadata_and_static_delete_dependencies(self):
        import json
        areas={};related={};floors={"up":{"floor_id":"up","name":"Up","created_at":1}};labels={"warm":{"label_id":"warm","name":"Warm","created_at":1}}
        def ws(cmd,args):
            if cmd=="config/area_registry/list":return list(areas.values())
            if cmd=="config/floor_registry/list":return list(floors.values())
            if cmd=="config/label_registry/list":return list(labels.values())
            if cmd in ("config/entity_registry/list","config/device_registry/list"):return []
            if cmd=="search/related":return related
            if cmd=="config/area_registry/create":
                areas["room"]={"area_id":"room",**args}
                return areas["room"]
            if cmd=="config/area_registry/delete":
                del areas[args["area_id"]]
                return None
            raise AssertionError(cmd)
        metadata={"icon":"mdi:home","aliases":["Room B","Room A"],"labels":["warm"],"floor_id":"up"}
        op=l.parse({"action":"registry_create","target":"area_registry","configuration":json.dumps({"name":"Room",**metadata})})
        prior=l.inspect(op,ws)
        floors["up"]["name"]="Changed"
        with self.assertRaises(BridgeError):l.dispatch(op,prior,ws,lambda r:None,lambda f:f())
        floors["up"]["name"]="Up"
        observed=l.dispatch(op,prior,ws,lambda r:None,lambda f:f())[1]
        self.assertEqual(observed,{"id":"room","exists":True,"name":"Room","metadata":{**metadata,"aliases":["Room A","Room B"]}})
        delete=l.parse({"action":"registry_delete","target":"area_registry.room"})
        related["automation"]=["automation.demo"]
        with self.assertRaisesRegex(BridgeError,"REGISTRY_DEPENDENCY_FOUND"):l.inspect(delete,ws)
        related.clear()
        prior=l.inspect(delete,ws)
        self.assertEqual(prior["dependency_scope"],l.DEPENDENCY_SCOPE)
        with self.assertRaises(BridgeError):l.dispatch(delete,{**prior,"dependency_scope":"native_assignments_only"},ws,lambda r:None,lambda f:f())
        self.assertEqual(l.dispatch(delete,prior,ws,lambda r:None,lambda f:f())[1],{"id":"room","exists":False})

    def test_extended_creation_rejects_untyped_fields(self):
        import json
        for target,config in (("area_registry",{"name":"Room","picture":"https://example.com"}),("floor_registry",{"name":"Up","level":True}),("label_registry",{"name":"Warm","color":"red"}),("area_registry",{"name":"Room","aliases":["x","x"]}),("area_registry",{"name":"Room","floor_id":"../bad"})):
            with self.assertRaises(BridgeError):l.parse({"action":"registry_create","target":target,"configuration":json.dumps(config)})


    def test_integration_lifecycle_binds_created_identity_and_unload(self):
        row={"entry_id":"fixture","domain":"demo","state":"loaded","disabled_by":None,"supports_unload":True,"created_at":1.0}
        writes=[]
        def ws(cmd,args):
            if cmd=="config_entries/get_single":return {"config_entry":dict(row)}
            if cmd=="config_entries/disable":
                writes.append(args)
                row.update(state="not_loaded",disabled_by="user")
                return {"require_restart":False}
            raise AssertionError(cmd)
        op={"action":"integration_disable","target":"fixture"}
        prior=l.inspect(op,ws)
        self.assertIn("identity",prior)
        row["supports_unload"]=False
        with self.assertRaises(BridgeError):l.dispatch(op,prior,ws,lambda r:None,lambda f:f())
        row["supports_unload"]=True;row["created_at"]=2.0
        with self.assertRaises(BridgeError):l.dispatch(op,prior,ws,lambda r:None,lambda f:f())
        row["created_at"]=1.0
        legacy={k:v for k,v in prior.items() if k!="identity"}
        with self.assertRaises(BridgeError):l.dispatch(op,legacy,ws,lambda r:None,lambda f:f())
        self.assertEqual(writes,[])
        result=l.dispatch(op,prior,ws,lambda r:None,lambda f:f())[1]
        self.assertEqual(result["identity"],prior["identity"])
        self.assertNotIn("identity",l.verify(op,legacy,{"require_restart":False},ws))
