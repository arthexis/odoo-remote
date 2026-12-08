import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


def load_module():
    odoo = types.ModuleType('odoo')
    odoo.api = types.SimpleNamespace(model=lambda f: f, model_create_multi=lambda f: f)
    odoo.models = types.SimpleNamespace(Model=object)
    errors = types.ModuleType('odoo.exceptions')
    errors.ValidationError = type('ValidationError', (Exception,), {})
    path = Path(__file__).resolve().parents[1] / 'addons/crm_lifecycle/models/mail_activity.py'
    spec = importlib.util.spec_from_file_location('activity_lock', path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {'odoo': odoo, 'odoo.exceptions': errors}):
        spec.loader.exec_module(module)
    return module


class ActivityLockTests(unittest.TestCase):
    def test_lock_order_and_version_update(self):
        m = load_module()
        cr = Mock()
        cr.fetchall.return_value = [(1, False), (9, False)]
        m.protect_targets(cr, [9, 1, 9])
        self.assertEqual(cr.execute.call_args_list[0].args[1], ([1, 9],))
        self.assertIn('ORDER BY id FOR UPDATE', cr.execute.call_args_list[0].args[0])
        self.assertIn('UPDATE crm_lead', cr.execute.call_args_list[1].args[0])
        self.assertEqual(cr.execute.call_count, 2)
        cr.commit.assert_not_called()

    def test_archived_rejected_without_update(self):
        m = load_module()
        cr = Mock()
        cr.fetchall.return_value = [(1, False), (9, True)]
        with self.assertRaises(m.ValidationError):
            m.protect_targets(cr, [1, 9])
        self.assertEqual(cr.execute.call_count, 1)

    def test_empty_is_noop(self):
        cr = Mock()
        load_module().protect_targets(cr, [])
        cr.execute.assert_not_called()
