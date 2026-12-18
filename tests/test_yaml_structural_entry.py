"""P108: one reversible typed mapping entry, not arbitrary YAML fragments."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError,render_write_plans
import yaml_editor as y
import yaml_broker as broker
from mcp_server import definitions

class StructuralEntryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.backups=self.root/"backup";self.backups.mkdir(mode=0o700)
        self.path="configuration.yaml";self.file=self.root/self.path
        self.settings={"writes_enabled":True,"yaml_write_files":[self.path]}
        self.raw=(b'# '+b'x'*13000+b'\ntype: custom:chart-panel\nappearance:\n  width: 20\n'
                  b'  opaque: !secret keep\nother: "{{ original }}"\n')
        self.file.write_bytes(self.raw)
        self.edit={"node_path":["appearance","visible"],"entry_index":1,"value":"true"}
    def prepare(self,edit=None):
        return y.patch_operation(self.settings,{"path":self.path,"sha256":y.digest(self.raw),"patch":edit or self.edit},self.root)
    def test_exact_apply_backup_restore_and_position(self):
        op=self.prepare()
        self.assertEqual(op["patch"],{**self.edit,"prior":""})
        self.assertEqual(self.file.read_bytes(),self.raw)
        expected=self.raw.replace(b"  opaque:",b"  visible: true\n  opaque:")
        self.assertEqual(op["desired_hash"],y.digest(expected))
        observed=y.apply(self.settings,op,"1"*32,self.root,self.backups,lambda:True)
        self.assertEqual(self.file.read_bytes(),expected)
        self.assertEqual(observed["sha256"],y.digest(expected))
        self.assertEqual(y.load_backup(self.backups,"1"*32)["patch"],op["patch"])
        reverse=y.restore_operation(self.settings,{"backup_id":"1"*32},self.root,self.backups)
        self.assertEqual(reverse["patch"],y.inverse_receipt(op["patch"]))
        y.apply(self.settings,reverse,"2"*32,self.root,self.backups,lambda:True)
        self.assertEqual(self.file.read_bytes(),self.raw)
    def test_exact_first_middle_last_insert_and_delete(self):
        for index in range(3):
            with self.subTest(index=index):
                p={**self.edit,"entry_index":index}
                self.file.write_bytes(self.raw)
                changed,receipt=y.patch_bytes(self.root,self.path,y.digest(self.raw),p)
                self.file.write_bytes(changed)
                before,inverse=y.patch_bytes(self.root,self.path,y.digest(changed),y.patch_request(receipt,True))
                self.assertEqual(before,self.raw)
                self.assertEqual(inverse,y.inverse_receipt(receipt))
    def test_scope_and_stale_hash_enforced_in_broker(self):
        op=self.prepare()
        request={"op":"patch_preflight","path":self.path,"expected":op["prior_hash"],"patch":self.edit,"result":op["desired_hash"]}
        self.assertEqual(broker.handle(self.root,{self.path},request),{"ok":True})
        with self.assertRaisesRegex(BridgeError,"YAML_WRITE_NOT_ALLOWED"):broker.handle(self.root,set(),request)
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):broker.handle(self.root,{self.path},{**request,"result":"0"*64})
        self.assertEqual(broker.handle(self.root,{self.path},{**request,"op":"patch_replace"}),{"ok":True})
        self.assertEqual(y.digest(self.file.read_bytes()),op["desired_hash"])
    def test_failure_rollback_and_stale_external_change(self):
        op=self.prepare()
        checks=iter([True,False,True])
        with self.assertRaisesRegex(BridgeError,"YAML_ROLLED_BACK"):
            y.apply(self.settings,op,"3"*32,self.root,self.backups,lambda:next(checks))
        self.assertEqual(self.file.read_bytes(),self.raw)
        self.file.write_bytes(self.raw+b"# external change\n")
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):
            y.apply(self.settings,op,"4"*32,self.root,self.backups,lambda:True)
        self.assertEqual(self.file.read_bytes(),self.raw+b"# external change\n")
    def test_time_constraints_and_inverse(self):
        raw=b'condition:\n  - condition: time\n    before: "22:00"\n    after: "06:00"\n'
        for path,index,value in ((["condition",0,"weekday"],3,"[mon, fri]"),
                                 (["condition",0,"weekday"],3,'["mon","fri"]'),
                                 (["condition",0,"before"],1,"")):
            with self.subTest(value=value):
                changed,receipt=y.scalar_patch(raw,{"node_path":path,"entry_index":index,"value":value})
                self.assertEqual(y.scalar_patch(changed,y.patch_request(receipt,True))[0],raw)
        # Removal of the only time constraint is never accepted.
        with self.assertRaises(BridgeError):
            y.scalar_patch(b'condition:\n  - condition: time\n    before: "22:00"\n',{"node_path":["condition",0,"before"],"entry_index":1,"value":""})
    def test_unsafe_targets_values_and_ambiguous_format_refused(self):
        for p in ({**self.edit,"value":"{{ template }}"},{**self.edit,"value":"!secret hidden"},
                  {**self.edit,"value":"true\n  bad: true"},{**self.edit,"node_path":["appearance","password"]},
                  {**self.edit,"entry_index":True},{**self.edit,"entry_index":-1},{**self.edit,"entry_index":100},
                  {**self.edit,"node_path":["unknown","visible"]},{"edits":[self.edit,{"node_path":["demo"],"value":"2"}]}):
            self.assertFalse(y.valid_patch(p),p)
        for raw in (b'type: custom:chart-panel\nappearance: &shared\n  width: 20\ncopy: *shared\n',
                    b'type: entity\nappearance:\n  width: 20\n',
                    b'type: custom:chart-panel\nappearance: {width: 20}\n',
                    b'type: custom:chart-panel\nappearance:\n  width: 20\n  width: 30\n',
                    b'type: custom:chart-panel\nappearance:\n  width: 20\n  visible: false\n',
                    b'type: custom:chart-panel\r\nappearance:\r\n  width: 20\r\n',
                    b'type: custom:chart-panel\nappearance:\n  width: 20 # comment\n'):
            with self.subTest(raw=raw):
                with self.assertRaises(BridgeError):y.scalar_patch(raw,self.edit)
        for raw in (b'type: custom:chart-panel\nappearance:\n  width: 20\n  # attached\n  visible: true\n',
                    b'type: custom:chart-panel\nappearance:\n  width: 20\n  visible: true # attached\n',
                    b'type: custom:chart-panel\nappearance:\n  width: 20\n  visible: !secret hidden\n'):
            with self.subTest(raw=raw):
                with self.assertRaises(BridgeError):y.scalar_patch(raw,{**self.edit,"value":""})
    def test_wrong_ordinal_and_nonreversible_intervening_comment(self):
        changed=self.raw.replace(b"  width: 20",b"  width: 20\n  visible: true\n  # keep next comment")
        self.file.write_bytes(changed)
        deletion={**self.edit,"value":""}
        with self.assertRaises(BridgeError):y.patch_bytes(self.root,self.path,y.digest(changed),deletion)
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):y.scalar_patch(changed,{**deletion,"entry_index":0})
        self.assertEqual(self.file.read_bytes(),changed)
    def test_persistent_plan_approval_execution_and_verified_restore(self):
        from bridge_actions import Plans
        from system_journal import Journal
        journal_path=self.root/"journal";journal_path.mkdir(mode=0o700)
        plans=Plans();journal=Journal(journal_path);plans.attach_system_journal(journal)
        prepare=y.operation;apply=y.apply;restore=y.restore_operation
        args={"path":self.path,"sha256":y.digest(self.raw),"patch":self.edit}
        with patch("yaml_editor.operation",side_effect=lambda settings,args:prepare(settings,args,self.root)), \
             patch("yaml_editor.apply",side_effect=lambda settings,op,id:apply(settings,op,id,self.root,self.backups,lambda:True)), \
             patch("yaml_editor.restore_operation",side_effect=lambda settings,args:restore(settings,args,self.root,self.backups)):
            row=plans.prepare_yaml(self.settings,args)
            self.assertEqual(self.file.read_bytes(),self.raw)
            with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):plans.execute(self.settings,row["id"])
            nonce=plans.local_pending()[0]["nonce"]
            plans.local_decision(row["id"],nonce,"approve")
            done=plans.execute(self.settings,row["id"])
            self.assertEqual(done["stage"],"done")
            self.assertEqual(journal.status(row["id"])["operation"]["patch"]["entry_index"],1)
            inverse=plans.prepare_yaml(self.settings,{"backup_id":row["id"]},restore=True)
            self.assertEqual(inverse["operation"]["patch"],y.inverse_receipt(done["operation"]["patch"]))
            with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):plans.execute(self.settings,inverse["id"])
            plans.local_decision(inverse["id"],plans.local_pending()[0]["nonce"],"approve")
            self.assertEqual(plans.execute(self.settings,inverse["id"])["stage"],"done")
            self.assertEqual(self.file.read_bytes(),self.raw)
    def test_local_approval_display_and_tool_schema(self):
        op=self.prepare()
        row={"id":"a"*32,"nonce":"x"*43,"stage":"pending","operation":op,"expires":2000000000}
        with patch("bridge_actions.PLANS.local_pending",return_value=[row]):
            rendered=render_write_plans()
        self.assertIn("Adăugare",rendered)
        self.assertIn("poziție 2",rendered)
        self.assertIn("(absent)",rendered)
        self.assertNotIn("!secret keep",rendered)
        tools=definitions({**self.settings,"extended_read":True})
        tool=next(t for t in tools if t["name"]=="bridge_prepare_yaml_change")
        self.assertEqual(tool["inputSchema"]["properties"]["patch"]["anyOf"][1]["properties"]["entry_index"]["maximum"],99)

if __name__=="__main__":unittest.main()
