"""Preservation, reachable defense trees, national state closure and sprite masks."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from arsenal_audit import ROOT, DOCS, BASE, Inventory, effective_overrides, inherited, unit_names
from arsenal_textures import rgba
from test_bmd_assets import pixels
from modlib import arsenal_original_bytes, aircraft_original_effective


class ArsenalExpansion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = json.loads(gzip.decompress(BASE.read_bytes()))
        cls.manifest = json.loads((DOCS / 'expansion-manifest.json').read_text())
        cls.textures = json.loads((DOCS / 'texture-manifest.json').read_text())
        cls.inv = Inventory()

    def test_existing_game_bytes_effective_stats_and_menus_preserved(self):
        for path, digest in self.before['files'].items():
            if path.startswith(('Factions/', 'config/', 'generic/', 'choser/', 'common/', 'sounds/')) or path == 'all-units.template':
                self.assertEqual(hashlib.sha256(arsenal_original_bytes(ROOT / path)).hexdigest(), digest, path)
        for name, old in self.before['unit_effective'].items():
            self.assertEqual(effective_overrides(aircraft_original_effective(self.inv.data[name])), old, name)
        for producer, menu in self.before['menus'].items():
            self.assertTrue(set(menu) <= self.inv.menus[producer], producer)

    def test_nations_factories_and_all_three_defense_tiers_reachable(self):
        after = self.inv.report()
        self.assertEqual({n['hq'] for n in after}, {n['hq'] for n in self.before['nations']})
        self.assertEqual(len(after), 24)
        for n in after:
            for factory, menu in n['factory'].items():
                self.assertTrue(menu, factory)
            if n['hq'] == 'hqvn':
                old = next(x for x in self.before['nations'] if x['hq'] == n['hq'])
                self.assertEqual(n['bmd'], old['bmd'])
                self.assertEqual(n['radar'], old['radar'])
                continue
            self.assertTrue(n['radar'], n['hq'])
            prices = {self.inv.data[u]['core']['price'] for u in n['bmd']}
            self.assertTrue({'165000', '330000', '550000'} <= prices, n['hq'])
            for radar in n['radar']:
                self.assertTrue(any(radar in self.inv.menus[p] for p in n['reachable']), radar)
        japan = next(n for n in after if n['hq'] == 'hqjpn')
        for name in japan['bmd']:
            self.assertIn('/NATO/', self.inv.data[name]['core']['copyFrom'])

    def test_clone_overrides_cannot_change_combat_weapons_economy_or_ai(self):
        # This allowlist is independent of the generator's field constants.
        core_allowed = {'copyFrom', 'name', 'tags', 'displayText', 'displayText_ru'}
        references = {'convertTo', 'guiBuildUnit', 'ai_considerSameAsBuilding', 'unitShownInUI', 'textAddUnitName',
                      'descriptionAddFromUnit', 'descriptionAddUnitStats', 'upgradedFrom', 'onCreateSpawnUnitOf',
                      'spawnUnits', 'produceUnits', 'attachments_addNewUnits', 'unitsSpawnedOnDeath'}
        images = {'image', 'image_wreak', 'image_turret', 'image_shadow', 'icon_zoomed_out', 'image_back',
                  'image_end', 'image_start', 'image_middle', 'image_shield'}
        for row in self.manifest['units']:
            old = inherited(ROOT / row['source_file'])
            new = inherited(ROOT / row['file'])
            for section, values in new.items():
                for key, value in values.items():
                    if old.get(section, {}).get(key) == value:
                        continue
                    allowed = (section == 'core' and (key in core_allowed or key.startswith('builtFrom_'))
                               or key in references or key in images or 'sound' in key.lower())
                    self.assertTrue(allowed, (row['id'], section, key))
            self.assertEqual(new.get('ai'), old.get('ai'), row['id'])
            for section, values in new.items():
                for key in ('convertTo', 'guiBuildUnit', 'attachments_addNewUnits'):
                    for target in unit_names(values.get(key, '')):
                        if target in self.inv.paths and '/0_Units ' in self.inv.paths[target]:
                            self.assertTrue(target.startswith('ars_' + row['nation'].lower() + '_'), (row['id'], target))
            if row['production']:
                for producer in row['production']['producers']:
                    self.assertIn(row['id'].lower(), self.inv.menus[producer])
                if 'Factory' in row['production']['reason']:
                    origin = row['production']['donor_producer']
                    self.assertIn(row['source'].lower(), self.before['menus'][origin])

    def test_national_variants_reachable_only_by_their_recipient(self):
        reports = {n['hq']: n for n in self.inv.report()}
        owners = {n['code'].lower(): n['hq'] for n in self.manifest['nations']}
        owners.update(usmc='hqus', ruvdv='hqru')
        for hq, nation in reports.items():
            for name in nation['reachable']:
                if name.startswith('ars_'):
                    code = name.split('_', 2)[1]
                    self.assertEqual(owners.get(code), hq, name)
        for row in self.manifest['units']:
            if row['production'] and row['nation'] != 'EUAF':
                self.assertIn(row['id'].lower(), reports[owners[row['nation'].lower()]]['reachable'])

    def test_iskander_is_available_only_to_russia(self):
        iskanders = {name for name, path in self.inv.paths.items()
                     if '/RU_9K720 Iskander/' in path
                     or '/RU_9K720 Iskander/' in self.inv.data[name]['core'].get('copyFrom', '')}
        self.assertTrue(iskanders)
        producers = {p for p, menu in self.inv.menus.items() if iskanders.intersection(menu)}
        self.assertEqual(producers, {'ru_modernfactory'})
        for nation in self.inv.report():
            available = iskanders.intersection(nation['reachable'])
            if nation['hq'] == 'hqru':
                self.assertEqual(available, {'9k720', '9k72030dep'})
            else:
                self.assertFalse(available, nation['hq'])

    def test_masked_pixels_alpha_geometry_and_teamcolor(self):
        from arsenal_textures import paint
        for row in self.textures['files']:
            if not row['file']:
                continue
            w, h, source = rgba(row['source'])
            nw, nh, new = pixels(ROOT / row['file'])
            mw, mh, mask = pixels(ROOT / row['mask'])
            self.assertEqual((w, h), (nw, nh))
            self.assertEqual((w, h), (mw, mh))
            changed = 0
            for i, pixel in enumerate(new):
                original = tuple(source[4*i:4*i+4])
                self.assertEqual(pixel[3], original[3], row['file'])
                if pixel != original:
                    changed += 1
                    self.assertTrue(paint(original), row['file'])
                    self.assertEqual(mask[i][0], 255)
                else:
                    self.assertEqual(mask[i][0], 0)
            self.assertEqual(changed, row['changed_pixels'])
            self.assertEqual(hashlib.sha256((ROOT / row['source']).read_bytes()).hexdigest(), row['source_sha256'])


if __name__ == '__main__':
    unittest.main()
