import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from bridge_actions import Plans
import yaml_editor as y
from mcp_server import definitions,validate_settings

class YamlEditorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/"config"
        self.root.mkdir()
        self.backups=Path(self.tmp.name)/"backup"
        self.backups.mkdir(mode=0o700)
        self.file=self.root/"configuration.yaml"
        self.file.write_text("demo:\n  value: 1\n",encoding="utf-8")
        self.settings=validate_settings({"remote_enabled":True,"remote_provider":"tailscale","remote_host":"demo.example.ts.net","remote_token":"z"*64,"remote_entities":["sensor.demo"],"remote_extended_read":True,"remote_read_scope":"selected","remote_yaml_files":["configuration.yaml"],"remote_writes_enabled":True,"remote_write_entities":[],"remote_yaml_write_files":["configuration.yaml"]})
        self.assertTrue(self.settings["enabled"])
    def op(self):
        before=y.read_exact(self.settings,"configuration.yaml",self.root)
        return y.operation(self.settings,{"path":"configuration.yaml","sha256":before["sha256"],"content":"demo:\n  value: 2\n"},self.root)

    def test_visual_block_exact_patch_inverse(self):
        raw=b'card:\n  appearance:\n    visible: true\n    color: "#123456"\n    width: 10\n  other: !secret keep\n'
        path=["card","appearance"]
        p={"node_path":path,"value":'visible: false\n    color: "#abcdef"\n    width: 20'}
        wanted,receipt=y.scalar_patch(raw,p)
        self.assertEqual(wanted,raw.replace(b'visible: true\n    color: "#123456"\n    width: 10',p["value"].encode()))
        self.assertTrue(y.valid_patch(receipt,True))
        self.assertEqual(y.scalar_patch(wanted,y.patch_request(receipt,True))[0],raw)

    def test_visual_block_rejects_opaque_changed_shape_and_style(self):
        raw=b'appearance:\n  visible: true\n  width: 10\nnext: 1\n'
        path=["appearance"]
        for value in ('visible: false\n  width: true','width: 20\n  visible: false','visible: false\n  height: 20','visible: false\n    width: 20','visible: false\n  width: 20 # comment','visible: false\n  width: 20\n  token: "none"','{"visible":false,"width":20}'):
            with self.subTest(value=value),self.assertRaises(BridgeError):
                y.scalar_patch(raw,{"node_path":path,"value":value})
        for prior in (b'appearance:\n  visible: true # retain\n  width: 10\n',b'appearance:\n  visible: true\n  width: 10\n  token: !secret value\n',b'appearance:\n  visible: true\n  visible: false\n  width: 10\n',b'appearance: {visible: true, width: 10}\n'):
            with self.subTest(prior=prior),self.assertRaises(BridgeError):
                y.scalar_patch(prior,{"node_path":path,"value":"visible: false\n  width: 20"})

    def test_explicit_raw_read_does_not_grant_write(self):
        raw={"remote_enabled":True,"remote_provider":"tailscale","remote_host":"demo.example.ts.net","remote_token":"z"*64,"remote_entities":["sensor.demo"],"remote_extended_read":True,"remote_read_scope":"selected","remote_yaml_files":["configuration.yaml"],"remote_yaml_raw_read_files":["configuration.yaml"]}
        settings=validate_settings(raw)
        self.assertTrue(settings["enabled"])
        names=[t["name"] for t in definitions(settings)]
        self.assertEqual(names.count("bridge_yaml_read_exact"),1)
        self.assertNotIn("bridge_prepare_yaml_change",names)
        exact=y.read_exact(settings,"configuration.yaml",self.root)
        with self.assertRaisesRegex(BridgeError,"YAML_WRITE_NOT_ALLOWED"):
            y.operation(settings,{"path":"configuration.yaml","sha256":exact["sha256"],"content":"demo: 3\n"},self.root)
        with self.assertRaisesRegex(BridgeError,"YAML_READ_NOT_ALLOWED"):
            y.read_exact(settings,"other.yaml",self.root)
        self.assertFalse(validate_settings({**raw,"remote_yaml_raw_read_files":["other.yaml"]})["enabled"])
        self.assertFalse(validate_settings({**raw,"remote_yaml_raw_read_files":["*"]})["enabled"])
        self.assertEqual(self.file.read_text(),exact["content"])

    def test_preflight_refuses_wrong_owner_before_backup(self):
        op=self.op()
        with patch("yaml_editor.os.geteuid",return_value=self.file.stat().st_uid+1):
            with self.assertRaisesRegex(BridgeError,"YAML_PERMISSION_OR_FILE_TYPE"):
                y.apply(self.settings,op,"e"*32,self.root,self.backups,lambda:True)
        self.assertEqual(self.file.read_text(),op["prior"])
        self.assertEqual(list(self.backups.iterdir()),[])
    def test_preflight_refuses_unwritable_parent_before_backup(self):
        op=self.op()
        with patch("yaml_editor.os.access",return_value=False):
            with self.assertRaisesRegex(BridgeError,"YAML_DIRECTORY_NOT_WRITABLE"):
                y.apply(self.settings,op,"f"*32,self.root,self.backups,lambda:True)
        self.assertEqual(self.file.read_text(),op["prior"])
        self.assertEqual(list(self.backups.iterdir()),[])
    def test_unprivileged_writer_rejects_extended_metadata(self):
        op=self.op()
        with patch("yaml_editor.os.listxattr",return_value=["user.demo"]):
            with self.assertRaisesRegex(BridgeError,"YAML_METADATA_UNSUPPORTED"):
                y.apply(self.settings,op,"e"*32,self.root,self.backups,lambda:True)
        self.assertEqual(self.file.read_text(),op["prior"])
        self.assertEqual(list(self.backups.iterdir()),[])
    def test_exact_write_backup_and_restore(self):
        op=self.op(); id="a"*32
        result=y.apply(self.settings,op,id,self.root,self.backups,lambda:True)
        self.assertTrue(result["configuration_valid"])
        self.assertEqual(self.file.read_text(),op["desired"])
        self.assertEqual((self.backups/(id+".json")).stat().st_mode&0o777,0o600)
        restore=y.restore_operation(self.settings,{"backup_id":id},self.root,self.backups)
        y.apply(self.settings,restore,"b"*32,self.root,self.backups,lambda:True)
        self.assertEqual(self.file.read_text(),op["prior"])
    def test_backup_changed_after_native_validation_is_uncertain(self):
        op=self.op(); id="a"*32; calls=0
        def check():
            nonlocal calls
            calls+=1
            if calls==2:(self.backups/(id+".json")).unlink()
            return True
        with self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):
            y.apply(self.settings,op,id,self.root,self.backups,check)
        self.assertEqual(self.file.read_text(),op["desired"])

    def test_retained_yaml_provenance_and_journal_receipt(self):
        from system_journal import Journal
        journal=Journal(self.backups)
        op=self.op(); id="a"*32
        projected={k:v for k,v in op.items() if k not in ("prior","desired")}
        journal.begin_projected(id,projected,1300)
        receipt=y.apply(self.settings,op,id,self.root,self.backups,lambda:True)
        inverse=y.restore_operation(self.settings,{"backup_id":id},self.root,self.backups)
        with self.assertRaisesRegex(BridgeError,"BACKUP_INVALID"):
            y.verify_retained_restore(id,inverse,journal)
        for bad in ({**receipt,"backup_id":"b"*32},{**receipt,"sha256":"0"*64},{**receipt,"configuration_valid":1},{**receipt,"reload_required":False},{**receipt,"extra":True}):
            with self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):
                journal.finish(id,"done",bad)
            self.assertEqual(journal.status(id)["stage"],"running")
        journal.mark_uncertain(id)
        with self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):
            journal.reconcile(id,{**receipt,"sha256":"0"*64})
        journal.reconcile(id,receipt)
        y.verify_retained_restore(id,inverse,journal)
        with self.assertRaisesRegex(BridgeError,"BACKUP_INVALID"):
            y.verify_retained_restore(id,{**inverse,"path":"other.yaml"},journal)
        # Missing historical journal entries retain the preexisting legacy path.
        y.verify_retained_restore("b"*32,inverse,journal)

    def test_legacy_backup_schema_and_duplicate_keys(self):
        import json
        op=self.op()
        record=y.backup_record(op)
        self.assertEqual(y.backup_json(json.dumps(record).encode()),record)
        for bad in ({**record,"path":"../configuration.yaml"},{**record,"desired_hash":"bad"},{**record,"desired_hash":record["prior_hash"]},{**record,"prior":123},{**record,"prior":"changed"},{**record,"extra":True}):
            with self.assertRaises(BridgeError):y.backup_json(json.dumps(bad).encode())
        id="a"*32
        path=self.backups/(id+".json")
        path.write_text(json.dumps(record)[:-1]+',"path":"configuration.yaml"}')
        path.chmod(0o600)
        with self.assertRaisesRegex(BridgeError,"BACKUP_INVALID"):y.load_backup(self.backups,id)
        self.assertTrue(path.exists())
        self.assertEqual(self.file.read_text(),op["prior"])

    def test_backup_readback_failure_prevents_yaml_replacement(self):
        op=self.op()
        with patch("yaml_editor.load_backup",return_value={"corrupted":True}):
            with self.assertRaisesRegex(BridgeError,"BACKUP_FAILED"):
                y.apply(self.settings,op,"a"*32,self.root,self.backups,lambda:True)
        self.assertEqual(self.file.read_text(),op["prior"])
    def test_duplicate_backup_refuses_write_and_preserves_existing_bytes(self):
        op=self.op(); id="a"*32
        self.file.chmod(0o640)
        y.save_backup(self.backups,id,op)
        archive=self.backups/(id+".json")
        before=archive.read_bytes()
        with self.assertRaisesRegex(BridgeError,"BACKUP_FAILED"):
            y.apply(self.settings,op,id,self.root,self.backups,lambda:True)
        self.assertEqual(self.file.read_bytes(),op["prior"].encode())
        self.assertEqual(archive.read_bytes(),before)
        self.assertEqual(self.file.stat().st_mode&0o777,0o640)
        self.assertEqual(list(self.root.iterdir()),[self.file])

    def test_concurrent_file_change_during_validation_is_not_overwritten(self):
        op=self.op(); id="a"*32; calls=0
        other=b"demo:\n  value: 9\n"
        def check():
            nonlocal calls
            calls+=1
            if calls==2:
                self.file.write_bytes(other)
                return False
            return True
        with self.assertRaisesRegex(BridgeError,"YAML_ROLLBACK_UNVERIFIED"):
            y.apply(self.settings,op,id,self.root,self.backups,check)
        self.assertEqual(self.file.read_bytes(),other)
        self.assertEqual(calls,2)
        self.assertEqual(y.load_backup(self.backups,id),y.backup_record(op))

    def test_successful_validation_with_changed_file_is_not_confirmed(self):
        op=self.op(); id="a"*32; calls=0
        other=b"demo:\n  value: 9\n"
        def check():
            nonlocal calls
            calls+=1
            if calls==2:self.file.write_bytes(other)
            return True
        with self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):
            y.apply(self.settings,op,id,self.root,self.backups,check)
        self.assertEqual(self.file.read_bytes(),other)
        self.assertEqual(y.load_backup(self.backups,id),y.backup_record(op))
        self.assertEqual(list(self.root.iterdir()),[self.file])

    def test_invalid_configuration_restores_original(self):
        op=self.op(); sequence=iter([True,False,True])
        with self.assertRaisesRegex(BridgeError,"YAML_ROLLED_BACK"):
            y.apply(self.settings,op,"c"*32,self.root,self.backups,lambda:next(sequence))
        self.assertEqual(self.file.read_text(),op["prior"])
    def test_stale_and_symlink_refused(self):
        op=self.op();self.file.write_text("demo:\n  value: 3\n")
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):
            y.apply(self.settings,op,"d"*32,self.root,self.backups,lambda:True)
        self.file.unlink()
        (self.root/"another.yaml").write_text("demo:\n  value: 3\n")
        self.file.symlink_to(self.root/"another.yaml")
        with self.assertRaises(BridgeError):
            y.read_exact(self.settings,"configuration.yaml",self.root)
    def test_secrets_templates_duplicate_anchors_and_scope_refused(self):
        for raw in ("password: hidden\n","demo: !secret name\n","demo: '{{ value }}'\n","demo: 1\ndemo: 2\n","demo: &a [*a]\n","demo: 1 # comment\n","shell_command:\n  demo: whoami\n","demo: 'https://example.org'\n"):
            with self.subTest(raw=raw):
                with self.assertRaises(BridgeError):y.validate_document(raw.encode())
        with self.assertRaises(BridgeError):y.read_exact(self.settings,"../secrets.yaml",self.root)
        self.assertEqual(len(definitions(self.settings)),15)
        self.assertIn("bridge_read_core",[t["name"] for t in definitions(self.settings)])
        self.assertNotIn("bridge_approve_change",[t["name"] for t in definitions(self.settings)])
    def test_scalar_patch_preserves_opaque_bytes_and_exact_inverse(self):
        raw="# original comment\npackages: !include_dir_named packages\ndemo:\n  value: 1.00 # preserve\n  reference: !secret hidden_name\n  template: \"{{ states('sensor.demo') }}\"\n"
        self.file.write_bytes(raw.encode())
        args={"path":"configuration.yaml","sha256":y.digest(raw.encode()),"patch":{"node_path":["demo","value"],"value":"2.50"}}
        op=y.operation(self.settings,args,self.root)
        self.assertNotIn("prior",op)
        self.assertNotIn("desired",op)
        self.assertEqual(op["patch"]["prior"],"1.00")
        out=y.apply(self.settings,op,"1"*32,self.root,self.backups,lambda:True)
        self.assertEqual(self.file.read_bytes(),raw.replace("1.00","2.50").encode())
        self.assertTrue(out["configuration_valid"])
        self.assertNotIn("hidden_name",(self.backups/("1"*32+".json")).read_text())
        inverse=y.restore_operation(self.settings,{"backup_id":"1"*32},self.root,self.backups)
        y.apply(self.settings,inverse,"2"*32,self.root,self.backups,lambda:True)
        self.assertEqual(self.file.read_bytes(),raw.encode())

    def test_scalar_patch_invalid_native_config_rolls_back(self):
        raw="# original\ndemo: {value: 1, ref: !secret hidden_name}\n"
        self.file.write_bytes(raw.encode())
        op=y.operation(self.settings,{"path":"configuration.yaml","sha256":y.digest(raw.encode()),"patch":{"node_path":["demo","value"],"value":"2"}},self.root)
        sequence=iter([True,False,True])
        with self.assertRaisesRegex(BridgeError,"YAML_ROLLED_BACK"):y.apply(self.settings,op,"3"*32,self.root,self.backups,lambda:next(sequence))
        self.assertEqual(self.file.read_bytes(),raw.encode())

    def test_scalar_patch_rejects_unsafe_paths_aliases_type_changes_and_stale_state(self):
        for raw,path,value in (("demo: &a {value: 1}\ncopy: *a\n",["demo","value"],"2"),("demo: {value: 1, value: 2}\n",["demo","value"],"3"),("demo: {value: !secret hidden_name}\n",["demo","value"],"2"),("demo: {value: 1}\n",["demo","value"],"2.0"),("password: 123\n",["password"],"456"),("demo: {value: 1}\n",["demo","value"],"1\nnew: 2")):
            with self.assertRaises(BridgeError):y.scalar_patch(raw.encode(),{"node_path":path,"value":value})
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):y.operation(self.settings,{"path":"configuration.yaml","sha256":"0"*64,"patch":{"node_path":["demo","value"],"value":"2"}},self.root)
        with self.assertRaisesRegex(BridgeError,"YAML_WRITE_NOT_ALLOWED"):y.operation({**self.settings,"writes_enabled":False},{"path":"configuration.yaml","sha256":y.digest(self.file.read_bytes()),"patch":{"node_path":["demo","value"],"value":"2"}},self.root)

    def test_whole_file_rollback_detects_concurrent_change_after_check(self):
        op=self.op()
        calls=0
        def check():
            nonlocal calls
            calls+=1
            if calls==3:self.file.write_text("demo: {value: 9}\n")
            return calls!=2
        with self.assertRaisesRegex(BridgeError,"YAML_ROLLBACK_UNVERIFIED"):
            y.apply(self.settings,op,"4"*32,self.root,self.backups,check)
        self.assertEqual(self.file.read_text(),"demo: {value: 9}\n")

    def test_local_yaml_plan_keeps_raw_only_in_ingress_review(self):
        op=self.op()
        plans=Plans()
        with patch("yaml_editor.operation",return_value=op):
            p=plans.prepare_yaml(self.settings,{})
        self.assertNotIn("prior",p["operation"])
        self.assertNotIn("desired",p["operation"])
        self.assertNotIn("nonce",p)
        local=plans.local_pending()[0]
        self.assertEqual(local["operation"]["prior"],op["prior"])
        with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):plans.execute(self.settings,p["id"])
        plans.local_decision(p["id"],local["nonce"],"approve")
        with patch("yaml_editor.apply",return_value={"sha256":op["desired_hash"],"backup_id":p["id"],"configuration_valid":True,"reload_required":True}):
            self.assertEqual(plans.execute(self.settings,p["id"])["stage"],"done")

if __name__=="__main__":
    unittest.main()

class QuotedScalarTests(unittest.TestCase):
    def test_exact_quote_style_and_opaque_bytes(self):
        for raw,path,value in (
            ("mode: 'single' # keep\nsecret_ref: !secret hidden\n",["mode"],"'queued'"),
            ('trigger:\n  at: "06:00:00" # keep\n',["trigger","at"],'"07:30:00"'),
            ("condition: {before: '23:00'}\n",["condition","before"],"'22:00'"),
        ):
            changed,receipt=y.scalar_patch(raw.encode(),{"node_path":path,"value":value})
            self.assertTrue(y.valid_patch(receipt,True))
            restored,_=y.scalar_patch(changed,{"node_path":path,"value":receipt["prior"]})
            self.assertEqual(restored,raw.encode())
    def test_quoted_patch_refuses_arbitrary_string_tag_escape_and_style_change(self):
        for raw,path,value in (
            ("name: 'single'\n",["name"],"'queued'"),
            ("mode: 'private'\n",["mode"],"'queued'"),
            ("mode: 'single'\n",["mode"],'"queued"'),
            ("mode: single\n",["mode"],"'queued'"),
            ("mode: !!str 'single'\n",["mode"],"'queued'"),
            ("at: '06:00'\n",["at"],"'24:00'"),
            ("at: '06:00'\n",["at"],"'07:00'\nother: 1"),
        ):
            with self.assertRaises(BridgeError):y.scalar_patch(raw.encode(),{"node_path":path,"value":value})

class CompoundPatchTests(unittest.TestCase):
    def setUp(self):
        self.raw=b"# keep\ndemo: {min: 1.0, max: 2.0, enabled: true}\nmode: 'single'\nref: !include other.yaml\n"
        self.patch={"edits":[{"node_path":["demo","min"],"value":"3.5"},{"node_path":["demo","max"],"value":"5.0"},{"node_path":["mode"],"value":"'queued'"}]}
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.file=self.root/"configuration.yaml"
        self.file.write_bytes(self.raw)
        self.backups=self.root/"backups"
        self.backups.mkdir(mode=0o700)
        self.settings={"writes_enabled":True,"yaml_write_files":["configuration.yaml"]}
    def prepare(self,p=None):
        return y.operation(self.settings,{"path":"configuration.yaml","sha256":y.digest(self.raw),"patch":self.patch if p is None else p},self.root)
    def test_apply_and_restore_all_edits_exactly(self):
        op=self.prepare()
        self.assertEqual(len(op["patch"]["edits"]),3)
        observed=y.apply(self.settings,op,"1"*32,self.root,self.backups,lambda:True)
        self.assertEqual(self.file.read_bytes(),self.raw.replace(b"1.0",b"3.5").replace(b"2.0",b"5.0").replace(b"'single'",b"'queued'"))
        self.assertEqual(observed["sha256"],y.digest(self.file.read_bytes()))
        inverse=y.restore_operation(self.settings,{"backup_id":"1"*32},self.root,self.backups)
        self.assertEqual(inverse["patch"],y.inverse_receipt(op["patch"]))
        y.apply(self.settings,inverse,"2"*32,self.root,self.backups,lambda:True)
        self.assertEqual(self.file.read_bytes(),self.raw)
    def test_reject_duplicate_paths_and_invalid_last_edit_before_write(self):
        e=self.patch["edits"][0]
        for p in ({"edits":[e,e]},{"edits":[e,{"node_path":["demo"],"value":"2"}]},{"edits":[e,{"node_path":["missing"],"value":"true"}]},{"edits":[e,{"node_path":["demo","max"],"value":"2.0"}]}):
            with self.assertRaises(BridgeError):self.prepare(p)
            self.assertEqual(self.file.read_bytes(),self.raw)
            self.assertEqual(list(self.backups.iterdir()),[])
    def test_native_validation_failure_reverts_whole_batch(self):
        op=self.prepare();checks=iter([True,False,True])
        with self.assertRaisesRegex(BridgeError,"YAML_ROLLED_BACK"):
            y.apply(self.settings,op,"3"*32,self.root,self.backups,lambda:next(checks))
        self.assertEqual(self.file.read_bytes(),self.raw)

    def test_patch_transaction_conflict_never_overwrites_concurrent_bytes(self):
        op=self.prepare(); calls=0
        other=self.raw.replace(b"1.0",b"9.0")
        def check():
            nonlocal calls
            calls+=1
            if calls==2:
                self.file.write_bytes(other)
                return False
            return True
        with self.assertRaisesRegex(BridgeError,"YAML_ROLLBACK_UNVERIFIED"):
            y.apply(self.settings,op,"4"*32,self.root,self.backups,check)
        self.assertEqual(self.file.read_bytes(),other)
        self.assertEqual(calls,2)
        self.assertEqual(y.load_backup(self.backups,"4"*32),y.backup_record(op))

    def test_patch_duplicate_backup_preserves_original_and_archive(self):
        op=self.prepare(); id="5"*32
        self.file.chmod(0o640)
        y.save_backup(self.backups,id,op)
        archive=self.backups/(id+".json")
        before=archive.read_bytes()
        with self.assertRaisesRegex(BridgeError,"BACKUP_FAILED"):
            y.apply(self.settings,op,id,self.root,self.backups,lambda:True)
        self.assertEqual(self.file.read_bytes(),self.raw)
        self.assertEqual(archive.read_bytes(),before)
        self.assertEqual(self.file.stat().st_mode&0o777,0o640)

    def test_patch_missing_archive_after_validation_not_confirmed(self):
        op=self.prepare(); id="6"*32; calls=0
        def check():
            nonlocal calls
            calls+=1
            if calls==2:(self.backups/(id+".json")).unlink()
            return True
        with self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):
            y.apply(self.settings,op,id,self.root,self.backups,check)
        self.assertEqual(y.digest(self.file.read_bytes()),op["desired_hash"])
        self.assertEqual(list(self.backups.iterdir()),[])


class FlowEntityListTests(unittest.TestCase):
    def test_exact_flow_list_inverse(self):
        raw=b"# keep\ndemo: {entities: [sensor.a, sensor.b], reference: !secret hidden}\n"
        patch={"node_path":["demo","entities"],"value":"[sensor.c, sensor.b, sensor.a]"}
        changed,receipt=y.compound_patch(raw,patch)
        self.assertEqual(changed,raw.replace(b"[sensor.a, sensor.b]",b"[sensor.c, sensor.b, sensor.a]"))
        self.assertTrue(y.valid_patch(receipt,True))
        self.assertEqual(y.compound_patch(changed,y.patch_request(receipt,True))[0],raw)
    def test_refuse_nonliteral_sequences(self):
        for raw,value in ((b"entities: [sensor.a, sensor.b]\n","[sensor.a,sensor.a]"),(b"entities: [sensor.a, sensor.b]\n","[sensor.a, input_text.private]"),(b"entities: [sensor.a, sensor.b]\n","[sensor.a, !secret hidden]"),(b"entities:\n  - sensor.a\n  - sensor.b\n","[sensor.c]"),(b"entities: ['sensor.a']\n","[sensor.c]"),(b"entities: [sensor.a, # comment\n sensor.b]\n","[sensor.c]")):
            with self.assertRaises(BridgeError):y.compound_patch(raw,{"node_path":["entities"],"value":value})

class BlueprintInputPatchTests(unittest.TestCase):
    def test_existing_input_is_changed_without_touching_blueprint(self):
        raw=b"- alias: Fixture\n  use_blueprint:\n    path: owner/example.yaml\n    input:\n      source: 'sensor.a'\n      targets: [light.a]\n"
        patch={"edits":[{"node_path":[0,"use_blueprint","input","source"],"value":"'sensor.b'"},{"node_path":[0,"use_blueprint","input","targets"],"value":"[light.a, light.b]"}]}
        changed,receipt=y.compound_patch(raw,patch)
        self.assertIn(b"path: owner/example.yaml",changed)
        self.assertEqual(y.compound_patch(changed,y.patch_request(receipt,True))[0],raw)
        with self.assertRaises(BridgeError):y.compound_patch(raw,{"node_path":[0,"use_blueprint","input","source"],"value":"'switch.b'"})
        with self.assertRaises(BridgeError):y.compound_patch(raw,{"node_path":[0,"use_blueprint","path"],"value":"'owner/other.yaml'"})
        with self.assertRaises(BridgeError):y.compound_patch(raw.replace(b"owner/example.yaml",b"../outside.yaml"),patch)

class InlinePackageTests(unittest.TestCase):
    def test_create_rename_remove_inline_package_and_reverse(self):
        old=b"homeassistant:\n  packages: {} # preserve\nother: !include opaque.yaml\n"
        values=['{"demo":{"input_boolean":{"active":{"name":"Fixture"}}}}','{"renamed":{"input_number":{"target":{"name":"Target","min":0,"max":40,"step":1,"mode":"box"}}}}','{}']
        data=old
        for value in values:
            patch={"node_path":["homeassistant","packages"],"value":value}
            changed,receipt=y.compound_patch(data,patch)
            self.assertEqual(y.compound_patch(changed,y.patch_request(receipt,True))[0],data)
            self.assertIn(b"# preserve\nother: !include opaque.yaml",changed)
            data=changed
        self.assertEqual(data,old)
    def test_refuse_unsupported_package_map(self):
        for v in ('{"demo":{}}','{"demo":{"input_boolean":{"active":{"name":"Fixture","initial":true}}}}','{"demo":{"input_number":{"target":{"name":"Target","min":40,"max":0,"step":1}}}}','{"demo":{"input_boolean":{"active":{"name":"Fixture"}}},"demo":{}}','{"demo":{"automation":[]}}'):
            self.assertFalse(y.valid_patch({"node_path":["homeassistant","packages"],"value":v}))
        with self.assertRaises(BridgeError):y.compound_patch(b"homeassistant:\n  packages: !include_dir_named packages\n",{"node_path":["homeassistant","packages"],"value":"{}"})

class BlockEntityListTests(unittest.TestCase):
    def test_exact_block_edit_and_inverse_with_opaque_siblings(self):
        for raw,value in (
            (b"demo:\n  entities:\n    - sensor.a\n    - sensor.b\n  opaque: !secret hidden\n","- sensor.c\n    - sensor.a\n    - sensor.b"),
            (b"entities:\n- sensor.a\n- sensor.b\nother: !include opaque.yaml\n","- sensor.c\n- sensor.a"),
            (b"entities:\n  - sensor.a # preserve\nother: 1\n","- sensor.c\n  - sensor.d")
        ):
            path=["demo","entities"] if raw.startswith(b"demo:") else ["entities"]
            desired,receipt=y.compound_patch(raw,{"node_path":path,"value":value})
            self.assertTrue(y.valid_patch(receipt,True))
            self.assertEqual(y.compound_patch(desired,y.patch_request(receipt,True))[0],raw)
    def test_reject_changed_indent_or_comment_inside_target(self):
        raw=b"demo:\n  entities:\n    - sensor.a\n    - sensor.b\n  other: 1\n"
        for value in ("- sensor.a\n  - sensor.b","[sensor.c]","- sensor.a\n    - sensor.a","- sensor.a\n    - !secret hidden"):
            with self.assertRaises(BridgeError):y.compound_patch(raw,{"node_path":["demo","entities"],"value":value})
        with self.assertRaises(BridgeError):
            y.compound_patch(raw.replace(b"- sensor.a\n",b"- sensor.a # keep\n"),{"node_path":["demo","entities"],"value":"- sensor.c"})
    def test_blueprint_source_name_default_and_inverse(self):
        raw=b"blueprint:\n  name: 'Old name'\n  domain: automation\n  input:\n    source:\n      default: 'sensor.a'\ntrigger: !input source\n"
        patch={"edits":[{"node_path":["blueprint","name"],"value":"'New name'"},{"node_path":["blueprint","input","source","default"],"value":"'sensor.b'"}]}
        desired,receipt=y.compound_patch(raw,patch)
        self.assertIn(b"trigger: !input source",desired)
        self.assertEqual(y.compound_patch(desired,y.patch_request(receipt,True))[0],raw)
        with self.assertRaises(BridgeError):y.compound_patch(raw,{"node_path":["blueprint","input","source","default"],"value":"'switch.b'"})

class GenericVisualYamlTests(unittest.TestCase):
    def test_literal_collection_and_inverse(self):
        raw=b'demo:\n  display_options: {"font_size":12,"show_label":true} # keep\n  opaque: !secret hidden\n'
        patch={"node_path":["demo","display_options"],"value":'{"font_size":16,"show_label":false,"color":"#123456"}'}
        desired,receipt=y.compound_patch(raw,patch)
        self.assertIn(b"# keep\n  opaque: !secret hidden",desired)
        self.assertEqual(y.compound_patch(desired,y.patch_request(receipt,True))[0],raw)
        for value in ('{"display_action":true}','{"color":"https://example.org"}','{"font_size":12,"font_size":16}'):
            self.assertFalse(y.valid_patch({"node_path":["demo","display_options"],"value":value}))


class NestedVisualYamlTests(unittest.TestCase):
    def test_exact_yaml_custom_leaf_preserves_opaque_bytes(self):
        raw=b'type: custom:future-card\nappearance:\n  layout_options:\n    color: "#123456" # retain\n    token: !secret keep\n  other: "{{ opaque }}"\n'
        path=["appearance","layout_options","color"]
        desired,receipt=y.scalar_patch(raw,{"node_path":path,"value":'"#abcdef"'})
        self.assertEqual(desired,raw.replace(b'"#123456"',b'"#abcdef"'))
        self.assertTrue(y.valid_patch(receipt,True))
        self.assertEqual(y.scalar_patch(desired,y.patch_request(receipt,True))[0],raw)
        for value in ("'#abcdef'",'"https://example.com"','"{{ x }}"','"free text"'):
            with self.assertRaises(BridgeError):y.scalar_patch(raw,{"node_path":path,"value":value})
    def test_yaml_leaf_context_must_be_existing_custom_card(self):
        path=["appearance","color"]
        for raw in (b'type: tile\nappearance:\n  color: "red"\n',b'appearance:\n  color: "red"\n',b'type: custom:future-card\ntype: custom:other\nappearance:\n  color: "red"\n',b'type: custom:future-card\nappearance:\n  color: red\n',b'type: custom:future-card\nappearance:\n  color: !secret red\n'):
            with self.assertRaises(BridgeError):y.scalar_patch(raw,{"node_path":path,"value":'"blue"'})
        raw=b'views:\n- cards:\n  - type: custom:future-card\n    appearance: {color: "red", opaque: !secret keep}\n'
        desired,receipt=y.scalar_patch(raw,{"node_path":["views",0,"cards",0,"appearance","color"],"value":'"blue"'})
        self.assertEqual(desired,raw.replace(b'"red"',b'"blue"'))
        self.assertEqual(y.scalar_patch(desired,y.patch_request(receipt,True))[0],raw)


    def test_visual_yaml_new_routes_reject_ambiguous_opaque_mappings(self):
        for suffix in (b'opaque:\n  x: 1\n  x: 2\n',b'opaque:\n  1: a\n  "1": b\n'):
            raw=b'type: custom:future-card\nappearance:\n  color: "red"\n'+suffix
            with self.assertRaises(BridgeError):y.scalar_patch(raw,{"node_path":["appearance","color"],"value":'"blue"'})
            raw=b'appearance:\n  visible: true\n  width: 10\n'+suffix
            with self.assertRaises(BridgeError):y.scalar_patch(raw,{"node_path":["appearance"],"value":"visible: false\n  width: 20"})


class WeekdayPatchTests(unittest.TestCase):
    def test_existing_time_condition_lists_and_exact_inverse(self):
        for raw,value in (
            (b"# keep\nconditions:\n  - condition: time\n    weekday: [mon, tue] # keep\n    after: !input start\n","[wed, fri, sun]"),
            (b"conditions:\n  - condition: time\n    weekday:\n      - mon\n      - tue\n    after: !input start\n","- wed\n      - fri"),
        ):
            patch={"node_path":["conditions",0,"weekday"],"value":value}
            changed,receipt=y.compound_patch(raw,patch)
            self.assertTrue(y.valid_patch(receipt,True))
            self.assertEqual(y.compound_patch(changed,y.patch_request(receipt,True))[0],raw)
            self.assertIn(b"after: !input start",changed)
            self.assertIn(value.encode(),changed)
    def test_refuse_non_time_context_or_lossy_list(self):
        raw=b"conditions:\n  - condition: time\n    weekday: [mon, tue]\n"
        for value in ("[]","[mon, mon]","[sensor.a]","[monday]","[mon, !input day]","['mon']","- mon\n- fri"):
            with self.assertRaises(BridgeError):y.compound_patch(raw,{"node_path":["conditions",0,"weekday"],"value":value})
        for document in (raw.replace(b"time",b"state"),raw.replace(b"[mon, tue]",b"[mon, # keep\n      tue]"),raw.replace(b"condition: time",b"condition: time\n    condition: time")):
            with self.assertRaises(BridgeError):y.compound_patch(document,{"node_path":["conditions",0,"weekday"],"value":"[wed]"})


class QuotedEntityListAndSectionDefaultTests(unittest.TestCase):
    def test_literal_uniform_quotes_and_inverse(self):
        for raw,prior,value in (
            (b"entities: ['sensor.a', 'switch.b'] # keep\nother: !secret hidden\n","['sensor.a', 'switch.b']","['sensor.c']"),
            (b'entities:\n  - "sensor.a"\n  - "switch.b"\nother: !include opaque.yaml\n','- "sensor.a"\n  - "switch.b"','- "switch.c"\n  - "sensor.d"'),
        ):
            changed,receipt=y.compound_patch(raw,{"node_path":["entities"],"value":value})
            self.assertEqual(changed,raw.replace(prior.encode(),value.encode()))
            self.assertTrue(y.valid_patch(receipt,True))
            self.assertEqual(y.compound_patch(changed,y.patch_request(receipt,True))[0],raw)
    def test_mixed_quotes_escapes_and_style_changes_refused(self):
        raw=b"entities: ['sensor.a', 'switch.b']\n"
        for value in ("[sensor.c]",'["sensor.c"]',"['sensor.c', switch.d]","['sensor.c', 'sensor.c']","['sensor.c\\\\n']","['input_text.private']"):
            with self.assertRaises(BridgeError):y.compound_patch(raw,{"node_path":["entities"],"value":value})
    def test_section_default_preserves_other_inputs(self):
        raw=b"blueprint:\n  domain: automation\n  input:\n    section:\n      input:\n        targets:\n          default: ['light.a']\n        source:\n          default: 'sensor.a'\ntrigger: !input source\n"
        path=["blueprint","input","section","input","targets","default"]
        changed,receipt=y.compound_patch(raw,{"node_path":path,"value":"['light.b', 'light.c']"})
        self.assertEqual(changed,raw.replace(b"['light.a']",b"['light.b', 'light.c']"))
        self.assertEqual(y.compound_patch(changed,y.patch_request(receipt,True))[0],raw)
        with self.assertRaises(BridgeError):y.compound_patch(raw.replace(b"section:\n",b"section:\n      selector: {}\n"),{"node_path":path,"value":"['light.b']"})


    def test_patch_bytes_conflict_and_compound_inverse(self):
        raw=b"# unchanged\nentities: ['sensor.a']\nconditions:\n  - condition: time\n    weekday: [mon]\nother: !include opaque.yaml\n"
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);file=root/"configuration.yaml"
            file.write_bytes(raw)
            p={"edits":[{"node_path":["entities"],"value":"['sensor.b', 'sensor.c']"},{"node_path":["conditions",0,"weekday"],"value":"[tue, wed]"}]}
            desired,receipt=y.patch_bytes(root,file.name,y.digest(raw),p)
            self.assertEqual(desired,raw.replace(b"['sensor.a']",b"['sensor.b', 'sensor.c']").replace(b"[mon]",b"[tue, wed]"))
            self.assertEqual(file.read_bytes(),raw)
            self.assertTrue(y.valid_patch(receipt,True))
            self.assertEqual(y.patch_request(receipt),p)
            self.assertEqual(y.patch_bytes(root,file.name,y.digest(raw),p,y.digest(desired))[0],desired)
            self.assertEqual(y.compound_patch(desired,y.patch_request(receipt,True))[0],raw)
            for prior,expected in (("0"*64,None),(y.digest(raw),"0"*64)):
                with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):y.patch_bytes(root,file.name,prior,p,expected)
                self.assertEqual(file.read_bytes(),raw)
            (root/"link.yaml").symlink_to(file)
            with self.assertRaises((BridgeError,OSError)):y.patch_bytes(root,"link.yaml",y.digest(raw),p)
            os.link(file,root/"hard.yaml")
            with self.assertRaises(BridgeError):y.patch_bytes(root,"hard.yaml",y.digest(raw),p)
            (root/"hard.yaml").unlink()
            self.assertEqual(file.read_bytes(),raw)
