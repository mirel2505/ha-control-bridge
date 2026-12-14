import os
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
if Path("/app/yaml_broker.py").is_file():sys.path.insert(0,"/app")
from bridge import BridgeError
import yaml_broker as b
import yaml_editor as y

class BrokerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.file=self.root/"test.yaml"
        self.file.write_bytes(b"value: 1")
        self.hash=y.digest(b"value: 1")
        self.scope=frozenset({"test.yaml"})
    def request(self,**changes):
        return {"op":"replace","path":"test.yaml","expected":self.hash,"content":"value: 2",**changes}
    def test_exact_scope_and_stale_hash(self):
        for req,code in [
            (self.request(path="other.yaml"),"YAML_WRITE_NOT_ALLOWED"),
            (self.request(path="../test.yaml"),"YAML_WRITE_NOT_ALLOWED"),
            (self.request(expected="0"*64),"STATE_CHANGED"),
            (self.request(content="shell_command: {demo: whoami}"),"YAML_EDIT_UNSAFE"),
            (self.request(op="shell"),"INVALID_ARGUMENTS"),
            (self.request(extra=True),"INVALID_ARGUMENTS"),
        ]:
            with self.subTest(req=req):
                with self.assertRaisesRegex(BridgeError,code):b.handle(self.root,self.scope,req)
        self.assertEqual(self.file.read_bytes(),b"value: 1")
    def test_symlink_and_hardlink_refused(self):
        other=self.root/"other.yaml";other.write_bytes(b"value: 1")
        self.file.unlink();self.file.symlink_to(other)
        with self.assertRaises((BridgeError,OSError)):b.handle(self.root,self.scope,self.request())
        self.file.unlink();os.link(other,self.file)
        with self.assertRaisesRegex(BridgeError,"YAML_PERMISSION_OR_FILE_TYPE"):b.handle(self.root,self.scope,self.request())
        self.assertEqual(other.read_bytes(),b"value: 1")
    def test_disabled_and_invalid_scope_never_start_worker(self):
        self.assertIsNone(b.start({},self.root))
        raw={"remote_enabled":True,"remote_writes_enabled":True,"remote_extended_read":True,"remote_yaml_files":["*"],"remote_yaml_write_files":["*"]}
        self.assertIsNone(b.start(raw,self.root))
    def test_pinned_parent_rejects_replaced_directory_even_with_same_content(self):
        folder=self.root/"folder";folder.mkdir()
        (folder/"test.yaml").write_bytes(b"value: 1")
        path="folder/test.yaml"
        fd,_=y._parent(self.root,path)
        try:pins={path:y.parent_identity(fd)}
        finally:os.close(fd)
        folder.rename(self.root/"moved")
        folder.mkdir();(folder/"test.yaml").write_bytes(b"value: 1")
        req=self.request(path=path)
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):b.handle(self.root,frozenset({path}),req,pins)
        self.assertEqual((folder/"test.yaml").read_bytes(),b"value: 1")
        self.assertEqual((self.root/"moved"/"test.yaml").read_bytes(),b"value: 1")
    def test_existing_unsafe_content_is_never_replaced(self):
        old=b"shell_command: {demo: whoami}"
        self.file.write_bytes(old)
        with self.assertRaisesRegex(BridgeError,"YAML_EDIT_UNSAFE"):
            b.handle(self.root,self.scope,self.request(expected=y.digest(old)))
        self.assertEqual(self.file.read_bytes(),old)
    def test_broker_derives_patch_under_scope_and_result_hash(self):
        raw=b"# original\nvalue: 1.00\nreference: !secret hidden_name\n"
        self.file.write_bytes(raw)
        expected=y.digest(raw)
        patch={"node_path":["value"],"value":"2.50"}
        result=y.digest(raw.replace(b"1.00",b"2.50"))
        req={"op":"patch_preflight","path":"test.yaml","expected":expected,"patch":patch,"result":result}
        self.assertEqual(b.handle(self.root,self.scope,req),{"ok":True})
        self.assertEqual(self.file.read_bytes(),raw)
        for changes in ({"path":"other.yaml"},{"expected":"0"*64},{"result":"0"*64},{"patch":{"node_path":["reference"],"value":"2"}},{"content":"injected"}):
            with self.assertRaises(BridgeError):b.handle(self.root,self.scope,{**req,**changes})
        self.assertEqual(self.file.read_bytes(),raw)
        b.handle(self.root,self.scope,{**req,"op":"patch_replace"})
        self.assertEqual(y.digest(self.file.read_bytes()),result)
        b.handle(self.root,self.scope,{**req,"op":"patch_replace","expected":result,"result":expected,"patch":{"node_path":["value"],"value":"1.00"}})
        self.assertEqual(self.file.read_bytes(),raw)

    def test_extended_metadata_is_not_silently_discarded(self):
        try:os.setxattr(self.file,"user.ha_test",b"preserve")
        except OSError:self.skipTest("filesystem does not support user xattrs")
        with self.assertRaisesRegex(BridgeError,"YAML_METADATA_UNSUPPORTED"):
            b.handle(self.root,self.scope,self.request())
        self.assertEqual(os.getxattr(self.file,"user.ha_test"),b"preserve")
        self.assertEqual(self.file.read_bytes(),b"value: 1")
    @unittest.skipUnless(os.geteuid()==0,"requires root container for real cross-UID test")
    def test_unprivileged_caller_preserves_foreign_owner_and_mode(self):
        self.root.chmod(0o755)
        os.chown(self.file,65534,65534);self.file.chmod(0o644)
        backups=self.root/"backup";backups.mkdir(mode=0o700);os.chown(backups,12345,12345)
        raw={"remote_enabled":True,"remote_writes_enabled":True,"remote_extended_read":True,"remote_yaml_files":["*"],"remote_yaml_write_files":["test.yaml"]}
        broker=b.start(raw,self.root)
        self.assertIsNotNone(broker)
        try:
            pid=os.fork()
            if pid==0:
                try:
                    os.setgroups([]);os.setgid(12345);os.setuid(12345)
                    assert os.geteuid()==12345 and not os.access(self.root,os.W_OK)
                    y.ROOT=self.root;y.FILESYSTEM_BROKER=broker
                    settings={"writes_enabled":True,"yaml_write_files":self.scope}
                    op=y.operation(settings,{"path":"test.yaml","sha256":self.hash,"content":"value: 2"},self.root)
                    result=y.apply(settings,op,"a"*32,self.root,backups,lambda:True)
                    assert result["backup_id"]=="a"*32
                    assert self.file.read_bytes()==b"value: 2"
                    restore=y.restore_operation(settings,{"backup_id":"a"*32},self.root,backups)
                    y.apply(settings,restore,"b"*32,self.root,backups,lambda:True)
                    try:broker.replace("other.yaml",self.hash,b"value: 3")
                    except BridgeError as e:assert str(e)=="YAML_WRITE_NOT_ALLOWED"
                    else:raise AssertionError("scope bypass")
                    os._exit(0)
                except BaseException as e:
                    print(repr(e),file=sys.stderr,flush=True);os._exit(1)
            _,status=os.waitpid(pid,0)
            self.assertEqual(os.waitstatus_to_exitcode(status),0)
            self.assertEqual(self.file.read_bytes(),b"value: 1")
            m=self.file.stat()
            self.assertEqual((m.st_uid,m.st_gid,m.st_mode&0o777),(65534,65534,0o644))
        finally:broker.close()

if __name__=="__main__":unittest.main()
