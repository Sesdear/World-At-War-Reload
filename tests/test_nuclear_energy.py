"""Static contracts and the actual INI numeric-action subset, not an engine emulator.

Native borrow deltas and ownership transfer are supplied explicitly. These tests
do not emulate event scheduling, spatial queries, damage, saves or multiplayer.
"""
import re
import struct
import sys
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_battery_config import NumericActions
from modlib import AI_COUNTS, ROOT, expand, fields, globals_for

STRUCTURES = ROOT / 'Factions/0_Builds/0b_resource_structures'
EXTRACTOR = STRUCTURES / 'uranium extractor/uranium_extractor.ini'
PLANT = STRUCTURES / 'nuclear power plant'
TEMPLATE = PLANT / 'nuclear_power_plant.template'
PARAMETERS = ROOT / 'config/nuclear_energy.template'
OFFLINE = PLANT / 'nuclear_power_plant.ini'
ONLINE = PLANT / 'nuclear_power_plant_online.ini'


class NuclearNumbers(NumericActions):
    """Evaluate fuel actions from INI; no automatic event or time simulation."""
    def __init__(self, resources):
        super().__init__(resources)
        self.sections = fields(TEMPLATE)
        self.states = {fields(path)['core']['name']: fields(path)['core']
                       for path in (OFFLINE, ONLINE)}
        self.state = fields(OFFLINE)['core']['name']
        self.memory = SimpleNamespace(fuelSecond=0, fuelAvailable=False)
        self.unit.completed = True
        self.unit.hp = 6000
        self.unit.tags = lambda includes: includes in self.states[self.state]['tags'].split(',')
        self.conversions = 0
        self.action('nuclearInitialize')

    def value(self, expression):
        expression = re.sub(r'\bfalse\b', 'False', expression)
        expression = re.sub(r'\btrue\b', 'True', expression)
        return super().value(expression)

    def borrow(self, state=None):
        return dict((key, self.value(value)) for key, value in
                    self.assignments(self.states[state or self.state]['borrowResourcesWhileBuilt']))['power']

    def action(self, name, automatic=False, depth=0):
        if depth > 10:
            raise AssertionError('Native direct-action recursion limit exceeded')
        section = self.sections['hiddenAction_' + name]
        # Spatial spotting is deliberately outside this numeric subset.
        if name in ('nuclearClearSpotted', 'nuclearMarkSpotted'):
            return True
        if automatic and not self.value(section['autoTrigger']):
            return False
        if 'requireConditional' in section and not self.value(section['requireConditional']):
            return False
        for key in ('setUnitMemory', 'addResources'):
            for variable, expression in self.assignments(section.get(key, '')):
                value = self.value(expression)
                if key == 'setUnitMemory':
                    setattr(self.memory, variable, value)
                else:
                    self.resources[variable] = self.resources.get(variable, 0) + value
        for child in section.get('alsoTriggerAction', '').split(','):
            if child.strip():
                self.action(child.strip(), depth=depth + 1)
        if 'convertTo' in section:
            target = section['convertTo']
            # Native conversion releases the old borrow then applies the new one.
            self.resources['power'] = self.resources.get('power', 0) + self.borrow() - self.borrow(target)
            self.state = target
            self.conversions += 1
        return True

    def tick(self, second):
        self.clock = second
        return self.action('nuclearFuelTick', automatic=True)

    def transfer(self, new_resources):
        # Explicit native ownership accounting prerequisite, before teamChanged.
        self.resources['power'] = self.resources.get('power', 0) + self.borrow()
        new_resources['power'] = new_resources.get('power', 0) - self.borrow()
        self.resources = new_resources
        self.unit.teamId += 1
        return self.action('nuclearCaptured')


class NuclearEnergy(unittest.TestCase):
    def setUp(self):
        self.variables = globals_for(ROOT)
        self.extractor = fields(EXTRACTOR)
        self.plant = fields(TEMPLATE)
        self.offline = fields(OFFLINE)
        self.online = fields(ONLINE)
        self.numeric = NuclearNumbers({'power': 0, 'uranium': 0})

    def number(self, expression):
        return self.numeric.value(expression)

    def test_building_contracts(self):
        for config, price, hp, seconds, size in (
                (self.extractor, 3000, 800, '30s', (1, 1)),
                (self.plant, 30000, 6000, '120s', (5, 5))):
            with self.subTest(size=size):
                core = config['core']
                self.assertEqual(self.number(core['price'].split(',', 1)[0]), price)
                self.assertEqual(self.number(core['maxHp']), hp)
                self.assertEqual(expand(core['buildSpeed'], self.variables), seconds)
                self.assertEqual(core['isBuilding'], 'true')
                self.assertEqual(config['attack']['canAttack'], 'false')
                self.assertEqual(config['movement']['movementType'], 'NONE')
                for key in ('footprint', 'constructionFootprint'):
                    left, top, right, bottom = map(int, core[key].split(','))
                    self.assertEqual((right - left + 1, bottom - top + 1), size)
        self.assertEqual(self.extractor['core']['placeOnlyOnResPool'], 'true')
        self.assertNotIn('placeOnlyOnResPool', self.plant['core'])

    def test_native_uranium_generation_and_fuel_depot_power_price(self):
        core = self.extractor['core']
        self.assertNotIn('fueldepot', core['copyFrom'].lower())
        amounts = dict((key, self.number(value)) for key, value in
                       self.numeric.assignments(core['generation_resources']))
        self.assertEqual(amounts, {'uranium': 25})
        self.assertEqual(self.number(core['generation_delay']), 60)
        self.assertEqual(amounts['uranium'] * 60 / self.number(core['generation_delay']), 25)
        self.assertEqual(self.numeric.macro(core['price']), '3000,power=100')
        fuel_depot = fields(ROOT / 'generic/fueldepot.template')
        self.assertIn(',power=', fuel_depot['core']['price'])
        self.assertNotIn('borrowResourcesWhileBuilt', core)
        self.assertNotIn('borrowResourcesWhileAlive', core)
        self.assertFalse(any(key.startswith('builtFrom_1_isLocked') for key in core))
        returned = self.extractor['hiddenAction_returnPower']
        self.assertEqual(returned['autoTriggerOnEvent'], 'destroyed')
        self.assertEqual(self.numeric.macro(returned['addResources']), 'power=100')
        self.assertNotIn('Reserves', core['displayDescription'])
        self.assertNotIn('резервирует', core['displayDescription_ru'])
        self.assertEqual(self.numeric.borrow(self.offline['core']['name']), 0)
        self.assertEqual(self.numeric.borrow(self.online['core']['name']), -12000)
        for config in (self.offline, self.online, self.plant):
            self.assertNotIn('generation_resources', config['core'])

    def test_global_player_resource_and_all_constants_used(self):
        resource = fields(ROOT / 'all-units.template')['global_resource_uranium']
        self.assertEqual(resource, {
            'displayName': 'Uranium', 'displayName_ru': 'Уран',
            'displayNameShort': 'Uranium', 'displayNameShort_ru': 'Уран',
            'priority': '5', 'displayColor': '#789459',
            'iconImage': 'ROOT:common/uraniumico.png',
            'displayNameHideWhenIconShownInText': 'true',
            'displayWhenZero': 'true', 'displayPos': '3',
        })
        configs = '\n'.join(path.read_text(encoding='utf-8')
                            for path in (EXTRACTOR, TEMPLATE, OFFLINE, ONLINE))
        macros = ' '.join(re.findall(r'\$\{([^}]+)\}', configs))
        definitions = fields(PARAMETERS)['core']
        self.assertGreaterEqual(len(definitions), 12)
        for name in definitions:
            self.assertTrue(name.startswith('@global '))
            self.assertRegex(macros, r'\b' + re.escape(name[8:]) + r'\b')

    def test_manual_builders_no_ai_or_quantity_caps(self):
        wind = fields(STRUCTURES / 'wind generator/wind_generator.ini')['core']
        builders = wind['builtFrom_1_name']
        self.assertEqual(len(builders.split(',')), 34)
        for config in (self.extractor, self.offline):
            self.assertEqual(config['core']['builtFrom_1_name'], builders)
        self.assertNotIn('builtFrom_1_name', self.online['core'])
        self.assertNotIn('builtFrom_1_name', self.plant['core'])
        for config in (self.extractor, self.plant):
            self.assertEqual(config['ai']['disableUse'], 'true')
            self.assertFalse(AI_COUNTS.intersection(config['ai']))
            self.assertNotIn('unit_limits.template', config['core']['copyFrom'])
        self.assertNotIn('builtFrom_1_isLocked', self.offline['core'])
        self.assertNotIn('builtFrom_1_isLocked', self.plant['core'])

    def test_fuel_prepaid_once_per_game_second_and_only_state_changes_convert(self):
        resources = {'power': 0, 'uranium': 150}
        reactor = NuclearNumbers(resources)
        self.assertEqual(resources['power'], 0)
        for second in range(3):
            self.assertTrue(reactor.tick(second))
            self.assertEqual(resources['uranium'], 150 - 50 * (second + 1))
            self.assertEqual(resources['power'], 12000)
            self.assertEqual(reactor.conversions, 1)
            for offset in (0, 0.1, 0.9):
                self.assertFalse(reactor.tick(second + offset))
            self.assertEqual(resources['uranium'], 150 - 50 * (second + 1))
        self.assertTrue(reactor.tick(3))
        self.assertEqual(resources, {'power': 0, 'uranium': 0})
        self.assertEqual(reactor.conversions, 2)
        reactor.tick(4)
        self.assertEqual(reactor.conversions, 2)
        resources['uranium'] = 50
        reactor.tick(5)
        self.assertEqual(resources['uranium'], 0)
        self.assertEqual(resources['power'], 12000)
        self.assertEqual(reactor.conversions, 3)

    def test_insufficient_fuel_never_runs_negative_and_incomplete_never_starts(self):
        for fuel in (0, 1, 49, 49.999):
            with self.subTest(fuel=fuel):
                resource = {'power': 0, 'uranium': fuel}
                reactor = NuclearNumbers(resource)
                for second in range(5):
                    reactor.tick(second)
                    self.assertEqual(resource, {'power': 0, 'uranium': fuel})
                self.assertEqual(reactor.conversions, 0)
        reactor = NuclearNumbers({'power': 0, 'uranium': 100})
        reactor.unit.completed = False
        self.assertFalse(reactor.tick(10))
        self.assertEqual(reactor.resources['uranium'], 100)
        reactor.unit.completed = True
        self.assertTrue(reactor.tick(10))
        self.assertEqual(reactor.resources['uranium'], 50)

    def test_multiple_plants_pay_sequentially_from_one_players_stock(self):
        resources = {'power': 0, 'uranium': 125}
        reactors = [NuclearNumbers(resources) for _ in range(3)]
        for reactor in reactors:
            reactor.tick(0)
        self.assertEqual(resources, {'power': 24000, 'uranium': 25})
        self.assertEqual([r.conversions for r in reactors], [1, 1, 0])
        for reactor in reactors:
            reactor.tick(1)
        self.assertEqual(resources, {'power': 0, 'uranium': 25})
        resources['uranium'] += 150
        for reactor in reactors:
            reactor.tick(2)
        self.assertEqual(resources, {'power': 36000, 'uranium': 25})

    def test_capture_discards_paid_interval_without_transferring_fuel(self):
        old = {'power': 100, 'uranium': 100}
        new = {'power': 200, 'uranium': 50}
        reactor = NuclearNumbers(old)
        reactor.tick(0)
        reactor.clock = 0.5
        reactor.transfer(new)
        self.assertEqual(old, {'power': 100, 'uranium': 50})
        self.assertEqual(new, {'power': 200, 'uranium': 50})
        self.assertEqual(reactor.state, self.offline['core']['name'])
        self.assertFalse(reactor.tick(0.9))
        reactor.tick(1)
        self.assertEqual(new, {'power': 12200, 'uranium': 0})
        reactor.unit.hp = 0
        self.assertFalse(reactor.action('nuclearCaptured'))
        self.assertEqual(new, {'power': 12200, 'uranium': 0})

    def test_player_stocks_are_independent(self):
        first = NuclearNumbers({'power': 0, 'uranium': 50})
        allied = NuclearNumbers({'power': 0, 'uranium': 0})
        for second in (0, 1):
            first.tick(second)
            allied.tick(second)
            self.assertEqual(allied.resources, {'power': 0, 'uranium': 0})
        self.assertEqual(first.resources, {'power': 0, 'uranium': 0})

    def test_actual_battery_actions_respond_to_main_supply_removal(self):
        resources = {'power': 0, 'uranium': 50, 'batteryCount': 1, 'batteryCharge': 3000}
        reactor = NuclearNumbers(resources)
        grid = NumericActions(resources, controller=True)
        reactor.tick(0)
        grid.action('batteryGridTick')
        self.assertEqual(resources['batteryMode'], 2)
        self.assertEqual(resources['batteryOutput'], 0)
        self.assertEqual(resources['power'], 12000)
        reactor.tick(1)
        grid.action('batteryGridTick')
        self.assertEqual(resources['batteryMode'], 3)
        self.assertEqual(resources['batteryOutput'], 1000)
        self.assertEqual(resources['power'], 1000)
        resources['uranium'] = 50
        reactor.tick(2)
        grid.action('batteryGridTick')
        self.assertEqual(resources['batteryMode'], 2)
        self.assertEqual(resources['batteryOutput'], 0)
        self.assertEqual(resources['power'], 12000)
        for key, value in {'BATTERY_CAPACITY': '1000', 'BATTERY_MAX_SYSTEM_OUTPUT': '1000',
                           'BATTERY_CHARGE_TIME': '300', 'BATTERY_DISCHARGE_TIME': '30'}.items():
            self.assertEqual(self.variables[key], value)

    def test_completed_death_only_uses_neutral_source_then_local_instant_nuke(self):
        meltdown = self.plant['hiddenAction_nuclearMeltdown']
        self.assertEqual(meltdown['autoTriggerOnEvent'], 'destroyed')
        self.assertEqual(meltdown['requireConditional'], 'if self.completed')
        self.assertEqual(meltdown['switchToNeutralTeam'], 'true')
        self.assertEqual(meltdown['alsoTriggerAction'], 'nuclearMeltdownFire')
        self.assertNotIn('fireTurretXAtGround', meltdown)
        fire = self.plant['hiddenAction_nuclearMeltdownFire']
        self.assertEqual(fire['fireTurretXAtGround'], 'meltdown')
        self.assertEqual(fire['fireTurretXAtGround_withOffset'], '0,0')
        turret = self.plant['turret_meltdown']
        self.assertEqual((turret['x'], turret['y']), ('0', '0'))
        self.assertEqual(turret['canShoot'], 'false')
        explosion = self.plant['projectile_' + turret['projectile']]
        self.assertEqual(self.number(explosion['areaDamage']), 4000)
        self.assertEqual(self.number(explosion['areaRadius']), 200)
        self.assertEqual(explosion['shouldRevealFog'], 'false')
        self.assertEqual(self.number(explosion['areaExpandTime']), 0)
        for key in ('instant', 'targetGround', 'friendlyFire', 'nukeWeapon',
                    'areaHitAirAndLandAtSameTime', 'largeHitEffect'):
            self.assertEqual(explosion[key], 'true')
        self.assertNotIn('nuclearOnline', meltdown['requireConditional'])
        for section in self.plant.values():
            self.assertFalse({'spawnUnits', 'onCreateSpawnUnitOf'}.intersection(section))
        self.assertNotIn('nukesEnabled', TEMPLATE.read_text(encoding='utf-8'))
        self.assertEqual(self.plant['hiddenAction_nuclearCaptured']['requireConditional'], 'if self.hp > 0')

    def test_balance_production_chain_from_actual_numeric_configuration(self):
        extraction = self.number(self.extractor['core']['generation_resources'].split('=', 1)[1])
        tick_seconds = self.number(self.extractor['core']['generation_delay']) / 60
        consumption = -self.number(self.plant['hiddenAction_nuclearPayFuel']['addResources'].split('=', 1)[1])
        reserve = self.number(self.extractor['core']['price'].split('power=', 1)[1])
        output = -self.numeric.borrow(self.online['core']['name'])
        for extractors, plants, net in ((2, 1, 11800), (4, 2, 23600), (10, 5, 59000),
                                       (20, 10, 118000), (100, 50, 590000)):
            with self.subTest(plants=plants):
                self.assertEqual(extractors * extraction / tick_seconds, plants * consumption)
                self.assertEqual(plants * output - extractors * reserve, net)
        cost = self.number(self.plant['core']['price']) + 2 * self.number(self.extractor['core']['price'].split(',', 1)[0])
        self.assertEqual(cost, 36000)
        self.assertGreater(11800 / cost, 350 / 1800)

    def test_new_user_text_has_ru_and_preserves_dynamic_placeholders(self):
        pairs = {'displayText', 'displayDescription', 'text', 'description',
                 'displayName', 'displayNameShort', 'builtFrom_1_isLockedMessage'}
        configs = (self.extractor, self.plant,
                   {'uranium': fields(ROOT / 'all-units.template')['global_resource_uranium']})
        for config in configs:
            for section, values in config.items():
                for key in pairs.intersection(values):
                    with self.subTest(section=section, key=key):
                        self.assertTrue(values[key])
                        translated = values[key + '_ru']
                        self.assertRegex(translated, '[А-Яа-яЁё]')
                        tokens = lambda text: sorted(re.findall(r'\$\{[^}]+\}|%\{[^}]+\}|\\n', text))
                        self.assertEqual(tokens(values[key]), tokens(translated))

    def test_extractor_visual_canvas_is_one_and_half_tiles_and_centered(self):
        graphics = self.extractor['graphics']
        width, height = struct.unpack('>II', (EXTRACTOR.parent / graphics['image']).read_bytes()[16:24])
        world_width = float(graphics['scaleImagesTo']) * float(graphics['imageScale'])
        self.assertEqual(world_width, 1.5 * 20)
        self.assertEqual(world_width * height / width, 1.5 * 20)
        self.assertEqual((graphics['image_offsetX'], graphics['image_offsetY']), ('0', '0'))
        self.assertEqual(graphics['imageSmoothing'], 'false')
        # Rendering size must not change placement or occupancy of the resource pool.
        core = self.extractor['core']
        self.assertEqual(core['footprint'], '0,0,0,0')
        self.assertEqual(core['constructionFootprint'], '0,0,0,0')
        self.assertEqual((core['buildingToFootprintOffsetX'], core['buildingToFootprintOffsetY']), ('10', '10'))

    def test_png_assets_crc_dimensions_rgba_and_wrecks_differ(self):
        art = [(EXTRACTOR.parent / name, {(944, 944)}) for name in
               ('uranium_extractor.png', 'uranium_extractor_wreck.png')]
        art += [(PLANT / name, {(128, 144)}) for name in
                ('nuclear_power_plant.png', 'nuclear_power_plant_wreck.png')]
        art.append((ROOT / 'common/uraniumico.png', {(20, 20), (24, 24)}))
        payloads = []
        for path, sizes in art:
            with self.subTest(asset=path.name):
                data = path.read_bytes()
                self.assertEqual(data[:8], b'\x89PNG\r\n\x1a\n')
                position, compressed, dimensions, ended = 8, b'', None, False
                while position < len(data):
                    length = struct.unpack('>I', data[position:position + 4])[0]
                    tag = data[position + 4:position + 8]
                    body = data[position + 8:position + 8 + length]
                    crc = struct.unpack('>I', data[position + 8 + length:position + 12 + length])[0]
                    self.assertEqual(zlib.crc32(tag + body) & 0xffffffff, crc)
                    if tag == b'IHDR':
                        width, height, depth, color, compression, filtering, interlace = struct.unpack('>IIBBBBB', body)
                        dimensions = (width, height)
                        self.assertIn(dimensions, sizes)
                        self.assertEqual((depth, color, compression, filtering, interlace), (8, 6, 0, 0, 0))
                    elif tag == b'IDAT':
                        compressed += body
                    elif tag == b'IEND':
                        ended = True
                    position += length + 12
                self.assertTrue(ended)
                self.assertEqual(position, len(data))
                width, height = dimensions
                self.assertEqual(len(zlib.decompress(compressed)), height * (width * 4 + 1))
                payloads.append(data)
        self.assertNotEqual(payloads[0], payloads[1])
        self.assertNotEqual(payloads[2], payloads[3])


if __name__ == '__main__':
    unittest.main()
