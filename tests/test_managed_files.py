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
        with self.assertRaisesRegex(BridgeError,"MANAGED_HASH_INVALID"):
            m.operation(self.settings,{"action":"delete_file","path":self.path,"sha256":"invalid"},self.root)
        with self.assertRaisesRegex(BridgeError,"MANAGED_FIELDS_INVALID"):
            m.operation(self.settings,{"action":"delete_file","path":self.path},self.root)
        with self.assertRaisesRegex(BridgeError,"MANAGED_FIELDS_INVALID"):
            m.operation(self.settings,{"action":"delete_file","path":self.path,"sha256":self.sha,"unexpected":True},self.root)
        self.assertEqual((self.root/"test.yaml").read_text(),self.data)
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

class ScopedSourceFilesTests(ManagedFilesTests):
    def setUp(self):
        super().setUp()
        self.blueprint="blueprints/automation/owner/demo.yaml"
        self.copy_path="blueprints/automation/owner/copy.yaml"
        self.package="packages/demo.yaml"
        self.package_renamed="packages/new.yaml"
        (self.root.parent/"blueprints"/"automation"/"owner").mkdir(parents=True,mode=0o755)
        (self.root.parent/"packages").mkdir(mode=0o755)
        scope=(self.blueprint,self.copy_path,self.package,self.package_renamed)
        self.settings.update(source_file_lifecycle=True,config_writes=True,system_writes=True,yaml_write_files=scope,yaml_raw_read_files=scope)
        self.source="blueprint:\n  name: Fixture\n  domain: automation\n  input:\n    target_light:\n      name: Target light\n      default: light.demo\n      selector:\n        entity:\n          domain: light\ntriggers:\n  - trigger: time\n    at: '12:00:00'\nactions:\n  - action: light.turn_on\n    target:\n      entity_id: !input target_light\n"
    def test_source_blueprint_create_edit_copy_delete_restore(self):
        created=self.execute({"action":"create_file","path":self.blueprint,"content":self.source})
        self.assertEqual(m.read_exact(self.settings,{"path":self.blueprint},self.root)["content"],self.source)
        updated=self.source.replace("name: Fixture","name: Updated")
        edited=self.execute({"action":"edit_file","path":self.blueprint,"sha256":created["sha256"],"content":updated})
        self.assertEqual(m.read_exact(self.settings,{"path":self.blueprint},self.root)["content"],updated)
        self.restore(edited["backup_id"])
        self.assertEqual(m.read_exact(self.settings,{"path":self.blueprint},self.root)["content"],self.source)
        self.execute({"action":"copy_file","path":self.blueprint,"destination":self.copy_path,"sha256":created["sha256"]})
        self.assertEqual((self.root.parent/self.copy_path).read_text(),self.source)
        with patch("managed_files.delete_blueprint",side_effect=BridgeError("SOURCE_IN_USE")):
            with self.assertRaises(BridgeError):self.execute({"action":"delete_file","path":self.blueprint,"sha256":created["sha256"]})
        self.assertTrue((self.root.parent/self.blueprint).exists())
        with patch("managed_files.delete_blueprint",side_effect=lambda path:(self.root.parent/path).unlink()) as guard:
            deleted=self.execute({"action":"delete_file","path":self.blueprint,"sha256":created["sha256"]})
            guard.assert_called_once_with(self.blueprint)
        self.assertFalse((self.root.parent/self.blueprint).exists())
        self.restore(deleted["backup_id"])
        self.assertEqual((self.root.parent/self.blueprint).read_text(),self.source)
    def test_external_package_lifecycle_and_exact_inverse(self):
        content="input_boolean:\n  active:\n    name: Fixture\n"
        created=self.execute({"action":"create_file","path":self.package,"content":content})
        renamed=self.execute({"action":"rename_file","path":self.package,"destination":self.package_renamed,"sha256":created["sha256"]})
        self.assertEqual((self.root.parent/self.package_renamed).read_text(),content)
        self.restore(renamed["backup_id"])
        self.assertEqual((self.root.parent/self.package).read_text(),content)
        deleted=self.execute({"action":"delete_file","path":self.package,"sha256":created["sha256"]})
        self.restore(deleted["backup_id"])
        self.assertEqual((self.root.parent/self.package).read_text(),content)
    def test_source_opt_in_and_explicit_scope_required(self):
        args={"action":"create_file","path":self.blueprint,"content":self.source}
        for change in ({"source_file_lifecycle":False},{"config_writes":False},{"system_writes":False},{"yaml_write_files":()},{"yaml_raw_read_files":()}):
            with self.assertRaisesRegex(BridgeError,"SOURCE_FILE_NOT_ALLOWED"):m.operation({**self.settings,**change},args,self.root)
        for path in ("blueprints/automation/owner/unlisted.yaml","configuration.yaml","blueprints/automation/../demo.yaml"):
            with self.assertRaises(BridgeError):m.operation(self.settings,{**args,"path":path},self.root)
        self.assertFalse((self.root.parent/self.blueprint).exists())
    def test_source_validation_and_native_delete_guard(self):
        from source_documents import validate,delete_blueprint
        for bad in (self.source.replace("domain: automation","domain: script"),self.source.replace("!input target_light","!input unknown"),self.source.replace("action: light.turn_on","action: !input target_light"),self.source.replace("default: light.demo","default: light.token_value"),self.source.replace("!input target_light","!secret hidden")):
            with self.assertRaises(BridgeError):validate(self.blueprint,bad.encode())
        calls=[]
        delete_blueprint(self.blueprint,lambda cmd,args:calls.append((cmd,args)))
        self.assertEqual(calls,[("blueprint/delete",{"domain":"automation","path":"owner/demo.yaml"})])
    def test_cross_scope_and_blueprint_direct_rename_denied(self):
        created=self.execute({"action":"create_file","path":self.blueprint,"content":self.source})
        for action,destination in (("rename_file",self.copy_path),("copy_file",self.package),("copy_file",m.PREFIX+"copy.yaml")):
            with self.assertRaises(BridgeError):m.operation(self.settings,{"action":action,"path":self.blueprint,"destination":destination,"sha256":created["sha256"]},self.root)
