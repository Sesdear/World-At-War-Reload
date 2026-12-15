"""Scope conservation, shared native limits and Indian elephant integration."""
import base64
import hashlib
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from modlib import ROOT, fields, globals_for, unit_update_manifest, unit_update_original_bytes
from arsenal_audit import Inventory
from test_bmd_assets import pixels

ELEPHANT = 'Factions/0_Units Land/war_elephant/'


class UnitUpdate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.review = unit_update_manifest()
        cls.inv = Inventory()

    def test_exact_review_changes_only_authorized_fields_and_art(self):
        radar_clones = {r['file'] for r in json.loads((ROOT / 'docs/arsenal_expansion/texture-manifest.json').read_text())['files']
                        if '/missile_defense_radars/' in r['source']}
        allowed_globals = set(self.review['globals'])
        for row in self.review['files']:
            path = ROOT / row['file']
            original = unit_update_original_bytes(path)
            self.assertEqual(hashlib.sha256(original).hexdigest(), row['before_sha256'])
            if path.suffix == '.png':
                self.assertTrue('/missile_defense/ISR/bmdArrow' in row['file'] or
                                '/missile_defense_radars/' in row['file'] or row['file'] in radar_clones, row['file'])
                continue
            before, after = fields(path, original), fields(path)
            differences = [(s, k, before.get(s, {}).get(k), after.get(s, {}).get(k))
                           for s in before.keys() | after.keys()
                           for k in before.get(s, {}).keys() | after.get(s, {}).keys()
                           if before.get(s, {}).get(k) != after.get(s, {}).get(k)]
            self.assertCountEqual(differences, [(f['section'], f['key'], f['before'], f['after']) for f in row['fields']])
            for section, key, old, new in differences:
                allowed = (row['file'] == 'config/unit_limits.template' and key in allowed_globals or
                           section == 'core' and re.fullmatch(r'(builtFrom_\d+|canBuild_2)_isLocked(?:Message(?:_ru)?)?', key) or
                           section.startswith('canBuild_arsenal_') and key == 'isLocked' or
                           section in ('action_truck', 'action_truckheavy', 'action_chopper', 'action_modernFactory') and key in ('isLocked', 'isLockedMessage', 'isLockedMessage_ru', 'guiBuildUnit') or
                           section == 'action_bmdPAC3Upgrade' and key in ('isLocked', 'ai_considerSameAsBuilding', 'convertTo', 'guiBuildUnit', 'alsoTriggerAction') or
                           section == 'hiddenAction_bmdPAC3UpgradeComplete' and key == 'convertTo' or
                           row['file'].endswith('/0c_logistic_vehicle/hemtt.ini') and section == 'core' and key == 'tags')
                self.assertTrue(allowed, (row['file'], section, key))
        self.assertEqual(len([r for r in self.review['files'] if '/missile_defense/ISR/bmdArrow' in r['file']]), 8)
        self.assertEqual(len([r for r in self.review['files'] if '/missile_defense_radars/' in r['file']]), 12)
        self.assertEqual(len(radar_clones), 18)

    def test_central_limits_and_all_supply_producers(self):
        constants = globals_for(ROOT)
        self.assertNotIn('MODERN_FACTORY_LIMIT', constants)
        self.assertEqual([constants[k] for k in ('SUPPLY_TRUCK_LIMIT', 'SUPPLY_HELICOPTER_LIMIT', 'BMD_TOTAL_LIMIT')], ['20', '20', '10'])
        counts = {'suppliertruck': 0, 'supplyhelo': 0}
        for uid, data in self.inv.data.items():
            for section, values in data.items():
                if not section.startswith('action_'):
                    continue
                for key in ('spawnUnits', 'produceUnits'):
                    target = re.split(r'[(,]', values.get(key, ''))[0].strip().lower()
                    if target not in self.inv.data:
                        continue
                    tags = self.inv.data[target]['core'].get('tags', '').split(',')
                    for tag, macro in [('suppliertruck', 'SUPPLY_TRUCK_LIMIT'), ('supplyhelo', 'SUPPLY_HELICOPTER_LIMIT')]:
                        if tag not in [t.strip() for t in tags]:
                            continue
                        counts[tag] += 1
                        self.assertEqual(values['guiBuildUnit'].lower(), target)
                        lock = values['isLocked']
                        self.assertIn("withTag='" + tag + "'", lock)
                        self.assertIn('greaterThan=19', lock)
                        self.assertIn('factoryQueue=true', lock)
                        self.assertIn('incompleteBuildings=true', lock)
                        self.assertTrue(values['isLockedMessage_ru'])
        self.assertGreaterEqual(counts['suppliertruck'], 26)
        self.assertGreaterEqual(counts['supplyhelo'], 6)

    def test_bmd_every_production_entry_and_state_shares_counter(self):
        for uid, data in self.inv.data.items():
            core = data['core']
            if 'missileDefense' not in [t.strip() for t in core.get('tags', '').split(',')]:
                continue
            for section, values in data.items():
                for key, value in values.items():
                    if key == 'convertTo' and value.lower() in self.inv.data:
                        self.assertIn('missileDefense', self.inv.data[value.lower()]['core']['tags'], (uid, value))
            for key, value in core.items():
                if re.fullmatch(r'builtFrom_\d+_name', key) and value != 'NONE':
                    lock = core[key[:-4] + 'isLocked']
                    self.assertIn("withTag='missileDefense'", lock)
                    self.assertIn('greaterThan=9', lock)
                    self.assertIn('factoryQueue=true', lock)
        for uid, data in self.inv.data.items():
            for section, values in data.items():
                if section == 'action_bmdPAC3Upgrade':
                    self.assertEqual(values['guiBuildUnit'], values['ai_considerSameAsBuilding'])
                    self.assertEqual(values['alsoTriggerAction'], 'bmdPAC3UpgradeComplete')
                    self.assertEqual(data['hiddenAction_bmdPAC3UpgradeComplete']['convertTo'], values['guiBuildUnit'])
                    self.assertIn('factoryQueue=true', values['isLocked'])

    def test_elephant_is_indian_only_and_reuses_rifle(self):
        u = self.inv.data['warelephantind']
        self.assertEqual(u['core']['price'], '1800')
        self.assertEqual(u['core']['maxHp'], '1800')
        self.assertEqual(u['core']['builtFrom_1_name'], 'heavybarracksIND')
        self.assertEqual(u['movement']['moveSpeed'], '0.42')
        self.assertEqual(u['attack']['canAttackFlyingUnits'], 'false')
        self.assertEqual(u['projectile_rifle'], self.inv.data['riflemanus']['projectile_rifle'])
        for i in range(1, 4):
            self.assertEqual(u['turret_' + str(i)]['projectile'], 'rifle')
            self.assertEqual(u['turret_' + str(i)]['onShoot_playAnimation'], 'fire')
        for nation in self.inv.nations:
            self.assertEqual('warelephantind' in self.inv.reachable(nation['hq']), nation['hq'] == 'hqind', nation['hq'])
        own = fields(ROOT / (ELEPHANT + 'war_elephant.ini'))
        self.assertFalse(any(s.startswith(('action_', 'hiddenAction_')) for s in own))
        self.assertEqual(len([s for s in own if s.startswith('arm_')]), 11)
        for s, values in own.items():
            self.assertFalse(any(k in values for k in ('convertTo', 'spawnUnits', 'produceUnits')))
            if s.startswith('arm_'):
                self.assertEqual(values['hidden'], 'if self.hp <= 0')
        self.assertEqual(set(self.review['new_configs']), {ELEPHANT + 'war_elephant.ini'})

    def test_native_keyframes_loop_and_riders_follow_platform(self):
        data = fields(ROOT / (ELEPHANT + 'war_elephant.ini'))
        for name, count, end in [('walk', 11, '1.20'), ('idle', 9, '3.20')]:
            anim = data['animation_' + name]
            self.assertEqual(len([k for k in anim if k.startswith('arm8_')]), count)
            for i in (range(1, 12) if name == 'walk' else range(5, 10)):
                self.assertEqual(anim['arm' + str(i) + '_0.00s'], anim['arm' + str(i) + '_' + end + 's'])
            for key, value in anim.items():
                if key.startswith('arm10_'):
                    self.assertEqual(anim[key.replace('arm10_', 'arm11_')], value)
        self.assertEqual(len([k for k in data['animation_fire'] if k.startswith('arm11_')]), 3)
        size = 0
        for rel in self.review['new_assets']:
            w, h, rgba = pixels(ROOT / rel)
            self.assertLessEqual(max(w, h), 80)
            self.assertTrue(any(p[3] == 0 for p in rgba))
            size += (ROOT / rel).stat().st_size
        self.assertLess(size, 40000)


if __name__ == '__main__':
    unittest.main()
