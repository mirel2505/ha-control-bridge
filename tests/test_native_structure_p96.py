"""P96 bounded native structural edits and typed predicates."""
import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import config_editor as c
from bridge import BridgeError

class Native96(unittest.TestCase):
    def op(self,raw,path,value,result=None,domain="automation"):
        key="123" if domain=="automation" else "demo"
        req={"expected_sha256":c.patch_digest(domain,key,raw),"edits":[{"path":path,"value":value}]}
        if result is not None:req["result_sha256"]=result
        return {"action":"native_config_patch","target":domain+":"+key,"configuration":json.dumps(req)}
    def test_roundtrip(self):
        delay={"delay":5}
        light={"action":"light.turn_on","target":{"entity_id":"light.demo"}}
        guard={"condition":"state","entity_id":"binary_sensor.demo","state":"on"}
        predicate={"condition":"template","value_template":"{{ has_value('sensor.demo') }}"}
        raw={"id":"123","alias":"Demo","triggers":[{"trigger":"state","entity_id":"binary_sensor.demo","to":"on","id":"demo"}],"conditions":[guard],
             "actions":[{"choose":[{"conditions":[guard],"sequence":[delay]}],"default":[]},{"opaque_fixture":True}]}
        for path,value in [
            (["triggers",0,"entry"],{"trigger":"numeric_state","entity_id":"sensor.demo","above":20,"id":"demo"}),
            (["conditions","entries"],[guard,predicate]),
            (["actions",0,"choose",0,"sequence","entries"],[delay,light]),
            (["actions",0,"choose",0,"sequence",0,"entry"],light),
            (["actions",0,"default","entries"],[light]),
            (["actions",0,"choose",0,"conditions",0,"entry"],predicate),
        ]:
            with self.subTest(path=path):
                prior,wanted=c.patch_prior_and_desired(self.op(raw,path,value),raw)
                self.assertEqual(c.patch_node("automation",wanted,path)[path[-1]],value)
                self.assertEqual(wanted["actions"][1],raw["actions"][1])
                inverse=self.op(wanted,path,prior["values"][0]["value"],c.patch_digest("automation","123",raw))
                self.assertEqual(c.patch_prior_and_desired(inverse,wanted)[1],raw)
                self.assertIn({"kind":c.patch_path("automation",path),"path":path},c.patch_candidates("automation",raw)["items"])
    def test_predicate(self):
        raw={"sequence":[{"wait_template":"{{ has_value('sensor.demo') }}","timeout":30}]}
        path=["sequence",0,"wait_template"]
        value="{{ is_state('binary_sensor.demo','on') }}"
        prior,wanted=c.patch_prior_and_desired(self.op(raw,path,value,domain="script"),raw)
        self.assertEqual(wanted["sequence"][0]["wait_template"],value)
        self.assertEqual(c.patch_prior_and_desired(self.op(wanted,path,prior["values"][0]["value"],domain="script"),wanted)[1],raw)
    def test_refusals(self):
        raw={"id":"123","triggers":[{"trigger":"state","entity_id":"sensor.demo","to":"on","id":"keep"}],"actions":[{"delay":5},{"opaque_fixture":True}]}
        cases=[
            (["triggers","entries"],raw["triggers"]),
            (["triggers",0,"entry"],{"trigger":"state","entity_id":"sensor.demo","to":"off","id":"modified"}),
            (["actions","entries"],[{"delay":7}]),
            (["actions",0,"entry"],{"action":"shell_command.demo"}),
            (["actions",0,"entry"],{"delay":5,"opaque_fixture":True}),
        ]
        for path,value in cases:
            with self.assertRaises(BridgeError):c.patch_prior_and_desired(self.op(raw,path,value),raw)
