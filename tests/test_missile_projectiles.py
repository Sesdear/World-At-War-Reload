"""Static projectile-category contracts; no game or probability simulation."""
import json
import sys
import unittest
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from modlib import ROOT, configs, fields, reference_path

MANIFEST = ROOT / 'tests/fixtures/missile-projectile-tags.json'
COMMON = ROOT / 'all-units.template'
TARGET_CATEGORIES = {'bmdstrategic', 'bmdnuclear', 'bmdballistic', 'bmdcruise'}
EXCLUDED_CATEGORIES = {'bmdairmissile', 'bmdatgm', 'bmdartillery'}
COMMON_TARGETS = {
    'ATACMS', '9K720', 'Hyper', 'tomahawk', 'harpoonOLD',
    'harpoonpatrol', 'lrasm', 'penguin',
}
NUCLEAR = [ROOT / 'Factions/0_Builds/9a_nuclear_structures' / filename
           for filename in ('nuke_launcher.ini', 'nuke_launcher esat.ini')]


def tags(value):
    # Native tags are case-insensitive, unlike many INI section identifiers.
    return {part.strip().casefold() for part in value.split(',') if part.strip()}


@lru_cache(maxsize=None)
def inherited(path):
    """Explicit config inheritance subset, matching the existing source checker."""
    own = fields(path)
    merged = {}
    for ref in own.get('core', {}).get('copyFrom', '').split(','):
        if ref.strip():
            parent = reference_path(path, ref, ROOT).resolve()
            for name, values in inherited(parent).items():
                merged.setdefault(name, {}).update(values)
    for name, values in own.items():
        merged.setdefault(name, {}).update(values)
    return merged


def effective_projectiles(path):
    """Only tags/default inheritance; not an emulation of native firing logic."""
    combined = {name: dict(values) for name, values in inherited(COMMON).items()}
    for name, values in inherited(path).items():
        combined.setdefault(name, {}).update(values)
    resolved = {}

    def section(name, chain=()):
        if name in chain:
            raise AssertionError(f'Section inheritance cycle in {path}: {name}')
        if name not in resolved:
            own = dict(combined.get(name, {}))
            for ref in reversed(own.get('@copyFromSection', '').split(',')):
                if ref.strip():
                    for key, value in section(ref.strip(), (*chain, name)).items():
                        own.setdefault(key, value)
            resolved[name] = own
        return resolved[name]

    return {name: section(name) for name in combined if name.startswith('projectile_')}


class MissileProjectileCategories(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
        cls.common = fields(COMMON)

    def test_exact_append_only_manifest_preserves_old_filters_and_statistics(self):
        self.assertEqual(self.manifest['schema'], 1)
        changes = self.manifest['changes']
        self.assertEqual(len(changes), 37)
        seen = set()
        for row in changes:
            with self.subTest(file=row['file'], section=row['section']):
                identity = (row['file'], row['section'], row['key'])
                self.assertNotIn(identity, seen)
                seen.add(identity)
                self.assertEqual(row['key'], 'tags')
                self.assertTrue(row['section'].startswith('projectile_'))
                actual = fields(ROOT / row['file'])[row['section']]
                self.assertEqual(actual['tags'], row['after'])
                self.assertTrue(row['after'].startswith(row['before'] + ','))
                self.assertLess(tags(row['before']), tags(row['after']))
                self.assertEqual(tags(row['after']) - tags(row['before']),
                                 {category.casefold() for category in row['categories']})
                self.assertEqual({key: value for key, value in actual.items() if key != 'tags'},
                                 row['other_fields'])

    def test_common_target_allowlist_is_explicit(self):
        actual = {name[len('projectile_'):] for name, values in self.common.items()
                  if name.startswith('projectile_') and 'bmdtarget' in tags(values.get('tags', ''))}
        self.assertEqual(actual, COMMON_TARGETS)
        for path in NUCLEAR:
            values = fields(path)['projectile_nukeProjectile']
            self.assertEqual(tags(values['tags']),
                             {'nuke', 'bmdstrategic', 'bmdnuclear', 'bmdballistic', 'bmdtarget'})

    def test_categories_do_not_promote_ordinary_ammunition(self):
        encountered = set()
        for path in configs():
            for name, values in fields(path).items():
                if not name.startswith('projectile_'):
                    continue
                projectile_tags = tags(values.get('tags', ''))
                encountered |= projectile_tags & (TARGET_CATEGORIES | EXCLUDED_CATEGORIES)
                with self.subTest(file=path.relative_to(ROOT).as_posix(), section=name):
                    if 'bmdtarget' in projectile_tags:
                        self.assertTrue(projectile_tags & TARGET_CATEGORIES)
                        self.assertFalse(projectile_tags & EXCLUDED_CATEGORIES)
                    if projectile_tags & {'gun', 'gunaa', 'bomb', 'seamine', 'era', 'wall'}:
                        self.assertNotIn('bmdtarget', projectile_tags)
        self.assertEqual(encountered, TARGET_CATEGORIES | EXCLUDED_CATEGORIES)

    def test_local_overrides_keep_the_correct_inherited_category(self):
        examples = [
            ('Factions/0_Units Air/interceptor/mig_31k/mig31k_hyper.ini', 'Hyper', 'bmdballistic', True),
            ('Factions/0_Units Air/strategic bombers/tu22/tu22kinzhal.ini', 'Hyper', 'bmdballistic', True),
            ('Factions/0_Units Land/3a_jeep/RU_GAZTigr_&_KornetD/RU_KornetD.ini', 'hellfire', 'bmdatgm', False),
            ('Factions/0_Units Land/4a_apc_ifv_mcv/RU_bmp3/Khrizantema.ini', 'hellfire', 'bmdatgm', False),
            ('Factions/0_Units Air/Heli Trans/uh60 US/uh60hellfire.ini', 'hellfire', 'bmdatgm', False),
            ('Factions/0_Units Land/5c_spaa/9k37buk/9k37buk_deployed.ini', 'sam', 'bmdairmissile', False),
        ]
        for filename, projectile, category, target in examples:
            with self.subTest(file=filename, projectile=projectile):
                values = effective_projectiles(ROOT / filename)['projectile_' + projectile]
                actual = tags(values.get('tags', ''))
                self.assertIn(category, actual)
                self.assertEqual('bmdtarget' in actual, target)

    def test_unit_missile_spawners_terminal_effects_and_reactor_are_excluded(self):
        excluded = ('harpoon', 'tomahawspawner', 'bazaltspawner',
                    'harpoondamage', 'tomahawkpr', 'satellitespawner',
                    'ERA', 'wall', 'null')
        for name in excluded:
            with self.subTest(projectile=name):
                self.assertNotIn('bmdtarget', tags(self.common['projectile_' + name].get('tags', '')))
        reactor = ROOT / 'Factions/0_Builds/0b_resource_structures/nuclear power plant/nuclear_power_plant.template'
        self.assertNotIn('bmdtarget', tags(fields(reactor)['projectile_reactorMeltdown'].get('tags', '')))
        for path in NUCLEAR:
            self.assertNotIn('bmdtarget', tags(fields(path)['projectile_randomTankNuke'].get('tags', '')))
        for filename in ('harpoon/harpoon.ini', 'tomahawk/tomahawk.ini', 'tomahawk/bazalt.ini'):
            core = inherited(ROOT / 'Factions/0_Neutral' / filename)['core']
            self.assertIn('cruisefly', tags(core['tags']))
            self.assertNotIn('bmdtarget', tags(core['tags']))

    def test_effective_local_projectile_overrides_do_not_create_new_targets(self):
        allowed = {'projectile_' + name for name in COMMON_TARGETS} | {'projectile_nukeProjectile'}
        # Inspect actual local overrides, avoiding repeated tests of all shared
        # defaults on every one of the hundreds of national variants.
        for path in configs():
            local = [name for name in fields(path) if name.startswith('projectile_')]
            if not local:
                continue
            effective = effective_projectiles(path)
            for name in local:
                actual = tags(effective[name].get('tags', ''))
                if 'bmdtarget' in actual:
                    with self.subTest(file=path.relative_to(ROOT).as_posix(), section=name):
                        self.assertIn(name, allowed)
                        self.assertTrue(actual & TARGET_CATEGORIES)
                        self.assertFalse(actual & EXCLUDED_CATEGORIES)


if __name__ == '__main__':
    unittest.main()
