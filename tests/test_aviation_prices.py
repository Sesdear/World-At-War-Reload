"""Aircraft minimum price, UAV increment and exact preservation regressions."""
import hashlib
import io
import json
from contextlib import redirect_stdout
from decimal import Decimal
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import update_aviation_prices as aviation
from modlib import (ROOT, aircraft_original_bytes, aviation_price_manifest,
                    aviation_price_original_bytes, aviation_price_original_effective)
from update_aircraft_prices import Index, money_oil, resource_price


class AviationPriceUpdate(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / 'all-units.template').write_text('[core]\n', encoding='utf-8')

    def put(self, rel, content):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.replace('\n', '\r\n').encode('utf-8'))
        return path

    def fixture(self):
        self.put('Factions/0_Units Air/Fighters/Low/low.ini',
                 '[core]\nname: low\nprice: 7000,oil=500,supplies=2\nmaxHp: 100\n'
                 '[action_mode]\nprice: 0\nconvertTo: lowstate\n')
        self.put('Factions/0_Units Air/Fighters/Low/lowState.ini',
                 '[core]\ncopyFrom: low.ini\nname: lowstate\n')
        self.put('Factions/0_Units Air/Fighters/High/high.ini',
                 '[core]\nname: high\nprice: 9000,oil=600\n')
        self.put('Factions/0_Units Air/drones/base/drone.ini',
                 '[core]\nname: drone\nprice: 800,oil=533\n'
                 '[action_rtb]\nprice: 0\n')
        self.put('Factions/arsenal_expansion/XX/ars_XX_drone.ini',
                 '[core]\ncopyFrom: ROOT:Factions/0_Units Air/drones/base/drone.ini\nname: ars_xx_drone\n')
        self.put('Factions/0_Units Air/Heli Attack/heli/heli.ini',
                 '[core]\nname: heli\nprice: 3000,oil=2000\n')
        self.put('Factions/0_Units Air/spyplane/balloon/balloon.ini',
                 '[core]\nname: balloon\nprice: 2500\n')
        self.put('Factions/0_Units Land/other/other.ini',
                 '[core]\nname: other\nprice: 500,oil=700\n')

    def test_rules_inheritance_isolation_and_idempotence(self):
        self.fixture()
        report, edits, _ = aviation.build_plan(self.root)
        self.assertEqual(report['summary']['aircraft_configurations'], 3)
        self.assertEqual(report['summary']['uav_configurations'], 2)
        self.assertEqual(report['summary']['changed_files'], 2)
        self.assertEqual({r['id'] for r in report['effective_prices']},
                         {'low', 'lowstate', 'drone', 'ars_xx_drone'})
        before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        aviation.apply_plan(self.root, report, edits)
        index = Index(self.root)
        for name in ('low', 'lowstate'):
            price = index.price(index.units[name])
            self.assertEqual(money_oil(price), (8000, 500))
            self.assertEqual(price.get('supplies'), 2)
            self.assertEqual(index.value(index.units[name], 'action_mode', 'price'), '0')
        for name in ('drone', 'ars_xx_drone'):
            price = index.price(index.units[name])
            self.assertEqual(money_oil(price), (2300, 533))
            self.assertEqual(index.value(index.units[name], 'action_rtb', 'price'), '0')
        for name, expected in (('high', '9000,oil=600'), ('heli', '3000,oil=2000'),
                               ('balloon', '2500'), ('other', '500,oil=700')):
            self.assertEqual(index.value(index.units[name], 'core', 'price'), expected)
        manifest = aviation.load_manifest(self.root)
        self.assertEqual(manifest['summary']['changed_aircraft_configurations'], 2)
        self.assertEqual(manifest['summary']['changed_uav_configurations'], 2)
        self.assertEqual(aviation.verify_applied(self.root, manifest), manifest['summary'])
        snapshot = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        with redirect_stdout(io.StringIO()):
            self.assertEqual(aviation.main(['--apply', '--root', str(self.root)]), 0)
        self.assertEqual(snapshot, {p: p.read_bytes() for p in snapshot})
        # The saved manifest restores original bytes and effective prices for layers below.
        drone = self.root / 'Factions/0_Units Air/drones/base/drone.ini'
        original = aviation_price_original_bytes(drone, self.root)
        self.assertEqual(original, before[drone])
        data = {'core': {'name': 'drone', 'price': '2300,oil=533'}}
        restored = aviation_price_original_effective(data, self.root)
        self.assertEqual(restored['core']['price'], '800,oil=533')
        self.assertEqual(data['core']['price'], '2300,oil=533')
        with self.assertRaisesRegex(ValueError, 'effective aviation price differs'):
            aviation_price_original_effective({'core': {'name': 'drone', 'price': '2301,oil=533'}}, self.root)
        tampered = drone.read_bytes().replace(b'2300', b'2301')
        with self.assertRaisesRegex(ValueError, 'reviewed aviation price bytes'):
            aviation_price_original_bytes(drone, self.root, tampered)

    def test_manifest_rejects_non_price_field(self):
        directory = self.root / 'docs/balance'
        directory.mkdir(parents=True)
        manifest = {
            'schema': 1, 'files': [{
                'file': 'Factions/0_Units Air/Fighters/Low/low.ini',
                'before_sha256': '0' * 64, 'after_sha256': '1' * 64,
                'fields': [{'section': 'core', 'key': 'maxHp', 'before': '100', 'after': '200',
                            'line': 4, 'before_line': 'maxHp: 100\r\n',
                            'after_line': 'maxHp: 200\r\n'}],
            }], 'effective_prices': [],
        }
        (directory / 'aviation-price-changes.json').write_text(json.dumps(manifest), encoding='utf-8')
        aviation_price_manifest.cache_clear()
        self.addCleanup(aviation_price_manifest.cache_clear)
        with self.assertRaisesRegex(ValueError, 'non-core-price field'):
            aviation_price_manifest(self.root)


class AppliedAviationPrices(unittest.TestCase):
    def test_applied_prices_and_national_copies_match_rules(self):
        manifest = aviation_price_manifest(ROOT)
        self.assertEqual(len(manifest['files']), 15)
        self.assertEqual(len(manifest['effective_prices']), 37)
        self.assertEqual(manifest['summary']['aircraft_configurations'], 538)
        self.assertEqual(manifest['summary']['uav_configurations'], 26)
        self.assertEqual(manifest['summary']['changed_aircraft_configurations'], 11)
        self.assertEqual(manifest['summary']['changed_uav_configurations'], 26)
        self.assertEqual(manifest['summary']['unchanged_units'], 3197)
        root = ROOT
        index = Index(root)
        categories, paths = aviation.classify(index, root)
        self.assertEqual(sum(c == 'aircraft' for c in categories.values()), 538)
        # 26 historical UAV configurations + 24 new national recon UAVs.
        self.assertEqual(sum(c == 'uav' for c in categories.values()), 50)
        changed = {row['id']: row for row in manifest['effective_prices']}
        self.assertEqual({n for n, c in categories.items() if n in changed and c == 'uav'},
                         {n for n, c in categories.items()
                          if c == 'uav' and not n.startswith('recon_uav_')})
        self.assertEqual(aviation.verify_applied(root, manifest), manifest['summary'])
        for row in manifest['effective_prices']:
            name, category = row['id'], row['category']
            self.assertEqual(categories[name], category)
            before = resource_price(row['before'])
            after = resource_price(row['after'])
            old_credits = before['credits']
            expected = max(old_credits, Decimal(8000)) if category == 'aircraft' else old_credits + Decimal(1500)
            self.assertEqual(after['credits'], expected, name)
            self.assertEqual({k: v for k, v in before.items() if k != 'credits'},
                             {k: v for k, v in after.items() if k != 'credits'}, name)
            actual = index.price(paths[name])
            self.assertEqual(actual, after, name)
        for name, category in categories.items():
            if category == 'aircraft':
                self.assertGreaterEqual(money_oil(index.price(paths[name]))[0], Decimal(8000), name)

    def test_historical_layers_still_restore_reviewed_price_files(self):
        manifest = aviation_price_manifest(ROOT)
        for row in manifest['files']:
            path = ROOT / row['file']
            self.assertEqual(hashlib.sha256(aviation_price_original_bytes(path)).hexdigest(),
                             row['before_sha256'])
            original = aircraft_original_bytes(path)
            self.assertNotEqual(original, path.read_bytes())


if __name__ == '__main__':
    unittest.main()
