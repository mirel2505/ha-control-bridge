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
        stage,obs=s.dispatch({"action":"restart_core"},ID,send=send,prior="valid")
        self.assertEqual(stage,"uncertain")
        self.assertFalse(obs["restart_verified"])
        self.assertEqual([x.args[0] for x in send.call_args_list],["config/core/check_config","services/homeassistant/restart"])
        send.reset_mock();send.return_value={"result":"invalid"}
        with self.assertRaisesRegex(BridgeError,"INVALID_CONFIGURATION"):s.dispatch({"action":"restart_core"},ID,send=send,prior="valid")
        send.assert_called_once_with("config/core/check_config",{})
    def test_backup_inventory_required(self):
        send=Mock(side_effect=lambda path,*a,**kw:{"result":"valid"} if path=="config/core/check_config" else {"service_response":{"backup":"demo"}})
        ws=Mock(return_value={"backups":[{"backup_id":"demo","name":"HA Control "+ID,"date":"2026-01-01T12:00:00Z","agents":{"private":{"size":100}},"failed_agent_ids":[],"password":"synthetic"}]})
        stage,obs=s.dispatch({"action":"backup_full"},ID,ws,send,NOW,prior="valid")
        self.assertEqual(stage,"done")
        self.assertEqual(obs["backup"],"demo")
        self.assertNotIn("password",obs)
        ws.assert_called_once_with("backup/info",{})
        ws.return_value={"backups":[]}
        from unittest.mock import patch
        with patch("system_operations.time.sleep"),self.assertRaisesRegex(BridgeError,"BACKUP_UNVERIFIED"):s.dispatch({"action":"backup_full"},ID,ws,send,NOW,prior="valid")
    def test_restore_guard_and_projection(self):
        args={"action":"restore_full","target":"old","recovery_backup":"new"}
        def ws(cmd,p):
            slug=p["endpoint"].split("/")[2]
            return {"slug":slug,"type":"full","protected":False,"date":"2026-01-01T11:00:00Z" if slug=="new" else "2025-12-01T11:00:00Z","size_bytes":100,"homeassistant":"2026.1.0","homeassistant_exclude_database":False,"location":None,"locations":[None],"location_attributes":{".local":{"size_bytes":100,"protected":False}}}
        prior=s.inspect(args,ws=ws,now=NOW)
        self.assertEqual(prior["recovery"]["slug"],"new")
        self.assertEqual(prior["metadata_version"],1)
        with self.assertRaisesRegex(BridgeError,"RECOVERY_BACKUP_REQUIRED"):s.inspect(args,ws=ws,now=datetime(2026,1,3,tzinfo=timezone.utc))
        send=Mock()
        self.assertEqual(s.dispatch(args,ID,ws,send,NOW,prior=prior)[0],"uncertain")
        send.assert_called_once_with("services/hassio/restore_full",{"slug":"old"},timeout=90)
        send.reset_mock()
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):s.dispatch(args,ID,ws,send,NOW,prior=None)
        send.assert_not_called()
    def test_app_and_reload_readback(self):
        ws=Mock(return_value={"slug":"demo","state":"stopped","version":"1.0","system_managed":False})
        args={"action":"app_start","target":"demo"}
        prior=s.inspect(args,ws=ws)
        self.assertEqual(prior["state"],"stopped")
        send=Mock(side_effect=lambda *a,**k:ws.return_value.update(state="started"))
        self.assertEqual(s.dispatch(args,ID,ws,send,prior=prior)[0],"done")
        send.assert_called_once()
        stale=Mock()
        with self.assertRaises(BridgeError):s.dispatch(args,ID,ws,stale,prior=prior)
        stale.assert_not_called()
        with self.assertRaisesRegex(BridgeError,"CONFIG_NO_CHANGE"):s.inspect(args,ws=ws)
        ws.return_value["system_managed"]=True
        with self.assertRaisesRegex(BridgeError,"STATE_UNAVAILABLE"):s.inspect(args,ws=ws)
        ws.return_value={"config_entry":{"entry_id":"demo","domain":"example","state":"loaded","disabled_by":None,"supports_unload":True,"created_at":100.0}}
        op={"action":"reload_integration","target":"demo"}
        prior=s.inspect(op,ws=ws)
        stage,obs=s.dispatch(op,ID,ws,Mock(return_value={"require_restart":False}),prior=prior)
        self.assertEqual(stage,"done");self.assertEqual(obs,prior)
        receipt=Mock()
        self.assertEqual(s.dispatch(op,ID,ws,Mock(return_value={"require_restart":True}),prior=prior,receipt=receipt),("uncertain",None))
        receipt.assert_called_once_with({"accepted":True,"require_restart":True})

class AppReadbackTests(unittest.TestCase):
    def test_transient_error_followed_by_stopped_never_reissues_write(self):
        from unittest.mock import patch
        row={"slug":"demo","version":"1.0","system_managed":False}
        ws=Mock(side_effect=[{**row,"state":"started"},{**row,"state":"error"},{**row,"state":"stopping"},{**row,"state":"stopped"}])
        send=Mock()
        with patch("system_operations.time.sleep"):
            stage,obs=s.dispatch({"action":"app_stop","target":"demo"},ID,ws,send,NOW,prior={"slug":"demo","state":"started","version":"1.0"})
        self.assertEqual((stage,obs["state"]),("done","stopped"))
        send.assert_called_once_with("services/hassio/addon_stop",{"addon":"demo"})
        self.assertEqual(ws.call_count,4)
    def test_persistent_error_and_invalid_identity_fail_closed(self):
        from unittest.mock import patch
        row={"slug":"demo","version":"1.0","system_managed":False,"state":"error"}
        ws=Mock(side_effect=[{**row,"state":"started"}]+[row]*4);send=Mock()
        prior={"slug":"demo","state":"started","version":"1.0"}
        with patch("system_operations.time.sleep"):
            with self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):s.dispatch({"action":"app_stop","target":"demo"},ID,ws,send,NOW,prior=prior)
        self.assertEqual(ws.call_count,5);send.assert_called_once()
        ws.side_effect=None;ws.return_value=row
        with self.assertRaisesRegex(BridgeError,"STATE_UNAVAILABLE"):s.inspect({"action":"app_stop","target":"demo"},ws=ws)
        ws.reset_mock();send.reset_mock();ws.return_value={**row,"slug":"other"}
        with self.assertRaisesRegex(BridgeError,"STATE_UNAVAILABLE"):s.dispatch({"action":"app_stop","target":"demo"},ID,ws,send,NOW,prior=prior)
        ws.assert_called_once();send.assert_not_called()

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
                self.assertEqual(send.call_args.args,({"action":"restart_core"},id))
                self.assertEqual(send.call_args.kwargs["prior"],"valid")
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

class JournalRetentionTests(unittest.TestCase):
    def test_rotation_preserves_consumed_ids_and_recent_records(self):
        from unittest.mock import patch
        now=[200000]
        with tempfile.TemporaryDirectory() as d,patch("system_journal.MAX_RECORDS",3):
            j=Journal(d,clock=lambda:now[0])
            ids=[format(i,"032x") for i in range(1,5)]
            for id,expiry in zip(ids[:3],[100,200,199999]):
                j.begin(id,{"action":"backup_full"},"valid",expiry)
                j.finish(id,"done",{"backup":"demo"})
            j.begin(ids[3],{"action":"backup_full"},"valid",200300)
            j.finish(ids[3],"done",{"backup":"new"})
            reopened=Journal(d,clock=lambda:now[0])
            for id in ids[:2]:
                with self.assertRaisesRegex(BridgeError,"PLAN_ARCHIVED"):reopened.status(id)
                with self.assertRaisesRegex(BridgeError,"PLAN_CONSUMED"):reopened.begin(id,{"action":"backup_full"},"valid",200300)
            self.assertEqual(reopened.status(ids[2])["stage"],"done")
            self.assertEqual(reopened.status(ids[3])["observed"],{"backup":"new"})
    def test_recent_records_and_uncertain_never_deleted(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d,patch("system_journal.MAX_RECORDS",1):
            j=Journal(d,clock=lambda:200000)
            j.begin(ID,{"action":"restart_core"},"valid",100)
            j.recover()
            with self.assertRaisesRegex(BridgeError,"PLAN_BLOCKED"):j.begin(OTHER,{"action":"backup_full"},"valid",200300)
            self.assertEqual(j.status(ID)["stage"],"uncertain")
            j.acknowledge(ID)
            j.begin(OTHER,{"action":"backup_full"},"valid",200300)
            j.finish(OTHER,"done",{"backup":"new"})
            with self.assertRaisesRegex(BridgeError,"SYSTEM_JOURNAL_LIMIT"):j.begin("c"*32,{"action":"backup_full"},"valid",200300)
            self.assertEqual(j.status(OTHER)["stage"],"done")
    def test_tombstone_limit_fails_closed_without_deleting_record(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d,patch("system_journal.MAX_RECORDS",1),patch("system_journal.MAX_TOMBSTONES",0):
            j=Journal(d,clock=lambda:200000)
            j.begin(ID,{"action":"backup_full"},"valid",100)
            j.finish(ID,"done",{"backup":"demo"})
            with self.assertRaisesRegex(BridgeError,"SYSTEM_JOURNAL_LIMIT"):j.begin(OTHER,{"action":"backup_full"},"valid",200300)
            self.assertEqual(j.status(ID)["stage"],"done")

class ReconciliationTests(unittest.TestCase):
    def row(self,**changes):
        return {"backup_id":"demo","name":"HA Control "+ID,"date":NOW.isoformat(),"agents":{"local":{"size":100}},"failed_agent_ids":[],**changes}
    def test_exact_legacy_backup_no_replay_after_restart(self):
        from bridge_actions import Plans
        from unittest.mock import patch
        settings={"extended_read":True,"read_scope":"all","writes_enabled":True,"write_scope":"approved","system_writes":True}
        with tempfile.TemporaryDirectory() as d:
            j=Journal(d);j.begin(ID,{"action":"backup_full"},"valid",int(NOW.timestamp())+120);j.finish(ID,"uncertain",None)
            p=Plans();p.attach_system_journal(Journal(d))
            ws=Mock(return_value={"backups":[self.row()]})
            with patch.object(s,"_exchange",ws),patch.object(s,"dispatch") as dispatch:
                status=p.status(ID,settings);self.assertEqual(status["stage"],"done")
                self.assertEqual(status["observed"]["backup"],"demo")
                self.assertEqual(p.status(ID,settings)["stage"],"done")
                dispatch.assert_not_called();ws.assert_called_once_with("backup/info",{})
            self.assertEqual(Journal(d).status(ID)["stage"],"done")
            self.assertEqual(p.local_pending(),[])
    def test_wrong_name_id_date_failed_duplicate_missing_size_rejected(self):
        variants=[[self.row(name="unrelated")],[self.row(backup_id="other")],[self.row(date="2025-01-01T00:00:00Z")],[self.row(failed_agent_ids=["bad"])],[self.row(),self.row()],[self.row(agents={})],[self.row(type="partial")]]
        for rows in variants:
            with self.subTest(rows=rows),self.assertRaises(BridgeError):
                s.named_backup(ID,Mock(return_value={"backups":rows}),NOW.replace(hour=11),NOW.replace(hour=13),"demo")
    def test_readback_failure_preserves_receipt_and_read_only_reconciliation(self):
        from unittest.mock import patch
        receipt=Mock();send=Mock(return_value={})
        with patch("system_operations.time.sleep"),self.assertRaises(BridgeError):
            s.dispatch({"action":"app_stop","target":"demo"},ID,Mock(side_effect=[{"slug":"demo","state":"started","version":"1","system_managed":False}]+[BridgeError("ADMIN_READ_FAILED")]*4),send,NOW,receipt=receipt,prior={"slug":"demo","state":"started","version":"1"})
        receipt.assert_called_once_with({"accepted":True});send.assert_called_once()
        record={"id":ID,"operation":{"kind":"system","action":"app_stop","target":"demo","prior":{"state":"started","version":"1"}}}
        ws=Mock(return_value={"result":"ok","data":{"slug":"demo","state":"stopped","version":"1","system_managed":False}})
        self.assertIsNone(s.reconcile(record,None,ws))
        self.assertEqual(s.reconcile(record,{"accepted":True},ws)["state"],"stopped")
        self.assertIsNone(s.reconcile({**record,"operation":{"action":"app_restart"}},{"accepted":True},ws))
        self.assertIsNone(s.reconcile({**record,"operation":{"action":"restore_full"}},{"accepted":True},ws))
    def test_backup_receipt_durable_and_failed_read_never_replays(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            j=Journal(d);j.begin(ID,{"action":"backup_full"},"valid",int(NOW.timestamp())+120)
            send=Mock(side_effect=[{"result":"valid"},{"service_response":{"backup":"demo"}}])
            with patch("system_operations.time.sleep"),self.assertRaises(BridgeError):
                s.dispatch({"action":"backup_full"},ID,Mock(side_effect=BridgeError("ADMIN_READ_FAILED")),send,NOW,receipt=lambda v:j.record_receipt(ID,v),prior="valid")
            j.finish(ID,"uncertain",None)
            reopened=Journal(d);self.assertEqual(reopened.receipt(ID),{"accepted":True,"backup":"demo"})
            self.assertEqual(send.call_count,2)
            self.assertEqual(send.call_args_list[0].args[0],"config/core/check_config")
            self.assertEqual(send.call_args_list[1].args[0],"services/hassio/backup_full?return_response")
            obs=s.reconcile(reopened.status(ID),reopened.receipt(ID),Mock(return_value={"backups":[self.row()]}),NOW)
            reopened.reconcile(ID,obs);self.assertEqual(reopened.status(ID)["stage"],"done")
            with self.assertRaisesRegex(BridgeError,"PLAN_CONSUMED"):reopened.begin(ID,{"action":"backup_full"},"valid",int(NOW.timestamp())+120)
    def test_reload_identity_and_stable_state(self):
        from unittest.mock import patch
        op={"action":"reload_integration","target":"demo"}
        row={"entry_id":"demo","domain":"example","state":"loaded","disabled_by":None,"supports_unload":True,"created_at":100.0}
        ws=Mock(return_value={"config_entry":row})
        prior=s.inspect(op,ws=ws)
        ws.side_effect=[{"config_entry":row},BridgeError("ADMIN_READ_FAILED"),{"config_entry":{**row,"state":"setup_in_progress"}},{"config_entry":row}]
        send=Mock(return_value={"require_restart":False})
        with patch("system_operations.time.sleep"):
            stage,obs=s.dispatch(op,ID,ws,send,NOW,prior=prior)
        self.assertEqual(stage,"done");self.assertEqual(obs,prior);send.assert_called_once()
        for changed in ({**row,"created_at":101.0},{**row,"supports_unload":False},{**row,"domain":"homeassistant"},{**row,"disabled_by":"user"}):
            ws.side_effect=None;ws.return_value={"config_entry":changed};send.reset_mock()
            with self.assertRaises(BridgeError):s.dispatch(op,ID,ws,send,NOW,prior=prior)
            send.assert_not_called()
        ws.return_value={"config_entry":row};send.reset_mock()
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):s.dispatch(op,ID,ws,send,NOW,prior={k:v for k,v in prior.items() if k!="identity"})
        send.assert_not_called()

class ExactUpdateTests(unittest.TestCase):
    def fixtures(self,provider="marketplace",features=23):
        registry={"entity_id":"update.fixture","platform":provider,"unique_id":"fixture_package","disabled_by":None}
        row={"entity_id":"update.fixture","state":"on","attributes":{"installed_version":"1.0","latest_version":"2.0","supported_features":features,"in_progress":False}}
        ws=Mock(return_value=registry)
        read=Mock(return_value=row)
        return ws,read,row
    def test_exact_target_version_and_readback(self):
        ws,read,row=self.fixtures()
        args={"action":"install_update","target":"update.fixture","version":"2.0","backup":False}
        prior=s.inspect(args,ws=ws,read=read)
        def mutate(*a,**kw):
            row["attributes"]["installed_version"]="2.0"
            row["state"]="off"
        send=Mock(side_effect=mutate);receipt=Mock()
        stage,observed=s.dispatch(args,ID,ws,send,NOW,receipt,prior,read)
        self.assertEqual(stage,"done")
        self.assertEqual(observed["installed_version"],"2.0")
        self.assertNotIn("unique_id",observed)
        send.assert_called_once_with("services/update/install",{"entity_id":"update.fixture","version":"2.0"},timeout=90)
        receipt.assert_called_once_with({"accepted":True})
        record={"id":ID,"operation":{**args,"prior":prior}}
        self.assertEqual(s.reconcile(record,{"accepted":True},ws,NOW,read),observed)
        self.assertIsNone(s.reconcile(record,None,ws,NOW,read))
    def test_refuse_latest_only_untrusted_provider_and_stale_version(self):
        args={"action":"install_update","target":"update.fixture","version":"2.0","backup":False}
        for provider,features,code in (("hassio",29,"UPDATE_FEATURE_UNSUPPORTED"),("template",23,"UPDATE_PROVIDER_UNSUPPORTED")):
            ws,read,_=self.fixtures(provider,features)
            with self.assertRaisesRegex(BridgeError,code):s.inspect(args,ws=ws,read=read)
        ws,read,row=self.fixtures()
        prior=s.inspect(args,ws=ws,read=read)
        row["attributes"]["latest_version"]="3.0"
        send=Mock()
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):s.dispatch(args,ID,ws,send,NOW,prior=prior,read=read)
        send.assert_not_called()
        for bad in ({**args,"target":"update.ha_control_bridge_update"},{**args,"target":"update.fixture,update.other"},{**args,"backup":"true"},{**args,"version":"https://example.invalid"}):
            with self.assertRaises(BridgeError):s.parse(bad)
    def test_failed_readback_does_not_repeat_update(self):
        from unittest.mock import patch
        ws,read,_=self.fixtures()
        args={"action":"install_update","target":"update.fixture","version":"2.0","backup":False}
        prior=s.inspect(args,ws=ws,read=read)
        send=Mock();receipt=Mock()
        with patch("system_operations.time.sleep"),self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):
            s.dispatch(args,ID,ws,send,NOW,receipt,prior,read)
        send.assert_called_once();receipt.assert_called_once()

class MarketplaceLifecycleTests(unittest.TestCase):
    def fixture(self):
        repo={"id":"1234","full_name":"example/fixture","category":"integration","domain":"fixture","installed":False,"can_install":True,"custom":False,"installed_version":"","available_version":"2.0"}
        calls=[]
        def ws(cmd,args):
            calls.append((cmd,args))
            if cmd=="marketplace/repositories/list":return [repo.copy()]
            if cmd=="config_entries/get":return []
            if cmd=="marketplace/repository/install":
                self.assertEqual(args,{"repository":"1234","version":"2.0","confirm_replace_built_in":False})
                repo.update(installed=True,installed_version="2.0")
                return None
            if cmd=="marketplace/repository/uninstall":
                self.assertEqual(args,{"repository":"1234"})
                repo.update(installed=False,installed_version="")
                return None
            raise AssertionError(cmd)
        return repo,ws,calls
    def test_install_uninstall_exact_and_reconciliation(self):
        repo,ws,calls=self.fixture()
        for action in ("marketplace_install","marketplace_uninstall"):
            op={"action":action,"target":"1234","version":"2.0"}
            prior=s.inspect(op,ws=ws)
            receipt=Mock()
            stage,obs=s.dispatch(op,ID,ws,Mock(),NOW,receipt,prior)
            self.assertEqual(stage,"done")
            self.assertEqual(obs["installed"],action=="marketplace_install")
            receipt.assert_called_once_with({"accepted":True})
            self.assertEqual(s.reconcile({"id":ID,"operation":{**op,"prior":prior}},{"accepted":True},ws),obs)
        self.assertEqual(sum(cmd=="marketplace/repository/install" for cmd,_ in calls),1)
        self.assertEqual(sum(cmd=="marketplace/repository/uninstall" for cmd,_ in calls),1)
    def test_reject_in_use_stale_and_protected(self):
        repo,ws,calls=self.fixture()
        op={"action":"marketplace_install","target":"1234","version":"2.0"}
        prior=s.inspect(op,ws=ws)
        repo["available_version"]="3.0"
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):s.dispatch(op,ID,ws,Mock(),NOW,prior=prior)
        self.assertFalse(any(cmd=="marketplace/repository/install" for cmd,_ in calls))
        repo.update(installed=True,installed_version="2.0")
        def used(cmd,args):
            if cmd=="config_entries/get":return [{"domain":"fixture"}]
            return ws(cmd,args)
        with self.assertRaisesRegex(BridgeError,"MARKETPLACE_REPOSITORY_IN_USE"):s.inspect({**op,"action":"marketplace_uninstall"},ws=used)
        repo["domain"]="ha_control_bridge"
        self.assertEqual(s.marketplace_catalog(ws),[])
        for bad in ({**op,"target":"https://example.invalid"},{**op,"confirm_replace_built_in":True},{**op,"version":"../main"}):
            with self.assertRaises(BridgeError):s.parse(bad)

class LatestUpdateTests(unittest.TestCase):
    fixtures=ExactUpdateTests.fixtures
    def test_latest_only_is_explicit_and_never_sends_version(self):
        ws,read,row=self.fixtures("hassio",29)
        op={"action":"install_latest_update","target":"update.fixture","version":"2.0","backup":True}
        prior=s.inspect(op,ws=ws,read=read)
        def mutate(*a,**kw):
            row["attributes"]["installed_version"]="2.0"
            row["state"]="off"
        send=Mock(side_effect=mutate)
        self.assertEqual(s.dispatch(op,ID,ws,send,NOW,prior=prior,read=read)[0],"done")
        send.assert_called_once_with("services/update/install",{"entity_id":"update.fixture","backup":True},timeout=90)
    def test_latest_drift_cannot_be_confirmed_and_no_fallback(self):
        from unittest.mock import patch
        op={"action":"install_latest_update","target":"update.fixture","version":"2.0","backup":False}
        ws,read,row=self.fixtures("hassio",29)
        prior=s.inspect(op,ws=ws,read=read)
        def mutate(*a,**kw):
            row["attributes"]["installed_version"]="3.0"
            row["state"]="off"
        send=Mock(side_effect=mutate)
        with patch("system_operations.time.sleep"),self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):
            s.dispatch(op,ID,ws,send,NOW,prior=prior,read=read)
        send.assert_called_once()
        for provider,features in (("marketplace",29),("hassio",15)):
            ws,read,_=self.fixtures(provider,features)
            with self.assertRaisesRegex(BridgeError,"UPDATE_FEATURE_UNSUPPORTED"):s.inspect(op,ws=ws,read=read)


class DurableRecoveryRegressionTests(unittest.TestCase):
    def test_interrupted_finalization_never_overwrites_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            j=Journal(d)
            j.begin(ID,{"action":"backup_full"},"valid",12345)
            j.record_receipt(ID,{"accepted":True,"backup":"fixture"})
            self.assertTrue(j.mark_uncertain(ID))
            self.assertFalse(j.mark_uncertain(ID))
            self.assertEqual(j.receipt(ID),{"accepted":True,"backup":"fixture"})
            with self.assertRaisesRegex(BridgeError,"INVALID_ARGUMENTS"):j.reconcile(ID,None)
            self.assertEqual(j.status(ID)["stage"],"uncertain")
            j.reconcile(ID,{"backup":"fixture"})
            self.assertFalse(j.mark_uncertain(ID))
            self.assertEqual(j.status(ID)["observed"],{"backup":"fixture"})

    def test_unexpected_adapter_exception_records_uncertainty_without_replay(self):
        from bridge_actions import Plans
        from unittest.mock import patch
        settings={"extended_read":True,"read_scope":"all","writes_enabled":True,"write_scope":"approved","system_writes":True}
        with tempfile.TemporaryDirectory() as d:
            j=Journal(d);p=Plans();p.attach_system_journal(j)
            def interrupted(*args,**kwargs):
                kwargs["receipt"]({"accepted":True,"backup":"fixture"})
                raise ValueError("synthetic adapter interruption")
            with patch.object(s,"inspect",return_value="valid"),patch.object(s,"dispatch",side_effect=interrupted) as send:
                row=p.prepare_system(settings,{"action":"backup_full"})
                id=row["id"]
                p.local_decision(id,p.local_pending()[0]["nonce"],"approve")
                with self.assertRaises(ValueError):p.execute(settings,id)
                self.assertEqual(j.status(id)["stage"],"uncertain")
                self.assertEqual(j.receipt(id),{"accepted":True,"backup":"fixture"})
                with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):p.execute(settings,id)
                restarted=Plans();restarted.attach_system_journal(Journal(d))
                self.assertEqual(restarted.status(id)["stage"],"uncertain")
                self.assertNotIn("observed",restarted.status(id))
                send.assert_called_once()

    def test_reconciled_result_limit_matches_original_kind(self):
        with tempfile.TemporaryDirectory() as d:
            j=Journal(d)
            j.begin_projected(ID,{"kind":"configuration","domain":"script","config_id":"fixture"},12345)
            j.mark_uncertain(ID)
            observed={"configuration":{"description":"x"*5000}}
            j.reconcile(ID,observed)
            self.assertEqual(j.status(ID)["observed"],observed)
            j.begin(OTHER,{"action":"backup_full"},"valid",12345)
            j.mark_uncertain(OTHER)
            with self.assertRaisesRegex(BridgeError,"INVALID_ARGUMENTS"):j.reconcile(OTHER,{"bad":"x"*5000})
            self.assertEqual(j.status(OTHER)["stage"],"uncertain")

class UpdateMarkerTests(unittest.TestCase):
    fixtures=ExactUpdateTests.fixtures
    def test_skip_and_clear_exact_readback(self):
        ws,read,row=self.fixtures()
        row["attributes"].update(skipped_version=None,auto_update=False)
        op={"action":"skip_update","target":"update.fixture","version":"2.0"}
        for action,state,marker,service in (("skip_update","off","2.0","skip"),("clear_skipped_update","on",None,"clear_skipped")):
            op["action"]=action
            prior=s.inspect(op,ws=ws,read=read)
            def mutate(*a,**kw):
                row["state"]=state
                row["attributes"]["skipped_version"]=marker
            send=Mock(side_effect=mutate);receipt=Mock()
            stage,observed=s.dispatch(op,ID,ws,send,NOW,receipt,prior,read)
            self.assertEqual(stage,"done")
            self.assertEqual(observed["skipped_version"],marker)
            self.assertEqual(observed["installed_version"],prior["installed_version"])
            send.assert_called_once_with("services/update/"+service,{"entity_id":op["target"]})
            receipt.assert_called_once_with({"accepted":True})
            record={"id":ID,"operation":{**op,"prior":prior}}
            self.assertEqual(s.reconcile(record,{"accepted":True},ws,NOW,read),observed)
            self.assertIsNone(s.reconcile(record,None,ws,NOW,read))

    def test_marker_missing_auto_update_and_drift(self):
        op={"action":"skip_update","target":"update.fixture","version":"2.0"}
        ws,read,row=self.fixtures()
        with self.assertRaisesRegex(BridgeError,"UPDATE_FEATURE_UNSUPPORTED"):s.inspect(op,ws=ws,read=read)
        row["attributes"].update(skipped_version=None,auto_update=True)
        with self.assertRaisesRegex(BridgeError,"UPDATE_FEATURE_UNSUPPORTED"):s.inspect(op,ws=ws,read=read)
        row["attributes"]["auto_update"]=False
        prior=s.inspect(op,ws=ws,read=read)
        row["attributes"]["latest_version"]="3.0"
        send=Mock()
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):s.dispatch(op,ID,ws,send,NOW,prior=prior,read=read)
        send.assert_not_called()
        row["attributes"]["latest_version"]="2.0"
        from unittest.mock import patch
        with patch("system_operations.time.sleep"),self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):
            s.dispatch(op,ID,ws,send,NOW,prior=prior,read=read)
        send.assert_called_once()
        for bad in ({**op,"backup":False},{**op,"target":"update.ha_control_bridge"},{**op,"version":"../main"}):
            with self.assertRaises(BridgeError):s.parse(bad)

class RestoreMetadataTests(unittest.TestCase):
    def fixture(self):
        def row(slug,date):
            return {"slug":slug,"type":"full","protected":False,"date":date,"size_bytes":100,"homeassistant":"2026.1.0","homeassistant_exclude_database":False,"location":None,"locations":[None],"location_attributes":{".local":{"size_bytes":100,"protected":False}},"extra":{"password":"private"}}
        rows={"old":row("old","2025-12-01T11:00:00Z"),"new":row("new","2026-01-01T11:00:00Z")}
        return rows,lambda cmd,p:rows[p["endpoint"].split("/")[2]]
    def test_refuses_unusable_recovery_metadata(self):
        args={"action":"restore_full","target":"old","recovery_backup":"new"}
        for patch in ({"protected":True},{"size_bytes":0},{"homeassistant_exclude_database":True},{"homeassistant":None},{"locations":[None,"remote"]},{"location_attributes":{".local":{"size_bytes":99,"protected":False}}},{"date":"2026-01-01T12:00:30Z"}):
            rows,ws=self.fixture();rows["new"].update(patch)
            with self.subTest(patch=patch),self.assertRaises(BridgeError):s.inspect(args,ws=ws,now=NOW)
    def test_drift_after_preparation_never_dispatches(self):
        args={"action":"restore_full","target":"old","recovery_backup":"new"}
        rows,ws=self.fixture();prior=s.inspect(args,ws=ws,now=NOW)
        self.assertNotIn("private",str(prior))
        rows["new"]["size_bytes"]=200;rows["new"]["location_attributes"][".local"]["size_bytes"]=200
        send=Mock()
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):s.dispatch(args,ID,ws,send,NOW,prior=prior)
        send.assert_not_called()
