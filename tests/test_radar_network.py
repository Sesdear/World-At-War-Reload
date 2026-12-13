"""Static radar integration contracts; these do not execute the game engine."""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from modlib import ROOT, fields, globals_for
from check_localization import supported, tokens


FOLDER = ROOT / 'Factions/0_Builds/0d_base_defenses/missile_defense_radars'
COMMON = ROOT / 'generic/missile_defense_radar.template'
FAMILIES = {'ru': 'bmdRadarRU', 'nato': 'bmdRadarNATO', 'chn': 'bmdRadarCHN',
            'isr': 'bmdRadarISR', 'irn': 'bmdRadarIRN', 'dprk': 'bmdRadarDPRK'}


class RadarNetwork(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = fields(COMMON)

    def test_all_national_variants_inherit_one_implementation(self):
        self.assertEqual({p.stem for p in FOLDER.glob('*.ini')}, set(FAMILIES))
        for family, name in FAMILIES.items():
            with self.subTest(family=family):
                data = fields(FOLDER / (family + '.ini'))
                self.assertEqual(set(data), {'core', 'graphics'})
                self.assertEqual(data['core']['copyFrom'], 'ROOT:generic/missile_defense_radar.template')
                self.assertEqual(data['core']['name'], name)
                self.assertEqual(set(data['core']),
                                 {'copyFrom', 'name', 'displayText', 'displayText_ru', 'builtFrom_1_name'})
                self.assertEqual(data['graphics'],
                                 {'image': family + '.png', 'image_wreak': family + '_wreck.png'})

    def test_shared_balance_and_three_by_three_footprint(self):
        core = self.data['core']
        expected = {'price': '${BMD_RADAR_PRICE}', 'maxHp': '${BMD_RADAR_HP}',
                    'buildSpeed': '${BMD_RADAR_BUILD_TIME}',
                    'borrowResourcesWhileBuilt': 'power=${BMD_RADAR_POWER}'}
        self.assertEqual({k: core[k] for k in expected}, expected)
        variables = globals_for(ROOT)
        for key, value in {'BMD_RADAR_PRICE': '30000', 'BMD_RADAR_HP': '2500',
                           'BMD_RADAR_BUILD_TIME': '45s', 'BMD_RADAR_POWER': '350',
                           'BMD_RADAR_COVERAGE': '600'}.items():
            self.assertEqual(variables[key], value)
        for field in ('footprint', 'constructionFootprint'):
            left, top, right, bottom = map(int, core[field].split(','))
            self.assertEqual((right - left + 1, bottom - top + 1), (3, 3))
        self.assertEqual(core['isBuilding'], 'true')
        self.assertEqual(self.data['movement']['moveSpeed'], '0')
        self.assertTrue(all(v == 'false' for v in self.data['attack'].values()))

    def test_power_is_reserved_once_and_online_threshold_is_zero(self):
        core = self.data['core']
        self.assertNotIn('power', core['price'])
        self.assertFalse(any(k.startswith('generation_') for k in core))
        online = self.data['hiddenAction_bmdRadarGoOnline']['requireConditional']
        offline = self.data['hiddenAction_bmdRadarGoOffline']['requireConditional']
        self.assertIn("self.resource(type='power') >= 0", online)
        self.assertIn("self.resource(type='power') < 0", offline)
        self.assertIn('self.completed', online)
        self.assertIn('memory.radarEnabled', online)
        for section in self.data.values():
            self.assertFalse(any(k in {'addResources', 'addResourcesWithLogic'} and 'power' in v
                                 for k, v in section.items()))

    def test_build_menu_checks_capacity_and_common_player_limit(self):
        lock = self.data['core']['builtFrom_1_isLocked']
        self.assertIn("self.resource(type='power') < ${BMD_RADAR_POWER}", lock)
        self.assertIn("withTag='bmdRadar', incompleteBuildings=true", lock)
        self.assertIn('${BMD_RADAR_LIMIT - 1}', lock)
        self.assertIn("withTag='modernFactory', lessThan=1", lock)
        self.assertNotIn('withinRange', lock)  # Native cached team counts.

    def test_lifecycle_and_toggling_do_not_reset_network_or_spotting_tags(self):
        self.assertEqual(self.data['hiddenAction_bmdRadarComplete']['autoTriggerOnEvent'],
                         'completeAndActive')
        self.assertEqual(self.data['hiddenAction_bmdRadarCaptured']['autoTriggerOnEvent'], 'teamChanged')
        self.assertEqual(self.data['hiddenAction_bmdRadarCaptured']['temporarilyRemoveTags'],
                         'bmdRadarOnline')
        self.assertEqual(self.data['hiddenAction_bmdRadarGoOnline']['temporarilyAddTags'], 'bmdRadarOnline')
        self.assertEqual(self.data['hiddenAction_bmdRadarGoOffline']['temporarilyRemoveTags'],
                         'bmdRadarOnline')
        self.assertEqual(self.data['hiddenAction_bmdRadarClearSpotted']['temporarilyRemoveTags'], 'spotted')
        self.assertNotIn('bmdRadarOnline', self.data['core']['tags'])
        self.assertFalse(any('resetToDefaultTags' in section for section in self.data.values()))
        for name, enabled in [('Enable', 'true'), ('Disable', 'false')]:
            section = self.data['action_bmdRadar' + name]
            self.assertEqual(section['setUnitMemory'], 'radarEnabled=' + enabled)
            self.assertEqual(section['alsoTriggerAction'], 'bmdRadarRefresh')

    def test_polling_is_bounded_and_has_no_custom_object_scan(self):
        self.assertEqual(self.data['core']['autoTriggerCooldownTime'], '1s')
        self.assertEqual(self.data['core']['autoTriggerCheckRate'], 'every8Frames')
        periodic = [(name, section) for name, section in self.data.items() if 'autoTrigger' in section]
        self.assertEqual([name for name, _ in periodic], ['hiddenAction_bmdRadarTick'])
        self.assertEqual(periodic[0][1]['autoTrigger'], 'if self.completed')
        text = COMMON.read_text()
        for forbidden in ('globalSearchForFirstUnit(', 'spawnUnits:', 'convertTo:', 'rnd('):
            self.assertNotIn(forbidden, text)
        self.assertNotIn('0_common_builds.template', self.data['core']['copyFrom'])

    def test_ai_cost_and_limits_use_the_native_production_chain(self):
        ai = self.data['ai']
        self.assertEqual(ai['maxGlobal'], '${AI_BMD_RADAR_MAXGLOBAL}')
        self.assertEqual(ai['maxEachBase'], '${AI_BMD_RADAR_MAXEACHBASE}')
        self.assertLess(float(ai['buildPriority']), 0.1)
        for path in FOLDER.glob('*.ini'):
            builders = fields(path)['core']['builtFrom_1_name'].split(',')
            self.assertEqual(len(builders), len(set(b.strip() for b in builders)))
            self.assertTrue(all(b.strip() for b in builders))

    def test_localization_preserves_live_values(self):
        for path in [COMMON, *FOLDER.glob('*.ini')]:
            for name, section in fields(path).items():
                for key, value in section.items():
                    if supported(name, key):
                        self.assertIn(key + '_ru', section, (path, name, key))
                        self.assertEqual(tokens(value), tokens(section[key + '_ru']), (path, name, key))

    def test_native_size_and_alpha_of_normal_and_destroyed_images(self):
        dimensions = set()
        for family in FAMILIES:
            images = []
            for suffix in ('', '_wreck'):
                path = FOLDER / (family + suffix + '.png')
                data = path.read_bytes()
                self.assertEqual(data[:8], b'\x89PNG\r\n\x1a\n', str(path))
                width, height, bits, color, compression, filtering, interlace = struct.unpack('>IIBBBBB', data[16:29])
                dimensions.add((width, height))
                self.assertEqual(bits, 8)
                self.assertIn(color, (4, 6), 'PNG needs an alpha channel')
                images.append(data)
            self.assertNotEqual(*images, 'Destroyed radar must be a separate drawing')
        self.assertEqual(dimensions, {(60, 60)}, 'Keep all radars on a common 3x3 sprite canvas')


if __name__ == '__main__':
    unittest.main()
