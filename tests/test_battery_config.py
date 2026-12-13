"""Execute the numeric INI action subset, not the game loader or event scheduler."""
import ast
import re
import struct
import sys
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from modlib import ROOT, fields, globals_for

FOLDER = ROOT / 'Factions/0_Builds/0b_resource_structures/battery storage'


class LazySelect(ast.NodeTransformer):
    def visit_Call(self, node):
        node = self.generic_visit(node)
        if isinstance(node.func, ast.Name) and node.func.id == 'select':
            return ast.copy_location(ast.IfExp(*node.args), node)
        return node


class NumericActions:
    """Only source-controlled numeric formulas; no spawn/message/time simulation."""
    compiled = {}
    parsed_assignments = {}
    def __init__(self, resources, controller=False):
        self.resources = resources
        self.clock = 0
        self.memory = SimpleNamespace(charge=0, epoch=0, registered=True,
                                      lastSecond=0, nextMode=0, nextOutput=0, delta=0,
                                      controller=SimpleNamespace(teamId=0))
        self.unit = SimpleNamespace(resource=lambda type: self.resources.get(type, 0),
                                    timeAlive=lambda: self.clock, teamId=0, completed=True,
                                    tags=lambda includes: includes in ('batteryStorage', 'building'))
        self.sections = fields(ROOT / 'config/battery.template')
        self.sections.update(fields(FOLDER / ('battery_controller.ini' if controller
                                              else 'battery_storage.ini')))
        self.variables = globals_for(ROOT)
        self.event_amount = 0

    def macro(self, text):
        def replace(match):
            expression = match[1]
            for name in sorted(self.variables, key=len, reverse=True):
                expression = re.sub(r'\b' + name + r'\b', self.variables[name], expression)
            # Macro expressions are static numeric arithmetic, not logic booleans.
            tree = ast.parse(expression, mode='eval')
            allowed = (ast.Expression, ast.Constant, ast.BinOp, ast.UnaryOp,
                       ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub, ast.UAdd)
            if any(not isinstance(node, allowed) for node in ast.walk(tree)):
                raise ValueError(expression)
            value = eval(compile(tree, '<macro>', 'eval'), {'__builtins__': {}})
            return str(value)
        return re.sub(r'\$\{([^}]+)\}', replace, text)

    def value(self, expression):
        if expression not in self.compiled:
            tree = ast.parse(self.macro(expression.removeprefix('if ')), mode='eval')
            tree = ast.fix_missing_locations(LazySelect().visit(tree))
            self.compiled[expression] = compile(tree, '<INI numeric expression>', 'eval')
        return eval(self.compiled[expression], {'__builtins__': {}},
                    {'self': self.unit, 'memory': self.memory, 'int': int, 'min': min,
                     'max': max, 'eventData': lambda **kw: self.event_amount,
                     'numberOfUnitsInTeam': lambda withTag, greaterThan:
                         self.resources.get('controllerCount', 0) > greaterThan})

    def assignments(self, text):
        if text not in self.parsed_assignments:
            self.parsed_assignments[text] = [(item.arg, ast.unparse(item.value)) for item in
                ast.parse('f(' + self.macro(text) + ')', mode='eval').body.keywords]
        return self.parsed_assignments[text]

    def action(self, name, automatic=False, depth=0):
        if depth > 10:
            raise AssertionError('Native direct-action recursion limit exceeded')
        section = self.sections['hiddenAction_' + name]
        if automatic and not self.value(section['autoTrigger']):
            return False
        if 'requireConditional' in section and not self.value(section['requireConditional']):
            return False
        for key in ('setUnitMemory', 'setResourcesWithLogic', 'addResourcesWithLogic'):
            if key not in section:
                continue
            for name, expression in self.assignments(section[key]):
                number = self.value(expression)
                if key == 'setUnitMemory':
                    setattr(self.memory, name, number)
                elif key == 'setResourcesWithLogic':
                    self.resources[name] = number
                else:
                    self.resources[name] = self.resources.get(name, 0) + number
        for child in section.get('alsoTriggerAction', '').split(','):
            if child.strip():
                self.action(child.strip(), depth=depth + 1)
        return True


class BatteryConfiguration(unittest.TestCase):
    def grid(self, count):
        resource = {'power': 1000, 'batteryCount': count}
        return resource, NumericActions(resource, True), [NumericActions(resource) for _ in range(count)]

    def tick(self, controller, nodes, second):
        controller.clock = second
        controller.action('batteryGridTick', automatic=True)
        for node in nodes:
            node.clock = second
            node.action('batteryTick', automatic=True)

    def test_actual_ini_charge_and_linear_discharge(self):
        for count in (1, 2, 10, 100):
            with self.subTest(count=count):
                resource, controller, nodes = self.grid(count)
                for second in range(1, 301):
                    self.tick(controller, nodes, second)
                    self.assertEqual(resource['batteryCharge'], count * second * 10)
                    self.assertEqual(resource['power'], 1000)
                    self.assertEqual(resource['batteryOutput'], 0)
                resource['power'] = 0
                controller.action('batteryGridTick')  # Set the discharge state, before node updates.
                self.assertEqual(resource['batteryOutput'], 1000)
                for second in range(1, 30 * count + 1):
                    self.tick(controller, nodes, 300 + second)
                    remaining = count * 3000 - second * 100
                    self.assertEqual(resource['batteryCharge'], remaining)
                    self.assertAlmostEqual(resource['batteryOutput'], 1000 * remaining / (count * 3000))
                    self.assertAlmostEqual(resource['power'], resource['batteryOutput'])
                self.assertEqual(resource['batteryCharge'], 0)
                self.assertAlmostEqual(resource['power'], 0)

    def test_zero_count_lazy_division_and_no_repeated_output_addition(self):
        resource, controller, _ = self.grid(0)
        resource['power'] = 0
        controller.action('batteryRefreshOutput')
        self.assertEqual(resource['batteryOutput'], 0)
        resource.update(batteryCount=1, batteryCharge=2400, batteryMode=3)
        for _ in range(100):
            controller.action('batteryRefreshOutput')
        self.assertEqual(resource['power'], 800)
        self.assertEqual(resource['batteryOutput'], 800)
        resource['power'] += 1000  # Main supply restored; own output cannot charge it.
        controller.action('batteryRefreshOutput')
        self.assertEqual(resource['power'], 1000)
        self.assertEqual(resource['batteryOutput'], 0)

    def test_once_per_epoch_capture_guard_and_cleanup_delta(self):
        resource, controller, nodes = self.grid(2)
        self.tick(controller, nodes, 1)
        self.assertFalse(nodes[0].action('batteryTick', automatic=True))
        self.assertEqual(resource['batteryCharge'], 20)
        nodes[0].unit.teamId = 1
        controller.clock = 2
        controller.action('batteryGridTick', automatic=True)
        self.assertFalse(nodes[0].action('batteryTick', automatic=True))
        resource['batteryCount'] -= 1  # Native capacity release precedes the queued event.
        controller.event_amount = nodes[0].memory.charge
        controller.action('batteryCleanup')
        self.assertEqual(resource['batteryCharge'], 10)
        self.assertEqual(nodes[0].memory.charge, 10)  # Transfer retains its local charge.

    def test_threshold_survives_native_float_cancellation(self):
        resource, controller, _ = self.grid(1)
        f32 = lambda n: struct.unpack('f', struct.pack('f', n))[0]
        output = f32(999.3333333333)
        cancelled = f32(f32(1000 + output) - output)
        self.assertLess(cancelled, 1000)
        resource.update(power=cancelled, batteryOutput=0)
        controller.action('batteryGridTick')
        self.assertEqual(resource['batteryMode'], 1)
        resource['power'] = 999
        controller.action('batteryGridTick')
        self.assertEqual(resource['batteryMode'], 0)

    def test_builders_ai_footprint_and_no_recurring_world_search(self):
        resource, controller, nodes = self.grid(1)
        node = nodes[0]
        core = fields(FOLDER / 'battery_storage.ini')['core']
        self.assertEqual(node.macro(core['price']), '2000')
        for name in ('footprint', 'constructionFootprint'):
            left, top, right, bottom = map(float, node.macro(core[name]).split(','))
            self.assertEqual((right - left + 1, bottom - top + 1), (2, 2))
        wind = fields(FOLDER.parent / 'wind generator/wind_generator.ini')['core']
        foundation = fields(FOLDER / 'battery_foundation.ini')['core']
        self.assertEqual(foundation['builtFrom_1_name'], wind['builtFrom_1_name'])
        self.assertNotIn('power', core['borrowResourcesWhileBuilt'])
        self.assertEqual(core['borrowResourcesWhileBuilt'], 'batteryCount=-1')
        self.assertNotIn('0_common_builds.template', core['copyFrom'])
        ai = fields(FOLDER / 'battery_foundation.ini')['ai']
        self.assertEqual(ai['disableUse'], 'true')
        self.assertNotIn('builtFrom_1_isLocked', foundation)
        for key in ('maxGlobal', 'maxEachBase', 'recommendedInEachBaseNum'):
            self.assertNotIn(key, ai)
        self.assertNotIn('unit_limits.template', core['copyFrom'])
        self.assertEqual(core['isUnrepairableUnit'], 'true')
        self.assertEqual(foundation['isUnrepairableUnit'], 'false')
        self.assertEqual(foundation['borrowResourcesWhileBuilt'], 'batteryCount=0')
        self.assertNotIn('builtFrom_1_name', core)
        sell = node.sections['action_batterySell']
        self.assertEqual(node.macro(sell['addResources']), 'credits=1600.0')
        self.assertEqual(sell['deleteSelf'], 'true')
        self.assertEqual(fields(FOLDER / 'battery_storage.ini')['ai']['disableUse'], 'true')
        self.assertNotIn('upgradedFrom', fields(FOLDER / 'battery_storage.ini')['ai'])
        self.assertEqual(ai['@copyFrom_skipThisSection'], 'true')
        spotting = node.sections['hiddenAction_batteryMarkSpotted']['requireConditional']
        self.assertEqual(spotting.count('numberOfUnitsInEnemyTeam'), 4)
        self.assertNotIn('withinRange', node.sections['hiddenAction_batterySpottingTick']['autoTrigger'])
        for unit in (node, controller):
            for section in unit.sections.values():
                if 'autoTrigger' in section:
                    self.assertNotRegex(str(section), 'globalSearchForFirstUnit|nearestUnit|withinRange|convertTo')
        helper = fields(FOLDER / 'battery_controller.ini')['core']
        for name in ('ignoreInUnitCapCalculation', 'canNotBeDirectlyAttacked', 'isUnselectable'):
            self.assertEqual(helper[name], 'true')

    def test_failed_controller_spawn_does_not_register_or_lose_charge(self):
        resource, _, nodes = self.grid(1)
        node = nodes[0]
        node.memory.registered = False
        node.memory.charge = 2100
        self.assertFalse(node.action('batteryRegister'))
        self.assertFalse(node.memory.registered)
        self.assertEqual(node.memory.charge, 2100)
        self.assertEqual(resource.get('batteryCharge', 0), 0)
        self.assertIn('rejoinAfter', node.sections['hiddenAction_batteryRejoin']['setUnitMemory'])

    def test_graphics_valid_rgba_and_wreck_distinct(self):
        images = []
        for filename in ('battery_storage.png', 'battery_storage_wreck.png'):
            data = (FOLDER / filename).read_bytes()
            self.assertEqual(data[:8], b'\x89PNG\r\n\x1a\n')
            pos, pixels = 8, b''
            while pos < len(data):
                length = struct.unpack('>I', data[pos:pos + 4])[0]
                tag, body = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + length]
                self.assertEqual(zlib.crc32(tag + body) & 0xffffffff,
                                 struct.unpack('>I', data[pos + 8 + length:pos + 12 + length])[0])
                if tag == b'IHDR':
                    self.assertEqual(struct.unpack('>IIBBBBB', body), (64, 64, 8, 6, 0, 0, 0))
                if tag == b'IDAT':
                    pixels += body
                pos += length + 12
            self.assertEqual(len(zlib.decompress(pixels)), 64 * (64 * 4 + 1))
            images.append(data)
        self.assertNotEqual(*images)


if __name__ == '__main__':
    unittest.main()
