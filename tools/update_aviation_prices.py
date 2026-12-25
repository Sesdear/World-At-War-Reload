#!/usr/bin/env python3
"""Apply the manned-aircraft price floor and the UAV price increase.

Rules:
  manned aircraft: new_credits = max(old_credits, 8000)
  UAV:             new_credits = old_credits + 1500

Only `[core] price` credits change; oil, other resources, alternate action
prices, non-aviation units and inherited national copies are handled through
the existing source definitions. Dry-run is read-only. --apply writes a
preservation manifest so a second run cannot apply the UAV increment again.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from modlib import ROOT, entries, recon_aircraft_original_bytes
from update_aircraft_prices import (Index, excluded, money_oil, patch_field,
                                    replaced_price, resource_price, sha)

MANIFEST = Path('docs/balance/aviation-price-changes.json')
REPORT = Path('docs/balance/AIRCRAFT_UAV_PRICE_UPDATE.md')
AIRCRAFT_MIN = Decimal(8000)
UAV_INCREMENT = Decimal(1500)


def classify(index, root):
    """Map lower-case unit IDs to `aircraft` or `uav` using inheritance paths."""
    result, paths = {}, {}
    for name, path in index.units.items():
        ancestors = index.ancestors(path)
        rels = [p.relative_to(root).as_posix() for p in ancestors]
        uav = any('/drones/' in '/' + rel or rel.startswith('generic/drone')
                  for rel in rels)
        aircraft = any('/0_Units Air/' in '/' + rel and not excluded(p)
                       for p, rel in zip(ancestors, rels))
        if uav and aircraft:
            raise ValueError(f'Ambiguous aircraft/UAV classification: {name}')
        if uav:
            result[name], paths[name] = 'uav', path
        elif aircraft:
            result[name], paths[name] = 'aircraft', path
    if not any(c == 'aircraft' for c in result.values()):
        raise ValueError('No manned aircraft found')
    if not any(c == 'uav' for c in result.values()):
        raise ValueError('No UAVs found')
    return result, paths


def desired_price(category, resolved):
    resources = resource_price(resolved)
    credits, oil = money_oil(resources)
    new_credits = max(credits, AIRCRAFT_MIN) if category == 'aircraft' else credits + UAV_INCREMENT
    if new_credits == credits:
        return None
    new_resolved = replaced_price(resolved, resolved, (new_credits, oil))
    wanted = resource_price(new_resolved)
    expected = dict(resources)
    expected['credits'] = new_credits
    if wanted != expected:
        raise ValueError(f'Price rewrite changed other resources: {resolved} -> {new_resolved}')
    return new_credits, oil, new_resolved


def build_plan(root):
    root = root.resolve()
    index = Index(root)
    categories, paths = classify(index, root)

    changed = {}
    for name, category in categories.items():
        path = paths[name]
        resolved = index.value(path, 'core', 'price') or '0'
        update = desired_price(category, resolved)
        if update is None:
            continue
        new_credits, oil, new_resolved = update
        raw, source = index.effective(path)[('core', 'price')]
        changed[name] = {
            'category': category, 'path': path, 'source': source,
            'old_resolved': resolved, 'new_resolved': new_resolved,
            'raw': raw, 'new_credits': new_credits, 'oil': oil,
        }

    consumers = defaultdict(list)
    for name, path in index.units.items():
        source = index.effective(path).get(('core', 'price'))
        if source:
            consumers[source[1]].append(name)

    groups = defaultdict(list)
    for name, row in changed.items():
        groups[row['source']].append(name)

    edits, edit_fields, errors = {}, defaultdict(list), []

    def change(path, wanted_credits, wanted_oil, context):
        raw = index.effective(context)[('core', 'price')][0]
        resolved = index.value(context, 'core', 'price') or '0'
        value = replaced_price(raw, resolved, (wanted_credits, wanted_oil))
        content = edits.get(path, index.raw[path])
        existing = next((r for r in edit_fields[path]
                         if (r['section'], r['key']) == ('core', 'price')), None)
        if existing:
            if existing['after'] != value:
                errors.append(f'Conflicting planned override: {path}')
            return
        after, row = patch_field(content, path, 'core', 'price', value)
        if after != content:
            edits[path] = after
            edit_fields[path].append(row)

    for source, names in sorted(groups.items()):
        wanted = {changed[n]['new_resolved'] for n in names}
        safe = (len(wanted) == 1 and set(consumers[source]) <= set(changed))
        if safe:
            name = names[0]
            change(source, changed[name]['new_credits'], changed[name]['oil'],
                   changed[name]['path'])
        else:
            # A shared source also feeds unchanged/excluded units: keep it intact
            # and override only concrete target roots. Descendants inherit once.
            ordered = sorted(names, key=lambda n: len(index.ancestors(paths[n])))
            changed_roots = {}
            for name in ordered:
                path = paths[name]
                row = changed[name]
                if any(p in index.ancestors(path) and value == row['new_resolved']
                       for p, value in changed_roots.items()):
                    continue
                change(path, row['new_credits'], row['oil'], path)
                changed_roots[path] = row['new_resolved']

    if errors:
        raise ValueError('\n'.join(errors))

    after = Index(root, edits)
    effective_prices = []
    for name, row in sorted(changed.items()):
        path = paths[name]
        old_value = index.value(path, 'core', 'price')
        new_value = after.value(path, 'core', 'price')
        if new_value != row['new_resolved']:
            errors.append(f'Effective price mismatch for {name}: {new_value} != {row["new_resolved"]}')
        if after.price(path) != {**index.price(path), 'credits': row['new_credits']}:
            errors.append(f'Effective resource mismatch for {name}')
        effective_prices.append({
            'id': name, 'section': 'core', 'key': 'price',
            'before': old_value, 'after': new_value,
            'category': row['category'],
            'configuration': path.relative_to(root).as_posix(),
            'price_source': row['source'].relative_to(root).as_posix(),
        })

    # Every other effective field and unit price must be byte/semantics identical.
    for name, path in index.units.items():
        before_data, after_data = index.effective(path), after.effective(path)
        for identity in before_data.keys() | after_data.keys():
            if identity == ('core', 'price') and name in changed:
                continue
            old_value = index.value(path, *identity)
            new_value = after.value(path, *identity)
            if old_value != new_value:
                errors.append(f'Unrelated effective change: {name} [{identity[0]}] {identity[1]}')
        if name not in changed and index.price(path) != after.price(path):
            errors.append(f'Unrelated price change: {name}')

    # Edited files may differ only on the exact [core] price line.
    changes = []
    for path in sorted(edits):
        before = index.raw[path]
        after_content = edits[path]
        old_entries, new_entries = entries(path, before)[0], entries(path, after_content)[0]
        if len(old_entries) != len(new_entries):
            errors.append(f'Entry count changed: {path.relative_to(root)}')
            continue
        before_lines = before.decode('utf-8-sig').splitlines(keepends=True)
        after_lines = after_content.decode('utf-8-sig').splitlines(keepends=True)
        fields = []
        for old, new in zip(old_entries, new_entries):
            if old[:3] != new[:3]:
                if old[:2] != new[:2] or old[:2] != ('core', 'price'):
                    errors.append(f'Unsupported field change: {path.relative_to(root)} {old[:3]} -> {new[:3]}')
                    continue
                fields.append({
                    'section': 'core', 'key': 'price',
                    'before': old[2], 'after': new[2],
                    'line': old[3],
                    'before_line': before_lines[old[3] - 1],
                    'after_line': after_lines[new[3] - 1],
                })
        if not fields:
            errors.append(f'No price field recorded: {path.relative_to(root)}')
        changes.append({
            'file': path.relative_to(root).as_posix(),
            'before_sha256': sha(before),
            'after_sha256': sha(after_content),
            'fields': fields,
        })

    if errors:
        raise ValueError('Price plan verification failed:\n' + '\n'.join(errors[:25]))

    summary = {
        'aircraft_configurations': sum(c == 'aircraft' for c in categories.values()),
        'uav_configurations': sum(c == 'uav' for c in categories.values()),
        'changed_files': len(changes),
        'changed_aircraft_configurations': sum(r['category'] == 'aircraft' for r in effective_prices),
        'changed_uav_configurations': sum(r['category'] == 'uav' for r in effective_prices),
        'total_units': len(index.units),
        'unchanged_units': len(index.units) - len(changed),
        'rules': {'aircraft_min_credits': 8000, 'uav_increment_credits': 1500},
    }
    report = {
        'schema': 1,
        'summary': summary,
        'files': changes,
        'effective_prices': effective_prices,
    }
    return report, edits, index


def apply_plan(root, report, edits):
    for row in report['files']:
        if sha((root / row['file']).read_bytes()) != row['before_sha256']:
            raise ValueError(f'Concurrent modification: {row["file"]}')
    for path, content in edits.items():
        path.write_bytes(content)
    destination = root / MANIFEST
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    write_report(root, report)


def load_manifest(root):
    path = root / MANIFEST
    if not path.is_file():
        return None
    result = json.loads(path.read_text(encoding='utf-8'))
    if result.get('schema') != 1:
        raise ValueError('Unsupported aviation price manifest schema')
    return result


def verify_applied(root, manifest):
    index = Index(root)
    for row in manifest['files']:
        path = root / row['file']
        if not path.is_file() or sha(recon_aircraft_original_bytes(path, root)) != row['after_sha256']:
            raise ValueError(f'Aviation price file differs from manifest: {row["file"]}')
        if row['before_sha256'] == row['after_sha256']:
            raise ValueError(f'Unchanged file in manifest: {row["file"]}')
    for row in manifest['effective_prices']:
        name = row['id'].lower()
        if name not in index.units:
            raise ValueError(f'Missing priced unit: {name}')
        actual = index.value(index.units[name], row['section'], row['key'])
        if actual != row['after']:
            raise ValueError(f'Effective price differs from manifest: {name}: {actual} != {row["after"]}')
    return manifest['summary']


def write_report(root, report):
    lines = [
        '# Стоимость самолётов и БПЛА',
        '',
        'Правила применены к эффективным ценам `[core] price`; нефть и остальные ресурсы сохранены.',
        '',
        '- Пилотируемые самолёты: `max(старая цена, 8000)` кредитов.',
        '- БПЛА: `старая цена + 1500` кредитов.',
        '',
        '| Показатель | Результат |',
        '|---|---:|',
        f"| Конфигураций самолётов проверено | {report['summary']['aircraft_configurations']} |",
        f"| Конфигураций БПЛА проверено | {report['summary']['uav_configurations']} |",
        f"| Изменённых файлов-источников | {report['summary']['changed_files']} |",
        f"| Изменённых конфигураций самолётов | {report['summary']['changed_aircraft_configurations']} |",
        f"| Изменённых конфигураций БПЛА | {report['summary']['changed_uav_configurations']} |",
        f"| Юнитов без изменения стоимости | {report['summary']['unchanged_units']} |",
        '',
        '## Изменённые конфигурации',
        '',
        '| Категория | ID | Старая цена | Новая цена | Источник цены |',
        '|---|---|---:|---:|---|',
    ]
    for row in report['effective_prices']:
        category = 'Самолёт' if row['category'] == 'aircraft' else 'БПЛА'
        old = resource_price(row['before']).get('credits', Decimal(0))
        new = resource_price(row['after']).get('credits', Decimal(0))
        lines.append(f"| {category} | `{row['id']}` | {old} | {new} | `{row['price_source']}` |")
    lines.extend([
        '',
        'Изменены только строки `[core] price` в перечисленных файлах-источниках;',
        'национальные копии и альтернативные состояния наследуют новую цену один раз.',
        f'Точные SHA-256, строки и эффективные цены: `{MANIFEST.as_posix()}`.',
        '',
    ])
    (root / REPORT).write_text('\n'.join(lines), encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true', help='read-only plan (default)')
    mode.add_argument('--apply', action='store_true', help='apply the validated plan')
    mode.add_argument('--verify', action='store_true', help='verify against the saved manifest')
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        manifest = load_manifest(root)
        if manifest:
            summary = verify_applied(root, manifest)
            print(json.dumps({'already_applied': True, **summary}, ensure_ascii=False, indent=2))
            return 0
        if args.verify:
            raise ValueError('No saved aviation price manifest')
        report, edits, _ = build_plan(root)
        print(json.dumps(report['summary'], ensure_ascii=False, indent=2))
        for row in report['files']:
            for field in row['fields']:
                print(f"{row['file']} [{field['section']}] {field['key']}: "
                      f"{field['before']} -> {field['after']}")
        if args.apply:
            apply_plan(root, report, edits)
            print('Applied; manifest and report written.')
        else:
            print('Dry run; no game files changed.')
        return 0
    except (ValueError, KeyError, OSError) as error:
        print(f'Aviation price update blocked: {error}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
