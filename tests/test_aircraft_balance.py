"""Aircraft balance cache, scope, exact-damage and preservation regressions."""
import base64
from decimal import Decimal
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from urllib.parse import quote
import xml.etree.ElementTree as ET
import zipfile

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import apply_aircraft_balance as balance
from modlib import (ROOT, aircraft_balance_manifest,
                    aircraft_balance_original_bytes,
                    aircraft_balance_original_effective)


PLANE = 'Factions/0_Units Air/Test/plane.ini'
SOURCE = ('https://github.com/Sesdear/World-At-War-Reload/blob/'
          '01fa4dd0bcb5fe0dfa45d60e2c884aca1eb4e89a/' + quote(PLANE))
NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'


def workbook(path, *, aircraft=None, weapon=None, formulas=None):
    """Use a real XLSX, including the production header and source contracts."""
    book = openpyxl.Workbook()
    book.remove(book.active)
    for title in ('Правила', 'Самолёты', 'Вооружение', 'Методика'):
        book.create_sheet(title)
    headers = {'Самолёты': {2: 'ID', 11: 'HP новое', 19: 'Скорость новая',
                           25: 'Энергия новая', 33: 'Топливо новое', 46: 'Исходник'},
               'Вооружение': {2: 'ID', 5: 'Оружие (turret)', 7: 'Снаряд',
                              11: 'Прямой урон · новый', 24: 'Исходник'}}
    for title, values in headers.items():
        for column, value in values.items():
            book[title].cell(4, column, value)
    air = {2: 'plane', 10: 100, 11: 200, 24: 30, 28: 300, 29: 300,
           46: SOURCE}
    gun = {2: 'plane', 5: 'turret_main', 6: 'projectile', 7: 'missile',
           10: 3, 11: 5.25, 12: 2, 13: 3.5, 14: 10, 15: 10,
           16: 300, 17: 300, 24: SOURCE}
    air.update(aircraft or {})
    gun.update(weapon or {})
    for title, values in (('Самолёты', air), ('Вооружение', gun)):
        for column, value in values.items():
            book[title].cell(5, column, value)
    for title, coordinate, formula in formulas or []:
        book[title][coordinate] = formula
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)
    book.close()


def formula_cache(path, sheet, coordinate, value=None, *, string=False):
    """Set an OOXML cached result, which openpyxl cannot calculate itself."""
    member = f'xl/worksheets/sheet{sheet}.xml'
    with zipfile.ZipFile(path) as archive:
        contents = {name: archive.read(name) for name in archive.namelist()}
    xml = ET.fromstring(contents[member])
    cell = xml.find(f'.//{{{NS}}}c[@r="{coordinate}"]')
    if cell is None or cell.find(f'{{{NS}}}f') is None:
        raise AssertionError('Fixture cell must already contain a formula')
    if string:
        cell.set('t', 'str')
    else:
        cell.attrib.pop('t', None)
    cached = cell.find(f'{{{NS}}}v')
    if cached is None:
        cached = ET.SubElement(cell, f'{{{NS}}}v')
    cached.text = None if value is None else str(value)
    contents[member] = ET.tostring(xml)
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, content in contents.items():
            archive.writestr(name, content)


class BalancePlanning(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / 'all-units.template').write_text('[core]\n')
        self.path = self.put(PLANE, '[core]\nname: plane\n'
                             'price: 100,oil=5,supplies=2\nmaxHp: 100\nenergyMax: 30\n'
                             '[attack]\nmaxAttackRange: 300\n'
                             '[turret_main]\nx: 0\ny: 0\nprojectile: missile\n'
                             'altProjectile: alternate\n'
                             '[turret_gun]\ncopyFrom: main\nprojectile: gun\n'
                             '[projectile_missile]\ndirectDamage: 3\nareaDamage: 2\nareaRadius: 10\n'
                             '[projectile_gun]\ndirectDamage: 7\nareaDamage: 1\n'
                             '[projectile_alternate]\ndirectDamage: 11\nareaDamage: 0\n')
        self.xlsx = self.root / balance.WORKBOOK
        workbook(self.xlsx)

    def put(self, rel, content):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
        return path

    def test_numeric_cache_required_but_cached_empty_string_is_blank(self):
        workbook(self.xlsx, formulas=[('Самолёты', 'K5', '=J5*2'),
                                     ('Самолёты', 'Y5', '=IF(1=1,"",X5)')])
        formula_cache(self.xlsx, 2, 'K5', 200)
        formula_cache(self.xlsx, 2, 'Y5', string=True)
        aircraft, _, _ = balance.table(self.xlsx)
        self.assertIsNone(aircraft['plane'][25])
        plan = balance.make_plan(self.root, self.xlsx)
        self.assertNotIn(('core', 'energyMax'), plan['wanted']['plane'])
        self.assertEqual(plan['index'].value(self.path, 'core', 'energyMax'), '30')
        formula_cache(self.xlsx, 2, 'K5')
        with self.assertRaisesRegex(ValueError, 'K5: missing formula cache'):
            balance.table(self.xlsx)

    def test_price_columns_and_missing_price_formula_caches_are_ignored(self):
        workbook(self.xlsx, aircraft={6: 'not a price', 7: -999, 9: 'oil=0'},
                 formulas=[('Самолёты', 'H5', '=1/0')])
        before = balance.prices(balance.BalanceIndex(self.root))
        files = {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        plan = balance.make_plan(self.root, self.xlsx)
        self.assertEqual(balance.prices(plan['index']), before)
        self.assertFalse(any(balance.is_cost(section, key)
                             for section, key in plan['wanted']['plane']))
        self.assertEqual({path: path.read_bytes() for path in files}, files)

    def test_smallest_damage_denominator_preserves_every_used_gun(self):
        for direct, area, denominator in ((5, 4, 1), (5.5, 4, 2), (5.25, 3.5, 4)):
            with self.subTest(denominator=denominator):
                workbook(self.xlsx, weapon={11: direct, 13: area})
                plan = balance.make_plan(self.root, self.xlsx)
                index = plan['index']
                multiplier = balance.decimal(index.value(self.path, 'attack', 'shootDamageMultiplier'), '1')
                self.assertEqual(multiplier, Decimal(1) / denominator)
                for projectile, expected in (
                    ('missile', (str(direct), str(area))),
                    ('gun', ('7', '1')), ('alternate', ('11', '0'))):
                    for key, target in zip(('directDamage', 'areaDamage'), expected):
                        raw = index.value(self.path, 'projectile_' + projectile, key)
                        self.assertRegex(raw, r'^\d+$')
                        self.assertEqual(Decimal(raw) * multiplier, Decimal(target))
                self.assertEqual(index.value(self.path, 'projectile_missile', 'areaRadius'), '10')

    def test_implicit_projectile_one_and_blank_damage_keep_exact_runtime_values(self):
        self.path.write_text(self.path.read_text().replace('projectile: missile\n', '')
                             .replace('[projectile_missile]', '[projectile_1]'))
        workbook(self.xlsx, weapon={7: '1', 13: None})
        plan = balance.make_plan(self.root, self.xlsx)
        index = plan['index']
        multiplier = Decimal(index.value(self.path, 'attack', 'shootDamageMultiplier'))
        self.assertEqual(multiplier, Decimal('0.25'))
        self.assertEqual(Decimal(index.value(self.path, 'projectile_1', 'directDamage')) * multiplier,
                         Decimal('5.25'))
        self.assertEqual(Decimal(index.value(self.path, 'projectile_1', 'areaDamage')) * multiplier,
                         Decimal('2'))
        self.assertEqual(Decimal(index.value(self.path, 'projectile_gun', 'directDamage')) * multiplier,
                         Decimal('7'))

    def test_stale_original_value_and_missing_id_reject_before_writes(self):
        before = self.path.read_bytes()
        workbook(self.xlsx, aircraft={10: 101})
        with self.assertRaisesRegex(ValueError, 'Stale|baseline|[Oo]riginal'):
            balance.make_plan(self.root, self.xlsx)
        workbook(self.xlsx, aircraft={2: 'missing'}, weapon={2: 'missing'})
        with self.assertRaisesRegex(ValueError, 'Unmatched|Missing|missing'):
            balance.make_plan(self.root, self.xlsx)
        self.assertEqual(self.path.read_bytes(), before)

    def test_conflicting_independent_ancestors_are_ambiguous(self):
        self.put('Factions/0_Units Air/Test/other.ini', '[core]\nname: other\n')
        self.put('Factions/arsenal_expansion/Test/child.ini', '[core]\nname: child\n'
                 'copyFrom: ROOT:' + PLANE + ', ROOT:Factions/0_Units Air/Test/other.ini\n')
        index = balance.BalanceIndex(self.root)
        with self.assertRaisesRegex(ValueError, '[Aa]mbiguous'):
            balance.mapping(index, {'plane': {}, 'other': {}})

    def test_stale_workbook_source_path_is_rejected(self):
        stale = SOURCE.replace('plane.ini', 'old-plane.ini')
        for sheet in ('Самолёты', 'Вооружение'):
            with self.subTest(sheet=sheet):
                workbook(self.xlsx, aircraft={46: stale} if sheet == 'Самолёты' else {},
                         weapon={24: stale} if sheet == 'Вооружение' else {})
                with self.assertRaisesRegex(ValueError, '[Ss]ource|[Ss]tale|[Pp]ath'):
                    balance.make_plan(self.root, self.xlsx)


class BalancePreservation(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / PLANE
        self.path.parent.mkdir(parents=True)
        self.before = b'[core]\nname: plane\nmaxHp: 100\nprice: 100,oil=5\n'
        self.after = self.before.replace(b'maxHp: 100', b'maxHp: 200')
        self.path.write_bytes(self.after)
        self.helpers = []
        for name, multiplier, direct, area in (
            ('fighter', '0.25', '210', '175'), ('attacker', '1', '60', '50')):
            rel = f'Factions/0_Neutral/harpoon/harpoon_air_{name}_600.ini'
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('[core]\ncopyFrom: harpoon.ini\nname: ' + path.stem + '\n'
                            '[attack]\nshootDamageMultiplier: ' + multiplier + '\n'
                            '[projectile_harpoondamage]\ndirectDamage: ' + direct + '\n'
                            'areaDamage: ' + area + '\nareaRadius: 20\n')
            self.helpers.append(rel)
        self.hp = {'section': 'core', 'key': 'maxHp', 'before': '100', 'after': '200'}
        self.manifest = {'schema': 1, 'files': [{
            'file': PLANE, 'before_base64': base64.b64encode(self.before).decode(),
            'before_sha256': hashlib.sha256(self.before).hexdigest(),
            'after_sha256': hashlib.sha256(self.after).hexdigest(), 'fields': [self.hp]}],
            'effective': {'plane': [self.hp]}, 'new_configs': self.helpers}
        self.fixture = self.root / balance.MANIFEST
        self.fixture.parent.mkdir(parents=True)
        self.addCleanup(aircraft_balance_manifest.cache_clear)

    def save(self):
        aircraft_balance_manifest.cache_clear()
        self.fixture.write_bytes(gzip.compress(json.dumps(self.manifest).encode()))

    def test_exact_byte_and_source_effective_normalization(self):
        self.save()
        self.assertEqual(aircraft_balance_original_bytes(self.path, self.root), self.before)
        current = {'core': {'name': 'plane', 'maxHp': '200', 'price': '100,oil=5'},
                   'turret_copied': {'copyFrom': 'main'}}
        normalized = aircraft_balance_original_effective(current, self.root)
        self.assertEqual(normalized['core']['maxHp'], '100')
        self.assertEqual(normalized['turret_copied'], current['turret_copied'])
        self.assertEqual(current['core']['maxHp'], '200')
        current['core']['maxHp'] = '201'
        with self.assertRaisesRegex(ValueError, 'effective aircraft balance differs'):
            aircraft_balance_original_effective(current, self.root)

    def test_economy_and_production_fields_cannot_be_authorized_by_manifest(self):
        for section, key in (('core', 'price'), ('action_rearm', 'price'),
                             ('core', 'streamingCost'), ('core', 'maxAllies'),
                             ('canBuild_plane', 'name'), ('graphics', 'image')):
            with self.subTest(section=section, key=key):
                self.manifest['files'][0]['fields'] = [self.hp, {
                    'section': section, 'key': key, 'before': None, 'after': '1'}]
                self.save()
                with self.assertRaisesRegex(ValueError, 'forbidden aircraft balance field'):
                    aircraft_balance_manifest(self.root)

    def test_hash_and_exact_semantic_delta_reject_hidden_price_change(self):
        self.save()
        with self.assertRaisesRegex(ValueError, 'reviewed aircraft balance bytes'):
            aircraft_balance_original_bytes(self.path, self.root, self.after + b'# edit\n')
        modified = self.after.replace(b'price: 100,oil=5', b'price: 101,oil=5')
        self.path.write_bytes(modified)
        self.manifest['files'][0]['after_sha256'] = hashlib.sha256(modified).hexdigest()
        self.save()
        with self.assertRaisesRegex(ValueError, 'exact field changes'):
            aircraft_balance_original_bytes(self.path, self.root)
        self.manifest['files'][0]['before_sha256'] = '0' * 64
        self.save()
        with self.assertRaisesRegex(ValueError, 'original SHA256 mismatch'):
            aircraft_balance_manifest(self.root)

    def test_service_helper_has_no_blanket_exemption(self):
        helper = self.root / self.helpers[0]
        helper.write_bytes(helper.read_bytes() + b'\n[core]\nprice: 1\n')
        self.save()
        with self.assertRaisesRegex(ValueError, 'exact aircraft Harpoon service profile'):
            aircraft_balance_manifest(self.root)


@unittest.skipUnless((ROOT / balance.MANIFEST).is_file(), 'requires the applied aircraft balance baseline')
class AppliedAircraftBalance(unittest.TestCase):
    def test_read_only_plan_is_idempotent_and_preserves_all_existing_costs(self):
        plan = balance.make_plan(ROOT, ROOT / balance.WORKBOOK)
        self.assertEqual(plan['edits'], {})
        self.assertEqual(plan['helpers'], {})
        self.assertGreater(balance.verify_values(plan), 0)
        self.assertEqual(balance.preservation(ROOT, plan['manifest']), len(plan['manifest']['prices']))
        balance.verify_helpers(ROOT)


if __name__ == '__main__':
    unittest.main()
