import sys,tempfile,unittest,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from extended_read import yaml_read
import yaml_editor as y

class EntryDiscovery(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.root=Path(t.name);self.path="one.yaml";self.file=self.root/self.path
        self.settings={"yaml_files":("*",),"writes_enabled":True,"yaml_write_files":[self.path]}
        self.raw=b'type: custom:chart-panel\nappearance:\n  width: 20\n  opaque: !secret keep\nother: "{{ original }}"\n'
        self.file.write_bytes(self.raw)
    def read(self,s=None):
        return yaml_read(self.settings if s is None else s,{"path":self.path},self.root)
    def test_exact_ordinal_no_values_no_writes(self):
        r=self.read();h=r["structural_entries"]
        self.assertEqual(r["sha256"],y.digest(self.raw))
        self.assertIn({"node_path":["appearance","visible"],"entry_index":1,"operation":"insert"},h["items"])
        self.assertIn({"node_path":["appearance","width"],"entry_index":0,"operation":"remove"},h["items"])
        self.assertNotIn("opaque",json.dumps(h));self.assertNotIn("keep",json.dumps(h))
        self.assertEqual(self.file.read_bytes(),self.raw)
    def test_scope_and_read_only(self):
        for s in ({**self.settings,"writes_enabled":False},{**self.settings,"yaml_write_files":["other.yaml"]}):
            self.assertNotIn("structural_entries",self.read(s))
    def test_alias_and_comments_not_advertised(self):
        self.file.write_bytes(b'type: custom:chart-panel\nappearance: &a\n  width: 20\ncopy: *a\n')
        self.assertEqual(self.read()["structural_entries"]["items"],[])
        self.file.write_bytes(b'type: custom:chart-panel\nappearance:\n  width: 20\n  visible: true # keep\n')
        self.assertNotIn("visible",[h["node_path"][-1] for h in self.read()["structural_entries"]["items"]])
    def test_time_and_limit(self):
        self.file.write_bytes(b'condition:\n  - condition: time\n    before: "22:00"\n    after: "06:00"\n')
        self.assertIn({"node_path":["condition",0,"before"],"entry_index":1,"operation":"remove"},self.read()["structural_entries"]["items"])
        self.file.write_bytes(b'condition:\n'+b'  - condition: time\n    before: "22:00"\n    after: "06:00"\n'*5)
        h=self.read()["structural_entries"];self.assertLessEqual(len(h["items"]),8);self.assertTrue(h["scan_limited"])
if __name__=="__main__":unittest.main()
