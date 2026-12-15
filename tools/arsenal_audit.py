"""ADD-ONLY arsenal inventory and preservation checks (not a game simulator).

Source inheritance, section inheritance and static macros are resolved for the
snapshot. The unmodified engine remains the authority for runtime predicates.
"""
from __future__ import annotations

import argparse
import ast
import gzip
import hashlib
import json
import re
import subprocess
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from modlib import (ROOT, entries, fields, reference_path, arsenal_original_bytes,
                    aircraft_original_effective, unit_update_manifest)

DOCS = ROOT / 'docs/arsenal_expansion'
BASE = DOCS / 'baseline.json.gz'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@lru_cache(None)
def inherited(path):
    own = fields(path)
    merged = {}
    # RW copies in declaration order: later parents override earlier parents.
    for ref in own.get('core', {}).get('copyFrom', '').split(','):
        if ref.strip():
            parent = reference_path(path, ref.strip(), ROOT).resolve()
            for section, values in inherited(parent).items():
                merged.setdefault(section, {}).update(values)
    for section, values in own.items():
        merged.setdefault(section, {}).update(values)
    return merged


def resolved(path):
    data = {s: dict(v) for s, v in inherited(path.resolve()).items()}
    # all-units.template is automatically loaded for every unit by the engine.
    if path.suffix == '.ini':
        base = inherited(ROOT / 'all-units.template')
        data = {s: dict(v) for s, v in base.items()} | {
            s: {**base.get(s, {}), **v} for s, v in data.items()}
    def section_values(s, seen=()):
        if s in seen:
            raise ValueError(f'Section cycle: {path} {seen} {s}')
        v = data[s]
        merged = {}
        for parent in v.get('@copyFromSection', '').split(','):
            if parent.strip():
                merged.update(section_values(parent.strip(), (*seen, s)))
        merged.update(v)
        return merged
    data = {s: section_values(s) for s in data}
    variables = {k[8:]: v for values in data.values() for k, v in values.items()
                 if k.startswith('@global ')}
    def macro(match, section):
        expression = match[1]
        scope = variables | {k[8:]: v for k, v in data[section].items() if k.startswith('@define ')}
        if expression in scope:
            return scope[expression]
        if re.fullmatch(r'\w+\.\w+', expression):
            s, k = expression.split('.')
            return data.get(s, {}).get(k, match[0])
        try:
            tree = ast.parse(expression, mode='eval')
            allowed = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Name, ast.Load,
                       ast.Constant, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub, ast.UAdd)
            if any(not isinstance(node, allowed) for node in ast.walk(tree)):
                return match[0]
            numeric = {k: float(v) for k, v in scope.items()
                       if re.fullmatch(r'-?\d+(?:\.\d+)?', v)}
            return format(eval(compile(tree, '<static macro>', 'eval'), {'__builtins__': {}}, numeric), 'g')
        except (ValueError, SyntaxError, NameError, TypeError, ZeroDivisionError):
            return match[0]
    return {s: {k: re.sub(r'\$\{([^}]+)}', lambda m: macro(m, s), v) for k, v in values.items()}
            for s, values in data.items()}


def unit_names(value):
    # Commas inside spawn parameters do not delimit units.
    result, depth, start = [], 0, 0
    for i, char in enumerate(value + ','):
        if char == '(':
            depth += 1
        elif char == ')':
            depth -= 1
        elif char == ',' and depth == 0:
            name = value[start:i].split('(')[0].split('*')[0].strip()
            if name and name.lower() not in {'none', 'setrally', 'reclaim', 'repair'}:
                result.append(name.lower())
            start = i + 1
    return result


@lru_cache(None)
def unit_defaults():
    return resolved(ROOT / 'all-units.template')


def effective_overrides(data):
    defaults = unit_defaults()
    # Historical comparisons pass a normalized unit. Match its reviewed global
    # constants when omitting defaults, without changing ordinary current reports.
    reviewed_globals = unit_update_manifest()['globals']
    if reviewed_globals and all(data.get('core', {}).get(key) == row['before']
                                for key, row in reviewed_globals.items()):
        defaults = aircraft_original_effective(defaults)
    return {s: {k: v for k, v in values.items() if defaults.get(s, {}).get(k) != v}
            for s, values in data.items() if not s.startswith('canBuild_arsenal_')
            and any(defaults.get(s, {}).get(k) != v for k, v in values.items())}


class Inventory:
    def __init__(self):
        self.data, self.paths = {}, {}
        for path in sorted([*ROOT.glob('Factions/**/*.ini'), *ROOT.glob('choser/**/*.ini')]):
            raw = fields(path)
            if raw.get('core', {}).get('dont_load', '').lower() == 'true':
                continue
            data = resolved(path)
            name = data.get('core', {}).get('name')
            if not name:
                continue
            if name.lower() in self.data:
                raise ValueError(f'Duplicate ID {name}: {path}, {self.paths[name.lower()]}')
            self.paths[name.lower()] = path.relative_to(ROOT).as_posix()
            self.data[name.lower()] = data
        self.edges = defaultdict(set)
        self.menus = defaultdict(set)
        for name, data in self.data.items():
            for section, values in data.items():
                if values.get('@copyFrom_skipThisSection') == 'true':
                    continue
                for key, value in values.items():
                    if section == 'core' and re.fullmatch(r'builtFrom_\d+_name', key):
                        for producer in unit_names(value):
                            self.menus[producer].add(name)
                    if ((section == 'core' and re.fullmatch(r'canBuild_\d+_name', key))
                            or (section.startswith('canBuild_') and key == 'name')):
                        self.menus[name].update(unit_names(value))
                    if section.startswith('action_') and key in {'convertTo', 'spawnUnits', 'produceUnits'}:
                        self.edges[name].update(unit_names(value))
            self.edges[name].update(self.menus[name])
        for name, menu in self.menus.items():
            self.edges[name].update(menu)
        chooser = self.data['factionchooser']
        self.nations = []
        for section, values in chooser.items():
            if section.startswith('action_') and 'convertTo' in values:
                self.nations.append({'hq': values['convertTo'].strip().lower(),
                                     'name': values['text'], 'name_ru': values['text_ru']})

    def reachable(self, start):
        seen, pending = set(), [start]
        national_tags = {t.strip() for t in self.data[start]['core'].get('tags', '').split(',')}
        while pending:
            name = pending.pop()
            if name not in seen and name in self.data:
                # New builtFrom options on existing shared drone airstrips have
                # an explicit recipient lock. Other dynamic prerequisites remain
                # the native engine's responsibility.
                lock = self.data[name]['core'].get('builtFrom_1_isLocked', '')
                country = re.match(r"if numberOfUnitsInTeam\(withTag='([^']+)',lessThan=1\) or", lock)
                if name.startswith('ars_') and country and country[1] not in national_tags:
                    continue
                seen.add(name)
                pending.extend(self.edges[name] - seen)
        return seen

    def roster(self, nation):
        reach = self.reachable(nation['hq'])
        def category(folder):
            return sorted(n for n in reach if folder in self.paths[n]
                          or folder in self.data[n]['core'].get('copyFrom', ''))
        normal = category('/2b_factory/')
        modern = category('/2c_modern_factory/')
        radar = sorted(n for n in reach if 'bmdRadar' in {t.strip() for t in self.data[n]['core'].get('tags', '').split(',')})
        bmd = sorted(n for n in reach if 'missileDefense' in {t.strip() for t in self.data[n]['core'].get('tags', '').split(',')})
        buildings = sorted(n for n in reach if self.data[n]['core'].get('isBuilding', 'false').lower() == 'true')
        return {**nation, 'reachable': sorted(reach),
                'units': sorted(reach - set(buildings)), 'buildings': buildings,
                'factory': {n: sorted(self.menus[n]) for n in normal},
                'modern_factory': {n: sorted(self.menus[n]) for n in modern},
                'bmd': bmd, 'radar': radar,
                'spaa': category('/5c_spaa/'), 'spa': category('/5a_spa/'), 'mlrs': category('/5b_mlrs/')}

    def report(self):
        return [self.roster(nation) for nation in self.nations]


def snapshot():
    if BASE.exists():
        raise SystemExit('Baseline already exists; refusing to overwrite it')
    tracked = subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT).decode().split('\0')
    inv = Inventory()
    data = {'schema': 2, 'commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT).decode().strip(),
            'branch': subprocess.check_output(['git', 'branch', '--show-current'], cwd=ROOT).decode().strip(),
            'files': {p: sha(ROOT / p) for p in tracked if p},
            'configurations': {p.relative_to(ROOT).as_posix(): resolved(p) for p in sorted([
                ROOT / 'all-units.template', *ROOT.glob('config/*.template'), *ROOT.glob('generic/*.template'),
                *ROOT.glob('Factions/**/*.template')])},
            'unit_paths': inv.paths, 'unit_effective': {n: effective_overrides(d) for n, d in inv.data.items()},
            'menus': {n: sorted(v) for n, v in inv.menus.items()}, 'nations': inv.report()}
    DOCS.mkdir(parents=True, exist_ok=True)
    BASE.write_bytes(gzip.compress(json.dumps(data, ensure_ascii=False, sort_keys=True).encode(), mtime=0))
    (DOCS / 'baseline-summary.json').write_text(json.dumps({
        'commit': data['commit'], 'branch': data['branch'], 'files': len(data['files']),
        'units': len(data['unit_paths']), 'nations': data['nations'], 'baseline_sha256': sha(BASE)},
        ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: data[k] for k in ('commit', 'branch')}, ensure_ascii=False))
    print(f"Snapshot: {len(data['files'])} files, {len(inv.data)} IDs, {len(inv.nations)} nations")


def verify():
    old = json.loads(gzip.decompress(BASE.read_bytes()))
    inv = Inventory()
    missing = [p for p in old['files'] if not (ROOT / p).is_file()]
    changed = [p for p, h in old['files'].items() if (ROOT / p).is_file() and sha(ROOT / p) != h]
    production_only = [p for p in changed if hashlib.sha256(arsenal_original_bytes(ROOT / p)).hexdigest() == old['files'][p]]
    game_changed = [p for p in changed if p not in production_only and (p.startswith(('Factions/', 'generic/', 'config/', 'choser/', 'common/', 'sounds/'))
                    or p == 'all-units.template')]
    units_removed = sorted(old['unit_paths'].keys() - inv.paths.keys())
    stats_changed = [n for n, d in old['unit_effective'].items() if n not in inv.data or
                     effective_overrides(aircraft_original_effective(inv.data[n])) != d]
    menus_removed = {n: sorted(set(options) - inv.menus[n]) for n, options in old['menus'].items()
                     if set(options) - inv.menus[n]}
    result = {'removed_files': missing, 'changed_original_game_files': game_changed,
              'production_only_appendices': production_only,
              'changed_tooling_or_docs': sorted(set(changed) - set(game_changed) - set(production_only)),
              'removed_units': units_removed, 'changed_old_effective_configs': stats_changed,
              'removed_build_options': menus_removed,
              'added_ids': len(inv.data) - len(old['unit_paths'])}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    (DOCS / 'regression.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    return not any((missing, game_changed, units_removed, stats_changed, menus_removed))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['snapshot', 'inventory', 'verify'])
    args = parser.parse_args()
    if args.command == 'snapshot':
        snapshot()
    elif args.command == 'inventory':
        print(json.dumps(Inventory().report(), ensure_ascii=False, indent=2))
    elif not verify():
        raise SystemExit(1)
