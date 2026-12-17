"""P101 guarded helper patch and non-target collection identity fixtures."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
import helper_operations as h

class HelperPatchTests(unittest.TestCase):
    def setUp(self):
        self.base={"name":"Demo","min":0,"max":100,"step":5,"mode":"box","initial":50,"unit_of_measurement":"C"}
        self.rows={"demo":self.base.copy(),"other":{"name":"Other"}}
        self.writes=[]
        self.op=h.parse({"action":"helper_update","target":"input_number.demo","configuration":json.dumps({"expected":self.base,"changes":{"max":120}})})
    def ws(self,cmd,args):
        if cmd=="input_number/list":return [{"id":k,**v} for k,v in self.rows.items()]
        if cmd=="input_number/update":
            self.writes.append((cmd,args))
            self.rows["demo"]={k:v for k,v in args.items() if k!="input_number_id"}
            return {"id":"demo",**self.rows["demo"]}
        if cmd=="input_number/delete":
            self.writes.append((cmd,args));del self.rows[args["input_number_id"]];return None
        raise AssertionError(cmd)
    def test_patch_replaces_only_intended_fields_and_reconciles(self):
        prior=h.inspect(self.op,self.ws)
        self.assertEqual(prior,{"id":"demo","configuration":self.base,"collection":h.fingerprint({"other":{}})})
        receipt=Mock()
        status,observed=h.dispatch(self.op,prior,self.ws,receipt,lambda f:f())
        self.assertEqual(status,"done")
        self.assertEqual(self.rows["demo"],{**self.base,"max":120})
        self.assertEqual(self.rows["other"],{"name":"Other"})
        self.assertEqual(observed,{"id":"demo","exists":True,"configuration":self.rows["demo"],"collection":prior["collection"]})
        self.assertEqual(h.verify(self.op,prior,receipt.call_args.args[0],self.ws),observed)
        self.rows["third"]={"name":"Third"}
        with self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):
            h.verify(self.op,prior,receipt.call_args.args[0],self.ws)
        self.assertEqual(len(self.writes),1)
    def test_stale_before_write_and_wrong_collection(self):
        prior=h.inspect(self.op,self.ws)
        self.rows["demo"]["step"]=10
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):
            h.dispatch(self.op,prior,self.ws,Mock(),lambda f:f())
        self.rows["demo"]=self.base.copy()
        self.rows["third"]={"name":"Third"}
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):
            h.dispatch(self.op,prior,self.ws,Mock(),lambda f:f())
        self.assertEqual(self.writes,[])
    def test_legacy_full_update_and_new_delete_proof(self):
        full={**self.op,"configuration":json.dumps({**self.base,"max":120})}
        legacy={"id":"demo","configuration":self.base}
        status,observed=h.dispatch(full,legacy,self.ws,Mock(),lambda f:f())
        self.assertEqual(status,"done")
        self.assertNotIn("collection",observed)
        delete={"action":"helper_delete","target":"input_number.demo"}
        with patch("audit_reads.helper_delete_preflight"):
            prior=h.inspect(delete,self.ws)
            status,observed=h.dispatch(delete,prior,self.ws,Mock(),lambda f:f())
        self.assertEqual(observed,{"id":"demo","exists":False,"collection":prior["collection"]})
    def test_validation(self):
        for changes in ({},{ "name":"Demo"},{"min":150},{"password":"x"},{"step":0}):
            with self.assertRaises(BridgeError):
                h.parse({**self.op,"configuration":json.dumps({"expected":self.base,"changes":changes})})
        with self.assertRaises(BridgeError):
            h.parse({"action":"helper_create","target":"input_number","configuration":self.op["configuration"]})
        with self.assertRaises(BridgeError):
            h.parse({**self.op,"configuration":'{"expected":{"name":"Demo","min":0,"max":100},"changes":{"max":120,"max":130}}'})

if __name__=="__main__":unittest.main()
