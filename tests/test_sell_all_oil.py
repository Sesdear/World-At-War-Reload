"""Static and numeric contracts for the HQ Sell All Oil action."""
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'tools'),
                str(Path(__file__).resolve().parent)]
from modlib import ROOT, fields
from test_battery_config import NumericActions

HQ_TEMPLATE = ROOT / 'generic/hq.template'
HQ_FILES = sorted((ROOT / 'Factions/0_Builds/0c_hq').glob('*/*.ini'))


class SellAllOil(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = fields(HQ_TEMPLATE)
        cls.action = cls.data['action_sellAllOil']

    def test_all_hq_configs_inherit_the_action_and_keep_existing_sell_buttons(self):
        self.assertEqual(len(HQ_FILES), 25)
        for path in HQ_FILES:
            with self.subTest(path=path):
                self.assertIn('ROOT:generic/hq.template', fields(path)['core']['copyFrom'])
        for name in ('action_sell400oil', 'action_sell800oil', 'action_sell1600oil'):
            self.assertIn(name, self.data)
            self.assertNotEqual(self.data[name].get('@copyFrom_skipThisSection'), 'true')

    def test_labels_and_localization_exact(self):
        self.assertEqual(self.action['text'], 'Sell All Oil')
        self.assertEqual(self.action['description'], 'Sell your entire oil reserve at the current exchange rate.')
        self.assertEqual(self.action['text_ru'], 'Продать всю нефть')
        self.assertEqual(self.action['description_ru'], 'Продать весь запас нефти по текущему обменному курсу.')

    def test_unavailable_without_oil_and_no_automatic_trigger(self):
        self.assertEqual(self.action['isLocked'], "if self.resource(type='oil') <= 0")
        self.assertEqual(self.action['requireConditional'], "if self.resource(type='oil') > 0")
        self.assertEqual(self.action['buildSpeed'], '0s')
        self.assertEqual(self.action['allowMultipleInQueue'], 'false')
        self.assertNotIn('autoTrigger', self.action)
        self.assertNotIn('autoTriggerOnEvent', self.action)

    def test_sell_all_semantics_rate_and_no_double_or_negative_execution(self):
        for oil, expected_credits in ((0, 0), (1, 0.7), (123, 86.1), (500, 350), (1601, 1120.7)):
            with self.subTest(oil=oil):
                resources = {'oil': oil, 'credits': 1000}
                node = NumericActions(resources)
                node.sections = {'hiddenAction_sellAllOil': {
                    'requireConditional': self.action['requireConditional'],
                    'addResourcesWithLogic': self.action['addResourcesWithLogic'],
                }}
                expected = {'oil': 0, 'credits': 1000 + expected_credits}
                self.assertEqual(node.action('sellAllOil'), oil > 0)
                self.assertAlmostEqual(resources['oil'], expected['oil'])
                self.assertAlmostEqual(resources['credits'], expected['credits'])
                # A repeated click must not sell again or create negative oil.
                self.assertFalse(node.action('sellAllOil'))
                self.assertAlmostEqual(resources['oil'], expected['oil'])
                self.assertAlmostEqual(resources['credits'], expected['credits'])


if __name__ == '__main__':
    unittest.main()
