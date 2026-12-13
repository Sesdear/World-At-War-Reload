"""Exact reference arithmetic tests; these do NOT execute the game engine/INI."""

import json
import sys
import unittest
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from battery_model import BatteryConfig, BatterySystem


class BatteryMathematics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = BatteryConfig.load()

    def system(self, count):
        system = BatterySystem(self.config)
        for number in range(count):
            system.build(str(number))
        return system

    def full(self, count):
        system = self.system(count)
        for _ in range(300):
            system.tick(1000)
        return system

    def assert_ledger(self, system):
        self.assertEqual(system.total_units, sum(system.batteries.values()))
        self.assertTrue(all(0 <= q <= 3000 for q in system.batteries.values()))
        self.assertGreaterEqual(system.total_units, 0)
        self.assertGreaterEqual(system.output, 0)
        self.assertLessEqual(system.output, 1000)

    def test_constants_come_from_template_and_rates_are_exact(self):
        self.assertEqual(self.config.capacity, 1000)
        self.assertEqual(self.config.scale, 3)
        self.assertEqual(self.config.interval, 1)
        self.assertEqual(self.config.charge_units, 10)
        self.assertEqual(self.config.discharge_units, 100)
        self.assertEqual(self.config.initial_units, 0)
        self.assertEqual(self.config.threshold, 1000)
        self.assertEqual(self.config.maximum_output, 1000)

    def test_parallel_charge_exactly_300_seconds_and_clamps(self):
        for count in (1, 2, 10, 100):
            with self.subTest(count=count):
                system = self.system(count)
                self.assertEqual(system.total_charge, 0)
                for second in range(1, 301):
                    system.tick(1000)
                    self.assertEqual(system.total_charge, Fraction(count * second * 10, 3))
                    self.assertEqual(system.output, 0)
                self.assertEqual(system.mode, 'CHARGED')
                system.tick(1000)
                self.assertEqual(system.total_charge, count * 1000)
                self.assert_ledger(system)

    def test_interruption_reserve_then_resumption_and_no_self_charge(self):
        system = self.system(10)
        for _ in range(60):
            system.tick(1000)
        self.assertEqual(system.total_charge, 2000)
        system.tick(999)
        self.assertEqual(system.mode, 'DISCHARGING')
        self.assertEqual(system.total_units, 6000 - 100)
        self.assertEqual(system.output, Fraction(590, 3))
        # Supplying large base power stops discharge and continues saved charge.
        before = system.total_units
        system.tick(2000)
        self.assertEqual(system.total_units, before + 100)
        self.assertEqual(system.output, 0)
        full = self.full(1)
        full.tick(0)
        self.assertEqual(full.total_units, 2900)
        self.assertEqual(full.output, Fraction(2900, 3))
        full.tick(0)  # Backup output is never added to main_power.
        self.assertEqual(full.total_units, 2800)

    def test_exact_linear_discharge_times_and_output_at_every_step(self):
        for count in (1, 2, 5, 10, 20, 50, 100):
            with self.subTest(count=count):
                system = self.full(count)
                duration = count * 30
                self.assertEqual(system.remaining_seconds, duration)
                system.main_power = Fraction(0)
                system._refresh()
                self.assertEqual(system.output, 1000)
                for second in range(1, duration + 1):
                    before = system.total_units
                    system.tick(0)
                    self.assertEqual(before - system.total_units, min(before, 100))
                    self.assertEqual(system.output, Fraction(1000 * (duration - second), duration))
                    self.assertEqual(system.remaining_seconds, duration - second)
                    self.assert_ledger(system)
                self.assertEqual(system.mode, 'EMPTY')
                system.tick(0)
                self.assertEqual(system.total_charge, 0)
                self.assertEqual(system.output, 0)

    def test_partial_charge_short_final_budget_and_order_independence(self):
        left, right = self.system(3), self.system(3)
        for system in (left, right):
            system.batteries = {'a': 12, 'b': 80, 'c': 19}
            system.total_units = 111
        right.batteries = dict(reversed(list(right.batteries.items())))
        for expected in (11, 0, 0):
            left.tick(0)
            right.tick(0)
            self.assertEqual(left.total_units, expected)
            self.assertEqual(right.total_units, expected)
            self.assertEqual(left.output, right.output)
            self.assert_ledger(left)

    def test_build_empty_during_charge_and_discharge(self):
        system = self.full(1)
        system.tick(0)
        old_charge, old_output = system.total_units, system.output
        system.build('new')
        self.assertEqual(system.batteries['new'], 0)
        self.assertEqual(system.total_units, old_charge)
        self.assertEqual(system.output, old_output / 2)
        system.tick(1000)
        self.assertEqual(system.batteries['new'], 10)
        self.assertEqual(system.total_units, old_charge + 20)
        self.assert_ledger(system)

    def test_destroy_or_sell_loses_only_actual_charge(self):
        system = self.full(2)
        system.tick(0)
        removed = system.batteries['0']
        before = system.total_units
        self.assertEqual(system.destroy('0'), removed)
        self.assertEqual(system.total_units, before - removed)
        self.assertEqual(system.total_capacity, 1000)
        self.assertEqual(system.output, 1000)
        system.destroy('1')
        self.assertEqual(system.count, 0)
        self.assertEqual(system.total_charge, 0)
        self.assertEqual(system.output, 0)
        system.tick(0)
        self.assert_ledger(system)

    def test_capture_preserves_charge_without_allied_pooling(self):
        old_owner, new_owner, ally = self.full(2), self.system(0), self.full(1)
        old_owner.tick(0)
        combined = old_owner.total_units + new_owner.total_units
        charge, ally_snapshot = old_owner.batteries['0'], ally.snapshot()
        old_owner.transfer('0', new_owner)
        self.assertNotIn('0', old_owner.batteries)
        self.assertEqual(new_owner.batteries['0'], charge)
        self.assertEqual(old_owner.total_units + new_owner.total_units, combined)
        new_owner.tick(0)
        self.assertEqual(ally.snapshot(), ally_snapshot)
        self.assert_ledger(old_owner)
        self.assert_ledger(new_owner)

    def test_reference_snapshot_roundtrip_and_reject_corrupt_ledger(self):
        system = self.full(10)
        for _ in range(17):
            system.tick(0)
        restored = BatterySystem.restore(self.config, system.snapshot())
        self.assertEqual(restored.snapshot(), system.snapshot())
        self.assertEqual(restored.output, system.output)
        self.assertEqual(restored.mode, system.mode)
        for power in (0, 1000, 999, 2000, 0):
            system.tick(power)
            restored.tick(power)
            self.assertEqual(restored.snapshot(), system.snapshot())
        invalid = json.loads(system.snapshot())
        invalid['total_units'] += 1
        with self.assertRaises(ValueError):
            BatterySystem.restore(self.config, json.dumps(invalid))

    def test_empty_no_batteries_and_linear_operation_counts(self):
        empty = self.system(0)
        for power in (0, 999, 1000):
            empty.tick(power)
            self.assertEqual(empty.output, 0)
            self.assertEqual(empty.last_node_operations, 0)
        for count in (10, 100, 500, 1000):
            with self.subTest(count=count):
                system = self.system(count)
                system.tick(1000)
                self.assertEqual(system.last_node_operations, count)
                before = system.total_units
                system.tick(0)
                self.assertEqual(system.last_node_operations, count)
                self.assertEqual(before - system.total_units, min(before, 100))
                self.assert_ledger(system)


if __name__ == '__main__':
    unittest.main()
