import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from bridge_actions import Plans
import managed_files as m

class ManagedFilesTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"managed";self.root.mkdir(mode=0o755)
        self.backups=Path(self.temp.name)/"backups";self.backups.mkdir(mode=0o700)
        self.settings={"managed_files":True,"writes_enabled":True,"write_scope":"approved","read_scope":"all"}
        self.n=0
        self.path=m.PREFIX+"test.yaml"
        self.data="value: 1"
        self.sha=m.digest(self.data.encode())
    def execute(self,args,check=lambda:True):
        op=m.operation(self.settings,args,self.root)
        self.n+=1;id=f"{self.n:032x}"
        return m.apply(self.settings,op,id,self.root,self.backups,check)
    def restore(self,id):
        op=m.restore_operation(self.settings,{"backup_id":id},self.root,self.backups)
        self.n+=1
        return m.apply(self.settings,op,f"{self.n:032x}",self.root,self.backups,lambda:True)
    def test_create_rename_delete_and_verified_restore(self):
        self.execute({"action":"create_directory","path":m.PREFIX+"folder"})
        created=self.execute({"action":"create_file","path":self.path,"content":self.data})
        self.assertEqual((self.root/"test.yaml").read_text(),self.data)
        self.assertEqual(created["sha256"],self.sha)
        renamed=self.execute({"action":"rename_file","path":self.path,"destination":m.PREFIX+"folder/moved.yaml","sha256":self.sha})
        self.assertFalse((self.root/"test.yaml").exists())
        self.restore(renamed["backup_id"])
        self.assertEqual((self.root/"test.yaml").read_text(),self.data)
        deleted=self.execute({"action":"delete_file","path":self.path,"sha256":self.sha})
        self.assertFalse((self.root/"test.yaml").exists())
        self.restore(deleted["backup_id"])
        self.assertEqual((self.root/"test.yaml").read_text(),self.data)
        self.assertTrue(all(x.stat().st_mode&0o777==0o600 for x in self.backups.iterdir()))
        removed=self.execute({"action":"delete_directory","path":m.PREFIX+"folder"})
        self.restore(removed["backup_id"])
        self.assertTrue((self.root/"folder").is_dir())
    def test_copy_and_empty_directory_rename_with_restore(self):
        self.execute({"action":"create_file","path":self.path,"content":self.data})
        self.execute({"action":"create_directory","path":m.PREFIX+"folder"})
        copy=self.execute({"action":"copy_file","path":self.path,"destination":m.PREFIX+"folder/copy.yaml","sha256":self.sha})
        self.assertEqual((self.root/"folder/copy.yaml").read_text(),self.data)
        self.assertEqual((self.root/"test.yaml").read_text(),self.data)
        self.restore(copy["backup_id"])
        self.assertFalse((self.root/"folder/copy.yaml").exists())
        move=self.execute({"action":"rename_directory","path":m.PREFIX+"folder","destination":m.PREFIX+"new_folder"})
        self.assertFalse((self.root/"folder").exists())
        self.assertTrue((self.root/"new_folder").is_dir())
        self.restore(move["backup_id"])
        self.assertTrue((self.root/"folder").is_dir())
        with self.assertRaises(BridgeError):m.operation(self.settings,{"action":"copy_file","path":self.path,"destination":self.path,"sha256":self.sha},self.root)
        self.execute({"action":"create_directory","path":m.PREFIX+"existing"})
        with self.assertRaises(BridgeError):m.operation(self.settings,{"action":"rename_directory","path":m.PREFIX+"folder","destination":m.PREFIX+"existing"},self.root)
        # Direct primitive must not overwrite an existing destination.
        fd=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY)
        try:
            with self.assertRaisesRegex(BridgeError,"MANAGED_TARGET_EXISTS"):m.rename_empty_no_replace(fd,"folder",fd,"existing")
        finally:os.close(fd)
    def test_edit_read_restore_and_conflict(self):
        self.execute({"action":"create_file","path":self.path,"content":self.data})
        self.assertEqual(m.read_exact(self.settings,{"path":self.path},self.root)["sha256"],self.sha)
        args={"action":"edit_file","path":self.path,"sha256":self.sha,"content":"value: 2"}
        op=m.operation(self.settings,args,self.root)
        self.assertNotIn("content",m.public_operation(op))
        edited=self.execute(args)
        self.assertEqual((self.root/"test.yaml").read_text(),"value: 2")
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):m.operation(self.settings,args,self.root)
        self.restore(edited["backup_id"])
        self.assertEqual((self.root/"test.yaml").read_text(),self.data)
        with self.assertRaisesRegex(BridgeError,"CONFIG_NO_CHANGE"):
            m.operation(self.settings,{**args,"content":self.data},self.root)
        checks=iter((True,False,True))
        with self.assertRaisesRegex(BridgeError,"YAML_ROLLED_BACK"):self.execute(args,lambda:next(checks))
        self.assertEqual((self.root/"test.yaml").read_text(),self.data)
    def test_no_overwrite_unsafe_paths_or_disabled_scope(self):
        self.execute({"action":"create_file","path":self.path,"content":self.data})
        for path in ("configuration.yaml",m.PREFIX+"../configuration.yaml",m.PREFIX+"secrets.yaml",m.PREFIX+"custom_components/demo.yaml",m.PREFIX+"//demo.yaml"):
            with self.assertRaises(BridgeError):m.operation(self.settings,{"action":"create_file","path":path,"content":self.data},self.root)
        with self.assertRaisesRegex(BridgeError,"MANAGED_TARGET_EXISTS"):
            m.operation(self.settings,{"action":"create_file","path":self.path,"content":"value: 2"},self.root)
        with self.assertRaisesRegex(BridgeError,"INVALID_ARGUMENTS"):
            m.operation(self.settings,{"action":"delete_file","path":self.path,"sha256":"invalid"},self.root)
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):
            m.operation(self.settings,{"action":"delete_file","path":self.path,"sha256":"0"*64},self.root)
        with self.assertRaisesRegex(BridgeError,"MANAGED_FILES_DISABLED"):
            m.operation({**self.settings,"managed_files":False},{"action":"delete_file","path":self.path,"sha256":self.sha},self.root)
        with self.assertRaises(BridgeError):
            m.operation(self.settings,{"action":"create_file","path":m.PREFIX+"unsafe.yaml","content":"password: hidden"},self.root)
    def test_symlink_hardlink_and_nonempty_directory(self):
        external=Path(self.temp.name)/"external.yaml";external.write_text(self.data)
        (self.root/"test.yaml").symlink_to(external)
        with self.assertRaises(BridgeError):m.operation(self.settings,{"action":"delete_file","path":self.path,"sha256":self.sha},self.root)
        (self.root/"test.yaml").unlink()
        os.link(external,self.root/"test.yaml")
        with self.assertRaisesRegex(BridgeError,"MANAGED_FILE_UNSAFE"):
            m.operation(self.settings,{"action":"delete_file","path":self.path,"sha256":self.sha},self.root)
        self.execute({"action":"create_directory","path":m.PREFIX+"folder"})
        self.execute({"action":"create_file","path":m.PREFIX+"folder/test.yaml","content":self.data})
        with self.assertRaisesRegex(BridgeError,"MANAGED_DIRECTORY_NOT_EMPTY"):
            m.operation(self.settings,{"action":"delete_directory","path":m.PREFIX+"folder"},self.root)
        self.assertEqual(external.read_text(),self.data)
    def test_backup_readback_failure_prevents_mutation(self):
        op=m.operation(self.settings,{"action":"create_file","path":self.path,"content":self.data},self.root)
        with patch("managed_files.load_record",return_value={"corrupted":True}):
            with self.assertRaisesRegex(BridgeError,"BACKUP_FAILED"):
                m.apply(self.settings,op,"a"*32,self.root,self.backups,lambda:True)
        self.assertFalse((self.root/"test.yaml").exists())
    def test_validation_failure_rolls_back(self):
        checks=iter((True,False,True))
        with self.assertRaisesRegex(BridgeError,"YAML_ROLLED_BACK"):
            self.execute({"action":"create_file","path":self.path,"content":self.data},lambda:next(checks))
        self.assertFalse((self.root/"test.yaml").exists())
        with self.assertRaisesRegex(BridgeError,"BACKUP_INVALID"):
            m.restore_operation(self.settings,{"backup_id":f"{self.n:032x}"},self.root,self.backups)
    def test_rollback_checks_original_snapshot_after_validation(self):
        calls=0
        def check():
            nonlocal calls
            calls+=1
            if calls==3:
                f=self.root/"test.yaml"
                f.write_text("value: 9");f.chmod(0o644)
            return calls!=2
        with self.assertRaisesRegex(BridgeError,"YAML_ROLLBACK_UNVERIFIED"):
            self.execute({"action":"create_file","path":self.path,"content":self.data},check)
        self.assertEqual((self.root/"test.yaml").read_text(),"value: 9")
    def test_final_receipt_checks_state_after_native_validation(self):
        calls=0
        def check():
            nonlocal calls
            calls+=1
            if calls==2:(self.root/"test.yaml").write_text("value: 9")
            return True
        with self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):
            self.execute({"action":"create_file","path":self.path,"content":self.data},check)
        self.assertFalse((self.backups/(f"{self.n:032x}"+".done.json")).exists())
    def test_plan_requires_local_approval_and_never_exposes_content(self):
        op=m.operation(self.settings,{"action":"create_file","path":self.path,"content":self.data},self.root)
        plans=Plans()
        with patch("managed_files.operation",return_value=op):
            p=plans.prepare_managed(self.settings,{})
        self.assertNotIn("content",p["operation"])
        self.assertNotIn("prior",p["operation"])
        with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):plans.execute(self.settings,p["id"])
        local=plans.local_pending()[0]
        self.assertEqual(local["operation"]["content"],self.data)
        plans.local_decision(p["id"],local["nonce"],"approve")
        with patch("managed_files.apply",return_value={"sha256":self.sha}) as apply:
            self.assertEqual(plans.execute(self.settings,p["id"])["stage"],"done")
            self.assertEqual(plans.execute(self.settings,p["id"])["stage"],"done")
            apply.assert_called_once()

if __name__=="__main__":unittest.main()
