import copy
import unittest
from tools.migration_preflight import preflight


class MigrationPreflightTests(unittest.TestCase):
    def setUp(self):
        self.mapping = {kind: ["legacy_" + kind, "current_" + kind]
                        for kind in ("module", "field", "parameter", "external_id")}
        self.inventory = {kind: {pair[0]: {"synthetic": True}}
                          for kind, pair in self.mapping.items()}
        self.inventory.update(backup_verified=True, record_count=3,
                              cron={"active": True, "interval_number": 2, "interval_type": "days"})

    def test_plan_preserves_inventory_and_is_repeatable(self):
        before = copy.deepcopy(self.inventory)
        plan = preflight(self.inventory, self.mapping)
        self.assertEqual(plan, preflight(self.inventory, self.mapping))
        self.assertEqual(self.inventory, before)
        self.assertEqual(plan["record_count"], 3)
        self.assertEqual(plan["cron"], before["cron"])
        self.assertIn("backup", plan["rollback"])

    def test_collision_missing_and_recovery(self):
        for kind in self.mapping:
            broken = copy.deepcopy(self.inventory)
            broken[kind][self.mapping[kind][1]] = {}
            with self.assertRaises(ValueError):
                preflight(broken, self.mapping)
            del broken[kind][self.mapping[kind][1]]
            self.assertEqual(preflight(broken, self.mapping)["record_count"], 3)
            del broken[kind][self.mapping[kind][0]]
            with self.assertRaises(ValueError):
                preflight(broken, self.mapping)

    def test_rejects_missing_backup_and_invalid_cron(self):
        self.inventory["backup_verified"] = False
        with self.assertRaises(ValueError):
            preflight(self.inventory, self.mapping)
        self.inventory["backup_verified"] = True
        self.inventory["cron"]["interval_number"] = 0
        with self.assertRaises(ValueError):
            preflight(self.inventory, self.mapping)
