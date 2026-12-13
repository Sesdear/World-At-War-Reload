import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from check_localization import ROOT, check, config_paths, supported, tokens
from modlib import modernization_manifest, modernization_original_bytes


class LocalizationChecker(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding='utf-8')
        return path

    def test_native_keys_are_section_specific(self):
        for section, key in [('core', 'displayText'), ('core', 'energyDisplayName'),
                             ('core', 'canBuild_3_isLockedAltMessage'),
                             ('core', 'builtFrom_1_isLockedMessage'), ('core', 'action_1_text'),
                             ('action_test', 'showMessageToPlayer'), ('resource_oil', 'displayName'),
                             ('placementRule_trees', 'cannotPlaceMessage')]:
            self.assertTrue(supported(section, key))
        for section, key in [('core', 'name'), ('core', 'price'), ('mod', 'title'),
                             ('turret_test', 'text'), ('core', 'displayLocaleKey'),
                             ('core', 'action_1_showMessageToPlayer'),
                             ('core', 'action_51_text'), ('core', 'builtFrom_30_isLockedMessage')]:
            self.assertFalse(supported(section, key))

    def test_inheritance_last_parent_defaults_and_section(self):
        self.write('all-units.template', '[action_default]\ntext: Default\ntext_ru: По умолчанию\n')
        self.write('first.template', '[action_base]\ntext: First\ntext_ru: Первый\n')
        self.write('second.template', '[action_base]\ntext: Second\ntext_ru: Второй\n')
        self.write('units/sub/unit.ini', '[core]\ncopyFrom: ROOT:first.template, ROOT:second.template\n'
                   '[action_copied]\n@copyFromSection: action_base\n')
        report = check(self.root)
        self.assertEqual(report['errors'], [])
        self.assertEqual(report['coverage_percent'], 100)
        # A local RU override must match the second parent's placeholders.
        self.write('second.template', '[action_base]\ntext: Second %{self.hp}\ntext_ru: Второй %{self.hp}\n')
        self.write('units/sub/unit.ini', '[core]\ncopyFrom: ROOT:first.template, ROOT:second.template\n'
                   '[action_base]\ntext_ru: Второй %{self.hp}\n')
        self.assertEqual(check(self.root)['errors'], [])

    def test_changed_english_cannot_use_unrelated_parent_translation(self):
        self.write('base.template', '[action_base]\ntext: Tank\ntext_ru: Танк\n')
        self.write('unit.ini', '[core]\ncopyFrom: base.template\n[action_base]\ntext: Truck\n')
        report = check(self.root)
        self.assertTrue(any('different English source' in e for e in report['errors']))
        self.assertIn('unit.ini', report['files_requiring_translation'])

    def test_missing_empty_duplicate_unsupported_and_utf8(self):
        self.write('unit.ini', '[action_test]\ntext: Test\ntext_ru:\ntext_ru:\nprice_ru: Цена\n')
        self.write('missing.template', '[action_other]\ntext: Missing\n')
        (self.root / 'bad.ini').write_bytes(b'[action_bad]\ntext: \xff\n')
        messages = '\n'.join(check(self.root)['errors'])
        for expected in ('missing Russian', 'empty Russian', 'duplicate key', 'unsupported localization', 'UTF-8'):
            self.assertIn(expected, messages)

    def test_dynamic_tokens_and_control_sequences(self):
        self.assertEqual(tokens('HP %{self.hp} / ${MAX}\\n{0} %1$s'),
                         tokens('ОЗ %{self.hp} / ${MAX}\\n{0} %1$s'))
        self.write('unit.ini', '[action_test]\ntext: HP %{self.hp}\\n${MAX}\n'
                   'text_ru: ОЗ %{self.maxHp}\\n${MAX}\n')
        self.assertTrue(any('placeholders' in e for e in check(self.root)['errors']))
        self.assertEqual(tokens('30% it is lost'), tokens('Теряется 30%'))

    def test_skip_section_is_evaluated_on_final_destination(self):
        self.write('grand.template', '[action_test]\ntext: Grand\ntext_ru: Предок\n')
        self.write('parent.template', '[core]\ncopyFrom: grand.template\n'
                   '[action_test]\n@copyFrom_skipThisSection: true\n')
        self.write('unit.ini', '[core]\ncopyFrom: parent.template\n'
                   '[action_test]\n@copyFrom_skipThisSection: false\n')
        self.assertEqual(check(self.root)['errors'], [])
        self.write('unit.ini', '[core]\ncopyFrom: parent.template\n'
                   '[action_test]\n@copyFrom_skipThisSection: 1\ntext: Local\ntext_ru: Свой\n')
        self.assertEqual(check(self.root)['errors'], [])

    def test_section_ignore_does_not_shadow_valid_earlier_parent(self):
        self.write('unit.ini', '[hiddenAction_A]\ntext: Alpha\ntext_ru: Альфа\n'
                   '[hiddenAction_B]\ntext: IGNORE\ntext_ru: IGNORE\ndescription: Bravo\ndescription_ru: Браво\n'
                   '[action_test]\n@copyFromSection: hiddenAction_A,hiddenAction_B\n'
                   'text_ru: Альфа\n')
        self.assertEqual(check(self.root)['errors'], [])

    def test_depth_limit_cannot_be_bypassed_by_cache(self):
        for i in range(12):
            self.write(f'{i:02}.template', '[core]\n' + (f'copyFrom: {i-1:02}.template\n' if i else ''))
        self.assertTrue(any('copyFrom cycle/depth' in e for e in check(self.root)['errors']))
        self.temp.cleanup()
        self.root.mkdir()
        content = ''.join(f'[template_{i}]\n@copyFromSection: template_{i+1}\n' for i in range(11))
        self.write('unit.ini', '[template_11]\nx: y\n' + content)
        self.assertTrue(any('@copyFromSection cycle/depth' in e for e in check(self.root)['errors']))

    def test_native_root_slash_and_optional_energy_name(self):
        self.write('base.template', '[core]\nenergyDisplayName: Energy\nenergyDisplayName_ru: Энергия\n')
        self.write('unit.ini', '[core]\ncopyFrom: ROOT:/base.template\n')
        self.assertEqual(check(self.root)['errors'], [])

    def test_builtin_translation_references_and_blank_sources(self):
        self.write('unit.ini', '[core]\nname: silo\ndisplayLocaleKey: NukeLaucher\n'
                   '[action_launch]\ntext: i:gui.actions.launchNuke\ndescription:\n')
        report = check(self.root)
        self.assertEqual(report['errors'], [])
        self.assertEqual(report['total_strings'], 0)
        self.assertEqual(len(report['excluded']), 3)

    def test_cycles_and_missing_inheritance_fail(self):
        self.write('a.template', '[core]\ncopyFrom: b.template\n')
        self.write('b.template', '[core]\ncopyFrom: a.template\n')
        self.write('unit.ini', '[core]\ncopyFrom: missing.template\n')
        messages = '\n'.join(check(self.root)['errors'])
        self.assertIn('cycle/depth', messages)
        self.assertIn('missing copyFrom', messages)

    def test_recursive_scan_ignores_references_and_fails_for_future_maps(self):
        self.write('references/test.ini', '[action_test]\ntext: ignored\n')
        self.write('photos/camera-settings.ini', '[action_test]\ntext: source photo metadata\n')
        self.write('nested/more/template.template', '[action_test]\ntext: Translate me\n')
        self.write('maps/test.tmx', '<map/>')
        report = check(self.root)
        self.assertEqual(report['configuration_files'], 1)
        self.assertEqual(report['files_requiring_translation'], ['nested/more/template.template'])
        self.assertTrue(any('map localization' in e for e in report['errors']))

    def test_ci_exit_status_and_read_only(self):
        path = self.write('test.template', '[action_x]\ntext: Missing\n')
        before = path.read_bytes()
        result = subprocess.run([sys.executable, str(ROOT / 'tools/check_localization.py'),
                                 '--root', str(self.root), '--json'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)['untranslated_strings'], 1)
        self.assertEqual(path.read_bytes(), before)


class LocalizationRegression(unittest.TestCase):
    def test_entire_mod_has_complete_russian_coverage(self):
        report = check(ROOT)
        self.assertEqual(report['errors'], [])
        self.assertEqual(report['untranslated_strings'], 0)
        self.assertEqual(report['coverage_percent'], 100)
        self.assertGreater(report['total_strings'], 4000)

    def test_all_original_bytes_preserved_except_explicit_fallback_fields(self):
        baseline = json.loads((ROOT / 'tests/fixtures/localization-baseline.json').read_text(encoding='utf-8'))
        fallbacks = {(r['file'], r['section'], r['key']): r['value'] for r in baseline['fallbacks']}
        sha = hashlib.sha256()
        additions = {
            'Factions/0_Builds/0b_resource_structures/wind generator/wind_generator.ini',
            'Factions/0_Builds/0b_resource_structures/battery storage/battery_storage.ini',
            'Factions/0_Builds/0b_resource_structures/battery storage/battery_controller.ini',
            'Factions/0_Builds/0b_resource_structures/battery storage/battery_foundation.ini',
            'config/battery.template',
            'config/nuclear_energy.template',
            'Factions/0_Builds/0b_resource_structures/uranium extractor/uranium_extractor.ini',
            'Factions/0_Builds/0b_resource_structures/nuclear power plant/nuclear_power_plant.ini',
            'Factions/0_Builds/0b_resource_structures/nuclear power plant/nuclear_power_plant_online.ini',
            'Factions/0_Builds/0b_resource_structures/nuclear power plant/nuclear_power_plant.template',
        } | set(modernization_manifest()['new_localization_configs'])
        paths = [p for p in config_paths(ROOT) if p.name != 'mod-info.txt'
                 and p.relative_to(ROOT).as_posix() not in additions]
        self.assertEqual(len(paths), baseline['configuration_files'])
        for path in paths:
            rel = path.relative_to(ROOT).as_posix()
            original, section = [], ''
            content = modernization_original_bytes(path)
            if rel == 'config/unit_limits.template':
                # Exact requested cap additions; retain the immutable historical digest.
                block = ('# Player construction limits; unfinished buildings count, states share a tag.\n'
                         '@global FIELD_POWER_PLANT_LIMIT: 25\n'
                         '@global WIND_GENERATOR_LIMIT: 25\n'
                         '@global NUCLEAR_POWER_PLANT_LIMIT: 10\n').encode()
                self.assertEqual(content.count(block), 1)
                content = content.replace(block, b'', 1)
            if rel.startswith('Factions/0_Builds/0b_resource_structures/tacticalelectricpower TEP/'):
                # New construction-only fields have exact roster/limit regressions.
                content = re.sub(rb'^builtFrom_[12]_(?:name|pos|isLocked|isLockedMessage(?:_ru)?):[^\r\n]*\r\n',
                                 b'', content, flags=re.MULTILINE)
                content = content.replace(
                    b'# Internal operating state, not a separate construction option.\r\n', b'')
                content = content.replace(b'tags:power,building,fieldPowerPlant\r\n',
                                          b'tags:power,building\t\r\n')
            if rel == 'all-units.template':
                # Remove exactly the reviewed addition, then hash every original byte.
                block = ('# Nuclear fuel is stored per player; power remains available capacity.\n'
                         '[global_resource_uranium]\n'
                         'displayName: Uranium\ndisplayName_ru: Уран\n'
                         'displayNameShort: Uranium\ndisplayNameShort_ru: Уран\n'
                         'priority: 5\ndisplayColor: #789459\n'
                         'iconImage: ROOT:common/uraniumico.png\n'
                         'displayNameHideWhenIconShownInText: true\n'
                         'displayWhenZero: true\ndisplayPos: 3\n\n').replace('\n', '\r\n').encode('utf-8')
                self.assertEqual(content.count(block), 1)
                content = content.replace(block, b'', 1)
            for line in content.splitlines(keepends=True):
                text = line.decode('utf-8-sig').strip()
                if re.fullmatch(r'\[[^\]]+\]', text):
                    section = text[1:-1]
                match = re.match(r'([^:=]+?)\s*[:=]\s*(.*)', text)
                if match:
                    key, value = match[1].strip(), match[2].strip()
                    if key.endswith('_ru') and supported(section, key[:-3]):
                        continue
                    if (rel, section, key) in fallbacks and value == fallbacks[rel, section, key]:
                        continue
                original.append(line)
            sha.update(rel.encode() + b'\0' + b''.join(original) + b'\0')
        self.assertEqual(sha.hexdigest(), baseline['original_bytes_sha256'],
                         'An English/gameplay byte changed; do not refresh the baseline.')


if __name__ == '__main__':
    unittest.main()
