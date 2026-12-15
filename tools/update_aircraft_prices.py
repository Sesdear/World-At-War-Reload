#!/usr/bin/env python3
"""Apply the supplied aircraft XLSX prices, never multiply repository prices.

Default/--dry-run reads only; --apply changes reviewed price fields and writes
the CSV and exact preservation manifest. --report optionally saves a JSON plan.
Only Python's standard library is needed. Formula cells require cached values.
"""
from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import io
import json
import posixpath
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree as ET

from modlib import ROOT, configs, entries, reference_path, aviation_price_manifest
from arsenal_audit import unit_names

WORKBOOK = Path('Tables/World_At_War_Reload_aircraft_plus600.xlsx')
MANIFEST = Path('docs/balance/aircraft-price-changes.json')
CSV = Path('docs/balance/aircraft_prices_after.csv')
NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
REL = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'


def sha(content):
    return hashlib.sha256(content).hexdigest()


def read_xlsx(path):
    """Typed OOXML reader: numeric caches stay numbers, text stays text.

    No formula evaluation, remote links, macros or workbook writes. Missing
    caches/errors are rejected when a required price cell is consumed.
    """
    with zipfile.ZipFile(path) as archive:
        strings = []
        if 'xl/sharedStrings.xml' in archive.namelist():
            strings = [''.join(t.text or '' for t in s.iter('{' + NS['m'] + '}t'))
                       for s in ET.fromstring(archive.read('xl/sharedStrings.xml'))]
        relations = {r.get('Id'): r.get('Target') for r in
                     ET.fromstring(archive.read('xl/_rels/workbook.xml.rels'))
                     if r.get('TargetMode') != 'External'}
        result = {}
        for sheet in ET.fromstring(archive.read('xl/workbook.xml')).findall('m:sheets/m:sheet', NS):
            target = relations[sheet.get(REL)]
            member = posixpath.normpath(target.lstrip('/') if target.startswith('/') else 'xl/' + target)
            if not member.startswith('xl/'):
                raise ValueError(f'Invalid worksheet member: {member}')
            rows = {}
            for row in ET.fromstring(archive.read(member)).findall('m:sheetData/m:row', NS):
                values = {}
                for cell in row:
                    column = re.sub(r'\d+', '', cell.get('r'))
                    value = cell.findtext('m:v', None, NS)
                    kind = cell.get('t', 'n')
                    if kind == 'inlineStr':
                        value = ''.join(t.text or '' for t in cell.iter('{' + NS['m'] + '}t'))
                    elif kind == 's':
                        value = strings[int(value)]
                    elif kind == 'n' and value is not None:
                        value = Decimal(value)
                    elif kind not in {'str', 'n'}:
                        value = None
                    values[column] = value
                rows[int(row.get('r'))] = values
            result[sheet.get('name')] = rows
        return result


@dataclass(frozen=True)
class Aircraft:
    name: str
    category: str
    old: tuple[int, int]
    new: tuple[int, int]
    sheet: str
    row: int


def table_prices(workbook):
    sheets = read_xlsx(workbook)
    for name in ('Самолёты', 'Все конфигурации', 'Примечания'):
        if name not in sheets:
            raise ValueError(f'Missing worksheet: {name}')
    prices, main = {}, {}
    for sheet, destination in (('Все конфигурации', prices), ('Самолёты', main)):
        for number, row in sheets[sheet].items():
            if number <= 5 or not row.get('G'):
                continue
            amounts = []
            for column in 'CDEF':
                value = row.get(column)
                if (not isinstance(value, Decimal) or not value.is_finite()
                        or value < 0 or value != value.to_integral_value()):
                    raise ValueError(f'{sheet}!{column}{number}: missing/non-integer numeric price cache')
                amounts.append(int(value))
            old, new = tuple(amounts[:2]), tuple(amounts[2:])
            if new != tuple(v * 7 for v in old):
                raise ValueError(f'{sheet}!E{number}: cached E/F prices disagree with C/D × 7')
            aircraft = Aircraft(str(row.get('B', '')), str(row.get('A', '')), old, new, sheet, number)
            for name in re.split(r'[,;\n]+', str(row['G'])):
                name = name.strip().lower()
                if not name or not re.fullmatch(r'[\w.-]+', name):
                    raise ValueError(f'{sheet}!G{number}: invalid unit ID {name!r}')
                if name in destination:
                    raise ValueError(f'{sheet}!G{number}: duplicate ID {name}')
                destination[name] = aircraft
    if not prices or not main:
        raise ValueError('Empty aircraft worksheet')
    for name, aircraft in main.items():
        if name not in prices or (prices[name].old, prices[name].new) != (aircraft.old, aircraft.new):
            raise ValueError(f'Main/all-configurations disagreement for {name}')
    return prices, main, sheets['Примечания']


class Index:
    """Resolve file/section inheritance and static price macros with provenance."""
    def __init__(self, root, overrides=None):
        self.root = root.resolve()
        overrides = overrides or {}
        paths = configs(self.root) + sorted((self.root / 'config').glob('*.template'))
        self.raw = {p: overrides.get(p, p.read_bytes()) for p in paths}
        self.own = {}
        for path, content in self.raw.items():
            parsed, bad = entries(path, content)
            if bad:
                raise ValueError(f'Malformed configuration: {path}: {bad[:1]}')
            fields = {}
            for section, key, value, _ in parsed:
                if (section, key) in fields and key == 'price':
                    raise ValueError(f'Duplicate price: {path} [{section}]')
                fields[section, key] = (value, path)
            self.own[path] = fields
        self.parents = {p: [reference_path(p, ref, self.root).resolve()
                           for ref in values.get(('core', 'copyFrom'), ('', p))[0].split(',') if ref.strip()]
                        for p, values in self.own.items()}
        # Project inheritance onto prices, production references and their
        # static macro dependencies. Shared projectile/effect definitions are
        # irrelevant here and otherwise multiply memory use by thousands.
        self.needed = set()
        for fields in self.own.values():
            for (s, k), (v, _) in fields.items():
                if (k in {'price', '@copyFromSection', '@copyFrom_skipThisSection'}
                        or k.startswith(('@global ', '@define '))
                        or (s == 'core' and (k in {'name', 'dont_load', 'tags'}
                                            or k.startswith(('builtFrom_', 'canBuild_'))))
                        or (s.startswith(('canBuild_', 'action_', 'hiddenAction_'))
                            and k in {'name', 'convertTo', 'spawnUnits', 'produceUnits'})):
                    self.needed.add((s, k))
        while True:
            extra = {(m[1], m[2]) for fields in self.own.values()
                     for identity, (v, _) in fields.items() if identity in self.needed
                     for m in re.finditer(r'\$\{(\w+)\.(\w+)}', v)}
            if extra <= self.needed:
                break
            self.needed.update(extra)
        self.cache, self.effective_cache, self.ancestor_cache = {}, {}, {}
        self.units = {}
        for path in self.own:
            if path.suffix != '.ini':
                continue
            data = self.effective(path)
            if data.get(('core', 'dont_load'), ('false', path))[0].lower() == 'true':
                continue
            name = self.value(path, 'core', 'name').lower()
            if name:
                if name in self.units:
                    raise ValueError(f'Duplicate unit ID: {name}')
                self.units[name] = path

    def merged(self, path, chain=()):
        if path in chain:
            raise ValueError(f'copyFrom cycle: {path}')
        if path not in self.cache:
            if path not in self.own:
                raise ValueError(f'Missing copyFrom: {path}')
            result = {}
            for parent in self.parents[path]:
                result.update(self.merged(parent, (*chain, path)))
            result.update({k: v for k, v in self.own[path].items() if k in self.needed})
            self.cache[path] = result
        return self.cache[path]

    def effective(self, path):
        if path not in self.effective_cache:
            raw = dict(self.merged(self.root / 'all-units.template'))
            raw.update(self.merged(path))
            sections, grouped = {}, defaultdict(dict)
            for (s, k), value in raw.items():
                grouped[s][k] = value

            def section(name, chain=()):
                if name in chain:
                    raise ValueError(f'Section cycle: {path} [{name}]')
                if name not in sections:
                    result = {}
                    refs = raw.get((name, '@copyFromSection'), ('', path))[0]
                    for parent in refs.split(','):
                        if parent.strip():
                            result.update(section(parent.strip(), (*chain, name)))
                    result.update(grouped[name])
                    sections[name] = result
                return sections[name]

            self.effective_cache[path] = {(s, k): v for s in {s for s, _ in raw}
                                          for k, v in section(s).items()}
        return self.effective_cache[path]

    def value(self, path, section, key, chain=()):
        identity = (section, key)
        if identity in chain:
            raise ValueError(f'Macro cycle: {path} {identity}')
        data = self.effective(path)
        value = data.get(identity, ('', path))[0]

        def macro(match):
            expression = match[1]
            variables = {k[8:]: (s, k) for s, k in data if k.startswith('@global ')}
            variables.update({k[8:]: (s, k) for s, k in data if s == section and k.startswith('@define ')})
            if expression in variables:
                s, k = variables[expression]
                return self.value(path, s, k, (*chain, identity))
            if re.fullmatch(r'\w+\.\w+', expression):
                s, k = expression.split('.')
                return self.value(path, s, k, (*chain, identity))
            tree = ast.parse(expression, mode='eval')
            allowed = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Name, ast.Load, ast.Constant,
                       ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub, ast.UAdd)
            if any(not isinstance(node, allowed) for node in ast.walk(tree)):
                raise ValueError(f'Unsupported price macro: {expression}')
            scope = {name: float(self.value(path, *variables[name], (*chain, identity)))
                     for name in {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}}
            return format(eval(compile(tree, '<price macro>', 'eval'), {'__builtins__': {}}, scope), 'g')

        return re.sub(r'\$\{([^}]+)}', macro, value)

    def ancestors(self, path):
        if path not in self.ancestor_cache:
            result = {path}
            for parent in self.parents[path]:
                result.update(self.ancestors(parent))
            self.ancestor_cache[path] = result
        return self.ancestor_cache[path]

    def price(self, path, section='core', key='price'):
        return resource_price(self.value(path, section, key) or '0')


def resource_price(value):
    resources = {}
    for term in value.split(','):
        pair = term.strip().split('=', 1)
        resource, number = ('credits', pair[0]) if len(pair) == 1 else (pair[0].strip(), pair[1].strip())
        if resource in resources:
            raise ValueError(f'Duplicate resource in price: {value}')
        try:
            resources[resource] = Decimal(number)
        except InvalidOperation as error:
            raise ValueError(f'Unresolved/non-numeric price: {value}') from error
        if not resources[resource].is_finite():
            raise ValueError(f'Non-finite price: {value}')
    return resources


def money_oil(resources):
    return resources.get('credits', Decimal(0)), resources.get('oil', Decimal(0))


def replaced_price(raw, resolved, new):
    """Replace only money/oil terms; retain other resource expressions verbatim."""
    original_terms, resolved_terms = raw.split(','), resolved.split(',')
    if len(original_terms) != len(resolved_terms):
        raise ValueError(f'A price macro expands to multiple resources: {raw}')
    result, seen = [], set()
    for original, expanded in zip(original_terms, resolved_terms):
        pair = expanded.strip().split('=', 1)
        resource = pair[0].strip() if len(pair) == 2 else 'credits'
        if resource in {'credits', 'oil'}:
            amount = new[0 if resource == 'credits' else 1]
            prefix = original.split('=', 1)[0] + '=' if '=' in original else ''
            result.append(prefix + str(amount))
            seen.add(resource)
        else:
            result.append(original)
    for resource, amount in zip(('credits', 'oil'), new):
        if resource not in seen and amount:
            result.append(f'{resource}={amount}')
    return ','.join(result)


def patch_field(content, path, section, key, value):
    matches = [(v, n) for s, k, v, n in entries(path, content)[0] if (s, k) == (section, key)]
    if len(matches) > 1:
        raise ValueError(f'Duplicate field: {path} [{section}] {key}')
    lines = content.decode('utf-8-sig').splitlines(keepends=True)
    bom = b'\xef\xbb\xbf' if content.startswith(b'\xef\xbb\xbf') else b''
    if matches:
        old, number = matches[0]
        line = lines[number - 1]
        match = re.match(r'(\s*' + re.escape(key) + r'\s*[:=]\s*)(.*?)(\s*)$', line)
        lines[number - 1] = match[1] + value + match[3]
    else:
        # A local override is needed only when changing a shared parent would
        # affect excluded units. Preserve every existing byte, including BOM/EOL.
        eol = '\r\n' if b'\r\n' in content else '\n'
        starts = [i for i, line in enumerate(lines) if line.strip() == f'[{section}]']
        if not starts:
            raise ValueError(f'Cannot add price without [{section}]: {path}')
        number = starts[-1] + 2
        lines.insert(number - 1, f'{key}: {value}{eol}')
        old = None
    after = bom + ''.join(lines).encode('utf-8')
    return after, {'section': section, 'key': key, 'before': old, 'after': value,
                   'line': number, 'before_line': None if old is None else content.decode('utf-8-sig').splitlines(keepends=True)[number - 1],
                   'after_line': lines[number - 1]}


def excluded(path):
    rel = path.as_posix().lower()
    return any(part in rel for part in ('/heli ', '/drones/', '/balloon/', '/suppliers/'))


def build_plan(root, workbook):
    root = root.resolve()
    table, main, notes = table_prices(workbook)
    index = Index(root)
    approved = {row['id']: money_oil(resource_price(row['after']))
                for row in aviation_price_manifest(root)['effective_prices']
                if row['section'] == 'core' and row['key'] == 'price'}
    targets, origins, errors, unmatched = {}, {}, [], []
    for name, aircraft in table.items():
        if name not in index.units:
            unmatched.append(name)
        elif excluded(index.units[name]):
            errors.append(f'Excluded unit in aircraft table: {name}')
        else:
            targets[name], origins[name] = aircraft, 'workbook'
    table_paths = {index.units[n]: a for n, a in targets.items()}
    for name, path in index.units.items():
        if name in targets or excluded(path):
            continue
        ancestors = index.ancestors(path)
        candidates = [p for p in table_paths if p in ancestors]
        if not candidates or any(excluded(p) for p in ancestors):
            continue
        # A nearer concrete parent identifies a form more precisely than its
        # distant base model (for example a different weapon loadout).
        nearest = [p for p in candidates if not any(p != q and p in index.ancestors(q) for q in candidates)]
        choices = {(table_paths[p].old, table_paths[p].new) for p in nearest}
        if len(choices) != 1:
            errors.append(f'Ambiguous inherited aircraft price: {name}')
            continue
        targets[name], origins[name] = table_paths[nearest[0]], 'inherited copy'
    for name, aircraft in targets.items():
        price = money_oil(index.price(index.units[name]))
        allowed = {aircraft.old, aircraft.new}
        if name in approved:
            allowed.add(approved[name])
        if price not in allowed:
            errors.append(f'Conflicting core price {name}: {price}, table {aircraft.old} -> {aircraft.new}')

    edits, edit_fields = {}, defaultdict(list)

    def change(path, section, key, wanted, context):
        raw = index.effective(context).get((section, key), ('0', path))[0]
        resolved = index.value(context, section, key) or '0'
        value = replaced_price(raw, resolved, wanted)
        content = edits.get(path, index.raw[path])
        existing = next((r for r in edit_fields[path] if (r['section'], r['key']) == (section, key)), None)
        if existing:
            if existing['after'] != value:
                errors.append(f'Conflicting planned override: {path} [{section}] {key}')
            return
        after, row = patch_field(content, path, section, key, value)
        if after != content:
            edits[path] = after
            edit_fields[path].append(row)

    consumers = defaultdict(list)
    for name, path in index.units.items():
        source = index.effective(path).get(('core', 'price'))
        if source:
            consumers[source[1]].append(name)
    groups = defaultdict(list)
    for name in targets:
        source = index.effective(index.units[name]).get(('core', 'price'))
        if source is None:
            errors.append(f'No inherited price: {name}')
        else:
            groups[source[1]].append(name)
    for source, names in groups.items():
        wanted = {targets[n].new for n in names}
        safe = len(wanted) == 1 and set(consumers[source]) <= targets.keys()
        if safe:
            if all(money_oil(index.price(index.units[n])) == approved.get(n)
                   and approved.get(n) != targets[n].new for n in names):
                continue
            name = names[0]
            if money_oil(index.price(index.units[name])) != targets[name].new:
                change(source, 'core', 'price', targets[name].new, index.units[name])
        else:
            # Keep the shared source intact and override only concrete aircraft
            # roots. Descendants with the same target inherit the new override.
            ordered = sorted(names, key=lambda n: len(index.ancestors(index.units[n])))
            changed_roots = {}
            for name in ordered:
                path, wanted = index.units[name], targets[name].new
                current = money_oil(index.price(path))
                if current == wanted:
                    continue
                if current == approved.get(name) and approved.get(name) != wanted:
                    continue
                if any(p in index.ancestors(path) and v == wanted for p, v in changed_roots.items()):
                    continue
                change(path, 'core', 'price', wanted, path)
                changed_roots[path] = wanted

    production, edges = [], defaultdict(set)
    for owner, path in index.units.items():
        data = index.effective(path)
        for (s, key), _ in data.items():
            if s == 'core' and re.fullmatch(r'builtFrom_\d+_name', key):
                for producer in unit_names(index.value(path, s, key)):
                    edges[producer].add(owner)
                    if owner in targets:
                        if (s, key[:-4] + 'price') in data:
                            errors.append(f'Unsupported builtFrom price: {owner} {key}')
                        production.append({'producer': producer, 'section': key, 'targets': [owner],
                                           'cost': 'unit core price'})
        sections = {s for s, _ in data}
        for section in sorted(sections):
            if data.get((section, '@copyFrom_skipThisSection'), ('false', path))[0].lower() == 'true':
                continue
            refs = []
            kind = 'menu'
            if section.startswith('canBuild_'):
                refs = unit_names(index.value(path, section, 'name'))
                price_key = 'price'
            elif section == 'core':
                # Legacy inline canBuild_N entries, including a possible price.
                for s, key in data:
                    if s == 'core' and re.fullmatch(r'canBuild_\d+_name', key):
                        refs2 = set(unit_names(index.value(path, s, key))) & targets.keys()
                        edges[owner].update(unit_names(index.value(path, s, key)))
                        if refs2:
                            inline_price = key[:-4] + 'price'
                            if (s, inline_price) in data:
                                errors.append(f'Unsupported inline production price: {owner} {inline_price}')
                            production.append({'producer': owner, 'section': key, 'targets': sorted(refs2), 'cost': 'unit core price'})
                continue
            elif section.startswith(('action_', 'hiddenAction_')):
                for key in ('produceUnits', 'spawnUnits', 'convertTo'):
                    refs.extend(unit_names(index.value(path, section, key)))
                price_key, kind = 'price', 'action'
            else:
                continue
            edges[owner].update(refs)
            matched = set(refs) & targets.keys()
            if not matched:
                continue
            if owner in targets and kind == 'action':
                # Conversion/reload actions have their own zero or incremental
                # cost. They must never acquire the full new purchase price.
                continue
            found = data.get((section, price_key))
            production.append({'producer': owner, 'section': section, 'targets': sorted(matched),
                               'cost': 'unit core price' if found is None else found[0]})
            if found is None and kind == 'menu':
                continue
            if len(matched) != 1 or len(refs) != 1 or found is None:
                errors.append(f'Unverified alternative production: {owner} [{section}]')
                continue
            name = next(iter(matched))
            aircraft = targets[name]
            amount = money_oil(index.price(path, section))
            allowed = {aircraft.old, aircraft.new}
            if name in approved:
                allowed.add(approved[name])
            if amount not in allowed:
                errors.append(f'Conflicting production price: {owner} [{section}]: {amount}')
            elif amount != aircraft.new and amount != approved.get(name):
                # A shared action needs all effective consumers checked too.
                source = found[1]
                if any((section, price_key) in index.effective(p)
                       and index.effective(p)[section, price_key][1] == source
                       and not (set(unit_names(index.value(p, section, 'name') or index.value(p, section, 'produceUnits')
                                               or index.value(p, section, 'spawnUnits') or index.value(p, section, 'convertTo'))) <= matched)
                       for p in index.units.values()):
                    errors.append(f'Shared production action has other targets: {owner} [{section}]')
                else:
                    change(source, section, price_key, aircraft.new, path)

    after = Index(root, edits)
    effective_prices, rows = [], []
    manifest_path = root / 'docs/arsenal_expansion/expansion-manifest.json'
    national = json.loads(manifest_path.read_text()) if manifest_path.exists() else {'units': [], 'nations': []}
    national_rows = {r['id'].lower(): r for r in national['units']}
    countries = {r['code']: r['name_ru'] for r in national.get('nations', [])}
    availability = defaultdict(list)
    for country in national.get('nations', []):
        seen, pending = set(), [country['hq']]
        while pending:
            name = pending.pop()
            if name in seen or name not in index.units:
                continue
            lock = index.value(index.units[name], 'core', 'builtFrom_1_isLocked')
            restriction = re.match(r"if numberOfUnitsInTeam\(withTag='([^']+)',lessThan=1\) or", lock)
            if name.startswith('ars_') and restriction and restriction[1] != country['tag']:
                continue
            seen.add(name)
            pending.extend(edges[name] - seen)
        for name in seen:
            availability[name].append(country['name_ru'])
    for name, path in index.units.items():
        old_data, new_data = index.effective(path), after.effective(path)
        for section, key in old_data.keys() | new_data.keys():
            old_value, new_value = index.value(path, section, key), after.value(path, section, key)
            if old_value == new_value:
                continue
            if key != 'price' or (section == 'core' and name not in targets):
                errors.append(f'Unrelated effective change: {name} [{section}] {key}')
            elif {k: v for k, v in resource_price(old_value).items() if k not in {'credits', 'oil'}} != {
                    k: v for k, v in resource_price(new_value).items() if k not in {'credits', 'oil'}}:
                errors.append(f'Other resource changed: {name} [{section}]')
            effective_prices.append({'id': name, 'section': section, 'key': key, 'before': old_value, 'after': new_value})
        if name not in targets:
            continue
        aircraft = targets[name]
        actual = money_oil(after.price(path))
        if actual != aircraft.new and actual != approved.get(name):
            errors.append(f'Planned effective price does not match XLSX: {name}')
        nation = national_rows.get(name, {}).get('nation')
        nation = countries.get(nation, nation) if nation else '; '.join(availability[name])
        if not nation:
            # Some unused technical states are unreachable from every HQ.
            # Use explicit national directory suffixes, never guess a country.
            codes = {code for p in index.ancestors(path) for code in countries
                     if re.search(r'(?:[ _])' + re.escape(code) + r'$', p.parent.name)}
            nation = '; '.join(countries[c] for c in sorted(codes)) or 'Не указана (служебная конфигурация)'
        source = after.effective(path)['core', 'price'][1].relative_to(root).as_posix()
        rows.append({'name': aircraft.name, 'id': after.value(path, 'core', 'name'), 'nation': nation,
                     'configuration': path.relative_to(root).as_posix(),
                     'old_money': aircraft.old[0], 'new_money': aircraft.new[0],
                     'old_oil': aircraft.old[1], 'new_oil': aircraft.new[1],
                     'price_source': source, 'match': origins[name],
                     'sheet': aircraft.sheet, 'row': aircraft.row, 'verification': 'PASS' if not errors else 'BLOCKED'})
    unknown = [name for name, path in index.units.items() if name not in targets
               and '/0_Units Air/' in path.as_posix() and not excluded(path)]
    changes = [{'file': p.relative_to(root).as_posix(), 'before_sha256': sha(index.raw[p]),
                'after_sha256': sha(edits[p]), 'fields': edit_fields[p]} for p in sorted(edits)]
    report = {'workbook_sha256': sha(workbook.read_bytes()), 'main_rows': len({a.row for a in main.values()}),
              'table_configurations': len(table), 'matched_configurations': len(targets),
              'national_copies': len(targets.keys() - table.keys()), 'changed_files': len(changes),
              'changes': changes, 'production': production, 'unmatched_table_ids': unmatched,
              'unmatched_aircraft': sorted(unknown), 'errors': sorted(set(errors)), 'aircraft': sorted(rows, key=lambda r: r['id'].lower())}
    return report, edits, effective_prices


def csv_bytes(rows):
    output = io.StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=list(rows[0]), lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode('utf-8-sig')


def apply_plan(root, report, edits, effective_prices):
    if report['errors'] or report['unmatched_table_ids']:
        raise ValueError('Conflicts/unmatched table IDs; refusing to apply any changes')
    manifest_path = root / MANIFEST
    if edits and manifest_path.exists():
        raise ValueError('Existing preservation manifest: review the changed workbook/configs before a new update')
    for row in report['changes']:
        if sha((root / row['file']).read_bytes()) != row['before_sha256']:
            raise ValueError(f"Concurrent modification: {row['file']}")
    for path, content in edits.items():
        path.write_bytes(content)
    if edits:
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps({'schema': 1, 'workbook_sha256': report['workbook_sha256'],
                                            'files': report['changes'], 'effective_prices': effective_prices},
                                           ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    destination = root / CSV
    content = csv_bytes(report['aircraft'])
    if not destination.exists() or destination.read_bytes() != content:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--xlsx', type=Path, help='default: ROOT/' + WORKBOOK.as_posix())
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true', help='read-only plan (default)')
    mode.add_argument('--apply', action='store_true', help='explicitly apply the validated plan')
    parser.add_argument('--report', type=Path, help='optional JSON report, including proposed changes')
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        report, edits, effective_prices = build_plan(root, args.xlsx or root / WORKBOOK)
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps({k: report[k] for k in ('main_rows', 'table_configurations', 'matched_configurations',
                                                'national_copies', 'changed_files', 'unmatched_table_ids',
                                                'unmatched_aircraft', 'errors')}, ensure_ascii=False, indent=2))
        for row in report['changes']:
            for field in row['fields']:
                print(f"{row['file']} [{field['section']}] {field['key']}: {field['before']} -> {field['after']}")
        if report['errors'] or report['unmatched_table_ids']:
            return 1
        if args.apply:
            apply_plan(root, report, edits, effective_prices)
            print('Applied; CSV and exact preservation manifest written.')
        else:
            print('Dry run; no game files changed.')
        return 0
    except (ValueError, KeyError, OSError, zipfile.BadZipFile, ET.ParseError) as error:
        print(f'Aircraft price update blocked: {error}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
