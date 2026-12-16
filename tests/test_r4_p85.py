"""P85 native Sections header and responsive grid options, synthetic only."""
import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError
from admin_reads import dashboard_projection

class Sections85(unittest.TestCase):
    def op(self,raw,edit,result=None):
        data={"expected_sha256":p.digest(raw),"edits":[edit]}
        if result is not None:data["result_sha256"]=result
        return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(data)}
    def test_roundtrip(self):
        root=["views",0];grid=root+["sections",0,"cards",0,"grid_options"]
        raw={"views":[{"type":"sections","header":{"layout":"start","badges_position":"top","card":{"type":"markdown","content":"{{ states('sensor.demo') }}"}}, "sections":[{"type":"grid","cards":[{"type":"custom:mushroom-template-card","primary":"Demo","grid_options":{"columns":6,"rows":2}}]}]}]}
        for path,old,value,kind in ((root+["header","layout"],"start","responsive","section_layout"),(root+["header","badges_position"],"top","bottom","section_layout"),(grid+["columns"],6,"full","grid_leaf"),(grid+["rows"],2,"auto","grid_leaf")):
            edit={"path":path,"value":value}
            prior,wanted=p.prior_and_desired(self.op(raw,edit),raw)
            expected=copy.deepcopy(raw);target=expected
            for key in path[:-1]:target=target[key]
            target[path[-1]]=value
            self.assertEqual(wanted,expected)
            self.assertEqual(p.prior_and_desired(self.op(wanted,{"path":path,"value":old},p.digest(raw)),wanted)[1],raw)
            self.assertIn({"path":path,"kind":kind},p.patch_candidates(raw)["items"])
        projection=dashboard_projection(raw)
        self.assertEqual(projection["views"][0]["header"]["badges_position"],"top")
        self.assertNotIn("content",projection["views"][0]["header"].get("card",{}))
        for path,value in ((root+["header","layout"],"vertical"),(root+["header","card"],"Demo"),(grid+["columns"],"auto"),(grid+["rows"],"full")):
            with self.assertRaises(BridgeError):p.prior_and_desired(self.op(raw,{"path":path,"value":value}),raw)
