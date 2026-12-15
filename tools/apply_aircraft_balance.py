#!/usr/bin/env python3
"""Transfer cached aircraft balance values from XLSX, preserving every price.

No formula evaluation or balance calculation. Dry-run is read-only. Apply first
validates an in-memory overlay, then records exact originals and all unit costs.
The manifest makes verification and subsequent runs independent of Git state.
Requires openpyxl; uses the existing modlib/price inheritance implementation.
"""
from __future__ import annotations

import argparse
import base64
import csv
import gzip
import hashlib
import io
import json
import math
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path

from modlib import ROOT, entries, aviation_price_manifest
from update_aircraft_prices import Index, excluded, patch_field, sha

WORKBOOK = Path('Tables/World_At_War_Reload_Aircraft_Balance_600.xlsx')
MANIFEST = Path('docs/balance/aircraft-balance-changes.json.gz')
REPORT = Path('docs/balance/AIRCRAFT_BALANCE_600_REPORT.md')
CSV = Path('docs/balance/aircraft_balance_applied.csv')
HELPERS = {
    'harpoon_air_fighter_600': (Decimal('52.5'), Decimal('43.75'), 4),
    'harpoon_air_attacker_600': (Decimal('60'), Decimal('50'), 1),
}
HELPER_DIR = Path('Factions/0_Neutral/harpoon')
# One-based workbook column numbers: old, cached new, engine section/key.
SCALARS = (
    (10, 11, 'core', 'maxHp'),
    (18, 19, 'movement', 'moveSpeed'),
    (20, 21, 'movement', 'moveAccelerationSpeed'),
    (22, 23, 'movement', 'maxTurnSpeed'),
    (24, 25, 'core', 'energyMax'),
    (26, 27, 'core', 'energyRegen'),
    (28, 29, 'attack', 'maxAttackRange'),
    (30, 31, 'core', 'fogOfWarSightRange'),
    (38, 39, 'core', 'maxTransportingUnits'),
)
UNCHANGED = ((42, 'core', 'selfRegenRate'), (43, 'movement', 'turnAcceleration'),
             (44, 'movement', 'moveDecelerationSpeed'))


def number(value, where='number'):
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError(f'{where}: numeric cached value required: {value!r}')
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError(f'{where}: non-finite value')
    # XLSX contains binary floating point tails, e.g. 2.6449999999999996.
    # Fifteen significant digits recover its stored spreadsheet precision.
    return Decimal(format(result, '.15g')).normalize()


def fmt(value):
    if isinstance(value, (Decimal, int, float)):
        return format(Decimal(str(value)).normalize(), 'f')
    return str(value)


def decimal(value, default=None):
    if value == '' and default is not None:
        return Decimal(default)
    try:
        return number(Decimal(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f'Unresolved/non-numeric INI value: {value!r}') from None


def equal(actual, wanted):
    try:
        return decimal(actual) == decimal(wanted)
    except ValueError:
        return actual == wanted


def table(workbook):
    import openpyxl
    cached = openpyxl.load_workbook(workbook, data_only=True, read_only=False)
    formulas = openpyxl.load_workbook(workbook, data_only=False, read_only=True)
    expected = ['Правила', 'Самолёты', 'Вооружение', 'Методика']
    if cached.sheetnames != expected:
        raise ValueError(f'Unexpected workbook sheets: {cached.sheetnames}')
    # Read every sheet, including methodology/rules; never apply their factors.
    sheets = {s.title: [tuple(c for c in r) for r in s.iter_rows(values_only=True)]
              for s in cached}
    for sheet in formulas:
        for row in sheet.iter_rows():
            for cell in row:
                if (cell.data_type == 'f' and sheet.title in ('Самолёты','Вооружение')
                        and not (sheet.title=='Самолёты' and cell.column in (6,7,8,9))
                        and sheets[sheet.title][cell.row-1][cell.column-1] is None
                        and cached[sheet.title][cell.coordinate].data_type != 'str'):
                    raise ValueError(f'{sheet.title}!{cell.coordinate}: missing formula cache')
    headers = {'Самолёты': {2: 'ID', 11: 'HP новое', 19: 'Скорость новая',
                           25: 'Энергия новая', 33: 'Топливо новое', 46: 'Исходник'},
               'Вооружение': {2: 'ID', 5: 'Оружие (turret)', 7: 'Снаряд',
                              11: 'Прямой урон · новый', 24: 'Исходник'}}
    for s, columns in headers.items():
        for col, header in columns.items():
            if sheets[s][3][col-1] != header:
                raise ValueError(f'Changed workbook schema: {s} column {col}')
    aircraft, weapons = {}, defaultdict(list)
    for rowno, values in enumerate(sheets['Самолёты'][4:], 5):
        row = dict(enumerate(values, 1))
        if not row[2]:
            continue
        name = str(row[2]).lower()
        if name in aircraft:
            raise ValueError(f'Ambiguous workbook aircraft ID: {name}')
        for old, new, _, _ in SCALARS:
            for col in (old, new):
                if row[col] is not None:
                    row[col] = number(row[col], f'Самолёты row {rowno} column {col}')
        for col in (12,13,14,15,16,17,32,33,34,35,36,37,40,41,42,43,44):
            if row[col] is not None:
                row[col] = number(row[col], f'Самолёты row {rowno} column {col}')
        row['row'] = rowno
        aircraft[name] = row
    for rowno, values in enumerate(sheets['Вооружение'][4:], 5):
        row = dict(enumerate(values, 1))
        if not row[2]:
            continue
        name = str(row[2]).lower()
        if name not in aircraft:
            raise ValueError(f'Weapon without aircraft: {name}')
        if row[6] != 'projectile':
            raise ValueError(f'Unsupported weapon slot: {name} {row[6]}')
        for col in range(10, 19):
            if row[col] is not None:
                row[col] = number(row[col], f'Вооружение row {rowno} column {col}')
        row['row'] = rowno
        weapons[name].append(row)
    cached.close()
    formulas.close()
    if not aircraft or not weapons:
        raise ValueError('Empty balance workbook')
    return aircraft, weapons, sheets


class BalanceIndex(Index):
    def __init__(self, root, overrides=None, full=True):
        super().__init__(root, overrides)
        if full:
            self.needed = {identity for own in self.own.values() for identity in own}
        else:
            self.needed |= {identity for own in self.own.values() for identity in own
                            if is_cost(*identity)}
            while True:
                extra={(m[1],m[2]) for own in self.own.values()
                       for identity,(v,_) in own.items() if identity in self.needed
                       for m in re.finditer(r'\$\{(\w+)\.(\w+)}',v)}
                if extra<=self.needed: break
                self.needed.update(extra)
        self.cache.clear()
        self.effective_cache.clear()
        self.turret_cache = {}

    def effective(self, path):
        # Index.__init__ calls this before the additional cache exists.
        if not hasattr(self, 'turret_cache'):
            return super().effective(path)
        if path not in self.turret_cache:
            raw = super().effective(path)
            result = dict(raw)
            sections = {s.lower(): s for s, _ in raw}
            cache = {}
            def turret(name, chain=()):
                name = sections.get(name.lower(), name)
                if name in chain:
                    raise ValueError(f'turret.copyFrom cycle: {path} {name}')
                if name not in cache:
                    own = {k: v for (s,k),v in raw.items() if s == name}
                    parent = own.get('copyFrom', ('', path))[0]
                    inherited = turret('turret_' + parent, (*chain, name)) if parent else {}
                    cache[name] = dict(inherited) | own
                return cache[name]
            for s in sections.values():
                if s.startswith('turret_'):
                    result.update({(s,k):v for k,v in turret(s).items()})
            self.turret_cache[path] = result
        return self.turret_cache[path]

    def section(self, path, name):
        names = {s.lower():s for s,_ in self.effective(path)}
        if name.lower() not in names:
            raise ValueError(f'Missing section: {path} [{name}]')
        return names[name.lower()]

    def update(self, path, content):
        self.raw[path] = content
        self.own[path] = {(s,k):(v,path) for s,k,v,_ in entries(path, content)[0]}
        self.needed.update(self.own[path])
        # Only descendants can observe this change. Avoid caching stale values.
        affected = {p for p in self.cache.keys() | self.effective_cache.keys() | self.turret_cache.keys()
                    if path in self.ancestors(p)}
        for p in affected:
            self.cache.pop(p, None)
            self.effective_cache.pop(p, None)
            self.turret_cache.pop(p, None)


def is_cost(section, key):
    lower = key.lower()
    return ('price' in lower or 'cost' in lower or
            lower.startswith('borrowresources'))


def prices(index):
    return {name: {s + '.' + k: index.value(path,s,k)
                   for s,k in index.effective(path) if is_cost(s,k)}
            for name,path in sorted(index.units.items())}


def mapping(index, aircraft):
    missing = set(aircraft) - index.units.keys()
    if missing:
        raise ValueError(f'Unmatched workbook IDs: {sorted(missing)}')
    result = {n:n for n in aircraft}
    paths = {index.units[n]:n for n in aircraft}
    for name,path in index.units.items():
        if name in result or excluded(path) or name in HELPERS:
            continue
        ancestors = index.ancestors(path)
        choices = [p for p in paths if p in ancestors]
        if not choices or any(excluded(p) for p in ancestors):
            continue
        nearest = [p for p in choices if not any(p != q and p in index.ancestors(q) for q in choices)]
        if len(nearest) != 1:
            raise ValueError(f'Ambiguous national/state match: {name}: {nearest}')
        result[name] = paths[nearest[0]]
    return result


def patch(content, path, section, key, value):
    if section not in {s for s,_,_,_ in entries(path, content)[0]}:
        eol = b'\r\n' if b'\r\n' in content else b'\n'
        if not content.endswith((b'\n', b'\r')):
            content += eol
        return content + eol + f'[{section}]'.encode() + eol + f'{key}: {value}'.encode() + eol
    return patch_field(content, path, section, key, value)[0]


def replace_resource(value, resource, amount):
    expression = rf'(\b{resource}\s*=\s*)-?\d+(?:\.\d+)?'
    result, count = re.subn(expression, lambda m:m[1] + fmt(amount), value)
    if count != 1:
        raise ValueError(f'Expected exactly one {resource} amount: {value}')
    return result


def thresholds(value, resource, ratio):
    # Only relative fill-level predicates. Absolute emergency predicates never
    # reach this function; the selected sections are explicit below.
    expression = rf"(type\s*=\s*['\"]{resource}['\"]\s*,\s*(?:lessThan|greaterThan)\s*=\s*)(\d+(?:\.\d+)?)"
    result, count = re.subn(expression, lambda m:m[1] + fmt(Decimal(m[2])*ratio), value)
    if not count:
        raise ValueError(f'No {resource} threshold: {value}')
    return result


def desired(index, path, row, weapon_rows, original=None):
    """All expected runtime fields, not just changed ones; no economic fields."""
    want, metrics = {}, []
    def put(s,k,v,source):
        v = fmt(v)
        if (s,k) in want and not equal(want[s,k],v):
            raise ValueError(f'Conflicting worksheet targets: {path} {s}.{k}')
        want[s,k] = v
        metrics.append((s,k,v,source))
    for old,new,s,k in SCALARS:
        if row[new] is not None:
            put(s,k,row[new],f'Самолёты!{row["row"]}:{new}')
    for col,s,k in UNCHANGED:
        if row[col] is not None:
            # Keep unchanged characteristics in the verification contract.
            put(s,k,row[col],f'Самолёты!{row["row"]}:{col} (без изменений)')
    baseline = original or index
    for old,new,s,resource in ((32,33,'hiddenAction_fuelcreated','localfuel'),
                               (34,35,'hiddenAction_refuelairstrip','localfuel'),
                               (36,37,'hiddenAction_createdflares','localflares')):
        if row[new] is not None:
            value = baseline.value(path,s,'addResources')
            put(s,'addResources',replace_resource(value,resource,row[new]),f'Самолёты!{row["row"]}:{new}')
    if row[35] is not None and baseline.value(path,'hiddenAction_refueltankernear','addResources'):
        s='hiddenAction_refueltankernear'
        put(s,'addResources',replace_resource(baseline.value(path,s,'addResources'),'localfuel',row[35]),'дозаправка от танкера')
    if row[33] is not None:
        ratio=row[33]/row[32]
        for s,k in (('hiddenAction_refuelairstrip','requireConditional'),
                    ('hiddenAction_refueltankernear','requireConditional'),
                    ('hiddenAction_fuelhalf','autoTrigger'),
                    ('hiddenAction_tankerdisconnect','autoTrigger')):
            value=baseline.value(path,s,k)
            if value and 'localfuel' in value:
                put(s,k,thresholds(value,'localfuel',ratio),'относительный порог топлива')
        for s,k in baseline.effective(path):
            if s.startswith('decal_fuel') and k=='isVisible':
                put(s,k,thresholds(baseline.value(path,s,k),'localfuel',ratio),'индикатор топлива')
    if row[37] is not None:
        for k in ('autoTrigger','requireConditional'):
            s='hiddenAction_reloadflare'
            value=baseline.value(path,s,k)
            if value:
                put(s,k,thresholds(value,'localflares',row[37]/row[36]),'порог пополнения ловушек')
    if row[41] is not None:
        for s,k in baseline.effective(path):
            if s.startswith('turret_') and k=='interceptProjectiles_andUnderDistance':
                put(s,k,row[41],f'Самолёты!{row["row"]}:41')
    damage = {}
    for w in weapon_rows:
        turret = index.section(path,str(w[5]))
        projectile = index.value(path,turret,'projectile') or '1'
        if projectile.lower() != str(w[7]).lower():
            raise ValueError(f'Weapon mapping changed: {path} {turret}: {projectile} != {w[7]}')
        if w[17] is not None:
            # With no local limiter, the workbook range is the attack range.
            if baseline.value(path,turret,'limitingRange'):
                put(turret,'limitingRange',w[17],f'Вооружение!{w["row"]}:17')
            elif row[29] != w[17]:
                raise ValueError(f'Unsupported range mapping: {path} {turret}')
        if projectile.lower() == 'harpoon':
            helper = 'harpoon_air_fighter_600' if w[11] == Decimal('52.5') else 'harpoon_air_attacker_600'
            if (w[11],w[13]) != HELPERS[helper][:2] or w[15] != 20:
                raise ValueError(f'Unsupported Harpoon target: {w}')
            put(index.section(path,'projectile_harpoon'),'spawnUnit',helper,'разрешённая отдельная цепочка Harpoon')
            continue
        section=index.section(path,'projectile_'+projectile)
        for col,key in ((11,'directDamage'),(13,'areaDamage'),(15,'areaRadius')):
            if w[col] is not None:
                identity=(section,key)
                if identity in damage and damage[identity] != w[col]:
                    raise ValueError(f'Conflicting projectile values: {path} {identity}')
                damage[identity]=w[col]
    denominator=1
    for (s,k),v in damage.items():
        if k != 'areaRadius':
            denominator=math.lcm(denominator,Fraction(v).denominator)
        elif v != int(v):
            raise ValueError(f'Unsupported fractional integer radius: {path} {v}')
    if denominator not in (1,2,4):
        raise ValueError(f'Unsupported exact damage denominator: {denominator}')
    put('attack','shootDamageMultiplier',Decimal(1)/denominator,'точное целочисленное представление урона')
    # Compensate every used projectile, including unchanged guns/alternate slots.
    used = {s for s,k in damage if k != 'areaRadius'}
    for s,k in baseline.effective(path):
        if s.startswith('turret_') and k in ('projectile','altProjectile'):
            ref=baseline.value(path,s,k)
            if ref and ref.lower() not in ('none','harpoon'):
                used.add(index.section(path,'projectile_'+ref))
    for s in sorted(used):
        for k in ('directDamage','areaDamage'):
            raw=baseline.value(path,s,k)
            if raw or (s,k) in damage:
                target=damage.get((s,k),decimal(raw,'0'))
                numerator=target*denominator
                if numerator != int(numerator):
                    raise ValueError(f'Non-integer damage numerator: {path} {s}.{k}')
                put(s,k,int(numerator),'Вооружение; числитель ×'+str(denominator))
    for (s,k),v in damage.items():
        if k=='areaRadius':
            put(s,k,v,'Вооружение; радиус в единицах движка')
    return want, metrics


def source_snapshot(index,path):
    """Exactly the historical arsenal_audit.resolved view (no turret.copyFrom)."""
    import ast
    raw=Index.effective(index,path)
    data=defaultdict(dict)
    for (s,k),(v,_) in raw.items():
        data[s][k]=v
    variables={k[8:]:v for values in data.values() for k,v in values.items() if k.startswith('@global ')}
    def macro(match,section):
        expression=match[1]
        scope=variables | {k[8:]:v for k,v in data[section].items() if k.startswith('@define ')}
        if expression in scope:
            return scope[expression]
        if re.fullmatch(r'\w+\.\w+',expression):
            s,k=expression.split('.')
            return data.get(s,{}).get(k,match[0])
        try:
            tree=ast.parse(expression,mode='eval')
            allowed=(ast.Expression,ast.BinOp,ast.UnaryOp,ast.Name,ast.Load,ast.Constant,
                     ast.Add,ast.Sub,ast.Mult,ast.Div,ast.USub,ast.UAdd)
            if any(not isinstance(node,allowed) for node in ast.walk(tree)):
                return match[0]
            numeric={k:float(v) for k,v in scope.items() if re.fullmatch(r'-?\d+(?:\.\d+)?',v)}
            return format(eval(compile(tree,'<static macro>','eval'),{'__builtins__':{}},numeric),'g')
        except (ValueError,SyntaxError,NameError,TypeError,ZeroDivisionError):
            return match[0]
    return {s:{k:re.sub(r'\$\{([^}]+)}',lambda m:macro(m,s),v) for k,v in values.items()}
            for s,values in data.items()}


def game_files(root):
    paths=[]
    for directory in ('Factions','generic','config','choser','common','NATO_simbols','sounds','soundtrack'):
        if (root/directory).exists():
            paths.extend(p for p in (root/directory).rglob('*') if p.is_file())
    paths.extend(p for p in root.iterdir() if p.is_file() and p.suffix in ('.template','.ini','.png','.ogg','.txt'))
    return {p.relative_to(root).as_posix():sha(p.read_bytes()) for p in sorted(set(paths))}


def load_manifest(root):
    path=root/MANIFEST
    if not path.exists():
        return None
    result=json.loads(gzip.decompress(path.read_bytes()))
    if result.get('schema')!=1:
        raise ValueError('Unsupported balance manifest')
    for row in result['files']:
        raw=base64.b64decode(row['before_base64'],validate=True)
        if sha(raw)!=row['before_sha256']:
            raise ValueError(f'Corrupt original bytes: {row["file"]}')
    return result


def original_index(root,manifest):
    overrides={root/r['file']:base64.b64decode(r['before_base64']) for r in manifest['files']}
    return BalanceIndex(root,overrides)


def validate_original(index, aircraft, weapons, matches):
    """Reject a stale/mismatched source rather than silently inventing mappings."""
    for name,source in matches.items():
        path=index.units[name]; row=aircraft[source]
        if name==source:
            from urllib.parse import unquote
            match=re.search(r'/blob/[^/]+/(.+)$',str(row[46]))
            if not match or unquote(match[1])!=path.relative_to(index.root).as_posix():
                raise ValueError(f'Stale workbook source path: {name}: {row[46]}')
        for col,s,k in UNCHANGED:
            if row[col] is not None and decimal(index.value(path,s,k),'0')!=row[col]:
                raise ValueError(f'Unchanged source field mismatch: {name} {s}.{k}')
        for col,section,resource in ((32,'hiddenAction_fuelcreated','localfuel'),
                                     (34,'hiddenAction_refuelairstrip','localfuel'),
                                     (36,'hiddenAction_createdflares','localflares')):
            if row[col] is not None:
                value=index.value(path,section,'addResources')
                match=re.search(rf'\b{resource}\s*=\s*(-?\d+(?:\.\d+)?)',value)
                if not match or Decimal(match[1])!=row[col]:
                    raise ValueError(f'Original resource mismatch: {name} {section}: {value}')
        if row[40] is not None:
            actual=[decimal(index.value(path,s,k)) for s,k in index.effective(path)
                    if s.startswith('turret_') and k=='interceptProjectiles_andUnderDistance']
            if not actual or any(v!=row[40] for v in actual):
                raise ValueError(f'Original EW radius mismatch: {name}')
        tanker_refill=index.value(path,'hiddenAction_refueltankernear','addResources')
        if row[34] is not None and tanker_refill:
            match=re.search(r'\blocalfuel\s*=\s*(-?\d+(?:\.\d+)?)',tanker_refill)
            if not match or Decimal(match[1])!=row[34]:
                raise ValueError(f'Original tanker refill mismatch: {name}: {tanker_refill}')
        for old,new,s,k in SCALARS:
            if row[old] is not None:
                actual=decimal(index.value(path,s,k),'0')
                if actual!=row[old]:
                    raise ValueError(f'Original scalar mismatch: {name} {s}.{k}: {actual} != {row[old]}')
        for w in weapons[source]:
            from urllib.parse import unquote
            match=re.search(r'/blob/[^/]+/(.+)$',str(w[24]))
            if not match or unquote(match[1])!=index.units[source].relative_to(index.root).as_posix():
                raise ValueError(f'Stale weapon source path: {source}: {w[24]}')
            turret=index.section(path,str(w[5])); ref=str(w[7])
            section=index.section(path,'projectile_'+ref)
            if ref.lower()=='harpoon':
                section=index.section(path,'projectile_harpoondamage')
            for col,k in ((10,'directDamage'),(12,'areaDamage'),(14,'areaRadius')):
                if w[col] is not None:
                    actual=decimal(index.value(path,section,k),'0')
                    if actual!=w[col]:
                        raise ValueError(f'Original weapon mismatch: {name} {ref}.{k}: {actual} != {w[col]}')
            actual=decimal(index.value(path,turret,'limitingRange') or index.value(path,'attack','maxAttackRange'))
            if w[16] is not None and actual!=w[16]:
                raise ValueError(f'Original weapon range mismatch: {name} {turret}: {actual} != {w[16]}')
        for old,new,col in ((12,13,11),(14,15,13),(16,17,15)):
            values=[w[col] for w in weapons[source] if w[col] is not None
                    and (col!=15 or w[8]=='Бомба')]
            if row[new] is not None and (not values or max(values)!=row[new]):
                raise ValueError(f'Workbook analytical maximum disagrees with slots: {source} column {new}')


def make_plan(root,workbook):
    aircraft,weapons,sheets=table(workbook)
    manifest=load_manifest(root)
    if manifest and manifest['workbook_sha256']!=sha(workbook.read_bytes()):
        raise ValueError('Workbook differs from the applied balance; explicit review required')
    index=BalanceIndex(root)
    origin=original_index(root,manifest) if manifest else index
    matches=mapping(index,aircraft)
    validate_original(origin,aircraft,weapons,matches)
    wanted,metrics={},{}
    for name,source in matches.items():
        p=index.units[name]
        wanted[name],metrics[name]=desired(index,p,aircraft[source],weapons[source],origin)
    edits={}
    for name in sorted(matches,key=lambda n:len(index.ancestors(index.units[n]))):
        p=index.units[name]
        content=index.raw[p]
        for (s,k),v in wanted[name].items():
            current=index.value(p,s,k)
            # Missing multiplier is the engine default1, no gratuitous field.
            if k=='shootDamageMultiplier' and not current:
                current='1'
            if not equal(current,v):
                if (s,k) in {(s,k) for _,s,k in UNCHANGED}:
                    raise ValueError(f'Unchanged worksheet field drifted: {p} {s}.{k}')
                content=patch(content,p,s,k,v)
        if content!=index.raw[p]:
            edits[p]=content
            index.update(p,content)
    helpers={}
    for name,(direct,area,denom) in HELPERS.items():
        path=root/HELPER_DIR/(name+'.ini')
        content=(f'[core]\ncopyFrom: harpoon.ini\nname: {name}\n\n'
                 f'[attack]\nshootDamageMultiplier: {fmt(Decimal(1)/denom)}\n\n'
                 f'[projectile_harpoondamage]\ndirectDamage: {fmt(direct*denom)}\n'
                 f'areaDamage: {fmt(area*denom)}\nareaRadius: 20\n').encode()
        if path.exists() and path.read_bytes()!=content:
            raise ValueError(f'Conflicting service configuration: {path}')
        if not path.exists():
            helpers[path]=content
    return {'root':root,'workbook':workbook,'aircraft':aircraft,'weapons':weapons,'sheets':sheets,
            'matches':matches,'wanted':wanted,'metrics':metrics,'edits':edits,'helpers':helpers,
            'manifest':manifest,'index':index,'origin':origin}


def verify_values(plan):
    idx=plan['index']
    errors=[]
    checks=0
    for name,values in plan['wanted'].items():
        p=idx.units[name]
        for (s,k),v in values.items():
            actual=idx.value(p,s,k)
            if not actual and k=='shootDamageMultiplier': actual='1'
            checks+=1
            if not equal(actual,v): errors.append(f'{name} {s}.{k}: {actual!r} != {v!r}')
    if errors: raise ValueError('Balance verification failed:\n'+'\n'.join(errors[:25]))
    return checks


def preservation(root,manifest):
    updated=aviation_price_manifest(root)
    idx=BalanceIndex(root,full=False)
    current=prices(idx)
    # Allow only the exact reviewed aviation price update, restoring its old
    # values before enforcing the historical zero-cost-change contract.
    for row in updated['effective_prices']:
        name=row['id']; key=row['section']+'.'+row['key']
        actual=current.get(name,{}).get(key)
        if actual!=row['after']:
            raise ValueError(f'Aviation price preservation failed: {name} {key}: {actual!r} != {row["after"]!r}')
        current[name][key]=row['before']
    before=manifest['prices']
    changed=[n for n in before if current.get(n)!=before[n]]
    extra=set(current)-set(before)
    missing=set(before)-set(current)
    if changed or missing or extra!=set(HELPERS):
        raise ValueError(f'Cost/unit preservation failed: changed={changed[:10]} missing={sorted(missing)} extra={sorted(extra)}')
    current_files=game_files(root)
    edited={r['file']:r for r in manifest['files']}
    revised={r['file']:r for r in updated['files']}
    errors=[]
    for path,before_sha in manifest['game_files'].items():
        expected=edited[path]['after_sha256'] if path in edited else before_sha
        if path in revised:
            previous=edited[path]['after_sha256'] if path in edited else before_sha
            if previous!=revised[path]['before_sha256']:
                raise ValueError(f'Aviation price before SHA differs from previous state: {path}')
            expected=revised[path]['after_sha256']
        if current_files.get(path)!=expected:
            errors.append(path)
    extra_files=set(current_files)-set(manifest['game_files'])
    if errors or extra_files!=set(manifest['new_configs']):
        raise ValueError(f'Scope preservation failed: changed/missing={errors[:10]}, new={sorted(extra_files)}')
    # This proves that every non-aircraft inherits identical original files:
    # no modified file may be an ancestor of an unrelated pre-existing unit.
    revised_units={r['id'] for r in updated['effective_prices']}
    for name,path in idx.units.items():
        if name in manifest['matches'] or name in HELPERS: continue
        touched={p.relative_to(root).as_posix() for p in idx.ancestors(path)} & (edited.keys() | revised.keys())
        old_touched=touched & edited.keys()
        new_touched=touched & revised.keys()
        if old_touched or (new_touched and name not in revised_units):
            raise ValueError(f'Unrelated unit inherits modified aircraft: {name}: {touched}')
    return len(before)


def capture_manifest(plan,baseline_prices,baseline_files):
    root=plan['root']; before=plan['origin']; after=plan['index']
    files=[]
    for path,content in sorted(plan['edits'].items()):
        old=path.read_bytes()
        a={(s,k):v for s,k,v,_ in entries(path,old)[0]}
        b={(s,k):v for s,k,v,_ in entries(path,content)[0]}
        fields=[{'section':s,'key':k,'before':a.get((s,k)),'after':b.get((s,k))}
                for s,k in sorted(a.keys()|b.keys()) if a.get((s,k))!=b.get((s,k))]
        from modlib import _aircraft_balance_rows
        _aircraft_balance_rows(fields,path.relative_to(root).as_posix())
        if any(is_cost(f['section'],f['key']) for f in fields):
            raise ValueError(f'Attempted economic edit: {path}')
        files.append({'file':path.relative_to(root).as_posix(),'before_base64':base64.b64encode(old).decode(),
                      'before_sha256':sha(old),'after_sha256':sha(content),'fields':fields})
    effective={}
    # Origin must be independent of the mutable simulation index on first apply.
    original=BalanceIndex(root)
    for name in plan['matches']:
        path=after.units[name]
        a=source_snapshot(original,path); b=source_snapshot(after,path)
        changes=[]
        for s in sorted(a.keys()|b.keys()):
            for k in sorted(a.get(s,{}).keys()|b.get(s,{}).keys()):
                old=a.get(s,{}).get(k); new=b.get(s,{}).get(k)
                if old!=new: changes.append({'section':s,'key':k,'before':old,'after':new})
        if changes: effective[name]=changes
    return {'schema':1,'workbook_sha256':sha(plan['workbook'].read_bytes()),'files':files,
            'effective':effective,'new_configs':[p.relative_to(root).as_posix() for p in sorted(plan['helpers'])],
            'prices':baseline_prices,'game_files':baseline_files,'matches':plan['matches'],
            'validation':{'static':'pending','engine':'pending'}}


def write_reports(plan,manifest,checks):
    root=plan['root']; idx=BalanceIndex(root)
    original=original_index(root,manifest)
    output=io.StringIO(newline='')
    writer=csv.writer(output,lineterminator='\n')
    writer.writerow(['id','source_id','origin','file','section','parameter','old_effective','new_from_workbook_or_representation','actual_effective','source'])
    for name in sorted(plan['matches']):
        source=plan['matches'][name]; p=idx.units[name]
        for s,k,v,cell in sorted(plan['metrics'][name]):
            old=original.value(p,s,k)
            actual=idx.value(p,s,k)
            if k=='shootDamageMultiplier': old=old or '1'; actual=actual or '1'
            writer.writerow([name,source,'workbook' if name==source else 'national/state copy',
                             p.relative_to(root).as_posix(),s,k,old,v,actual,cell])
        # Runtime weapon damage includes the supported damage multiplier.
        for w in plan['weapons'][source]:
            section=idx.section(p,'projectile_'+str(w[7]))
            for col,key in ((11,'directDamage'),(13,'areaDamage'),(15,'areaRadius')):
                if w[col] is None: continue
                if str(w[7]).lower()=='harpoon':
                    helper=idx.value(p,section,'spawnUnit').lower()
                    if helper not in HELPERS or helper not in idx.units:
                        raise ValueError(f'Unexpected Harpoon service binding: {name}: {helper}')
                    terminal=idx.units[helper]
                    raw=decimal(idx.value(terminal,'projectile_harpoondamage',key),'0')
                    actual=raw*(decimal(idx.value(terminal,'attack','shootDamageMultiplier'),'1') if key!='areaRadius' else 1)
                else:
                    raw=decimal(idx.value(p,section,key),'0')
                    actual=raw*(decimal(idx.value(p,'attack','shootDamageMultiplier'),'1') if key!='areaRadius' else 1)
                writer.writerow([name,source,'runtime weapon',p.relative_to(root).as_posix(),str(w[5])+':'+str(w[7]),
                                 key,fmt(w[col-1]) if w[col-1] is not None else '',fmt(w[col]),fmt(actual),f'Вооружение!{w["row"]}:{col}'])
    (root/CSV).parent.mkdir(parents=True,exist_ok=True)
    (root/CSV).write_text(output.getvalue(),encoding='utf-8')
    variants=sum(n!=s for n,s in plan['matches'].items())
    report=f'''# Баланс самолётов 600

Источник: `{WORKBOOK}` (SHA256 `{manifest['workbook_sha256']}`).
Применены готовые числовые кэши XLSX; формулы и баланс не пересчитывались.
Рабочая ветка: `hlnikniky/balance`, исходная ревизия
`97fde122882598df49d0b3e7ddbd37a555da632f`; перед изменениями ветка сверена
с origin (расхождение 0/0). Исходный каталог с незавершённым rebase не менялся;
результат размещён в существующем worktree этой ветки.

| Показатель | Результат |
|---|---:|
| Табличных конфигураций самолётов | {len(plan['aircraft'])} |
| Национальных/унаследованных вариантов | {variants} |
| Всего обработанных конфигураций | {len(plan['matches'])} |
| Изменённых существующих INI | {len(manifest['files'])} |
| Проверок целевых/согласованных полей | {checks} |
| Соответствие применимых значений | 100% |
| Цен существующих юнитов изменено | 0 из {len(manifest['prices'])} |
| Самолётов добавлено / удалено | 0 / 0 |
| Всех существующих юнитов удалено | 0 |
| Служебных Harpoon добавлено (разрешённое исключение) | 2 |
| Текстур, меню, посторонней техники изменено | 0 |

## Содержимое таблицы и соответствие движку

Изучены все четыре листа. `Правила` (29×11) описывает коэффициенты классов и ресурсов,
его A — класс, B–K — приросты HP, ракет, боекомплекта, скорости, дальности,
поворота, ускорения, обзора, РЭБ и транспорта; нижний блок A/B содержит названия
и общие приросты. `Методика` (25×2): A — параметр, B — описание/ограничение.
Их коэффициенты не применялись повторно.
`Самолёты` (385 строк, 166 базовых и 219 состояний/модификаций): A — название,
B — ID, C — класс, D — состояние, E — каталог; F/G — прежние/новые деньги,
H/I — прежняя/новая нефть, полностью исключены;
J/K HP; L–Q аналитические максимумы урона/радиуса; R/S скорость; T/U ускорение;
V/W поворот; X/Y энергия; Z/AA её регенерация; AB/AC дальность; AD/AE обзор;
AF/AG начальное топливо; AH/AI дозаправка за событие; AJ/AK начальные ловушки;
AL/AM транспорт; AN/AO радиус перехвата РЭБ; AP–AR неизменяемые регенерация HP,
угловое ускорение и замедление; AS список снарядов; AT исходник.

`Вооружение` (1406 строк): A — название, B — ID, C — класс, D — состояние,
E — турель, F — слот, G — снаряд, H — тип, I — цели; J/K directDamage;
L/M areaDamage; N/O areaRadius; P/Q эффективная дальность (limitingRange либо
maxAttackRange); R энергия/выстрел и S задержка остаются прежними; T/U аналитические
проценты; V прежние модификаторы целей; W примечание Harpoon; X исходник.
Аналитические максимумы и DPS самостоятельными INI-параметрами не добавлялись.
Отсутствующие значения не превращались в нули. Время производства, интервалы,
энергия выстрела, ограничения целей и существующие mutator-поля не изменялись.

## Представление значений и состояния

Числа скорости, ускорения, поворота, дальности и обзора переданы в исходных единицах
Rusted Warfare без пересчёта в км/ч или секунды. Числовые хвосты точности XLSX
нормализованы до 15 значащих цифр. Прямой урон, урон по площади и радиус движок
читает как целые. Дробные значения урона точно представлены числителями ×2/×4 и
`[attack] shootDamageMultiplier:0.5/0.25`; все используемые снаряды, включая пушки,
компенсированы. Итоговый урон в CSV указан после множителя, до прежних модификаторов
целей. Радиусы целые, без округления. Дроби половин/четвертей представлены точно.

Энергия соответствует energyMax, регенерация — energyRegen. Топливо и ловушки —
localfuel/localflares в addResources, не секунды. Вместе с начальным запасом локально
масштабированы процентные пороги пополнения/индикаторы; аварийные абсолютные пороги,
расход, события и интервалы сохранены. Существующий логический оператор индикатора
полного топлива сохранён. Полётные/посадочные состояния берут собственные строки,
включая нулевые ускорение и поворот. Все convertTo остаются в обработанной группе.
РЭБ изменяет только существующие interceptProjectiles_andUnderDistance, не дальность
атаки или набор турелей. Общие шаблоны и оригинальный морской Harpoon не изменены.

Пользователь явно разрешил две служебные копии Harpoon, поскольку общий наносит
урон также кораблям. fighter-копия:52.5/43.75/20; attacker-копия:60/50/20.
Три авиационных состояния используют соответствующую цепочку. Это единственное
согласованное исключение из запрета добавления юнитов; новых самолётов/оружейных
моделей/графических ресурсов нет. Напалм меняется только в табличном снаряде,
урон отдельного вторичного огня сохранён.

Неоднозначных соответствий:0. Неподдерживаемых применимых параметров:0.
Национальные копии сопоставлены по ближайшему конкретному предку copyFrom;
учтены @global, @define, @copyFromSection и turret.copyFrom. Все изменения —
локальные переопределения авиационных конфигураций. Точные исходные/целевые/
фактические значения и происхождение каждого поля: `aircraft_balance_applied.csv`.

## Сохранность и воспроизведение

Manifest `aircraft-balance-changes.json.gz` хранит исходные байты, SHA256,
точные изменения полей, source-effective дельты, эффективные цены ВСЕХ исходных
юнитов (включая action/streaming/resource costs) и хэши игровых файлов.
Проверяется отсутствие изменений стоимости, удалений, посторонних файлов и
потомков изменённых конфигураций вне авиации. Исторические fixtures и ранее
выполненные изменения сохранены; нормализация снимает только точные новые дельты.

```sh
python3 tools/apply_aircraft_balance.py --dry-run --details
python3 tools/apply_aircraft_balance.py --apply
python3 tools/apply_aircraft_balance.py --verify
```

Требуется openpyxl. Повторный запуск должен показывать 0 изменений и 0 добавлений.

## Проверки

{manifest.get('validation',{}).get('static','pending')}

{manifest.get('validation',{}).get('engine','pending')}
'''
    (root/REPORT).write_text(report,encoding='utf-8')


def verify_helpers(root):
    index=BalanceIndex(root)
    for name,(direct,area,_) in HELPERS.items():
        if name not in index.units: raise ValueError(f'Missing service unit: {name}')
        p=index.units[name]; mult=decimal(index.value(p,'attack','shootDamageMultiplier'),'1')
        for k,target in (('directDamage',direct),('areaDamage',area),('areaRadius',Decimal(20))):
            actual=decimal(index.value(p,'projectile_harpoondamage',k))*(mult if k!='areaRadius' else 1)
            if actual!=target: raise ValueError(f'{name} {k}: {actual} != {target}')


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    mode=ap.add_mutually_exclusive_group()
    mode.add_argument('--dry-run',action='store_true')
    mode.add_argument('--apply',action='store_true')
    mode.add_argument('--verify',action='store_true')
    ap.add_argument('--root',type=Path,default=ROOT)
    ap.add_argument('--workbook',type=Path,default=WORKBOOK)
    ap.add_argument('--details',action='store_true',help='include each proposed field in dry-run output')
    args=ap.parse_args(argv)
    root=args.root.resolve()
    workbook=args.workbook if args.workbook.is_absolute() else root/args.workbook
    try:
        # Capture ALL inherited economic requirements before any edits/simulation.
        costs=prices(BalanceIndex(root,full=False))
        baseline_files=game_files(root)
        plan=make_plan(root,workbook)
        manifest=plan['manifest']
        checks=verify_values(plan) # validates projected overlay, not disk yet
        summary={'table_configurations':len(plan['aircraft']),'national_states':sum(n!=s for n,s in plan['matches'].items()),
                 'processed':len(plan['matches']),'pending_ini_changes':len(plan['edits']),
                 'pending_service_additions':len(plan['helpers']),'projected_field_checks':checks}
        if args.verify:
            if not manifest: raise ValueError('No preserved baseline: run --apply first')
            if plan['edits'] or plan['helpers']: raise ValueError('Disk configurations differ from balance targets')
            preserved=preservation(root,manifest)
            verify_helpers(root)
            summary.update({'verified':True,'price_changes':0,'preserved_unit_costs':preserved})
        elif args.apply:
            if manifest:
                if plan['edits'] or plan['helpers']:
                    raise ValueError('Reviewed files changed after apply; restore/review explicitly before reapplying')
                preservation(root,manifest); verify_helpers(root)
            else:
                # Validate cost equality and absence of unrelated descendants on
                # the complete projected overlay before writing a single INI.
                projected=prices(BalanceIndex(root,plan['edits'],full=False))
                if projected!=costs: raise ValueError('Projected cost changes: refusing application')
                for name,p in plan['index'].units.items():
                    if name not in plan['matches'] and any(e in plan['index'].ancestors(p) for e in plan['edits']):
                        raise ValueError(f'Projected unrelated descendant: {name}')
                manifest=capture_manifest(plan,costs,baseline_files)
                (root/MANIFEST).parent.mkdir(parents=True,exist_ok=True)
                (root/MANIFEST).write_bytes(gzip.compress(json.dumps(manifest,ensure_ascii=False,sort_keys=True).encode(),mtime=0))
                for p,content in plan['edits'].items(): p.write_bytes(content)
                for p,content in plan['helpers'].items(): p.write_bytes(content)
                preservation(root,manifest); verify_helpers(root)
            write_reports(plan,manifest,checks)
            summary.update({'applied':True,'price_changes':0})
        else:
            if manifest: preservation(root,manifest)
            if args.details:
                summary['changes']=[]
                for p,content in sorted(plan['edits'].items()):
                    before={(s,k):v for s,k,v,_ in entries(p,p.read_bytes())[0]}
                    after={(s,k):v for s,k,v,_ in entries(p,content)[0]}
                    summary['changes'].append({'file':p.relative_to(root).as_posix(),
                        'fields':[{'section':s,'key':k,'before':before.get((s,k)),'after':after.get((s,k))}
                                  for s,k in sorted(before.keys()|after.keys())
                                  if before.get((s,k))!=after.get((s,k))]})
                summary['new_service_configs']=[p.relative_to(root).as_posix() for p in sorted(plan['helpers'])]
        print(json.dumps(summary,ensure_ascii=False,indent=2))
        return 0
    except (ValueError,OSError) as exc:
        ap.exit(1,f'ERROR: {exc}\n')


if __name__=='__main__':
    raise SystemExit(main())
