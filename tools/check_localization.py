#!/usr/bin/env python3
"""Read-only RU coverage and native INI inheritance checks (Python 3.10+)."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
SKIP = {'references', 'photos', 'dist', '.git', '.git-local', '.omx', '.codex', '.agents',
        '__pycache__', 'docs', 'tests', 'tools'}
FALLBACK_CORE = {'displayText', 'displayDescription'}
CORE = FALLBACK_CORE | {'energyDisplayName'}
LOCKS = {'isLockedMessage', 'isLockedAltMessage', 'isLockedAlt2Message'}
ACTION = LOCKS | {'text', 'description', 'textPostFix', 'showMessageToPlayer',
    'showMessageToAllPlayers', 'showMessageToAllEnemyPlayers',
    'showQuickWarLogToPlayer', 'showQuickWarLogToAllPlayers', 'debugMessage'}
RESOURCE = {'displayName', 'displayNameShort', 'displayTextPrefix',
    'displayTextPostfix', 'displayPrefixInHUD', 'displayPostfixInHUD'}


def supported(section, key):
    """Only keys passed to LocaleString/LogicString by the 1.15 loader."""
    if section == 'core':
        if key in CORE:
            return True
        match = re.fullmatch(r'(canBuild_\d+_|action_\d+_|builtFrom_(?:\d+_)?)(.+)', key)
        if match:
            prefix, field = match.groups()
            number = re.search(r'\d+', prefix)
            maximum = 29 if prefix.startswith('builtFrom_') else 50
            if number and int(number[0]) > maximum:
                return False
            # Legacy action_N messages are read without the prefix by the engine.
            fields = (LOCKS | {'text', 'description', 'textPostFix'} if prefix.startswith('action_')
                      else {'isLockedMessage'} if prefix.startswith('builtFrom_') else LOCKS)
            return field in fields
    if section.startswith(('action_', 'hiddenAction_')):
        return key in ACTION
    if section.startswith('canBuild_'):
        return key in LOCKS
    if section.startswith(('resource_', 'global_resource_')):
        return key in RESOURCE
    return section.startswith('placementRule_') and key == 'cannotPlaceMessage'


def mod_files(root):
    """Walk every mod directory, without visiting engine/build/tool trees."""
    for folder, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith('.')
                         and not (Path(folder) / d).is_symlink())
        yield from (Path(folder) / n for n in names if not (Path(folder) / n).is_symlink())


def config_paths(root):
    return sorted(p for p in mod_files(root)
                  if p.suffix.lower() in {'.ini', '.template'} or p.name == 'mod-info.txt')


@dataclass(frozen=True)
class Row:
    file: Path
    section: str
    key: str
    value: str
    line: int


def parse(path):
    """Match the line-based format used here; retain duplicate occurrences."""
    rows, bad, section = [], [], ''
    lines = path.read_text(encoding='utf-8-sig').splitlines()
    index = 0
    while index < len(lines):
        number = index + 1
        line = lines[index].strip()
        index += 1
        if not line or line.startswith(('#', ';')):
            continue
        if re.fullmatch(r'\[[^\]]+\]', line):
            section = line[1:-1]
            continue
        match = re.match(r'([^:=]+?)\s*[:=]\s*(.*)', line)
        if not match:
            bad.append((number, 'invalid configuration line'))
            continue
        key, value = match[1].strip(), match[2].strip()
        if value.startswith('"""'):
            content = value[3:]
            while '"""' not in content and index < len(lines):
                content += '\n' + lines[index]
                index += 1
            if '"""' not in content:
                bad.append((number, 'unterminated multiline value'))
            value = content.split('"""', 1)[0]
        rows.append(Row(path, section, key, value, number))
    return rows, bad


def tokens(value):
    """Keep expressions verbatim, allow translators to reorder placeholders."""
    pattern = (r'[$%]\{[^}]*\}|\{\d+(?:,[^}]*)?\}|'
               r'(?<![\w%])%(?:\d+\$)?[-+#0]*\d*(?:\.\d+)?[sdif]|'
               r'\\[nrt\\]|\n|\r|\t')
    return Counter(re.findall(pattern, value))


def check(root=ROOT):
    root = Path(root).resolve()
    paths = config_paths(root)
    errors, warnings, excluded, records = [], [], [], []
    data, rows_by_path, edges = {}, {}, {}

    def label(row):
        return f'{row.file.relative_to(root).as_posix()}:{row.line}: [{row.section}] {row.key}'

    baseline_path = root / 'tests/fixtures/localization-baseline.json'
    baseline = json.loads(baseline_path.read_text(encoding='utf-8')) if baseline_path.is_file() else {}
    legacy = {(d['file'], d['section'], d['key']): d['values']
              for d in baseline.get('legacy_duplicates', [])}
    for path in paths:
        try:
            rows, malformed = parse(path)
        except UnicodeDecodeError as exc:
            errors.append(f'{path.relative_to(root)}: invalid UTF-8: {exc}')
            rows, malformed = [], []
        errors.extend(f'{path.relative_to(root)}:{n}: {message}' for n, message in malformed)
        rows_by_path[path] = rows
        values, groups = {}, defaultdict(list)
        for row in rows:
            values.setdefault(row.section, {})[row.key] = row
            groups[row.section, row.key].append(row)
            if row.key.endswith('_ru') and not supported(row.section, row.key[:-3]):
                errors.append(label(row) + ': unsupported localization parameter')
        for (sec, key), group in groups.items():
            if len(group) > 1:
                known = legacy.get((path.relative_to(root).as_posix(), sec, key))
                message = label(group[-1]) + ': duplicate key'
                if known == [r.value for r in group] and not supported(sec, key) and not key.endswith('_ru'):
                    warnings.append(message + ' (unchanged legacy configuration)')
                else:
                    errors.append(message)
        data[path] = values
        edges[path] = []
        ref_row = values.get('core', {}).get('copyFrom')
        for ref in (ref_row.value if ref_row else '').split(','):
            ref = ref.strip().replace('\\', '/')
            if not ref:
                continue
            if ref.startswith('CORE:'):
                errors.append(label(ref_row) + ': external CORE inheritance requires an explicit audit')
                continue
            if '..' in ref:
                errors.append(label(ref_row) + ': native copyFrom forbids ..')
                continue
            parent = (root / ref[5:].lstrip('/') if ref.startswith('ROOT:') else path.parent / ref).resolve()
            edges[path].append(parent)

    def fill(target, source):
        for sec, fields in source.items():
            dest = target.setdefault(sec, {})
            skip = dest.get('@copyFrom_skipThisSection')
            if skip and skip.value.lower() in {'true', '1'}:
                continue
            for key, row in fields.items():
                dest.setdefault(key, row)

    def inherit(dest, path, chain=(), depth=0):
        if path in chain or depth > 10:
            errors.append(f'{path.relative_to(root)}: copyFrom cycle/depth exceeds 10')
            return
        for parent in reversed(edges.get(path, [])):
            if parent not in data:
                errors.append(f'{parent}: missing copyFrom target')
                continue
            # Fill the final destination from raw files: skipThisSection belongs to dest.
            fill(dest, data[parent])
            inherit(dest, parent, (*chain, path), depth + 1)

    effective_cache = {}

    def effective(path):
        if path in effective_cache:
            return effective_cache[path]
        combined = {s: dict(v) for s, v in data[path].items()}
        inherit(combined, path)
        if path.suffix == '.ini':
            # Nearest all-units.template, as selected by the native directory loader.
            folder = path.parent
            while folder.is_relative_to(root):
                defaults = folder / 'all-units.template'
                if defaults in data:
                    fill(combined, data[defaults])
                    inherit(combined, defaults, depth=1)
                    break
                if folder == root:
                    break
                folder = folder.parent
        def copy_section(dest, name, chain=()):
            if name in chain or len(chain) > 10:
                errors.append(f'{path.relative_to(root)}: @copyFromSection cycle/depth: {name}')
                return
            refs = combined.get(name, {}).get('@copyFromSection')
            for ref in reversed((refs.value if refs else '').split(',')):
                ref = ref.strip()
                if ref:
                    source = {k: r for k, r in combined.get(ref, {}).items() if r.value != 'IGNORE'}
                    if not source:
                        errors.append(f'{path.relative_to(root)}: missing section {ref}')
                    for key, row in source.items():
                        combined[dest].setdefault(key, row)
                    copy_section(dest, ref, (*chain, name))

        for name in list(combined):
            copy_section(name, name)
        effective_cache[path] = combined
        return effective_cache[path]

    def validate(source, ru, loc):
        if ru is None:
            errors.append(loc + ': missing Russian translation')
            return False
        if not ru.value.strip():
            errors.append(loc + ': empty Russian translation')
            return False
        if tokens(source.value) != tokens(ru.value):
            errors.append(loc + ': placeholders/control sequences differ')
            return False
        # A child overriding EN must not silently display a different parent's RU.
        if (source.file, source.section) != (ru.file, ru.section):
            original = data[ru.file].get(ru.section, {}).get(source.key)
            if original and original.value != source.value:
                errors.append(loc + ': Russian text inherited from a different English source')
                return False
        return True

    for path in paths:
        combined = effective(path)
        for row in rows_by_path[path]:
            if row.key.endswith('_ru') and supported(row.section, row.key[:-3]):
                source = combined.get(row.section, {}).get(row.key[:-3])
                if source is None:
                    errors.append(label(row) + ': Russian text has no default-language key')
                elif not row.value.strip():
                    errors.append(label(row) + ': empty Russian translation')
            if not supported(row.section, row.key):
                continue
            if not row.value.strip() or row.value.startswith('i:'):
                excluded.append({'file': path.relative_to(root).as_posix(), 'section': row.section,
                                 'key': row.key, 'reason': 'native i: translation' if row.value.startswith('i:') else 'empty source'})
                continue
            translated = combined.get(row.section, {}).get(row.key + '_ru')
            ok = validate(row, translated, label(row))
            records.append({'file': path.relative_to(root).as_posix(), 'section': row.section,
                            'key': row.key, 'translated': ok})
        # Validate final inheritance too; an inherited source may get a local RU override.
        for sec, values in combined.items():
            for key, row in values.items():
                if supported(sec, key) and row.value.strip() and not row.value.startswith('i:'):
                    validate(row, values.get(key + '_ru'), f'{path.relative_to(root)}: effective [{sec}] {key}')
        core = combined.get('core', {})
        if path.suffix == '.ini' and 'name' in core:
            for key in FALLBACK_CORE:
                if key not in core and 'displayLocaleKey' not in core:
                    errors.append(f'{path.relative_to(root)}: implicit core.name fallback for {key} needs localization')
            if 'displayLocaleKey' in core:
                excluded.append({'file': path.relative_to(root).as_posix(), 'section': 'core',
                                 'key': 'displayLocaleKey', 'reason': 'native units.*.name/description translation'})

    maps = sorted(p.relative_to(root).as_posix() for p in mod_files(root) if p.suffix.lower() == '.tmx')
    if maps:
        errors.extend(f'{p}: map localization needs a native TMX property audit' for p in maps)
    done = sum(r['translated'] for r in records)
    errors = sorted(set(errors))
    return {'configuration_files': len(paths), 'files_with_source_text': len({r['file'] for r in records}),
            'total_strings': len(records), 'translated_strings': done,
            'untranslated_strings': len(records) - done,
            'coverage_percent': round(100 * done / len(records), 2) if records else 100.0,
            'files_requiring_translation': sorted({r['file'] for r in records if not r['translated']}),
            'excluded': excluded, 'map_files': maps, 'errors': errors, 'warnings': sorted(set(warnings))}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--json', action='store_true', help='print the complete machine-readable report')
    args = parser.parse_args(argv)
    report = check(args.root)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Configurations: {report['configuration_files']}; source-text files: {report['files_with_source_text']}")
        print(f"RU: {report['translated_strings']}/{report['total_strings']} ({report['coverage_percent']}%); "
              f"untranslated: {report['untranslated_strings']}")
        print(f"Errors: {len(report['errors'])}; legacy warnings: {len(report['warnings'])}")
        for item in report['errors']:
            print('ERROR:', item)
        for item in report['warnings']:
            print('WARNING:', item)
        if report['files_requiring_translation']:
            print('Files requiring translation:')
            print('\n'.join(report['files_requiring_translation']))
    return 1 if report['errors'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
