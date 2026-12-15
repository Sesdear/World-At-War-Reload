import itertools
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from modlib import (ROOT, AI_COUNTS, audit, conjunction, configs, expand, fields, globals_for,
                    modernization_manifest, modernization_original_bytes, snapshot,
                    spotted_equivalence, unit_update_original_bytes)


class ModernizationManifestGuard(unittest.TestCase):
    def test_macros_validate_after_defaults_and_concrete_unit_inheritance(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            files = {'all-units.template': '[core]\ncopyFrom: ROOT:config/balance.template\n',
                     'config/balance.template': '[core]\n@global FACTORY_PRICE: 5000\n',
                     'generic/factory.template': '[core]\nprice: ${FACTORY_PRICE}\nmaxHp: ${FACTORY_HP}\n',
                     'Factions/unit.ini': '[core]\nname: factory\ncopyFrom: ROOT:generic/factory.template\n@global FACTORY_HP: 1200\n'}
            for name, content in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding='utf-8')
            self.assertEqual(audit(root)['errors'], [])
            (root / 'generic/factory.template').write_text('[core]\nprice: ${UNKNOWN_PRICE}\n', encoding='utf-8')
            self.assertTrue(any('unresolved variable UNKNOWN_PRICE' in error for error in audit(root)['errors']))

    def test_exact_field_diff_and_original_digest_are_required(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / 'tests/fixtures'
            folder.mkdir(parents=True)
            before = '[core]\nmaxHp: 1200\nprice: 5000\n'
            after = before.replace('5000', '15000')
            data = {'schema': 1,
                    'changes': [{'file': 'unit.ini', 'section': 'core', 'key': 'price',
                                 'before': '5000', 'after': '15000'}],
                    'file_texts': [{'file': 'unit.ini', 'before_text': before, 'after_text': after}],
                    'original_sha256': {'unit.ini': hashlib.sha256(before.encode()).hexdigest()}}
            for name in ('missile-projectile-tags.json', 'modern-factory-changes.json', 'bmd-existing-changes.json'):
                (folder / name).write_text(json.dumps({'schema': 1}), encoding='utf-8')
            fixture = folder / 'modernization-changes.json'
            fixture.write_text(json.dumps(data), encoding='utf-8')
            self.assertEqual(len(modernization_manifest(root)['changes']), 1)
            # A matching whole-file after_text still cannot conceal an extra HP edit.
            data['file_texts'][0]['after_text'] = after.replace('1200', '1201')
            fixture.write_text(json.dumps(data), encoding='utf-8')
            modernization_manifest.cache_clear()
            with self.assertRaisesRegex(ValueError, 'exact field changes'):
                modernization_manifest(root)
            data['file_texts'][0]['after_text'] = after
            data['original_sha256']['unit.ini'] = '0' * 64
            fixture.write_text(json.dumps(data), encoding='utf-8')
            modernization_manifest.cache_clear()
            with self.assertRaisesRegex(ValueError, 'before_text SHA256 mismatch'):
                modernization_manifest(root)
            modernization_manifest.cache_clear()


class ModRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline = json.loads((ROOT / 'tests/fixtures/optimization-baseline.json').read_text())
        cls.current = snapshot()

    def test_all_protected_configuration_properties(self):
        existing = {p: self.current['configs'].get(p) for p in self.baseline['configs']}
        self.assertEqual(self.baseline['configs'], existing,
                         'A protected property changed; inspect the file, do not refresh the baseline.')
        self.assertEqual(set(self.current['configs']) - set(existing), {
            'Factions/0_Builds/0b_resource_structures/battery storage/battery_storage.ini',
            'Factions/0_Builds/0b_resource_structures/battery storage/battery_controller.ini',
            'Factions/0_Builds/0b_resource_structures/battery storage/battery_foundation.ini',
            'Factions/0_Builds/0b_resource_structures/wind generator/wind_generator.ini',
            'Factions/0_Builds/0b_resource_structures/uranium extractor/uranium_extractor.ini',
            'Factions/0_Builds/0b_resource_structures/nuclear power plant/nuclear_power_plant.ini',
            'Factions/0_Builds/0b_resource_structures/nuclear power plant/nuclear_power_plant_online.ini',
            'Factions/0_Builds/0b_resource_structures/nuclear power plant/nuclear_power_plant.template'}
                         | set(modernization_manifest()['new_configs']))

    def test_assets_and_author_history_unchanged(self):
        existing = {p: self.current['assets_and_history'].get(p)
                    for p in self.baseline['assets_and_history']}
        self.assertEqual(self.baseline['assets_and_history'], existing)
        self.assertEqual(set(self.current['assets_and_history']) - set(existing), {
            'Factions/0_Builds/0b_resource_structures/battery storage/battery_storage.png',
            'Factions/0_Builds/0b_resource_structures/battery storage/battery_storage_wreck.png',
            'Factions/0_Builds/0b_resource_structures/wind generator/wind_generator.png',
            'Factions/0_Builds/0b_resource_structures/wind generator/wind_generator_wreck.png',
            'common/uraniumico.png',
            'Factions/0_Builds/0b_resource_structures/uranium extractor/uranium_extractor.png',
            'Factions/0_Builds/0b_resource_structures/uranium extractor/uranium_extractor_wreck.png',
            'Factions/0_Builds/0b_resource_structures/nuclear power plant/nuclear_power_plant.png',
            'Factions/0_Builds/0b_resource_structures/nuclear power plant/nuclear_power_plant_wreck.png'}
                         | set(modernization_manifest()['new_assets']))

    def test_only_central_limits_added_to_inheritance(self):
        for path, before in self.baseline['inheritance'].items():
            with self.subTest(path=path):
                now = fields(ROOT / path, modernization_original_bytes(ROOT / path)).get('core', {}).get('copyFrom', '')
                clean = lambda v: [r.strip() for r in v.split(',') if r.strip() and r.strip() != 'ROOT:config/unit_limits.template']
                self.assertEqual(clean(before), clean(now))

    def test_every_existing_ai_count_preserved(self):
        variables = globals_for(ROOT)
        for path, values in self.baseline['ai_limits'].items():
            now = fields(ROOT / path)['ai']
            self.assertEqual(values, {k: expand(v, variables) for k, v in now.items() if k in AI_COUNTS}, path)

    def test_towed_guns_keep_local_vision_when_deployed(self):
        ordnance = ROOT / 'Factions/0_Units Land/2b_ordnance'
        folders = sorted(ordnance.glob('AT_*')) + sorted(ordnance.glob('arty_*'))
        self.assertEqual({p.name for p in folders}, {
            'AT_CH', 'AT_Green', 'AT_RU', 'AT_US', 'AT_kaki',
            'arty_CH', 'arty_US', 'arty_green', 'arty_kaki'})
        artillery = fields(ROOT / 'generic/ARTY.template')['core']
        self.assertEqual(artillery['fogOfWarSightRange'], '13')
        for folder in folders:
            is_artillery = folder.name.startswith('arty_')
            base_name = 'artillery.ini' if is_artillery else 'AT.ini'
            deployed_name = 'artillerydeployed.ini' if is_artillery else 'deployed.ini'
            base = fields(folder / base_name)['core']
            deployed = fields(folder / deployed_name)['core']
            with self.subTest(unit=folder.name):
                self.assertEqual(deployed['copyFrom'], base_name)
                if is_artillery:
                    self.assertEqual(base['copyFrom'], 'ROOT:generic/ARTY.template')
                sight = base.get('fogOfWarSightRange', artillery['fogOfWarSightRange'])
                self.assertEqual(sight, '13')
                self.assertEqual(deployed.get('fogOfWarSightRange', sight), sight,
                                 'Deployment must not reveal the whole map.')

    def test_and_reordering_truth_table(self):
        source = "if numberOfUnitsInTeam(withTag='leader',greaterThan=0, withinRange=50) and not self.hasFlag(id=1)"
        terms = conjunction(source)
        self.assertEqual(len(terms), 2)
        reordered = conjunction('if ' + ' and '.join(reversed(terms)))
        for states in itertools.product((False, True), repeat=len(terms)):
            assignment = dict(zip(terms, states))
            self.assertEqual(all(assignment[t] for t in terms), all(assignment[t] for t in reordered))
        self.assertIsNone(conjunction('if self.isFlying() or self.hasParent()'))
        self.assertIsNone(conjunction('if self.isFlying() and rnd(0,1)>0.5'))

    def test_spotted_query_removal_preserves_actions_and_cooldown(self):
        rows = spotted_equivalence()
        files = {path: fields(ROOT / path) for path in rows}
        expected_a = 'if numberOfUnitsInEnemyTeam(lessThan=1, withinRange=200)'
        expected_not_a = 'if numberOfUnitsInEnemyTeam(greaterThan=0, withinRange=200)'
        for path, data in files.items():
            spotted, clear = data['hiddenAction_spotted'], data['hiddenAction_nonspotted']
            self.assertEqual(spotted, {'autoTrigger': expected_not_a, 'temporarilyAddTags': 'spotted'})
            self.assertEqual(clear, {'autoTrigger': expected_a, 'requireConditional': expected_a,
                                     'resetToDefaultTags': 'true'})
            # A=absence nearby; other absence predicates used to trigger rejected actions.
            count = rows[path]['before'].count('numberOfUnitsInEnemyTeam(') - 1
            self.assertIn(count, (3, 4))
            for a, *others in itertools.product((False, True), repeat=count + 1):
                old_clear = (a or any(others)) and a
                new_clear = a
                old_cooldown = (not a) or (a or any(others))
                new_cooldown = (not a) or a
                self.assertEqual((old_clear, old_cooldown), (new_clear, new_cooldown))
        for path in configs():
            if path.relative_to(ROOT).as_posix() in rows:
                continue
            data = fields(path)
            self.assertFalse({'hiddenAction_spotted', 'hiddenAction_nonspotted'} & data.keys(), str(path))
            for sec, values in data.items():
                for key in ('alsoTriggerAction', 'alsoQueueAction', 'onShoot_triggerActions'):
                    self.assertFalse({'spotted', 'nonspotted'} & {s.strip() for s in values.get(key, '').split(',')})

    def test_reviewed_change_values(self):
        path = ROOT / 'tests/fixtures/optimization-changes.json'
        if not path.exists():
            self.skipTest('Implementation not started: baseline-only verification')
        changes = json.loads(path.read_text())
        for row in changes:
            if row['key'] == '<syntax>':
                continue
            now = fields(ROOT / row['file'], modernization_original_bytes(ROOT / row['file'])).get(row['section'], {}).get(row['key'])
            self.assertEqual(now, row['after'], row['file'] + ' ' + row['key'])

    def test_modernization_exceptions_are_exact_and_keep_original_hashes(self):
        manifest = modernization_manifest()
        self.assertTrue(manifest['changes'])
        self.assertEqual({row['file'] for row in manifest['changes']},
                         {row['file'] for row in manifest['file_texts']})
        for row in manifest['file_texts']:
            with self.subTest(path=row['file']):
                path = ROOT / row['file']
                original = modernization_original_bytes(path)
                self.assertEqual(hashlib.sha256(original).hexdigest(),
                                 manifest['original_sha256'][row['file']])
                self.assertEqual(unit_update_original_bytes(path, ROOT, path.read_bytes()),
                                 row['after_text'].encode('utf-8'))
        for key in ('new_configs', 'new_assets', 'new_localization_configs'):
            self.assertTrue(manifest[key])
            self.assertTrue(all((ROOT / path).is_file() for path in manifest[key]), key)

    def test_modernization_does_not_hide_unreviewed_damage_or_added_fields(self):
        path = ROOT / 'Factions/0_Builds/9a_nuclear_structures/nuke_launcher.ini'
        reviewed = path.read_bytes()
        self.assertIn(b'areaDamage: 5400', reviewed)
        for changed in (reviewed.replace(b'areaDamage: 5400', b'areaDamage: 5401', 1),
                        reviewed + b'\n[projectile_unreviewed]\ndirectDamage: 1\n'):
            with self.assertRaisesRegex(ValueError, 'exact reviewed modernization after_text'):
                modernization_original_bytes(path, content=changed)


if __name__ == '__main__':
    unittest.main()
