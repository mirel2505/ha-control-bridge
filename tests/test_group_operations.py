import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
import group_operations as g

class GroupTests(unittest.TestCase):
    def test_exact_native_flow_and_member_readback(self):
        op=g.parse({"action":"group_create","target":"light","configuration":'{"name":"Room","entities":["light.one","light.two"],"all":false}'})
        rows=[{"entity_id":"light.one","unique_id":"a","platform":"demo","disabled_by":None},{"entity_id":"light.two","unique_id":"b","platform":"demo","disabled_by":None}]
        entries=[]
        calls=[]
        def ws(cmd,args):
            if cmd=="config_entries/get":return entries
            if cmd=="config/entity_registry/list":return rows
            raise AssertionError(cmd)
        def send(path,args):
            calls.append((path,args))
            if len(calls)==1:return {"type":"menu","handler":"group","step_id":"user","flow_id":"flow","menu_options":["light"]}
            if len(calls)==2:return {"type":"form","handler":"group","step_id":"light","flow_id":"flow","errors":{},"data_schema":[{"name":k} for k in ("name","entities","hide_members","all")]}
            entries.append({"entry_id":"group1","domain":"group","title":"Room","state":"loaded"})
            rows.append({"entity_id":"light.room","config_entry_id":"group1","platform":"group"})
            return {"type":"create_entry","flow_id":"flow","result":dict(entries[0])}
        prior=g.inspect(op,ws);receipts=[]
        result=g.dispatch(op,prior,ws,send,lambda p:{"entity_id":"light.room","attributes":{"entity_id":["light.one","light.two"]}},receipts.append,lambda f:f())
        self.assertEqual(result[0],"done")
        self.assertTrue(result[1]["membership_verified"])
        self.assertEqual(calls[-1][1]["hide_members"],False)
        self.assertEqual(receipts,[{"accepted":True,"entry_id":"group1"}])
        with self.assertRaises(BridgeError):g.verify(op,prior,receipts[0],ws,lambda p:{"entity_id":"light.room","attributes":{"entity_id":["light.one"]}})
