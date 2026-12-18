"""P106: exact local patches of complex YAML, without exposing opaque bytes."""
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
import yaml_editor as y
import yaml_broker as broker

class ComplexLocalPatchTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.backups=self.root/"backup";self.backups.mkdir(mode=0o700)
        self.path="configuration.yaml"
        self.file=self.root/self.path
        self.settings={"writes_enabled":True,"yaml_write_files":[self.path]}
        self.patch={"node_path":["demo","value"],"value":"2"}
        self.raw=(b"# "+b"x"*13000+b"\nshared: &base {temperature: 20}\ncopy: *base\n"
                  b"opaque: !secret unchanged\ndemo: {value: 1, note: '{{ original }}'}\n")
        self.file.write_bytes(self.raw)
    def prepare(self):
        return y.patch_operation(self.settings,{"path":self.path,"sha256":y.digest(self.raw),"patch":self.patch},self.root)
    def test_large_file_prepare_apply_and_restore(self):
        plan=self.prepare()
        self.assertEqual(self.file.read_bytes(),self.raw)
        self.assertEqual(plan["patch"],{**self.patch,"prior":"1"})
        self.assertNotIn("prior",plan);self.assertNotIn("desired",plan)
        desired=self.raw.replace(b"value: 1",b"value: 2")
        self.assertEqual(plan["desired_hash"],y.digest(desired))
        observed=y.apply(self.settings,plan,"a"*32,self.root,self.backups,lambda:True)
        self.assertEqual(self.file.read_bytes(),desired)
        self.assertEqual(observed["sha256"],y.digest(desired))
        backup=y.load_backup(self.backups,"a"*32)
        self.assertEqual(backup,y.backup_record(plan))
        reverse=y.restore_operation(self.settings,{"backup_id":"a"*32},self.root,self.backups)
        y.apply(self.settings,reverse,"b"*32,self.root,self.backups,lambda:True)
        self.assertEqual(self.file.read_bytes(),self.raw)
    def test_large_file_rollback(self):
        plan=self.prepare()
        checks=iter([True,False,True])
        with self.assertRaisesRegex(BridgeError,"YAML_ROLLED_BACK"):
            y.apply(self.settings,plan,"c"*32,self.root,self.backups,lambda:next(checks))
        self.assertEqual(self.file.read_bytes(),self.raw)
    def test_broker_recomputes_large_patch_and_refuses_wrong_hash(self):
        plan=self.prepare()
        request={"op":"patch_preflight","path":self.path,"expected":plan["prior_hash"],"patch":self.patch,"result":plan["desired_hash"]}
        scope={self.path}
        self.assertEqual(broker.handle(self.root,scope,request),{"ok":True})
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):
            broker.handle(self.root,scope,{**request,"result":"0"*64})
        self.assertEqual(broker.handle(self.root,scope,{**request,"op":"patch_replace"}),{"ok":True})
        self.assertEqual(y.digest(self.file.read_bytes()),plan["desired_hash"])
    def test_shared_ancestors_and_alias_target_are_refused(self):
        for raw,path in [(b"demo: &a {value: 1}\ncopy: *a\n",["demo","value"]),
                         (b"demo: &a {value: 1}\ncopy: *a\n",["copy","value"]),
                         (b"demo: {value: &a 1}\ncopy: *a\n",["demo","value"]),
                         (b"other: &a [*a]\ndemo: {value: 1}\n",["demo","value"])]:
            with self.subTest(path=path,raw=raw):
                with self.assertRaisesRegex(BridgeError,"YAML_EDIT_UNSAFE"):
                    y.scalar_patch(raw,{"node_path":path,"value":"2"})
    def test_old_full_replace_limit_and_scope_remain(self):
        with self.assertRaisesRegex(BridgeError,"YAML_EDIT_SIZE"):y.validate_document(self.raw)
        with self.assertRaisesRegex(BridgeError,"YAML_EDIT_SIZE"):
            y.scalar_patch(b"#"+b"x"*y.MAX_PATCH_FILE+b"\ndemo: {value: 1}\n",self.patch)
        with self.assertRaisesRegex(BridgeError,"YAML_WRITE_NOT_ALLOWED"):
            y.patch_operation({**self.settings,"yaml_write_files":[]},{"path":self.path,"sha256":y.digest(self.raw),"patch":self.patch},self.root)
    def test_stale_large_file_is_not_overwritten(self):
        plan=self.prepare()
        self.file.write_bytes(self.raw+b"# external edit\n")
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):
            y.apply(self.settings,plan,"d"*32,self.root,self.backups,lambda:True)
        self.assertEqual(self.file.read_bytes(),self.raw+b"# external edit\n")
    def test_expanded_alias_budget(self):
        raw=b"a: &a [1, 2]\n"
        for i in range(1,16):
            prev=chr(96+i);name=chr(97+i)
            raw+=f"{name}: &{name} [*{prev}, *{prev}]\n".encode()
        raw+=b"demo: {value: 1}\n"
        with self.assertRaisesRegex(BridgeError,"YAML_EDIT_UNSAFE"):y.scalar_patch(raw,self.patch)

if __name__=="__main__":unittest.main()
