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
        row={"entry_id":"fixture","domain":"demo","state":"loaded","disabled_by":None}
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
