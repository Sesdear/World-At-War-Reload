"""Factory roster conservation and inherited mechanics; no client emulation."""
import json
import re
import struct
import sys
import unittest
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from modlib import ROOT, configs, fields, globals_for

MANIFEST = json.loads((ROOT / 'tests/fixtures/modern-factory-changes.json').read_text())
MODERN = ROOT / 'Factions/0_Builds/2c_modern_factory'
HISTORIC = set(MANIFEST['retained_pre_1961'])
UNCERTAIN = set(MANIFEST['retained_uncertain'])
MOVED = {uid for row in MANIFEST['classification'] for uid in row['ids']}


def roster(core, number=1):
    return [uid.strip() for uid in core[f'canBuild_{number}_name'].split(',') if uid.strip()]


@lru_cache(None)
def resolved(path):
    """Resolve only explicit copyFrom, preserving the engine's parent priority."""
    own = fields(path)
    merged = {}
    for ref in reversed(own.get('core', {}).get('copyFrom', '').split(',')):
        ref = ref.strip()
        if not ref:
            continue
        parent = ROOT / ref[5:] if ref.startswith('ROOT:') else path.parent / ref
        for section, values in resolved(parent).items():
            merged.setdefault(section, {}).update(values)
    for section, values in own.items():
        merged.setdefault(section, {}).update(values)
    return merged


class ModernFactory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.units = {data['core']['name']: (path, data['core'])
                     for path in configs() if path.suffix == '.ini'
                     for data in [fields(path)] if 'name' in data.get('core', {})}

    def test_every_national_roster_is_partitioned_without_lost_or_duplicated_units(self):
        actual_factories = {p.relative_to(ROOT).as_posix() for p in (ROOT / 'Factions/0_Builds/2b_factory').rglob('*.ini')
                            if fields(p).get('core', {}).get('name', '').endswith('_Factory')}
        self.assertEqual(actual_factories, {f['file'] for f in MANIFEST['factories']})
        self.assertEqual(len(actual_factories), 27)
        self.assertEqual(len(list(MODERN.glob('*.ini'))), 27)
        original_ids = set()
        for factory in MANIFEST['factories']:
            with self.subTest(factory=factory['id']):
                old = fields(ROOT / factory['file'])['core']
                new_id = factory['id'].replace('Factory', 'ModernFactory')
                new = fields(MODERN / f'{new_id}.ini')['core']
                self.assertEqual(old['name'], factory['id'])
                self.assertEqual(new['name'], new_id)
                self.assertEqual(new['copyFrom'], 'ROOT:generic/modern_factory.template')
                old_ids, new_ids = roster(old), roster(new)
                self.assertEqual(old_ids.count('setRally'), 1)
                self.assertEqual(new_ids.count('setRally'), 1)
                self.assertEqual(len(old_ids), len(set(old_ids)))
                self.assertEqual(len(new_ids), len(set(new_ids)))
                self.assertFalse((set(old_ids) & set(new_ids)) - {'setRally'})
                self.assertEqual(set(old_ids) | set(new_ids), set(factory['roster']) - {''})
                self.assertEqual(new_ids[1:], [uid for uid in factory['roster'] if uid in MOVED])
                self.assertEqual(old_ids, [uid for uid in factory['roster'] if uid and uid not in MOVED])
                self.assertEqual(old['canBuild_1_pos'], new['canBuild_1_pos'])
                for uid in new_ids[1:]:
                    self.assertIn(uid, self.units)
                original_ids.update(set(factory['roster']) - {'setRally', ''})
        self.assertEqual(original_ids, MOVED | HISTORIC | UNCERTAIN)
        self.assertFalse(MOVED & HISTORIC or MOVED & UNCERTAIN or HISTORIC & UNCERTAIN)

    def test_specific_modernizations_are_classified_independently_of_the_platform(self):
        self.assertIn('m113BR', HISTORIC)
        self.assertIn('M60BR', HISTORIC)
        # The Korean M163 uses the legacy internal ID m113ROK.
        for uid in ('AAVPUSmarines', 'M60TSabra2TK', 'm109a7', 't72b3vdv', 'm113ROK'):
            self.assertIn(uid, MOVED)
        for uid in ('M60TSabra3TK', 'ptz09', 'M48A3K'):
            self.assertIn(uid, UNCERTAIN)
        rows = {uid: row for row in MANIFEST['classification'] for uid in row['ids']}
        self.assertEqual(rows['mlrs']['year'], '2024')
        self.assertEqual(rows['AAVPUS']['year'], '1984')
        self.assertEqual(rows['merkavaiv']['year'], '2004')
        for row in MANIFEST['classification']:
            with self.subTest(variant=row['name']):
                self.assertTrue(row['source'].startswith('https://'))
                self.assertTrue(row['note'])
                self.assertGreater(int(re.search(r'\d{4}', row['year'])[0]), 1960)
        self.assertEqual(len(MOVED) + len(HISTORIC) + len(UNCERTAIN), 196)

    def test_physics_repair_production_and_resource_requirements_are_inherited(self):
        base = resolved(ROOT / 'generic/factory.template')
        modern = resolved(ROOT / 'generic/modern_factory.template')
        allowed_core = {'copyFrom', 'price', 'displayText', 'displayText_ru',
                        'displayDescription', 'displayDescription_ru', 'tags'}
        for key, value in base['core'].items():
            if key not in allowed_core:
                self.assertEqual(modern['core'][key], value, key)
        for section, values in base.items():
            if section not in ('core', 'graphics', 'ai'):
                self.assertEqual(modern[section], values, section)
        for key, value in base['graphics'].items():
            self.assertEqual(modern['graphics'][key], value, key)
        self.assertEqual(base['core']['price'], '1000,power=16')
        self.assertEqual(modern['core']['price'], '${MODERN_FACTORY_PRICE}, power=16')
        self.assertEqual(globals_for(ROOT)['MODERN_FACTORY_PRICE'], '5000')
        self.assertEqual(modern['hiddenAction_points']['addResources'], 'power=16')
        self.assertEqual(set(modern['core']['tags'].split(',')), {'building', 'factory', 'modernFactory'})

    def test_same_national_engineers_keep_construction_dependencies_and_cap(self):
        for factory in MANIFEST['factories']:
            new_id = factory['id'].replace('Factory', 'ModernFactory')
            core = fields(MODERN / f'{new_id}.ini')['core']
            declarations = {key[:-4]: value for key, value in core.items()
                            if re.fullmatch(r'builtFrom_\d+_name', key)}
            actual_builders = {builder.strip() for value in declarations.values() for builder in value.split(',')}
            self.assertEqual(actual_builders, set(factory['builders']), new_id)
            for builder in factory['builders']:
                with self.subTest(factory=new_id, builder=builder):
                    source = self.units[builder][1]
                    prefix = next(key[:-4] for key, value in source.items()
                                  if re.fullmatch(r'canBuild_\d+_name', key)
                                  and factory['id'] in [s.strip() for s in value.split(',')])
                    target = next(key for key, value in declarations.items()
                                  if builder in [s.strip() for s in value.split(',')])
                    self.assertEqual(source[prefix + 'pos'], core[target + 'pos'])
                    lock = core[target + 'isLocked']
                    for key, value in source.items():
                        if re.fullmatch(re.escape(prefix) + r'isLocked(?:Alt2|Alt)?', key):
                            self.assertIn(value.removeprefix('if ').strip(), lock)
                    self.assertIn("withTag='modernFactory'", lock)
                    self.assertIn('incompleteBuildings=true', lock)
                    self.assertIn('${MODERN_FACTORY_LIMIT-1}', lock)
                    self.assertIn(target + 'isLockedMessage_ru', core)
        common = fields(ROOT / 'generic/modern_factory.template')
        self.assertEqual(common['ai']['maxGlobal'], '${AI_MODERN_FACTORY_MAXGLOBAL}')
        self.assertEqual(common['ai']['maxEachBase'], '${AI_MODERN_FACTORY_MAXEACHBASE}')
        self.assertLess(float(common['ai']['buildPriority']), float(fields(ROOT / 'generic/factory.template')['ai']['buildPriority']))

    def test_only_new_factories_expose_new_ground_missile_defense(self):
        ru = {'RU_Factory', 'RU_vdv_Factory', 'UKR_Factory'}
        nato = {'US_Factory', 'MarinesUS_Factory', 'UK_Factory', 'FR_Factory', 'GR_Factory',
                'ITA_Factory', 'SP_Factory', 'PN_Factory', 'TK_Factory', 'CN_Factory'}
        families = {**{f: ['bmdS300V4', 'bmdS400', 'bmdS500', 'bmdA135Kit'] for f in ru},
                    **{f: ['bmdPatriotPAC3', 'bmdTHAAD', 'bmdAegisAshoreKit'] for f in nato},
                    'CH_Factory': ['bmdHQ9B', 'bmdHQ19', 'bmdHQ29'],
                    'IS_Factory': ['bmdDavidsSling', 'bmdArrow2', 'bmdArrow3'],
                    'IRN_Factory': ['bmdKhordad15', 'bmdArman', 'bmdBavar373'],
                    'DPRK_Factory': ['bmdS200', 'bmdPyongae5', 'bmdPyongae6']}
        for factory in MANIFEST['factories']:
            old = fields(ROOT / factory['file'])['core']
            new = fields(MODERN / (factory['id'].replace('Factory', 'ModernFactory') + '.ini'))['core']
            self.assertFalse(any(uid.startswith('bmd') and uid not in MOVED for uid in roster(old)))
            if factory['id'] in families:
                self.assertEqual(roster(new, 2), families[factory['id']])
                for uid in roster(new, 2):
                    self.assertIn(uid, self.units)
                self.assertIn("withTag='missileDefense'", new['canBuild_2_isLocked'])
                self.assertIn('${BMD_TOTAL_LIMIT-1}', new['canBuild_2_isLocked'])
                self.assertIn('incompleteBuildings=true', new['canBuild_2_isLocked'])
            else:
                self.assertNotIn('canBuild_2_name', new)

    def test_localization_and_png_layer_dimensions(self):
        common = fields(ROOT / 'generic/modern_factory.template')
        for key in ('displayText', 'displayDescription'):
            self.assertTrue(common['core'][key])
            self.assertTrue(common['core'][key + '_ru'])
        original = ROOT / 'Factions/0_Builds/2b_factory/factory US/US_Factory.png'
        size = struct.unpack('>II', original.read_bytes()[16:24])
        for key in ('image', 'image_back', 'image_wreak'):
            path = ROOT / common['graphics'][key].removeprefix('ROOT:')
            data = path.read_bytes()
            self.assertEqual(data[:8], b'\x89PNG\r\n\x1a\n')
            self.assertEqual(struct.unpack('>II', data[16:24]), size)
            self.assertEqual(data[25], 6, 'RGBA PNG required for transparent layers')

    def test_exact_manifest_protects_existing_factory_parameters(self):
        expected_changes = []
        for row in MANIFEST['file_texts']:
            path = ROOT / row['file']
            with self.subTest(path=row['file']):
                self.assertEqual(path.read_bytes(), row['after_text'].encode('utf-8'))
                before = fields(path, row['before_text'].encode('utf-8'))
                after = fields(path, row['after_text'].encode('utf-8'))
                for section in sorted(set(before) | set(after)):
                    for key in sorted(set(before.get(section, {})) | set(after.get(section, {}))):
                        old, new = before.get(section, {}).get(key), after.get(section, {}).get(key)
                        if old != new:
                            expected_changes.append(dict(file=row['file'], section=section, key=key, before=old, after=new))
                            if section != 'action_modernFactory':
                                self.assertEqual((section, key), ('core', 'canBuild_1_name'))
                if 'Factory_mobile.ini' in row['file']:
                    action = after['action_modernFactory']
                    self.assertEqual(action['convertTo'], 'EUAF_ModernFactory')
                    self.assertEqual(action['price'], '${MODERN_FACTORY_PRICE}, power=16')
                    self.assertEqual(action['buildSpeed'], '45s')
                    self.assertEqual(action['whenBuilding_cannotMove'], 'true')
                    self.assertEqual(action['forceUnloadTransportNow'], 'true')
                    self.assertFalse(any(k.startswith(('spawn', 'produce')) for k in action))
                    for key in ('text', 'description', 'isLockedMessage'):
                        self.assertTrue(action[key])
                        self.assertTrue(action[key + '_ru'])
        order = lambda row: (row['file'], row['section'], row['key'])
        self.assertEqual(sorted(expected_changes, key=order), sorted(MANIFEST['changes'], key=order))


if __name__ == '__main__':
    unittest.main()
