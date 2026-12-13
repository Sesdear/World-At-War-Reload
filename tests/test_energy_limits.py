"""Construction-cap contracts; gameplay scheduling still requires the client."""
import re
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'tools'),
                str(Path(__file__).resolve().parent)]
from modlib import ROOT, configs, fields, globals_for
from test_battery_config import NumericActions

STRUCTURES = ROOT / 'Factions/0_Builds/0b_resource_structures'
TEP = STRUCTURES / 'tacticalelectricpower TEP'


def core(filename):
    return fields(filename)['core']


def resolved_core(path):
    own = core(path)
    merged = {}
    for ref in reversed(own.get('copyFrom', '').split(',')):
        if ref.strip():
            target = ROOT / ref.strip()[5:] if ref.strip().startswith('ROOT:') else path.parent / ref.strip()
            merged.update(resolved_core(target))
    merged.update(own)
    return merged


class EnergyLimits(unittest.TestCase):
    def test_constants_and_boundaries_use_actual_ini_predicates(self):
        data = [
            (core(TEP / 'TEP.ini'), 'fieldPowerPlant', 'FIELD_POWER_PLANT_LIMIT', 25),
            (core(STRUCTURES / 'wind generator/wind_generator.ini'), 'windGenerator', 'WIND_GENERATOR_LIMIT', 25),
            (core(STRUCTURES / 'nuclear power plant/nuclear_power_plant.ini'), 'nuclearPowerPlant', 'NUCLEAR_POWER_PLANT_LIMIT', 10),
        ]
        macros = NumericActions({})
        for config, tag, constant, limit in data:
            with self.subTest(tag=tag):
                self.assertEqual(globals_for(ROOT)[constant], str(limit))
                expression = config['builtFrom_1_isLocked']
                self.assertEqual(expression, f"if numberOfUnitsInTeam(withTag='{tag}', incompleteBuildings=true, greaterThan=${{{constant}-1}})")
                threshold = float(re.search(r'greaterThan=([^)]*)', macros.macro(expression))[1])
                for count in (0, limit - 1, limit, limit + 1):
                    self.assertEqual(count > threshold, count >= limit)
                for suffix in ('', '_ru'):
                    self.assertIn('${' + constant + '}', config['builtFrom_1_isLockedMessage' + suffix])
                self.assertIn(tag, config['tags'].split(','))
                self.assertNotIn('withinRange', expression)

    def test_tep_inheritance_groups_states_and_builder_positions(self):
        green = resolved_core(TEP / 'TEP.ini')
        kaki = resolved_core(TEP / 'TEPkaki.ini')
        self.assertEqual(green['tags'], 'power,building,fieldPowerPlant')
        self.assertEqual(kaki['tags'], green['tags'])
        expected = {}
        for path in configs():
            c = core(path) if 'core' in fields(path) else {}
            for k, v in c.items():
                if k.startswith('canBuild_') and k.endswith('_name'):
                    for target in ('tepgreen', 'TEPkaki'):
                        if target in [x.strip() for x in v.split(',')]:
                            expected[c['name']] = (target, c[k[:-4] + 'pos'])
        actual = {}
        for c in (green, kaki):
            for number in (1, 2):
                prefix = f'builtFrom_{number}_'
                for builder in c[prefix + 'name'].split(','):
                    builder = builder.strip()
                    self.assertNotIn(builder, actual)
                    actual[builder] = (c['name'], c[prefix + 'pos'])
                for suffix in ('isLocked', 'isLockedMessage', 'isLockedMessage_ru'):
                    self.assertEqual(c[prefix + suffix], green['builtFrom_1_' + suffix])
        self.assertEqual(actual, expected)
        self.assertEqual(len(actual), 34)
        for filename in ('TEPON.ini', 'TEPkakiON.ini'):
            c = resolved_core(TEP / filename)
            self.assertEqual(c['tags'], green['tags'])
            self.assertEqual(c['builtFrom_1_name'], 'NONE')
            self.assertEqual(c['builtFrom_2_name'], 'NONE')

    def test_nuclear_states_share_counter_without_blocking_conversions(self):
        folder = STRUCTURES / 'nuclear power plant'
        offline = resolved_core(folder / 'nuclear_power_plant.ini')
        online = resolved_core(folder / 'nuclear_power_plant_online.ini')
        for c in (offline, online):
            self.assertIn('nuclearPowerPlant', c['tags'].split(','))
        self.assertNotIn('builtFrom_1_name', online)
        self.assertNotIn('builtFrom_1_isLocked', online)
        for section, values in fields(folder / 'nuclear_power_plant.template').items():
            if 'convertTo' in values:
                self.assertFalse(any('LIMIT' in value for value in values.values()), section)

    def test_battery_and_extractor_remain_unlimited(self):
        for filename in ('battery storage/battery_storage.ini', 'uranium extractor/uranium_extractor.ini'):
            c = resolved_core(STRUCTURES / filename)
            self.assertFalse(any(k.startswith('builtFrom_') and k.endswith('isLocked') for k in c))
