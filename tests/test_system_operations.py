import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
import system_operations as s
from system_journal import Journal

ID="a"*32
OTHER="b"*32
NOW=datetime(2026,1,1,12,tzinfo=timezone.utc)

class SystemTests(unittest.TestCase):
    def test_strict_args(self):
        for v in (None,{"action":[]},{"action":"shell"},{"action":"restart_core","url":"http://x"},{"action":"app_stop","target":"../x"},{"action":"app_stop","target":"self"},{"action":"app_stop","target":"demo_ha_control_bridge"},{"action":"restore_full","target":"a","recovery_backup":"a"}):
            with self.subTest(v=v),self.assertRaises(BridgeError):s.parse(v)
    def test_check_config_and_restart_uncertain(self):
        send=Mock(return_value={"result":"valid"})
        self.assertEqual(s.inspect({"action":"restart_core"},send=send),"valid")
        send.assert_called_once_with("config/core/check_config",{})
        send.reset_mock()
        stage,obs=s.dispatch({"action":"restart_core"},ID,send=send)
        self.assertEqual(stage,"uncertain")
        self.assertFalse(obs["restart_verified"])
        send.assert_called_once_with("services/homeassistant/restart",{})
    def test_backup_inventory_required(self):
        send=Mock(return_value={"service_response":{"backup":"demo"}})
        ws=Mock(return_value={"slug":"demo","type":"full","protected":False,"date":"2026-01-01T12:00:00Z","password":"synthetic"})
        stage,obs=s.dispatch({"action":"backup_full"},ID,ws,send,NOW)
        self.assertEqual(stage,"done")
        self.assertEqual(obs["backup"],"demo")
        self.assertNotIn("password",obs)
        ws.assert_called_once_with("supervisor/api",{"endpoint":"/backups/demo/info","method":"get"})
        ws.return_value={"slug":"different"}
        with self.assertRaisesRegex(BridgeError,"BACKUP_UNVERIFIED"):s.dispatch({"action":"backup_full"},ID,ws,send,NOW)
    def test_restore_guard_and_projection(self):
        args={"action":"restore_full","target":"old","recovery_backup":"new"}
        def ws(cmd,p):
            slug=p["endpoint"].split("/")[2]
            return {"slug":slug,"type":"full","protected":False,"date":"2026-01-01T11:00:00Z" if slug=="new" else "2025-12-01T11:00:00Z"}
        self.assertEqual(s.inspect(args,ws=ws,now=NOW)["recovery"]["slug"],"new")
        with self.assertRaisesRegex(BridgeError,"RECOVERY_BACKUP_REQUIRED"):s.inspect(args,ws=ws,now=datetime(2026,1,3,tzinfo=timezone.utc))
        send=Mock()
        self.assertEqual(s.dispatch(args,ID,ws,send,NOW)[0],"uncertain")
        send.assert_called_once_with("services/hassio/restore_full",{"slug":"old"},timeout=90)
    def test_app_and_reload_readback(self):
        ws=Mock(return_value={"slug":"demo","state":"stopped","version":"1.0","system_managed":False})
        args={"action":"app_start","target":"demo"}
        self.assertEqual(s.inspect(args,ws=ws)["state"],"stopped")
        ws.return_value["state"]="started"
        self.assertEqual(s.dispatch(args,ID,ws,Mock())[0],"done")
        with self.assertRaisesRegex(BridgeError,"CONFIG_NO_CHANGE"):s.inspect(args,ws=ws)
        ws.return_value["system_managed"]=True
        with self.assertRaisesRegex(BridgeError,"STATE_UNAVAILABLE"):s.inspect(args,ws=ws)
        ws.return_value={"config_entry":{"entry_id":"demo","domain":"example","state":"loaded","data":{"password":"x"}}}
        stage,obs=s.dispatch({"action":"reload_integration","target":"demo"},ID,ws,Mock(return_value={"require_restart":False}))
        self.assertEqual(stage,"done");self.assertNotIn("data",obs)
        with self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):s.dispatch({"action":"reload_integration","target":"demo"},ID,ws,Mock(return_value={"require_restart":True}))

class JournalTests(unittest.TestCase):
    def test_restart_no_replay_and_local_ack(self):
        with tempfile.TemporaryDirectory() as d:
            j=Journal(d);j.begin(ID,{"action":"restart_core"},"valid",12345)
            self.assertEqual(j.status(ID)["stage"],"running")
            reopened=Journal(d)
            self.assertEqual(reopened.recover(),1)
            self.assertEqual(reopened.status(ID)["stage"],"uncertain")
            with self.assertRaisesRegex(BridgeError,"PLAN_CONSUMED"):reopened.begin(ID,{"action":"restart_core"},"valid",12345)
            with self.assertRaisesRegex(BridgeError,"PLAN_BLOCKED"):reopened.begin(OTHER,{"action":"backup_full"},"valid",12345)
            reopened.acknowledge(ID);reopened.begin(OTHER,{"action":"backup_full"},"valid",12345)
            reopened.finish(OTHER,"done",{"backup":"demo"})
            self.assertEqual(Journal(d).status(OTHER)["observed"],{"backup":"demo"})
            with self.assertRaisesRegex(BridgeError,"PLAN_CONSUMED"):reopened.begin(OTHER,{"action":"backup_full"},"valid",12345)
    def test_bad_directory_and_link(self):
        with tempfile.TemporaryDirectory() as d:
            os.chmod(d,0o755)
            with self.assertRaisesRegex(BridgeError,"SYSTEM_JOURNAL_UNAVAILABLE"):Journal(d)
            os.chmod(d,0o700)
            target=Path(d)/"other";target.write_text("unchanged")
            (Path(d)/"system-operations.sqlite3").symlink_to(target)
            with self.assertRaisesRegex(BridgeError,"SYSTEM_JOURNAL_UNAVAILABLE"):Journal(d)
            self.assertEqual(target.read_text(),"unchanged")
    def test_failed_finish_leaves_running(self):
        with tempfile.TemporaryDirectory() as d:
            j=Journal(d);j.begin(ID,{"action":"backup_full"},"valid",12345)
            with self.assertRaisesRegex(BridgeError,"INVALID_ARGUMENTS"):j.finish(ID,"done",{"bad":"x"*5000})
            self.assertEqual(j.status(ID)["stage"],"running")

class SystemPlanTests(unittest.TestCase):
    def test_exact_approval_recovery_and_no_replay(self):
        from bridge_actions import Plans
        from unittest.mock import patch
        settings={"extended_read":True,"read_scope":"all","writes_enabled":True,"write_scope":"approved","system_writes":True}
        with tempfile.TemporaryDirectory() as d:
            plans=Plans();plans.attach_system_journal(Journal(d))
            with patch.object(s,"inspect",return_value="valid"),patch.object(s,"dispatch",return_value=("uncertain",{"request_accepted":True})) as send:
                with self.assertRaisesRegex(BridgeError,"WRITE_DISABLED"):plans.prepare_system({**settings,"system_writes":False},{"action":"restart_core"})
                row=plans.prepare_system(settings,{"action":"restart_core"});id=row["id"]
                self.assertNotIn("nonce",row)
                with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):plans.execute(settings,id)
                send.assert_not_called()
                nonce=plans.local_pending()[0]["nonce"]
                plans.local_decision(id,nonce,"approve")
                self.assertEqual(plans.execute(settings,id)["stage"],"uncertain")
                send.assert_called_once_with({"action":"restart_core"},id)
                restarted=Plans();restarted.attach_system_journal(Journal(d))
                self.assertEqual(restarted.status(id)["stage"],"uncertain")
                self.assertEqual(restarted.status(id)["operation"],row["operation"])
                self.assertEqual(restarted.status(id)["expires"],row["expires"])
                with self.assertRaisesRegex(BridgeError,"PLAN_BLOCKED"):restarted.prepare_system(settings,{"action":"backup_full"})
                with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):restarted.execute(settings,id)
                restarted.local_decision(id,restarted.local_pending()[0]["nonce"],"acknowledge")
                self.assertEqual(restarted.status(id)["stage"],"acknowledged_uncertain")
                send.assert_called_once()
    def test_stale_preflight_no_intent_no_send(self):
        from bridge_actions import Plans
        from unittest.mock import patch
        settings={"extended_read":True,"read_scope":"all","writes_enabled":True,"write_scope":"approved","system_writes":True}
        with tempfile.TemporaryDirectory() as d:
            journal=Journal(d);plans=Plans();plans.attach_system_journal(journal)
            with patch.object(s,"inspect",side_effect=[{"state":"stopped"},{"state":"started"}]),patch.object(s,"dispatch") as send:
                row=plans.prepare_system(settings,{"action":"app_start","target":"demo"});id=row["id"]
                plans.local_decision(id,plans.local_pending()[0]["nonce"],"approve")
                with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):plans.execute(settings,id)
                send.assert_not_called()
                with self.assertRaisesRegex(BridgeError,"PLAN_NOT_FOUND"):journal.status(id)
