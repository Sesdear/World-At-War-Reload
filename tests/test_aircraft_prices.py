"""Workbook-driven pricing, inheritance, scope and repeatability regressions."""
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest
from xml.sax.saxutils import escape
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from update_aircraft_prices import (CSV, MANIFEST, WORKBOOK, Index, apply_plan,
                                   build_plan, money_oil, patch_field,
                                   table_prices)
from modlib import ROOT, aircraft_original_bytes, aircraft_original_effective


def workbook(path, rows, *, bad_cache=False):
    """Minimal real OOXML fixture with cached formula values and inline IDs."""
    namespace = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    sheets = ['Самолёты', 'Все конфигурации', 'Примечания', 'БПЛА']
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('xl/workbook.xml', f'<workbook xmlns="{namespace}" '
                         'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                         '<sheets>' + ''.join(f'<sheet name="{s}" sheetId="{i}" r:id="r{i}"/>'
                                              for i, s in enumerate(sheets, 1)) + '</sheets></workbook>')
        archive.writestr('xl/_rels/workbook.xml.rels', '<Relationships>' + ''.join(
            f'<Relationship Id="r{i}" Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, 5)) + '</Relationships>')
        for i in range(1, 5):
            xml = []
            for number, (name, money, oil) in enumerate(rows if i < 3 else [], 6):
                values = {'A': 'Истребитель', 'B': name, 'C': money, 'D': oil,
                          'E': money * 7, 'F': oil * 7, 'G': name}
                cells = []
                for column, value in values.items():
                    if isinstance(value, str):
                        cell = f'<c r="{column}{number}" t="inlineStr"><is><t>{escape(value)}</t></is></c>'
                    else:
                        formula = f'<f>{"C" if column == "E" else "D"}{number}*7</f>' if column in 'EF' else ''
                        cache = '' if bad_cache and column == 'E' else f'<v>{value}</v>'
                        cell = f'<c r="{column}{number}">{formula}{cache}</c>'
                    cells.append(cell)
                xml.append(f'<row r="{number}">' + ''.join(cells) + '</row>')
            archive.writestr(f'xl/worksheets/sheet{i}.xml',
                             f'<worksheet xmlns="{namespace}"><sheetData>' + ''.join(xml) + '</sheetData></worksheet>')


class AircraftPriceUpdater(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / 'all-units.template').write_text('[core]\n')
        workbook(self.root / WORKBOOK, [('plane', 100, 20)])
        self.put('Factions/Air/plane.ini', '[core]\nname: plane\nprice: 100,oil=20,supplies=3\n'
                 'maxHp: 900\n[action_mode]\nprice: 0\nconvertTo: mode\n'
                 '[core]\nbuiltFrom_1_name: airstrip\n')
        self.put('Factions/Air/mode.ini', '[core]\ncopyFrom: plane.ini\nname: mode\n')
        self.put('Factions/arsenal_expansion/JPN/copy.ini',
                 '[core]\ncopyFrom: ROOT:Factions/Air/plane.ini\nname: copy\n')
        self.put('Factions/airstrip.ini', '[core]\nname: airstrip\nprice: 500\n'
                 '[canBuild_planes]\nname: plane,copy\n')
        self.put('Factions/heli.ini', '[core]\nname: heli\nprice: 50,oil=10\n')

    def put(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.replace('\n', '\r\n').encode())
        return path

    def plan(self):
        return build_plan(self.root, self.root / WORKBOOK)

    def test_inheritance_mode_resources_scope_and_idempotence(self):
        before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        report, edits, effective = self.plan()
        self.assertEqual(report['errors'], [])
        self.assertEqual(report['matched_configurations'], 3)
        self.assertEqual(len(edits), 1)
        self.assertEqual(before, {p: p.read_bytes() for p in before})  # dry plan is read-only
        apply_plan(self.root, report, edits, effective)
        index = Index(self.root)
        for name in ('plane', 'mode', 'copy'):
            self.assertEqual(money_oil(index.price(index.units[name])), (700, 140))
            self.assertEqual(index.price(index.units[name])['supplies'], 3)
            self.assertEqual(index.value(index.units[name], 'action_mode', 'price'), '0')
        self.assertEqual((self.root / 'Factions/heli.ini').read_bytes(), before[self.root / 'Factions/heli.ini'])
        self.assertIn(b'maxHp: 900\r\n', next(iter(edits.values())))
        outputs = {p: p.read_bytes() for p in (self.root / CSV, self.root / MANIFEST)}
        second, edits, effective = self.plan()
        self.assertEqual(second['changed_files'], 0)
        apply_plan(self.root, second, edits, effective)
        self.assertEqual(outputs, {p: p.read_bytes() for p in outputs})

    def test_shared_non_aircraft_template_gets_local_override(self):
        self.put('generic/shared.template', '[core]\nprice: ${M},oil=${O},supplies=3\n'
                 '@global M: 100\n@define O: 20\n')
        self.put('Factions/Air/plane.ini', '[core]\ncopyFrom: ROOT:generic/shared.template\nname: plane\n')
        self.put('Factions/heli.ini', '[core]\ncopyFrom: ROOT:generic/shared.template\nname: heli\n')
        report, edits, effective = self.plan()
        self.assertEqual(report['errors'], [])
        self.assertEqual(list(edits), [self.root / 'Factions/Air/plane.ini'])
        apply_plan(self.root, report, edits, effective)
        index = Index(self.root)
        self.assertEqual(money_oil(index.price(index.units['heli'])), (100, 20))
        self.assertEqual(money_oil(index.price(index.units['copy'])), (700, 140))

    def test_conflicting_national_override_blocks_every_write(self):
        self.put('Factions/arsenal_expansion/JPN/copy.ini',
                 '[core]\ncopyFrom: ROOT:Factions/Air/plane.ini\nname: copy\nprice: 1,oil=1\n')
        report, edits, effective = self.plan()
        self.assertTrue(any('Conflicting core price copy' in e for e in report['errors']))
        with self.assertRaises(ValueError):
            apply_plan(self.root, report, edits, effective)
        self.assertFalse((self.root / MANIFEST).exists())

    def test_menu_override_is_updated_but_mode_action_is_not(self):
        self.put('Factions/airstrip.ini', '[core]\nname: airstrip\nprice: 500\n'
                 '[canBuild_planes]\nname: plane\nprice: 100,oil=20\n')
        report, edits, effective = self.plan()
        self.assertEqual(report['errors'], [])
        self.assertEqual(report['changed_files'], 2)
        apply_plan(self.root, report, edits, effective)
        index = Index(self.root)
        self.assertEqual(money_oil(index.price(index.units['airstrip'], 'canBuild_planes')), (700, 140))
        self.assertEqual(index.value(index.units['plane'], 'action_mode', 'price'), '0')

    def test_unmatched_and_free_production_fail_closed(self):
        self.put('Factions/airstrip.ini', '[core]\nname: airstrip\n[action_free]\nspawnUnits: plane\nprice: 0\n')
        report, _, _ = self.plan()
        self.assertTrue(any('Conflicting production price' in e for e in report['errors']))
        workbook(self.root / WORKBOOK, [('missing', 100, 20)])
        report, edits, effective = self.plan()
        self.assertEqual(report['unmatched_table_ids'], ['missing'])
        with self.assertRaises(ValueError):
            apply_plan(self.root, report, edits, effective)

    def test_numeric_cache_required_and_multiple_ids_supported(self):
        workbook(self.root / WORKBOOK, [('plane,copy', 100, 20)])
        self.assertEqual(set(table_prices(self.root / WORKBOOK)[0]), {'plane', 'copy'})
        workbook(self.root / WORKBOOK, [('plane', 100, 20)], bad_cache=True)
        with self.assertRaisesRegex(ValueError, 'numeric price cache'):
            table_prices(self.root / WORKBOOK)

    def test_patch_preserves_bom_crlf_and_unrelated_bytes(self):
        content = b'\xef\xbb\xbf[core]\r\n\tprice: 100,oil=20  \r\nmaxHp: 900\r\n'
        result, _ = patch_field(content, self.root / 'unit.ini', 'core', 'price', '700,oil=140')
        self.assertEqual(result, content.replace(b'100,oil=20', b'700,oil=140'))

    def test_exact_preservation_rejects_unreviewed_edits(self):
        path = self.root / 'Factions/Air/plane.ini'
        before = path.read_bytes()
        report, edits, effective = self.plan()
        apply_plan(self.root, report, edits, effective)
        self.assertEqual(aircraft_original_bytes(path, self.root), before)
        with self.assertRaisesRegex(ValueError, 'reviewed aircraft price bytes'):
            aircraft_original_bytes(path, self.root, path.read_bytes().replace(b'maxHp: 900', b'maxHp: 901'))
        data = {'core': {'name': 'plane', 'price': '700,oil=140,supplies=3'}}
        self.assertEqual(aircraft_original_effective(data, self.root)['core']['price'], '100,oil=20,supplies=3')
        data['core']['price'] = '701,oil=140,supplies=3'
        with self.assertRaises(ValueError):
            aircraft_original_effective(data, self.root)


class AppliedAircraftPrices(unittest.TestCase):
    def test_all_workbook_states_national_copies_and_report_match(self):
        report, edits, _ = build_plan(ROOT, ROOT / WORKBOOK)
        self.assertEqual(report['errors'], [])
        self.assertEqual(report['unmatched_table_ids'], [])
        self.assertEqual(report['unmatched_aircraft'], [])
        self.assertEqual(report['main_rows'], 122)
        self.assertEqual(report['table_configurations'], 385)
        self.assertEqual(report['national_copies'], 153)
        self.assertEqual(report['changed_files'], 0)
        self.assertEqual(edits, {})
        with (ROOT / CSV).open(encoding='utf-8-sig', newline='') as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 538)
        for expected, actual in zip(report['aircraft'], rows):
            self.assertEqual({k: str(v) for k, v in expected.items()}, actual)
        manifest = json.loads((ROOT / MANIFEST).read_text())
        self.assertEqual(len(manifest['files']), 150)
        for row in manifest['files']:
            restored = aircraft_original_bytes(ROOT / row['file'])
            self.assertNotEqual(restored, (ROOT / row['file']).read_bytes())


if __name__ == '__main__':
    unittest.main()
