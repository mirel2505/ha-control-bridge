import io
import json
import sys
import unittest
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ha_control_bridge"))
import bridge


class BridgeTests(unittest.TestCase):
    def test_fixed_destination_and_get(self):
        opener = Mock()
        opener.open.return_value.__enter__ = Mock(return_value=io.BytesIO(b'{"version":"test"}'))
        opener.open.return_value.__exit__ = Mock(return_value=False)
        self.assertEqual(bridge.read_core("config", "test-token", opener), {"version": "test"})
        req = opener.open.call_args.args[0]
        self.assertEqual(req.full_url, "http://supervisor/core/api/config")
        self.assertEqual(req.get_method(), "GET")

    def test_service_catalog_is_a_fixed_get(self):
        opener=Mock()
        opener.open.return_value.__enter__=Mock(return_value=io.BytesIO(b'[]'))
        opener.open.return_value.__exit__=Mock(return_value=False)
        self.assertEqual(bridge.read_core("services","test-token",opener),[])
        req=opener.open.call_args.args[0]
        self.assertEqual(req.full_url,"http://supervisor/core/api/services")
        self.assertEqual(req.get_method(),"GET")
    def test_reject_arbitrary_paths(self):
        for path in ("http://example.org", "services/switch/turn_on", "../", "states/sensor.a/../b"):
            with self.subTest(path=path), self.assertRaisesRegex(bridge.BridgeError, "OPERATION_NOT_ALLOWED"):
                bridge.read_core(path, "test-token", Mock())

    def test_missing_token(self):
        with self.assertRaisesRegex(bridge.BridgeError, "SUPERVISOR_TOKEN_MISSING"):
            bridge.read_core("config", "")

    def test_http_auth_error(self):
        opener = Mock()
        opener.open.side_effect = HTTPError("http://supervisor", 401, "private", {}, None)
        with self.assertRaisesRegex(bridge.BridgeError, "AUTHENTICATION_FAILED"):
            bridge.read_core("config", "test-token", opener)

    def test_redirect_rejected(self):
        self.assertIsNone(bridge.NoRedirect().redirect_request(None, None, 302, "", {}, "http://example.org"))

    def test_connection(self):
        result = bridge.connection(lambda _: {"version": "test"})
        self.assertTrue(result["connected"])
        self.assertFalse(result["writes_enabled"])
        self.assertFalse(result["remote_enabled"])

    def test_invalid_connection_response(self):
        self.assertFalse(bridge.connection(lambda _: [])["connected"])

    def test_inventory_minimizes(self):
        result = bridge.inventory(lambda _: [{"entity_id":"sensor.a","attributes":{"secret":"x"}},{"entity_id":"climate.b"}])
        self.assertEqual(result, {"total":2,"domains":{"climate":1,"sensor":1}})

    def test_invalid_entity(self):
        for entity in ("switch.a", "sensor.a?x", "sensor.a/../b", "sensor.a%2fb"):
            with self.assertRaisesRegex(bridge.BridgeError, "INVALID_ENTITY_ID"):
                bridge.entity_state(entity, Mock())

    def test_entity_allowlist(self):
        row = {"entity_id":"sensor.a","state":"3","attributes":{"secret":"x","unit_of_measurement":"C"}}
        result = bridge.entity_state("sensor.a", lambda _: row)
        self.assertNotIn("secret", json.dumps(result))
        self.assertEqual(result["state"], "3")

    def test_entity_mismatch(self):
        with self.assertRaisesRegex(bridge.BridgeError, "INVALID_UPSTREAM_RESPONSE"):
            bridge.entity_state("sensor.a", lambda _: {"entity_id":"sensor.b"})

    def test_escape(self):
        self.assertEqual(bridge.escape("<script>"), "&lt;script&gt;")


    def test_generator_render(self):
        with patch.object(bridge, "connection", return_value={"connected":False,"error":"test"}):
            page = bridge.render({}, "test-nonce")
        self.assertIn('nonce="test-nonce"', page)
        self.assertIn("crypto.getRandomValues", page)
        self.assertIn("Copy token", page)
        self.assertNotIn("{{SCRIPT_NONCE}}", page)
        self.assertNotIn("Math.random", page)
        self.assertIn("HA CONTROL / BRIDGE "+bridge.VERSION,page)
        self.assertIn("Copy endpoint",page)
        self.assertIn("https://login.tailscale.com/admin/settings/keys",page)
        self.assertNotIn("{{BRIDGE_VERSION}}",page)

if __name__ == "__main__":
    unittest.main()

class TemplateSecurityTests(unittest.TestCase):
    def test_dynamic_text_not_reinterpreted_as_template(self):
        with patch.object(bridge,"connection",return_value={"connected":False,"error":"{{WRITE_PLANS}}"}),patch.object(bridge,"render_write_plans",return_value="<p>synthetic plan</p>"):
            page=bridge.render({},"test-nonce")
        self.assertEqual(page.count("<p>synthetic plan</p>"),1)
        self.assertIn("{{WRITE_PLANS}}",page)

class SimplifiedPanelTests(unittest.TestCase):
    def test_four_main_sections_and_advanced_details(self):
        from html.parser import HTMLParser
        class Nav(HTMLParser):
            def __init__(self):super().__init__();self.nav=False;self.links=[]
            def handle_starttag(self,tag,attrs):
                if tag=="nav":self.nav=True
                if self.nav and tag=="a":self.links.append(dict(attrs).get("href"))
            def handle_endtag(self,tag):
                if tag=="nav":self.nav=False
        p=Nav();p.feed(bridge.TEMPLATE)
        self.assertEqual(p.links,[])
        for section in ("connection","permissions","approvals","history"):
            self.assertIn('id="'+section+'"',bridge.TEMPLATE)
        self.assertIn('id="open-settings"',bridge.TEMPLATE)
        self.assertIn('<details class="panel history-card" id="history">',bridge.TEMPLATE)
        self.assertIn('<details class="panel advanced-card" id="advanced"{{ADVANCED_OPEN}}>',bridge.TEMPLATE)

    def test_primary_access_preset_and_exact_update_summary(self):
        from unittest.mock import patch
        from bridge_actions import PLANS
        info={"nonce":"x"*43,"mode":"approved","preset":"read_write","read_scope":"all","managed":True,"config":True,"system":False,"app_slugs":[],"write_entities":[]}
        with patch("permission_setup.form",return_value=info):
            html=bridge.render_permissions()
            self.assertIn('name="preset"',html)
            self.assertIn('value="read_write" required checked',html)
            self.assertEqual(html.count('name="preset"'),3)
            self.assertIn('value="full_access"',html)
            self.assertIn('<details><summary>Politică personalizată (avansat)</summary>',html)
        row={"id":"a"*32,"nonce":"x"*43,"stage":"pending","operation":{"kind":"system","action":"install_update","target":"update.fixture","version":"2.0","backup":False,"prior":{"installed_version":"1.0"}}}
        with patch.object(PLANS,"local_pending",return_value=[row]):
            html=bridge.render_write_plans()
            self.assertIn("1.0 → 2.0",html)
            self.assertIn("Actualizare update.fixture",html)
            self.assertIn("Nu solicitat",html)
            self.assertIn("Detalii exacte",html)
            self.assertIn('value="approve"',html)

class DeferredDiagnosticTests(unittest.TestCase):
    def test_inventory_and_optional_probes_only_on_demand(self):
        from contextlib import ExitStack
        with ExitStack() as stack:
            stack.enter_context(patch.object(bridge,"connection",return_value={"connected":True,"core_version":"test"}))
            inventory=stack.enter_context(patch.object(bridge,"inventory",return_value={"total":3,"domains":{"sensor":3}}))
            diagnostics=stack.enter_context(patch.object(bridge,"render_local_diagnostics",return_value=""))
            for name in ("render_setup","render_yaml_scope","render_pairing","render_permissions","render_write_plans","render_read_policy","render_local_history"):
                stack.enter_context(patch.object(bridge,name,return_value=""))
            page=bridge.render({},"fixture")
            self.assertIn('id="advanced">',page)
            self.assertIn("Inventarul nu a fost verificat",page)
            inventory.assert_not_called()
            diagnostics.assert_called_once_with(False)
            page=bridge.render({"inventory":["1"]},"fixture")
            self.assertIn('id="advanced" open>',page)
            self.assertIn("3</strong> entities discovered",page)
            inventory.assert_called_once_with()
            page=bridge.render({"diagnostics":["1"]},"fixture")
            diagnostics.assert_called_with(True)
            inventory.assert_called_once_with()
            self.assertIn('id="advanced" open>',page)
            bridge.render({"inventory":["1","1"]},"fixture")
            inventory.assert_called_once_with()

    def test_configured_diagnostic_is_not_reported_checked_by_default(self):
        with patch("panel_state.form",return_value={"nonce":"x"*43,"entities":{"sensor":"sensor.fixture"},"share":False}),patch("panel_state.probe",return_value=[{"field":k,"status":"passed" if k=="sensor" else "not_configured"} for k in ("sensor","supply","returnSensor","thermostat","secondThermostat")]) as probe:
            page=bridge.render_local_diagnostics()
            self.assertIn("Neverificat",page)
            self.assertIn("Neconfigurat",page)
            probe.assert_not_called()
            page=bridge.render_local_diagnostics(True)
            probe.assert_called_once()
            self.assertIn("Verificat",page)

class UpdateMarkerPanelTests(unittest.TestCase):
    def test_exact_local_approval_is_not_an_installation(self):
        from bridge_actions import PLANS
        for action,label in (("skip_update","Ignoră actualizarea"),("clear_skipped_update","Reactivează actualizarea ignorată")):
            row={"id":"a"*32,"nonce":"x"*43,"stage":"pending","operation":{"kind":"system","action":action,"target":"update.fixture","version":"2.0","prior":{"installed_version":"1.0"}}}
            with patch.object(PLANS,"local_pending",return_value=[row]):
                page=bridge.render_write_plans()
            self.assertIn(label,page)
            self.assertIn("Versiune: 2.0",page)
            self.assertIn("Nu instalează actualizări",page)
            self.assertIn('value="approve"',page)

class RestoreApprovalPanelTests(unittest.TestCase):
    def test_restore_warning_does_not_claim_archive_integrity(self):
        from bridge_actions import PLANS
        row={"id":"a"*32,"nonce":"x"*43,"stage":"pending","operation":{"kind":"system","action":"restore_full","target":"old","recovery_backup":"new","prior":{"metadata_version":1}}}
        with patch.object(PLANS,"local_pending",return_value=[row]):
            page=bridge.render_write_plans()
        self.assertIn("Restaurare completă: old",page)
        self.assertIn("Backup de revenire: new",page)
        self.assertIn("nu sunt garantate",page)


class ApprovalRefreshTests(unittest.TestCase):
    def test_refresh_is_ingress_only_and_read_only(self):
        handler=Mock()
        handler.path="/approval-list"
        handler.client_address=(bridge.INGRESS_IP,1)
        with patch.object(bridge,"render_write_plans",return_value="<p>synthetic plan</p>") as render:
            bridge.Handler.do_GET(handler)
            handler.send_payload.assert_called_once_with(200,'<div data-approval-fragment="1"><p>synthetic plan</p></div>',"text/html; charset=utf-8")
            render.assert_called_once_with()
        handler.reset_mock()
        handler.client_address=("192.0.2.1",1)
        with patch.object(bridge,"render_write_plans") as render:
            bridge.Handler.do_GET(handler)
            handler.send_payload.assert_called_once_with(403,"Forbidden")
            render.assert_not_called()
        handler.reset_mock()
        handler.client_address=(bridge.INGRESS_IP,1)
        handler.path="/approval-list?approve=yes"
        with patch.object(bridge,"render_write_plans") as render:
            bridge.Handler.do_GET(handler)
            handler.send_payload.assert_called_once_with(404,"Not found")
            render.assert_not_called()
    def test_page_contains_explicit_refresh_button(self):
        self.assertIn('id="refresh-approvals"',bridge.TEMPLATE)
        self.assertIn('fetch("./approval-list"',bridge.TEMPLATE)
        self.assertIn('approvalListInUse()',bridge.TEMPLATE)
        self.assertIn('document.hidden',bridge.TEMPLATE)
