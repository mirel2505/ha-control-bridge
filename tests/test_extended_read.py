"""Synthetic tests for the extended read contract; never contact real Home Assistant."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from extended_read import inventory_page, entity_details, yaml_list, yaml_read
from mcp_server import definitions, dispatch, validate_settings

class ExtendedReadTests(unittest.TestCase):
    def settings(self, **kw):
        raw={"remote_enabled":True,"remote_provider":"tailscale","remote_host":"demo.example.ts.net",
             "remote_token":"z"*64,"remote_entities":["sensor.demo"],"remote_extended_read":True,
             "remote_read_scope":"all","remote_yaml_files":["*"]}
        raw.update(kw)
        return validate_settings(raw)

    def test_catalog_legacy_and_opt_in(self):
        old=self.settings(remote_extended_read=False,remote_read_scope="selected")
        self.assertTrue(old["enabled"])
        self.assertEqual(len(definitions(old)),3)
        new=self.settings()
        self.assertTrue(new["enabled"])
        self.assertEqual({t["name"] for t in definitions(new)},{
            "bridge_status","bridge_list_entities","bridge_get_state",
            "bridge_read_capabilities","bridge_inventory_page","bridge_read_entity",
            "bridge_yaml_list","bridge_yaml_read","bridge_read_core","bridge_read_admin",
            "bridge_read_editable_config",
        })
        self.assertEqual(len(definitions(new)),11)
        self.assertIn("bridge_read_admin",[t["name"] for t in definitions(new)])
        self.assertNotIn("bridge_read_admin",[t["name"] for t in definitions(self.settings(remote_read_scope="selected"))])
        self.assertIn("bridge_read_core",[t["name"] for t in definitions(new)])
        self.assertTrue(all(x["annotations"]["readOnlyHint"] for x in definitions(new)))
        self.assertFalse(self.settings(remote_extended_read=False)["enabled"])
        self.assertFalse(self.settings(remote_yaml_files=["../secrets.yaml"])["enabled"])
        rpc={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"bridge_write","arguments":{}}}
        self.assertEqual(dispatch(rpc,new)["error"]["code"],-32602)

    def test_access_capability_reports_local_policy_and_actual_system_readiness(self):
        import json
        from unittest.mock import patch
        from bridge_actions import PLANS
        rpc={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"bridge_read_capabilities","arguments":{}}}
        def capability(settings):
            return json.loads(dispatch(rpc,settings)["result"]["content"][0]["text"])
        self.assertEqual(capability(self.settings())["local_access_level"],"read")
        raw=dict(remote_writes_enabled=True,remote_write_scope="approved",remote_managed_files_enabled=True,remote_config_writes_enabled=True,remote_system_writes_enabled=True)
        full=self.settings(**raw)
        with patch.object(PLANS,"system_enabled",return_value=False):
            caps=capability(full)
            self.assertEqual(caps["local_access_level"],"full_access")
            self.assertFalse(caps["system_ready"])
        with patch.object(PLANS,"system_enabled",return_value=True):
            self.assertTrue(capability(full)["exact_update_ready"])
        raw["remote_system_writes_enabled"]=False
        self.assertEqual(capability(self.settings(**raw))["local_access_level"],"read_write")

    def test_paginated_all_and_selected(self):
        rows=[{"entity_id":"number.demo"},{"entity_id":"sensor.demo"},{"entity_id":"switch.demo"}]
        read=lambda _:rows
        self.assertEqual(inventory_page(self.settings(),{"limit":1},read)["next_offset"],1)
        self.assertEqual(inventory_page(self.settings(),{"domain":"number"},read)["items"],["number.demo"])
        self.assertEqual(inventory_page(self.settings(remote_read_scope="selected"),{},read)["items"],["sensor.demo"])
        with self.assertRaises(BridgeError):
            inventory_page(self.settings(),{"limit":101},read)

    def test_details_redact_sensitive_fields_and_nonselected(self):
        def read(path):
            return {"entity_id":path.split("/")[-1],"state":"23","attributes":{"min":0,"max":100,"token":"unsafe","friendly_name":"Demo"}}
        result=entity_details(self.settings(),{"entity_id":"number.demo"},read)
        self.assertEqual(result["attributes"],{"min":0,"max":100,"friendly_name":"Demo"})
        self.assertEqual(entity_details(self.settings(),{"entity_id":"input_text.demo"},read)["state"],"[filtered]")
        with self.assertRaises(BridgeError):
            entity_details(self.settings(remote_read_scope="selected"),{"entity_id":"number.demo"},read)

    def test_full_read_preserves_nested_diagnostic_attributes_without_secrets(self):
        diagnostic={"evaluation":{"blocked":True,"reason":"multiple_or_unknown_circuits","valid_hours":48,"circuits":[{"id":"loop_1","flow":1.5,"api_key":"synthetic"}]},"coverage_pct":98,"access_token":"synthetic","endpoint_url":"https://example.invalid","arbitrary_text":"https://example.invalid/private","constructor":{"leak":"synthetic"}}
        def read(path):
            return {"entity_id":path.split("/")[-1],"state":"ready","attributes":diagnostic}
        result=entity_details(self.settings(),{"entity_id":"sensor.demo"},read)
        self.assertEqual(result["attribute_scope"],"diagnostic_filtered")
        self.assertEqual(result["attributes"]["evaluation"]["reason"],"multiple_or_unknown_circuits")
        self.assertEqual(result["attributes"]["evaluation"]["circuits"],[{"id":"loop_1","flow":1.5}])
        self.assertEqual(result["attributes"]["coverage_pct"],98)
        self.assertEqual(result["attributes"]["arbitrary_text"],"[filtered]")
        self.assertEqual(result["attributes_redacted"],5)
        self.assertNotIn("access_token",result["attributes"])
        self.assertNotIn("endpoint_url",result["attributes"])
        self.assertEqual(entity_details(self.settings(remote_read_scope="selected"),{"entity_id":"sensor.demo"},read)["attributes"],{})
        self.assertEqual(entity_details(self.settings(),{"entity_id":"input_text.demo"},read)["attributes"],{})
        with self.assertRaisesRegex(BridgeError,"DIAGNOSTIC_ATTRIBUTES_TOO_LARGE"):
            entity_details(self.settings(),{"entity_id":"sensor.demo"},lambda _:{"entity_id":"sensor.demo","state":"ok","attributes":{"list":[0]*501}})

    def test_yaml_projection_and_filesystem_boundary(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"configuration.yaml").write_text("alias: Demo\npassword: hidden\napi: !secret api_value\nunknown_text: hidden\n",encoding="utf-8")
            (root/"secrets.yaml").write_text("password: hidden")
            (root/"outside.yaml").symlink_to(root/"secrets.yaml")
            (root/"custom_components").mkdir()
            (root/"custom_components"/"ignored.yaml").write_text("alias: hidden")
            self.assertEqual(yaml_list(self.settings(),{},root)["items"],["configuration.yaml"])
            result=yaml_read(self.settings(),{"path":"configuration.yaml"},root)
            self.assertFalse(result["raw_content"])
            self.assertEqual(len(result["sha256"]),64)
            self.assertEqual(result["projection"],{"alias":"Demo","api":"[filtered]","unknown_text":"[filtered]"})
            for name in ("secrets.yaml","outside.yaml","../configuration.yaml","custom_components/ignored.yaml"):
                with self.assertRaises(BridgeError):
                    yaml_read(self.settings(),{"path":name},root)
            with self.assertRaises(BridgeError):
                yaml_read(self.settings(remote_yaml_files=[]),{"path":"configuration.yaml"},root)

    def test_yaml_duplicate_and_cycle_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for raw in ("alias: one\nalias: two\n","a: &a [*a]\n"):
                (root/"configuration.yaml").write_text(raw)
                with self.assertRaises(BridgeError):
                    yaml_read(self.settings(),{"path":"configuration.yaml"},root)

if __name__=="__main__":
    unittest.main()

class PackageLayoutTests(unittest.TestCase):
    def test_literal_package_declarations(self):
        from extended_read import package_layout
        import yaml
        cases=[("homeassistant: {packages: {one: {}, two: {}}}",("*",),"mapping",2,None),
               ("homeassistant: {packages: !include_dir_named packages}",("*",),"include",None,"packages"),
               ("homeassistant: {packages: !include_dir_merge_named packages}",("configuration.yaml",),"include",None,None),
               ("homeassistant: {packages: !include packs.yaml}",("configuration.yaml","packs.yaml"),"include",None,"packs.yaml"),
               ("homeassistant: {packages: {one: {}, one: {}}}",("*",),"unverified",None,None)]
        for raw,scope,mode,count,target in cases:
            r=package_layout(yaml.compose(raw,Loader=yaml.SafeLoader),scope,"configuration.yaml")
            self.assertEqual((r["mode"],r["package_count"],r["target"]),(mode,count,target))
            self.assertIs(r["effective_verified"],False)


class RuntimeInventoryRevisionTests(unittest.TestCase):
    def test_runtime_revision_tracks_authorized_identities_not_states(self):
        settings={"read_scope":"all","entities":["sensor.one"]}
        rows=[{"entity_id":"sensor.two","state":"off"},{"entity_id":"sensor.one","state":"on"}]
        first=inventory_page(settings,{"limit":1},lambda _:rows)
        self.assertRegex(first["catalog_sha256"],r"^[a-f0-9]{64}$")
        self.assertEqual(inventory_page(settings,{"offset":1,"limit":1,"catalog_sha256":first["catalog_sha256"]},lambda _:list(reversed(rows)))["items"],["sensor.two"])
        self.assertEqual(inventory_page(settings,{},lambda _:[{**r,"state":"changed","attributes":{"token":"fixture"}} for r in rows])["catalog_sha256"],first["catalog_sha256"])
        with self.assertRaisesRegex(BridgeError,"CATALOG_CHANGED"):
            inventory_page(settings,{"catalog_sha256":first["catalog_sha256"]},lambda _:[rows[0],{"entity_id":"sensor.three"}])
        selected={**settings,"read_scope":"selected"}
        scoped=inventory_page(selected,{},lambda _:rows)
        self.assertEqual(scoped["items"],["sensor.one"])
        self.assertEqual(inventory_page(selected,{},lambda _:rows+[{"entity_id":"sensor.new"}])["catalog_sha256"],scoped["catalog_sha256"])
        with self.assertRaisesRegex(BridgeError,"CATALOG_CHANGED"):
            inventory_page(selected,{"catalog_sha256":first["catalog_sha256"]},lambda _:rows)
        def never_read(_):self.fail("invalid revision reached HA")
        with self.assertRaisesRegex(BridgeError,"INVALID_ARGUMENTS"):
            inventory_page(settings,{"catalog_sha256":"bad"},never_read)


class ReferenceCoverageTests(unittest.TestCase):
    def test_literal_include_coverage_respects_scope_and_hides_targets(self):
        from extended_read import yaml_references
        import yaml
        node=yaml.compose("a: !include one.yaml\nb: !include one.yaml\nc: !include two.yaml\nd: !include ../outside.yaml\npassword: !include hidden.yaml\n",Loader=yaml.SafeLoader)
        result=yaml_references(node,("sub/one.yaml",),"sub/config.yaml")
        self.assertEqual(result["coverage"],{"visible":2,"outside_scope":1,"invalid_target":1,"occurrences":4,"target_exists_verified":False})
        self.assertEqual(result["items"],[{"kind":"!include","target":"sub/one.yaml"},{"kind":"!include","target":None}])
        self.assertFalse(result["truncated"])
        self.assertNotIn("hidden.yaml",str(result))
        self.assertNotIn("two.yaml",str(result))
        self.assertNotIn("outside.yaml",str(result))

    def test_empty_and_bounded_reference_coverage(self):
        from extended_read import yaml_references
        import yaml
        for raw,expected in [("a: 1",0),("a: !include_dir_named packages",1)]:
            r=yaml_references(yaml.compose(raw,Loader=yaml.SafeLoader),("*",),"configuration.yaml")
            self.assertEqual(r["coverage"]["occurrences"],expected)
            self.assertEqual(r["coverage"]["visible"],expected)
        node=yaml.compose("\n".join(f"a{i}: !include f{i}.yaml" for i in range(101)),Loader=yaml.SafeLoader)
        r=yaml_references(node,("*",),"configuration.yaml")
        self.assertTrue(r["truncated"])
        self.assertEqual(r["coverage"]["occurrences"],100)
        self.assertEqual(len(r["items"]),100)


class SourceLayoutCoverageTests(unittest.TestCase):
    def test_blueprint_source_counts_only(self):
        from extended_read import blueprint_layout
        import yaml
        raw="""blueprint:
  domain: automation
  input:
    first:
      default: !secret private-value
      selector: {boolean: {}}
    section:
      input:
        second: {selector: {number: {}}}
        third: {}
        token: {}
    first_copy:
      input:
        first: {}
"""
        r=blueprint_layout(yaml.compose(raw), "blueprints/automation/demo.yaml")
        self.assertEqual(r["counts"],{"inputs":3,"sections":2,"with_default":1,"with_selector":2,"unclassified_entries":2})
        self.assertIs(r["schema_verified"],False)
        self.assertNotIn("private-value",str(r))
        self.assertNotIn("token",str(r))
        self.assertEqual(blueprint_layout(yaml.compose(raw),"blueprints/script/demo.yaml")["mode"],"unverified")
        self.assertIsNone(blueprint_layout(yaml.compose(raw),"configuration.yaml"))
    def test_package_value_coverage(self):
        from extended_read import package_layout
        import yaml
        node=yaml.compose("homeassistant: {packages: {one: {}, two: !include file.yaml, three: !secret private-value}}")
        r=package_layout(node,("*",),"configuration.yaml")
        self.assertEqual(r["coverage"],{"inline_mapping":1,"literal_include":1,"unclassified_entries":1,"effective_verified":False})
        self.assertNotIn("private-value",str(r))
        self.assertEqual(r["package_count"],3)
