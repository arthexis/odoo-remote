import unittest
from tools.legacy_rename import Rename


class MappingTest(unittest.TestCase):
    def test_explicit_mapping(self):
        Rename('legacy_lifecycle', 'crm_lifecycle', 'old_marker', 'new_marker',
               'legacy_lifecycle.paid_stage_id', 'crm_lifecycle.paid_stage_id',
               '_old_cron', '_new_cron').validate()

    def test_identifiers_fail_closed(self):
        for bad in ('x";DROP TABLE crm_lead;', 'with space', 'a'*64, ''):
            with self.assertRaises(ValueError):
                Rename('legacy_lifecycle', 'crm_lifecycle', bad, 'new_marker',
                       'legacy_lifecycle.paid_stage_id', 'crm_lifecycle.paid_stage_id',
                       '_old_cron', '_new_cron').validate()

    def test_parameter_binding(self):
        with self.assertRaises(ValueError):
            Rename('legacy_lifecycle', 'crm_lifecycle', 'old_marker', 'new_marker',
                   'other.paid_stage_id', 'crm_lifecycle.paid_stage_id', '_old_cron', '_new_cron').validate()
