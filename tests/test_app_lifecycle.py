import sys
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
import system_operations as s
ID="a"*32
class AppLifecycleTests(unittest.TestCase):
    def fixtures(self):
        row={"slug":"demo_app","repository":"demo","version":None,"version_latest":"2.0","installed":False,"available":True}
        writes=[]
        def ws(cmd,args):
            self.assertEqual(cmd,"supervisor/api")
            path=args["endpoint"]
            if path=="/store/addons":return {"addons":[row.copy()]}
            if path.endswith("/availability"):return {}
            if path.endswith("/info"):return {"slug":"demo_app","version":row["version"],"state":"stopped","system_managed":False}
            writes.append(args)
            if path.endswith("/install"):
                row.update(installed=True,version="2.0")
                return {"job_id":"b"*32}
            if path.endswith("/uninstall"):
                row.update(installed=False,version=None)
                return {}
            raise AssertionError(path)
        return row,ws,writes
    def test_native_install_uninstall_and_reconciliation(self):
        row,ws,writes=self.fixtures()
        for action in ("app_install","app_uninstall"):
            op={"action":action,"target":"demo_app","version":"2.0"}
            prior=s.inspect(op,ws=ws)
            evidence=Mock()
            stage,obs=s.dispatch(op,ID,ws,receipt=evidence,prior=prior)
            self.assertEqual(stage,"done")
            self.assertEqual(obs["installed"],action=="app_install")
            self.assertEqual(s.reconcile({"id":ID,"operation":{**op,"prior":prior}},evidence.call_args.args[0],ws),obs)
        self.assertEqual(writes,[{"endpoint":"/store/addons/demo_app/install","method":"post","data":{"background":True}},{"endpoint":"/addons/demo_app/uninstall","method":"post","data":{"remove_config":False},"timeout":60}])
    def test_version_drift_and_protected_app(self):
        row,ws,writes=self.fixtures()
        op={"action":"app_install","target":"demo_app","version":"2.0"}
        prior=s.inspect(op,ws=ws)
        row["version_latest"]="3.0"
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):s.dispatch(op,ID,ws,prior=prior)
        self.assertEqual(writes,[])
        with self.assertRaises(BridgeError):s.parse({**op,"target":"local_ha_control_bridge"})
        row.update(installed=True,version="2.0")
        def managed(cmd,args):
            if args["endpoint"].endswith("/info"):return {"slug":"demo_app","version":"2.0","state":"started","system_managed":False}
            return ws(cmd,args)
        with self.assertRaisesRegex(BridgeError,"APP_STOP_REQUIRED"):s.inspect({**op,"action":"app_uninstall"},ws=managed)

    def test_ineligible_catalog_rows_do_not_break_valid_entries_or_authorize_ambiguous_targets(self):
        row={"slug":"demo_app","repository":"demo","version":None,"version_latest":"2.0","installed":False,"available":True}
        rows=[row,{**row,"slug":"demo_secret"},{"slug":"invalid/route"},{**row,"slug":"duplicated"},{**row,"slug":"duplicated"},{**row,"slug":"local_ha_control_bridge"},{**row,"slug":"bad_flags","available":None},None]
        ws=Mock(return_value={"addons":rows})
        result,summary=s.app_store_catalog(ws,with_summary=True)
        self.assertEqual(result,[row])
        self.assertEqual(summary,{"source_total":8,"omitted":{"unsupported_identity":3,"duplicate_identity":2,"protected":1,"unsupported_metadata":1}})
        self.assertEqual(s.app_store_state("demo_app",ws),row)
        for slug in ("duplicated","bad_flags","local_ha_control_bridge"):
            with self.assertRaisesRegex(BridgeError,"APP_STORE_UNVERIFIED"):s.app_store_state(slug,ws)
        with self.assertRaisesRegex(BridgeError,"INVALID_UPSTREAM_RESPONSE"):s.app_store_catalog(Mock(return_value={"addons":{}}))

    def test_worker_catalog_filter_parity(self):
        row={"slug":"demo_app","repository":"demo","version":None,"version_latest":"2.0+build","installed":False,"available":True}
        rows=[row,{**row,"slug":"a"*36},{**row,"slug":"wifi_key_test"},{**row,"slug":"demo2","version_latest":"1.2.3.4"},{**row,"slug":"demo3","repository":"master_key"}]
        result,summary=s.app_store_catalog(Mock(return_value={"addons":rows}),with_summary=True)
        self.assertEqual(result,[row])
        self.assertEqual(summary["source_total"],5)
        self.assertEqual(summary["omitted"]["unsupported_identity"],2)
        self.assertEqual(summary["omitted"]["unsupported_metadata"],2)
