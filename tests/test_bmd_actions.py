"""User-facing BMD actions stay complete through mobile/deployed inheritance.

These are source contracts; they do not emulate projectile combat or prove game
frequencies. Arithmetic below checks static descriptions, never interception.
"""
import ast
import json
import re
import sys
import unittest
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from modlib import ROOT, fields, globals_for
from check_localization import supported, tokens

FOLDER = ROOT / 'Factions/0_Units Land/missile_defense'
ACTIONS = ROOT / 'generic/missile_defense_actions.template'


@lru_cache(None)
def inherited(path):
    """Explicit parent resolution: the engine gives the last parent priority."""
    own = fields(path)
    merged = {}
    for reference in own.get('core', {}).get('copyFrom', '').split(','):
        reference = reference.strip()
        if not reference:
            continue
        parent = ROOT / reference[5:] if reference.startswith('ROOT:') else path.parent / reference
        for section, values in inherited(parent.resolve()).items():
            merged.setdefault(section, {}).update(values)
    for section, values in own.items():
        merged.setdefault(section, {}).update(values)
    return merged


def static_text(value, variables, data):
    """Evaluate only the confirmed + - * / numeric subset used by this UI."""
    def replace(match):
        expression = match[1]
        if re.fullmatch(r'core\.[A-Za-z_0-9]+', expression):
            literal = data['core'][expression[5:]]
            if '${' in literal:
                raise AssertionError('The engine does not support macro chaining')
            return literal
        tree = ast.parse(expression, mode='eval')
        allowed = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Name, ast.Load,
                   ast.Constant, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub, ast.UAdd)
        for node in ast.walk(tree):
            if not isinstance(node, allowed):
                raise AssertionError(f'Unsupported UI arithmetic: {expression}')
            if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float)):
                raise AssertionError('Non-numeric UI arithmetic')
        numeric = {key: float(item) for key, item in variables.items()
                   if re.fullmatch(r'-?\d+(?:\.\d+)?', item)}
        return format(eval(compile(tree, '<description>', 'eval'), {'__builtins__': {}}, numeric), 'g')
    return re.sub(r'\$\{([^}]+)\}', replace, value)


class BmdActions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.units = {path: inherited(path.resolve()) for path in sorted(FOLDER.glob('*/*.ini'))}

    def assert_localized(self, path, section, values, key):
        self.assertTrue(values.get(key, '').strip(), (path, section, key))
        self.assertTrue(values.get(key + '_ru', '').strip(), (path, section, key + '_ru'))
        self.assertEqual(tokens(values[key]), tokens(values[key + '_ru']), (path, section, key))

    def test_every_visible_action_has_english_and_russian_help_after_inheritance(self):
        paths = [*self.units, ROOT / 'generic/missile_defense_radar.template',
                 ROOT / 'generic/missile_defense_naval.template']
        for path in paths:
            for section, values in inherited(path.resolve()).items():
                if not section.startswith('action_') or values.get('@copyFrom_skipThisSection') == 'true':
                    continue
                if values.get('isVisible') == 'false':
                    continue
                with self.subTest(path=path, section=section):
                    self.assert_localized(path, section, values, 'text')
                    self.assert_localized(path, section, values, 'description')
                    for key, value in values.items():
                        if supported(section, key):
                            self.assert_localized(path, section, values, key)

    def test_every_ground_state_inherits_one_native_dispose_without_a_refund(self):
        expected = fields(ACTIONS)['action_modDispose']
        self.assertEqual(expected['deleteSelf'], 'true')
        self.assertEqual(expected['ai_isDisabled'], 'true')
        self.assertNotIn('buildSpeed', expected)  # Existing batterySell uses the same native default.
        for forbidden in ('price', 'addResources', 'setResourcesWithLogic', 'spawnUnits',
                          'produceUnits', 'convertTo', 'autoTrigger', 'autoTriggerOnEvent'):
            self.assertNotIn(forbidden, expected)
        for path, data in self.units.items():
            with self.subTest(path=path):
                self.assertEqual(data['action_modDispose'], expected)
                self.assertEqual(sum(name == 'action_modDispose' for name in data), 1)

    def test_bmd_production_descriptions_are_static_tier_values_from_the_shared_source(self):
        common = fields(ACTIONS)['core']
        constants = globals_for(ROOT)
        for path, data in self.units.items():
            with self.subTest(path=path):
                self.assert_localized(path, 'core', data['core'], 'displayDescription')
                self.assertNotIn('displayDescription', fields(path)['core'])
                self.assertEqual(data['core']['displayDescription'], common['displayDescription'])
                variables = dict(constants)
                variables.update({key[8:]: value for values in data.values()
                                  for key, value in values.items() if key.startswith('@global ')})
                tier = variables['BMD_TIER']
                for key in ('displayDescription', 'displayDescription_ru'):
                    description = data['core'][key]
                    self.assertNotIn('%{', description)  # C0385az is not a dynamic action string.
                    result = static_text(description, variables, data)
                    self.assertNotIn('${', result)
                    for suffix in ('PRICE', 'HP', 'AMMO', 'RELOAD'):
                        self.assertRegex(result, r'(?<![\d.])' + re.escape(variables[f'BMD_TIER{tier}_{suffix}']) + r'(?![\d.])')
                    for suffix in ('STANDALONE_CHANCE', 'RADAR_CHANCE'):
                        chance = format(float(variables[f'BMD_TIER{tier}_{suffix}']) * 100, 'g')
                        self.assertIn(chance + '%', result)

    def test_status_help_explains_live_ammunition_and_radar_target_coverage(self):
        data = fields(ACTIONS)
        for suffix in ('Autonomous', 'Assisted', 'Empty', 'Reloading', 'Ready'):
            self.assert_localized(ACTIONS, 'action_bmd' + suffix, data['action_bmd' + suffix], 'description')
        self.assertIn("%{self.resource(type='bmdAmmo')}", data['action_bmdReloading']['description'])
        self.assertIn('target', data['action_bmdAssisted']['description'])
        self.assertIn('failure', data['action_bmdAutonomous']['description'])
        self.assertIn('${BMD_SHOT_INTERVAL}', data['action_bmdReloading']['description'])
        self.assertIn('${BMD_MAX_INTERCEPT_CHANCE * 100}', data['action_bmdReady']['description'])
        self.assertFalse(any(key in values for values in data.values()
                             for key in ('autoTrigger', 'autoTriggerOnEvent', 'spawnUnits', 'projectile')))

    def test_existing_naval_hulls_do_not_gain_the_ground_dispose_button(self):
        naval = fields(ROOT / 'generic/missile_defense_naval.template')
        self.assertEqual(naval['action_modDispose']['@copyFrom_skipThisSection'], 'true')
        fixture = json.loads((ROOT / 'tests/fixtures/bmd-existing-changes.json').read_text())
        ships = [ROOT / row['file'] for row in fixture['file_texts'] if '/0_Units Navy/' in row['file']]
        self.assertEqual(len(ships), 4)
        for ship in ships:
            data = inherited(ship.resolve())
            with self.subTest(ship=ship):
                self.assertEqual(data['action_modDispose']['@copyFrom_skipThisSection'], 'true')
                self.assert_localized(ship, 'action_bmdNavalRetrofit', data['action_bmdNavalRetrofit'], 'description')

    def test_radar_help_explains_net_power_and_automatic_recovery(self):
        path = ROOT / 'generic/missile_defense_radar.template'
        data = inherited(path.resolve())
        for suffix in ('Disable', 'Enable', 'Info', 'Operational', 'PowerFailure', 'Disabled'):
            self.assert_localized(path, 'action_bmdRadar' + suffix,
                                  data['action_bmdRadar' + suffix], 'description')
        failure = data['action_bmdRadarPowerFailure']['description']
        self.assertIn("%{self.resource(type='power')}", failure)
        self.assertIn('already included', failure)
        self.assertIn('automatically', failure)
        self.assertIn('do not stack', data['action_bmdRadarOperational']['description'])

    def test_factory_and_old_upgrade_actions_describe_the_actual_cost_and_outcome(self):
        for path in sorted((ROOT / 'Factions/0_Builds/2c_modern_factory').glob('*.ini')):
            data = inherited(path.resolve())
            with self.subTest(path=path):
                self.assert_localized(path, 'core', data['core'], 'displayDescription')
                self.assertIn('${MODERN_FACTORY_PRICE}', data['core']['displayDescription'])
                self.assertIn('1960', data['core']['displayDescription'])
        cases = [
            ('Factions/0_Builds/2b_factory/factory_EUAF/Factory_mobile.ini',
             'action_modernFactory', '${MODERN_FACTORY_PRICE}'),
            ('Factions/0_Units Land/5c_spaa/Patriot_US/patriot.ini',
             'action_bmdPAC3Upgrade', '${BMD_PATRIOT_UPGRADE_PRICE}'),
        ]
        for relative, section, price in cases:
            path = ROOT / relative
            values = fields(path)[section]
            self.assert_localized(path, section, values, 'description')
            self.assertIn(price, values['description'])
        retrofit = fields(ROOT / 'generic/missile_defense_naval.template')['action_bmdNavalRetrofit']
        for suffix in ('PRICE', 'AMMO', 'RELOAD'):
            self.assertIn('${BMD_TIER3_' + suffix + '}', retrofit['description'])


if __name__ == '__main__':
    unittest.main()
