import importlib.util
import sys
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load_model():
    odoo = types.ModuleType("odoo")
    odoo.api = types.SimpleNamespace(model=lambda fn: fn, model_create_multi=lambda fn: fn)
    odoo.fields = types.SimpleNamespace(Boolean=lambda **kwargs: None,
                                        Datetime=types.SimpleNamespace(now=lambda: datetime(2026, 1, 31)))
    odoo.models = types.SimpleNamespace(Model=object)
    exceptions = types.ModuleType("odoo.exceptions")
    exceptions.AccessError = type("AccessError", (Exception,), {})
    spec = importlib.util.spec_from_file_location("lifecycle_model", ROOT / "addons/crm_lifecycle/models/crm_lead.py")
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"odoo": odoo, "odoo.exceptions": exceptions}):
        spec.loader.exec_module(module)
    return module


class ContractTests(unittest.TestCase):
    def test_policy_values_fail_closed(self):
        parse = load_model()._positive_config
        self.assertEqual(parse(None, 30), 30)
        self.assertEqual(parse("12", 30), 12)
        for value in ("invalid", "0", "-1", "100001", "1.5"):
            with self.subTest(value=value):
                self.assertIsNone(parse(value, 30))

    def test_cron_configuration_and_domain(self):
        model = load_model()
        class Params:
            values = {"crm_lifecycle.retention_days": "10", "crm_lifecycle.batch_size": "2"}
            def sudo(self): return self
            def get_param(self, key): return self.values.get(key)
        class Env(dict):
            su = True
        class Lead:
            env = Env({"ir.config_parameter": Params()})
            def _lifecycle_paid_stage(self): return types.SimpleNamespace(id=42)
            def search(self, domain, order, limit):
                self.domain, self.limit = domain, limit
                return []
        lead = Lead()
        self.assertEqual(model.CrmLead._cron_lifecycle_archive_paid(lead), 0)
        self.assertEqual(lead.limit, 2)
        self.assertIn(("date_last_stage_update", "<=", datetime(2026, 1, 21)), lead.domain)
        self.assertIn(("activity_ids", "=", False), lead.domain)
        lead.env["ir.config_parameter"].values["crm_lifecycle.batch_size"] = "bad"
        lead.limit = None
        self.assertEqual(model.CrmLead._cron_lifecycle_archive_paid(lead), 0)
        self.assertIsNone(lead.limit)

    def test_cron_rejects_non_superuser(self):
        model = load_model()
        lead = types.SimpleNamespace(env=types.SimpleNamespace(su=False))
        with self.assertRaises(model.AccessError):
            model.CrmLead._cron_lifecycle_archive_paid(lead)

    def test_manifest_and_disabled_cron(self):
        import ast
        import xml.etree.ElementTree as ET
        manifest = ast.literal_eval((ROOT / "addons/crm_lifecycle/__manifest__.py").read_text())
        self.assertEqual(manifest["license"], "Other OSI approved licence")
        self.assertEqual(manifest["depends"], ["crm"])
        cron = ET.parse(ROOT / "addons/crm_lifecycle/data/ir_cron.xml")
        self.assertEqual(cron.find('.//field[@name="active"]').attrib["eval"], "False")

if __name__ == "__main__":
    unittest.main()
