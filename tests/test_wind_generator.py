"""Static integration contracts; actual lifecycle/rendering needs the game client."""
import struct
import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from modlib import ROOT, configs, fields, globals_for

FOLDER = ROOT / 'Factions/0_Builds/0b_resource_structures/wind generator'


class WindGenerator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = fields(FOLDER / 'wind_generator.ini')

    def test_cost_footprint_and_completed_capacity(self):
        core = self.data['core']
        self.assertEqual(core['price'], '1800')
        self.assertEqual(core['borrowResourcesWhileBuilt'], 'power=-350')
        for key in ('footprint', 'constructionFootprint'):
            left, top, right, bottom = map(int, core[key].split(','))
            self.assertEqual((right - left + 1, bottom - top + 1), (3, 2))
        self.assertEqual(core['isBuilding'], 'true')
        self.assertNotIn('borrowResourcesWhileAlive', core)
        self.assertFalse(any(s.startswith(('action_', 'hiddenAction_', 'projectile_', 'animation_'))
                             for s in self.data))
        self.assertFalse(any(k.startswith('generation_') for k in core))

    def test_available_to_every_existing_power_builder(self):
        expected = set()
        ids = set()
        for path in configs():
            core = fields(path).get('core', {})
            if 'name' in core:
                ids.add(core['name'])
            names = {name.strip().lower() for k, v in core.items()
                     if k.startswith('canBuild_') and k.endswith('_name') for name in v.split(',')}
            if names & {'tepgreen', 'tepkaki'}:
                expected.add(core['name'])
        builders = [s.strip() for s in self.data['core']['builtFrom_1_name'].split(',')]
        self.assertEqual(len(builders), len(set(builders)))
        self.assertEqual(set(builders), expected)
        self.assertTrue(set(builders) <= ids)
        self.assertEqual(len(expected), 34)

    def test_manual_building_without_type_limits(self):
        self.assertEqual(self.data['ai']['disableUse'], 'true')
        self.assertEqual(self.data['ai']['@copyFrom_skipThisSection'], 'true')
        self.assertNotIn('builtFrom_1_isLocked', self.data['core'])
        self.assertEqual(self.data['core']['copyFrom'], 'ROOT:generic/0_common_builds.template')
        for key in ('maxGlobal', 'maxEachBase', 'recommendedInEachBaseNum'):
            self.assertNotIn(key, self.data['ai'])
        self.assertFalse(any(k.startswith('AI_WIND_GENERATOR_') for k in globals_for(ROOT)))

    def test_localization_and_static_visuals(self):
        core, graphics = self.data['core'], self.data['graphics']
        self.assertEqual(core['displayText'], 'Wind Generator')
        self.assertEqual(core['displayText_ru'], 'Ветрогенератор')
        for key in ('displayDescription', 'displayDescription_ru'):
            self.assertIn('350', core[key])
        self.assertEqual(graphics['total_frames'], '1')
        self.assertEqual(graphics['scaleImagesTo'], '80')
        self.assertEqual(graphics['imageScale'], '1')
        self.assertEqual(graphics['imageSmoothing'], 'false')
        self.assertEqual(graphics['image_offsetY'], '-27')
        self.assertFalse(any(k.startswith('animation_') for k in graphics))

    def test_both_transparent_pngs_are_valid_and_distinct(self):
        images = []
        for key in ('image', 'image_wreak'):
            data = (FOLDER / self.data['graphics'][key]).read_bytes()
            self.assertEqual(data[:8], b'\x89PNG\r\n\x1a\n')
            pos, pixels, header = 8, b'', None
            while pos < len(data):
                size = struct.unpack('>I', data[pos:pos + 4])[0]
                tag = data[pos + 4:pos + 8]
                body = data[pos + 8:pos + 8 + size]
                crc = struct.unpack('>I', data[pos + 8 + size:pos + 12 + size])[0]
                self.assertEqual(zlib.crc32(tag + body) & 0xffffffff, crc)
                if tag == b'IHDR':
                    header = struct.unpack('>IIBBBBB', body)
                if tag == b'IDAT':
                    pixels += body
                pos += size + 12
                if tag == b'IEND':
                    break
            self.assertEqual(header, (1254, 1254, 8, 6, 0, 0, 0))
            self.assertEqual(len(zlib.decompress(pixels)), 1254 * (1254 * 4 + 1))
            images.append(data)
        self.assertNotEqual(*images)


if __name__ == '__main__':
    unittest.main()
