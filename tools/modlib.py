"""Conservative source checks for this mod; not an implementation of the RW loader."""
from __future__ import annotations

import hashlib
import base64
import gzip
import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from check_localization import supported as localizable

ROOT = Path(__file__).resolve().parents[1]
AI_COUNTS = {'maxGlobal', 'maxEachBase', 'recommendedInEachBaseNum',
             'whenUsingAsHarvester_recommendedInEachBase', 'whenUsingAsHarvester_recommendedGlobal'}


def configs(root=ROOT):
    return sorted([root / 'all-units.template', *root.glob('generic/*.template'),
                   *root.glob('Factions/**/*.ini'), *root.glob('Factions/**/*.template'),
                   *root.glob('choser/**/*.ini')])


def entries(path, content=None):
    """Keep occurrences and duplicate sections: silently collapsing them hides defects."""
    section = ''
    result, malformed = [], []
    text = path.read_text(encoding='utf-8-sig') if content is None else content.decode('utf-8-sig')
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith(('#', ';')):
            continue
        if re.fullmatch(r'\[[^\]]+\]', line):
            section = line[1:-1]
        else:
            match = re.match(r'([^:=]+?)\s*[:=]\s*(.*)', line)
            if match:
                result.append((section, match[1].strip(), match[2].strip(), number))
            else:
                malformed.append((number, line))
    return result, malformed


def fields(path, content=None):
    result = {}
    for sec, key, val, _ in entries(path, content)[0]:
        result.setdefault(sec, {})[key] = val
    return result


def conjunction(value):
    """Only pure AND expressions without OR are eligible for reordering."""
    if not value.startswith('if ') or re.search(r'\bor\b', value):
        return None
    body = value[3:]
    depth, quote, start, terms, i = 0, None, 0, [], 0
    while i < len(body):
        c = body[i]
        if quote:
            if c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif c == '(':
            depth += 1
        elif c == ')':
            depth -= 1
        elif depth == 0 and body[i:i + 5] == ' and ':
            terms.append(body[start:i].strip())
            i += 4
            start = i + 1
        i += 1
    terms.append(body[start:].strip())
    # These are read-only predicates. Random/memory/target reference expressions stay untouched.
    if len(terms) < 2 or not all(re.match(r'(?:not\s+)?(?:self\.|numberOfUnits)', t) for t in terms):
        return None
    if any(re.search(r'\b(?:rnd|random)\s*\(', t) for t in terms):
        return None
    return terms


def globals_for(root):
    return {k[8:]: v for path in sorted((root / 'config').glob('*.template'))
            for _, k, v, _ in entries(path)[0] if k.startswith('@global ')}


def expand(value, variables):
    return re.sub(r'\$\{([A-Z][A-Z_0-9]*)\}', lambda m: variables.get(m[1], m[0]), value)


def permitted(path, section, key):
    """Narrow exceptions. Exact before/after values are also recorded in changes.json."""
    if path.startswith('Factions/0_Builds/0b_resource_structures/tacticalelectricpower TEP/') and section == 'core' and key in {
            'builtFrom_1_name', 'builtFrom_1_pos', 'builtFrom_1_isLocked',
            'builtFrom_1_isLockedMessage', 'builtFrom_2_name', 'builtFrom_2_pos',
            'builtFrom_2_isLocked', 'builtFrom_2_isLockedMessage'}:
        return True  # Requested player caps; exact roster/locks tested in test_energy_limits.
    if path == 'all-units.template':
        if section == 'global_resource_uranium':
            return True  # New resource; exact definition is protected by nuclear regressions.
        if (section, key) in {('core', 'copyFrom'), ('core', 'ignoreInUnitCapCalculation'),
                             ('effect_trail', 'life'), ('effect_flak', 'life'), ('effect_flak', 'fadeOut')}:
            return True
        if section.startswith('projectile_') and key == 'trailEffectRate':
            return True
    if path.startswith(('generic/', 'Factions/', 'choser/')) and section == 'core' and key == 'copyFrom':
        return True  # Independently verified: only unit_limits.template may be added.
    if path in {'Factions/0_Builds/0d_base_defenses/laserDefense/laserKaki.ini',
                'Factions/0_Units Navy/1a_patrolships/halifax-class IS/halifax-class.ini'} and (section, key) == ('core', 'name'):
        return True
    helpers = {'Factions/0_Neutral/flare/flare.ini', 'Factions/0_Neutral/smoke/smoke.ini',
               'Factions/0_Neutral/napalm/napalm.ini', 'choser/deletebuilder/deletebuilder.ini',
               'Factions/0_Neutral/parachute/Parachute.ini',
               'Factions/0_Neutral/parachute/Parachute1.ini',
               'Factions/0_Neutral/parachute/Parachute2.ini'}
    if path in helpers and (section, key) == ('core', 'ignoreInUnitCapCalculation'):
        return True
    if path.startswith('Factions/') and (section, key) == ('graphics', 'movementEffectRate'):
        return True
    if path == 'Factions/0_Neutral/smoke/smoke.ini' and (section, key) in {
            ('hiddenAction_smoke', 'spawnEffects'), ('effect_smoke', 'life')}:
        return True
    if path.startswith('choser/chooser') and (section, key) == ('core', 'displayText'):
        return True
    return False


@lru_cache(maxsize=1)
def spotted_equivalence():
    # Exact baseline expressions; tests also lock the shared cooldown preconditions.
    return json.loads((ROOT / 'tests/fixtures/spotted-equivalence.json').read_text())


@lru_cache(maxsize=None)
def recon_aircraft_manifest(root=ROOT):
    """Reviewed recon UAV / aircraft weakening / elephant limit changes.

    This newer layer is peeled before the historical manifests so they keep
    protecting every older byte and semantic invariant.
    """
    path = root / 'docs/unit-update/recon-aircraft-changes.json'
    if not path.is_file():
        return {'schema': 1, 'file_texts': [], 'changes': [], 'original_sha256': {},
                'new_configs': [], 'new_assets': [], 'new_localization_configs': [],
                'effective': {}}
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('schema') != 1:
        raise ValueError('Unsupported recon/aircraft review schema')
    for key in ('file_texts', 'changes', 'original_sha256', 'new_configs',
                'new_assets', 'new_localization_configs', 'effective'):
        if key not in data:
            raise ValueError(f'Missing recon/aircraft review collection: {key}')
    paths = [row['file'] for row in data['file_texts']]
    if len(paths) != len(set(paths)) or set(paths) != set(data['original_sha256']):
        raise ValueError('Recon/aircraft original hashes must cover exactly reviewed texts')
    actual_changes = {}
    for row in data['file_texts']:
        rel = row['file']
        if (not isinstance(rel, str) or '\\' in rel or '..' in Path(rel).parts
                or Path(rel).as_posix() != rel
                or not rel.startswith(('Factions/', 'generic/'))):
            raise ValueError(f'Invalid recon/aircraft reviewed path: {rel}')
        original = row['before_text'].encode('utf-8')
        if hashlib.sha256(original).hexdigest() != data['original_sha256'][rel]:
            raise ValueError(f'{rel}: recon/aircraft before_text SHA256 mismatch')
        current = row['after_text'].encode('utf-8')
        for content in (original, current):
            values = {}
            for section, key, value, _ in entries(root / rel, content)[0]:
                values.setdefault((section, key), []).append(value)
            if content is original:
                before = values
            else:
                after = values
        for identity in before.keys() | after.keys():
            old, new = before.get(identity, []), after.get(identity, [])
            if old != new:
                if len(old) > 1 or len(new) > 1:
                    raise ValueError(f'{rel}: changed duplicate recon/aircraft field {identity}')
                actual_changes[(rel, identity[0], identity[1])] = (
                    old[0] if old else None, new[0] if new else None)
    declared = {(row['file'], row['section'], row['key']): (row['before'], row['after'])
                for row in data['changes']}
    if declared != actual_changes:
        differences = sorted(key for key in declared.keys() | actual_changes.keys()
                             if declared.get(key) != actual_changes.get(key))
        raise ValueError(f'Recon/aircraft texts differ from exact field changes: {differences[:12]}')
    for key in ('new_configs', 'new_assets', 'new_localization_configs'):
        values = data[key]
        if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
            raise ValueError(f'Invalid recon/aircraft {key}')
        if len(values) != len(set(values)):
            raise ValueError(f'Duplicate recon/aircraft {key}')
    return data


def recon_aircraft_original_bytes(path, root=ROOT, content=None):
    """Peel the reviewed feature layer; idempotent for already-peeled bytes."""
    content = path.read_bytes() if content is None else content
    rel = path.relative_to(root).as_posix()
    row = next((r for r in recon_aircraft_manifest(root)['file_texts']
                if r['file'] == rel), None)
    if row is None:
        return content
    before = row['before_text'].encode('utf-8')
    after = row['after_text'].encode('utf-8')
    digest = hashlib.sha256(content).hexdigest()
    if digest == hashlib.sha256(after).hexdigest():
        return before
    if digest == hashlib.sha256(before).hexdigest():
        return content
    raise ValueError(f'{rel}: differs from reviewed recon/aircraft change bytes')


def recon_aircraft_original_effective(data, root=ROOT):
    name = data.get('core', {}).get('name', '').lower()
    rows = recon_aircraft_manifest(root)['effective'].get(name, [])
    if not rows:
        return data
    result = {section: dict(values) for section, values in data.items()}
    for row in rows:
        section, key = row['section'], row['key']
        if data.get(section, {}).get(key) != row['after']:
            raise ValueError(f'{name}: effective recon/aircraft value differs: {section}.{key}')
        if row['before'] is None:
            result.get(section, {}).pop(key, None)
            if section in result and not result[section]:
                del result[section]
        else:
            result.setdefault(section, {})[key] = row['before']
    return result


@lru_cache(maxsize=None)
def unit_update_manifest(root=ROOT):
    """Individually reviewed limits/art additions, layered over historical fixtures."""
    path = root / 'docs/unit-update/changes.json'
    if not path.exists():
        return {'files': [], 'effective': {}, 'globals': {}, 'new_configs': [], 'new_assets': []}
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('schema') != 1:
        raise ValueError('Unsupported unit update review schema')
    for row in data['files']:
        original = base64.b64decode(row['before_base64'], validate=True)
        if hashlib.sha256(original).hexdigest() != row['before_sha256']:
            raise ValueError(f"{row['file']}: unit update original SHA256 mismatch")
    return data


def unit_update_original_bytes(path, root=ROOT, content=None):
    content = path.read_bytes() if content is None else content
    rel = path.relative_to(root).as_posix()
    row = next((r for r in unit_update_manifest(root)['files'] if r['file'] == rel), None)
    if row is None:
        return content
    if hashlib.sha256(content).hexdigest() != row['after_sha256']:
        raise ValueError(f'{rel}: differs from reviewed limits/art update bytes')
    return base64.b64decode(row['before_base64'], validate=True)


_AIRCRAFT_BALANCE_HELPERS = {
    'Factions/0_Neutral/harpoon/harpoon_air_fighter_600.ini': ('0.25', '210', '175'),
    'Factions/0_Neutral/harpoon/harpoon_air_attacker_600.ini': ('1', '60', '50'),
}


def _aircraft_balance_field(section, key, after):
    """Only the workbook's fields and their local representation dependencies."""
    scalar = {
        'core': {'maxHp', 'energyMax', 'energyRegen', 'fogOfWarSightRange', 'maxTransportingUnits'},
        'movement': {'moveSpeed', 'moveAccelerationSpeed', 'maxTurnSpeed'},
        'attack': {'maxAttackRange', 'shootDamageMultiplier'},
    }
    numeric = key in scalar.get(section, set())
    if section.startswith('projectile_'):
        numeric = key in {'directDamage', 'areaDamage', 'areaRadius'}
        if section == 'projectile_harpoon' and key == 'spawnUnit':
            return after in {Path(p).stem for p in _AIRCRAFT_BALANCE_HELPERS}
        if numeric:
            return after is not None and bool(re.fullmatch(r'\d+', after))
    if section.startswith('turret_'):
        numeric = key in {'limitingRange', 'interceptProjectiles_andUnderDistance'}
    if numeric:
        return after is not None and bool(re.fullmatch(r'-?\d+(?:\.\d+)?', after))
    number = r'\d+(?:\.\d+)?'
    if section in {'hiddenAction_fuelcreated', 'hiddenAction_refuelairstrip',
                   'hiddenAction_refueltankernear', 'hiddenAction_createdflares'} and key == 'addResources':
        resource = 'localflares' if section == 'hiddenAction_createdflares' else 'localfuel'
        return after is not None and bool(re.fullmatch(resource + r'\s*[:=]\s*' + number, after))
    compact = re.sub(r'\s+', '', after or '')
    fuel = r"self\.resource\(type='localfuel',lessThan=" + number + r'\)'
    flares = r"self\.resource\(type='localflares',lessThan=" + number + r'\)'
    if section in {'hiddenAction_refuelairstrip', 'hiddenAction_refueltankernear',
                   'hiddenAction_reloadflare'} and key == 'requireConditional':
        return bool(re.fullmatch('if' + (flares if section == 'hiddenAction_reloadflare' else fuel), compact))
    full_fuel = r"self\.resource\(type='localfuel',greaterThan=" + number + r'\)'
    triggers = {'hiddenAction_fuelhalf': 'if' + full_fuel,
                'hiddenAction_tankerdisconnect': r"ifself\.hasParent\(withTag='gastankerair'\)and" + full_fuel,
                'hiddenAction_reloadflare': r'ifnotself\.isFlying\(\)and' + flares}
    if section in triggers and key == 'autoTrigger':
        return bool(re.fullmatch(triggers[section], compact))
    if re.fullmatch(r'decal_fuel(?:100|95|90|85|80|75|70|65|60|55|50|45|40|35|30|25|20|15|10|5|0)', section) and key == 'isVisible':
        return bool(re.fullmatch('if' + fuel + ('or' + full_fuel if section == 'decal_fuel100' else ''), compact))
    return False


def _aircraft_balance_rows(rows, label):
    if not isinstance(rows, list):
        raise ValueError(f'{label}: aircraft balance fields must be a list')
    result = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'section', 'key', 'before', 'after'}:
            raise ValueError(f'{label}: invalid aircraft balance field row')
        section, key = row['section'], row['key']
        if not isinstance(section, str) or not isinstance(key, str):
            raise ValueError(f'{label}: invalid aircraft balance field identity')
        if any(value is not None and not isinstance(value, str)
               for value in (row['before'], row['after'])):
            raise ValueError(f'{label}: aircraft balance values must be strings or null')
        identity = section, key
        if identity in result or row['before'] == row['after']:
            raise ValueError(f'{label}: duplicate/unchanged aircraft balance field {section}.{key}')
        if not _aircraft_balance_field(section, key, row['after']):
            raise ValueError(f'{label}: forbidden aircraft balance field {section}.{key}')
        result[identity] = row['before'], row['after']
    return result


def _aircraft_balance_entries(path, content):
    parsed, malformed = entries(path, content)
    if malformed:
        raise ValueError(f'{path}: malformed aircraft balance configuration')
    result = {}
    for section, key, value, _ in parsed:
        result.setdefault((section, key), []).append(value)
    return result


def _aircraft_balance_helper(path, content):
    """Two exact service profiles, with no new graphics, actions or economy."""
    multiplier, direct, area = _AIRCRAFT_BALANCE_HELPERS[path.as_posix()]
    expected = {('core', 'copyFrom'): ['harpoon.ini'], ('core', 'name'): [path.stem],
                ('attack', 'shootDamageMultiplier'): [multiplier],
                ('projectile_harpoondamage', 'directDamage'): [direct],
                ('projectile_harpoondamage', 'areaDamage'): [area],
                ('projectile_harpoondamage', 'areaRadius'): ['20']}
    if _aircraft_balance_entries(path, content) != expected:
        raise ValueError(f'{path}: differs from exact aircraft Harpoon service profile')


@lru_cache(maxsize=None)
def aircraft_balance_manifest(root=ROOT):
    """Read exact aircraft-only deltas, preserving every historical fixture."""
    fixture = root / 'docs/balance/aircraft-balance-changes.json.gz'
    if not fixture.is_file():
        return {'files': [], 'effective': {}, 'new_configs': [], 'new_localization_configs': []}
    data = json.loads(gzip.decompress(fixture.read_bytes()))
    if not isinstance(data, dict) or data.get('schema') != 1:
        raise ValueError('Unsupported aircraft balance preservation schema')
    if (not isinstance(data.get('files'), list) or not isinstance(data.get('effective'), dict)
            or not isinstance(data.get('new_configs'), list)):
        raise ValueError('Invalid aircraft balance preservation collections')
    additions = data['new_configs']
    if (any(not isinstance(rel, str) for rel in additions)
            or len(additions) != len(set(additions)) or set(additions) != set(_AIRCRAFT_BALANCE_HELPERS)):
        raise ValueError('Aircraft balance service configurations must be the two reviewed Harpoon paths')
    localization = data.setdefault('new_localization_configs', list(additions))
    if (not isinstance(localization, list) or any(not isinstance(rel, str) for rel in localization)
            or len(localization) != len(set(localization)) or set(localization) != set(additions)):
        raise ValueError('Aircraft balance localization configurations differ from service configurations')
    seen = set()
    for row in data['files']:
        if (not isinstance(row, dict) or not {'file', 'before_base64', 'before_sha256',
                                             'after_sha256', 'fields'} <= row.keys()):
            raise ValueError('Invalid aircraft balance file record')
        rel = row['file']
        if (not isinstance(rel, str) or rel in seen or '\\' in rel or '..' in Path(rel).parts
                or Path(rel).as_posix() != rel or not rel.endswith('.ini') or not rel.startswith(
                    ('Factions/0_Units Air/', 'Factions/arsenal_expansion/'))):
            raise ValueError(f'Invalid aircraft balance configuration path: {rel}')
        seen.add(rel)
        original = base64.b64decode(row['before_base64'], validate=True)
        if (not re.fullmatch(r'[0-9a-f]{64}', row['before_sha256'])
                or hashlib.sha256(original).hexdigest() != row['before_sha256']):
            raise ValueError(f'{rel}: aircraft balance original SHA256 mismatch')
        if not re.fullmatch(r'[0-9a-f]{64}', row['after_sha256']):
            raise ValueError(f'{rel}: invalid aircraft balance after SHA256')
        declared = _aircraft_balance_rows(row['fields'], rel)
        before = _aircraft_balance_entries(root / rel, original)
        if not declared:
            raise ValueError(f'{rel}: empty aircraft balance field changes')
        for identity, (old, _) in declared.items():
            if before.get(identity, []) != ([] if old is None else [old]):
                raise ValueError(f'{rel}: aircraft balance before field differs: {identity}')
    for name, rows in data['effective'].items():
        if not isinstance(name, str) or not name or name != name.lower():
            raise ValueError(f'Invalid aircraft balance effective ID: {name}')
        _aircraft_balance_rows(rows, name)
    for rel in additions:
        helper_content = recon_aircraft_original_bytes(root / rel, root)
        _aircraft_balance_helper(Path(rel), helper_content)
    return data


def aircraft_balance_original_bytes(path, root=ROOT, content=None):
    content = path.read_bytes() if content is None else content
    rel = path.relative_to(root).as_posix()
    manifest = aircraft_balance_manifest(root)
    if rel in manifest['new_configs']:
        _aircraft_balance_helper(Path(rel), content)
        return content
    row = next((r for r in manifest['files'] if r['file'] == rel), None)
    if row is None:
        return content
    if hashlib.sha256(content).hexdigest() != row['after_sha256']:
        raise ValueError(f'{rel}: differs from reviewed aircraft balance bytes')
    original = base64.b64decode(row['before_base64'], validate=True)
    if hashlib.sha256(original).hexdigest() != row['before_sha256']:
        raise ValueError(f'{rel}: aircraft balance original SHA256 mismatch')
    before, after = (_aircraft_balance_entries(path, value) for value in (original, content))
    actual = {}
    for identity in before.keys() | after.keys():
        old, new = before.get(identity, []), after.get(identity, [])
        if old != new:
            if len(old) > 1 or len(new) > 1:
                raise ValueError(f'{rel}: changed duplicate aircraft balance field {identity}')
            actual[identity] = old[0] if old else None, new[0] if new else None
    if actual != _aircraft_balance_rows(row['fields'], rel):
        raise ValueError(f'{rel}: aircraft balance bytes differ from exact field changes')
    return original


def aircraft_balance_original_effective(data, root=ROOT):
    name = data.get('core', {}).get('name', '').lower()
    rows = aircraft_balance_manifest(root)['effective'].get(name, [])
    if not rows:
        return data
    result = {section: dict(values) for section, values in data.items()}
    for row in rows:
        section, key = row['section'], row['key']
        if data.get(section, {}).get(key) != row['after']:
            raise ValueError(f'{name}: effective aircraft balance differs: {section}.{key}')
        if row['before'] is None:
            result.get(section, {}).pop(key, None)
            if section in result and not result[section]:
                del result[section]
        else:
            result.setdefault(section, {})[key] = row['before']
    return result


@lru_cache(maxsize=None)
def modernization_manifest(root=ROOT):
    """Exact feature changes; the historical optimization baseline stays immutable.

    The manifest registers files individually, never by directory/prefix. Full
    before/after texts preserve ordering, BOM, whitespace and removed fields.
    Semantic rows separately prove that these texts contain only reviewed edits.
    """
    fixture = root / 'tests/fixtures/modernization-changes.json'
    if not fixture.is_file():
        balance = aircraft_balance_manifest(root)
        return {'changes': [], 'file_texts': [], 'new_configs': list(balance['new_configs']), 'new_assets': [],
                'new_localization_configs': list(balance['new_localization_configs']), 'original_sha256': {}}
    data = json.loads(fixture.read_text(encoding='utf-8'))
    if data.get('schema') != 1:
        raise ValueError(f'Unsupported modernization fixture: {fixture}')
    result = {key: list(data.get(key, [])) for key in
              ('changes', 'file_texts', 'new_configs', 'new_assets', 'new_localization_configs')}
    result['original_sha256'] = dict(data.get('original_sha256', {}))
    for name in ('missile-projectile-tags.json', 'modern-factory-changes.json', 'bmd-existing-changes.json'):
        source = fixture.parent / name
        addition = json.loads(source.read_text(encoding='utf-8'))
        if addition.get('schema') != 1:
            raise ValueError(f'Unsupported modernization fixture: {source}')
        result['changes'].extend(addition.get('changes', []))
        result['file_texts'].extend(addition.get('file_texts', []))
    arsenal = fixture.parent / 'arsenal-additions.json'
    if arsenal.is_file():
        additions = json.loads(arsenal.read_text(encoding='utf-8'))
        if additions.get('schema') != 1:
            raise ValueError(f'Unsupported arsenal fixture: {arsenal}')
        for key in ('new_configs', 'new_assets', 'new_localization_configs'):
            for path in additions.get(key, []):
                if not path.startswith('Factions/arsenal_expansion/') or '..' in Path(path).parts:
                    raise ValueError(f'Invalid arsenal addition: {path}')
                result[key].append(path)
    update = unit_update_manifest(root)
    for key in ('new_configs', 'new_assets'):
        result[key].extend(update[key])
    result['new_localization_configs'].extend(update['new_configs'])
    balance = aircraft_balance_manifest(root)
    result['new_configs'].extend(balance['new_configs'])
    result['new_localization_configs'].extend(balance['new_localization_configs'])
    recon = recon_aircraft_manifest(root)
    for key in ('new_configs', 'new_assets', 'new_localization_configs'):
        result[key].extend(recon[key])
    for key in ('new_configs', 'new_assets', 'new_localization_configs'):
        if len(result[key]) != len(set(result[key])):
            raise ValueError(f'Duplicate modernization {key}')
    seen = set()
    for row in result['changes']:
        identity = (row['file'], row['section'], row['key'])
        if identity in seen:
            raise ValueError(f'Duplicate modernization change: {identity}')
        seen.add(identity)
    paths = [row['file'] for row in result['file_texts']]
    if len(paths) != len(set(paths)):
        raise ValueError('Duplicate modernization file text')
    if set(paths) != set(result['original_sha256']):
        raise ValueError('Modernization original hashes must cover exactly the reviewed file texts')
    actual_changes = {}
    for row in result['file_texts']:
        original = row['before_text'].encode('utf-8')
        if hashlib.sha256(original).hexdigest() != result['original_sha256'][row['file']]:
            raise ValueError(f"{row['file']}: modernization before_text SHA256 mismatch")
        versions = []
        for content in (original, row['after_text'].encode('utf-8')):
            values = {}
            for section, key, value, _ in entries(root / row['file'], content)[0]:
                values.setdefault((section, key), []).append(value)
            versions.append(values)
        before, after = versions
        for section, key in before.keys() | after.keys():
            old, new = before.get((section, key), []), after.get((section, key), [])
            if old != new:
                if len(old) > 1 or len(new) > 1:
                    raise ValueError(f"{row['file']}: changed duplicate field {section}.{key}")
                actual_changes[row['file'], section, key] = (
                    old[0] if old else None, new[0] if new else None)
    declared = {(row['file'], row['section'], row['key']): (row['before'], row['after'])
                for row in result['changes']}
    if declared != actual_changes:
        differences = sorted(key for key in declared.keys() | actual_changes.keys()
                             if declared.get(key) != actual_changes.get(key))
        raise ValueError(f'Modernization texts differ from exact field changes: {differences[:12]}')
    return result


@lru_cache(None)
def arsenal_production_additions(root=ROOT):
    fixture = root / 'docs/arsenal_expansion/production-additions.json'
    return json.loads(fixture.read_text()) if fixture.is_file() else []


@lru_cache(None)
def aircraft_price_manifest(root=ROOT):
    fixture = root / 'docs/balance/aircraft-price-changes.json'
    if not fixture.is_file():
        return {'files': [], 'effective_prices': []}
    manifest = json.loads(fixture.read_text(encoding='utf-8'))
    if manifest.get('schema') != 1:
        raise ValueError('Unsupported aircraft price preservation schema')
    for row in manifest['files']:
        for field in row['fields']:
            if field['key'] != 'price' or not (field['section'] == 'core' or
                    field['section'].startswith(('canBuild_', 'action_', 'hiddenAction_'))):
                raise ValueError('Aircraft preservation contains a non-price field')
    for row in manifest['effective_prices']:
        if row['key'] != 'price':
            raise ValueError('Aircraft effective preservation contains a non-price field')
    return manifest


@lru_cache(None)
def aviation_price_manifest(root=ROOT):
    fixture = root / 'docs/balance/aviation-price-changes.json'
    if not fixture.is_file():
        return {'files': [], 'effective_prices': []}
    manifest = json.loads(fixture.read_text(encoding='utf-8'))
    if manifest.get('schema') != 1:
        raise ValueError('Unsupported aviation price preservation schema')
    seen_files = set()
    for row in manifest['files']:
        rel = row.get('file')
        if (not isinstance(rel, str) or rel in seen_files or '\\' in rel or '..' in Path(rel).parts
                or Path(rel).as_posix() != rel or not rel.startswith('Factions/0_Units Air/')):
            raise ValueError(f'Invalid aviation price configuration path: {rel}')
        seen_files.add(rel)
        if not (isinstance(row.get('before_sha256'), str) and re.fullmatch(r'[0-9a-f]{64}', row['before_sha256'])
                and isinstance(row.get('after_sha256'), str) and re.fullmatch(r'[0-9a-f]{64}', row['after_sha256'])):
            raise ValueError(f'{rel}: invalid aviation price SHA256')
        if not isinstance(row.get('fields'), list) or not row['fields']:
            raise ValueError(f'{rel}: empty aviation price fields')
        for field in row['fields']:
            if (field.get('section') != 'core' or field.get('key') != 'price'
                    or not isinstance(field.get('before'), str) or not isinstance(field.get('after'), str)
                    or field['before'] == field['after']
                    or not isinstance(field.get('line'), int) or field['line'] < 1
                    or not isinstance(field.get('before_line'), str)
                    or not isinstance(field.get('after_line'), str)
                    or not re.search(r'\bprice\s*[:=]', field['before_line'])
                    or not re.search(r'\bprice\s*[:=]', field['after_line'])):
                raise ValueError(f'{rel}: aviation price update contains a non-core-price field')
    seen_effective = set()
    for row in manifest['effective_prices']:
        if (not isinstance(row.get('id'), str) or row['id'] != row['id'].lower()
                or row['id'] in seen_effective
                or row.get('section') != 'core' or row.get('key') != 'price'
                or not isinstance(row.get('before'), str) or not isinstance(row.get('after'), str)
                or row['before'] == row['after']):
            raise ValueError('Invalid aviation effective price record')
        seen_effective.add(row['id'])
    return manifest


def aviation_price_original_bytes(path, root=ROOT, content=None):
    """Undo the exact reviewed aircraft/UAV price lines from the latest update."""
    content = recon_aircraft_original_bytes(path, root, content)
    rel = path.relative_to(root).as_posix()
    row = next((r for r in aviation_price_manifest(root)['files'] if r['file'] == rel), None)
    if row is None:
        return content
    if hashlib.sha256(content).hexdigest() != row['after_sha256']:
        raise ValueError(f'{rel}: differs from reviewed aviation price bytes')
    bom = b'\xef\xbb\xbf' if content.startswith(b'\xef\xbb\xbf') else b''
    lines = content.decode('utf-8-sig').splitlines(keepends=True)
    for field in reversed(row['fields']):
        position = field['line'] - 1
        if position >= len(lines) or lines[position] != field['after_line']:
            raise ValueError(f'{rel}: reviewed aviation price line differs')
        lines[position] = field['before_line']
    original = bom + ''.join(lines).encode('utf-8')
    if hashlib.sha256(original).hexdigest() != row['before_sha256']:
        raise ValueError(f'{rel}: aviation price before SHA256 differs')
    changed = {(f['section'], f['key']) for f in row['fields']}
    old_entries = entries(path, original)[0]
    new_entries = entries(path, content)[0]
    if ([(s, k, v) for s, k, v, _ in old_entries if (s, k) not in changed] !=
            [(s, k, v) for s, k, v, _ in new_entries if (s, k) not in changed]):
        raise ValueError(f'{rel}: aviation manifest hides a non-price change')
    return original


def aviation_price_original_effective(data, root=ROOT):
    """Restore exact pre-update effective credits before older preservation layers."""
    name = data.get('core', {}).get('name', '').lower()
    result = data
    for row in aviation_price_manifest(root)['effective_prices']:
        if row['id'] != name:
            continue
        section, key = row['section'], row['key']
        if data.get(section, {}).get(key) != row['after']:
            raise ValueError(f'{name}: effective aviation price differs: {section}.{key}')
        if result is data:
            result = {s: dict(v) for s, v in data.items()}
        result[section][key] = row['before']
    return result


def aircraft_original_bytes(path, root=ROOT, content=None):
    """Undo reviewed balance/price lines, retaining historical fixtures.

    Both complete-file hashes are checked. Any other edit (including a changed
    price outside this manifest) still fails the original preservation tests.
    """
    content = recon_aircraft_original_bytes(path, root, content)
    content = aviation_price_original_bytes(path, root, content)
    content = aircraft_balance_original_bytes(path, root, content)
    content = unit_update_original_bytes(path, root, content)
    rel = path.relative_to(root).as_posix()
    row = next((r for r in aircraft_price_manifest(root)['files'] if r['file'] == rel), None)
    if row is None:
        return content
    if hashlib.sha256(content).hexdigest() != row['after_sha256']:
        raise ValueError(f'{rel}: differs from reviewed aircraft price bytes')
    bom = b'\xef\xbb\xbf' if content.startswith(b'\xef\xbb\xbf') else b''
    lines = content.decode('utf-8-sig').splitlines(keepends=True)
    for field in reversed(row['fields']):
        position = field['line'] - 1
        if lines[position] != field['after_line']:
            raise ValueError(f'{rel}: reviewed price line differs')
        if field['before_line'] is None:
            del lines[position]
        else:
            lines[position] = field['before_line']
    original = bom + ''.join(lines).encode('utf-8')
    if hashlib.sha256(original).hexdigest() != row['before_sha256']:
        raise ValueError(f'{rel}: aircraft price before SHA256 differs')
    changed = {(f['section'], f['key']) for f in row['fields']}
    old_entries = entries(path, original)[0]
    new_entries = entries(path, content)[0]
    if ([(s, k, v) for s, k, v, _ in old_entries if (s, k) not in changed] !=
            [(s, k, v) for s, k, v, _ in new_entries if (s, k) not in changed]):
        raise ValueError(f'{rel}: aircraft manifest hides a non-price change')
    return original


def aircraft_original_effective(data, root=ROOT):
    """Normalize exact reviewed aircraft changes for historical preservation checks."""
    data = recon_aircraft_original_effective(data, root)
    data = aviation_price_original_effective(data, root)
    data = aircraft_balance_original_effective(data, root)
    name = data.get('core', {}).get('name', '').lower()
    update = unit_update_manifest(root)
    if name != 'warelephantind':
        data = {s: dict(v) for s, v in data.items()}
        changes = [('core', k, v) for k, v in update['globals'].items()]
        changes.extend((r['section'], r['key'], r) for r in update['effective'].get(name, []))
        for section, key, row in changes:
            if data.get(section, {}).get(key) != row['after']:
                raise ValueError(f'{name}: effective unit update differs: {section}.{key}')
            if row['before'] is None:
                data.get(section, {}).pop(key, None)
            else:
                data.setdefault(section, {})[key] = row['before']
    result = data
    for row in aircraft_price_manifest(root)['effective_prices']:
        if row['id'] != name:
            continue
        section, key = row['section'], row['key']
        if data.get(section, {}).get(key) != row['after']:
            raise ValueError(f'{name}: effective price differs from reviewed after value')
        if result is data:
            result = {s: dict(v) for s, v in data.items()}
        result[section][key] = row['before']
    return result


def arsenal_original_bytes(path, root=ROOT, content=None):
    content = path.read_bytes() if content is None else content
    content = aircraft_original_bytes(path, root, content)
    rel = path.relative_to(root).as_posix()
    row = next((r for r in arsenal_production_additions(root) if r['file'] == rel), None)
    if row is None:
        return content
    suffix = row['append_text'].encode('utf-8')
    if not suffix or not content.endswith(suffix):
        raise ValueError(f'{rel}: arsenal production appendix changed')
    original = content[:-len(suffix)]
    if hashlib.sha256(original).hexdigest() != row['original_sha256']:
        raise ValueError(f'{rel}: original bytes before arsenal appendix changed')
    parsed, malformed = entries(path, suffix)
    allowed = {'name', 'pos', 'isLocked', 'isLockedMessage', 'isLockedMessage_ru'}
    if malformed or any(not s.startswith('canBuild_arsenal_') or k not in allowed
                        or (k == 'name' and not v.startswith('ars_')) for s, k, v, _ in parsed):
        raise ValueError(f'{rel}: appendix contains a non-production change')
    return original


def modernization_original_bytes(path, root=ROOT, content=None):
    """Reverse only an exact reviewed file, verifying its pre-feature SHA256.

    A changed damage/range value, missing field, reordered line or unrelated
    addition fails here instead of being hidden by a broad baseline exemption.
    """
    content = arsenal_original_bytes(path, root, content)
    rel = path.relative_to(root).as_posix()
    manifest = modernization_manifest(root)
    row = next((row for row in manifest['file_texts'] if row['file'] == rel), None)
    if row is None:
        return content
    if content != row['after_text'].encode('utf-8'):
        raise ValueError(f'{rel}: differs from exact reviewed modernization after_text')
    original = row['before_text'].encode('utf-8')
    if hashlib.sha256(original).hexdigest() != manifest['original_sha256'][rel]:
        raise ValueError(f'{rel}: modernization before_text does not match the pre-feature SHA256')
    return original


def protected_hash(path, root):
    values = []
    variables = globals_for(root)
    rel = path.relative_to(root).as_posix()
    fallback_path = ROOT / 'tests/fixtures/localization-baseline.json'
    fallbacks = {(r['file'], r['section'], r['key'], r['value'])
                 for r in localization_baseline()['fallbacks']} if fallback_path.exists() else set()
    for sec, key, value, _ in entries(path, modernization_original_bytes(path, root))[0]:
        if key.endswith('_ru') and localizable(sec, key[:-3]):
            continue
        if (rel, sec, key, value) in fallbacks:
            continue
        if permitted(rel, sec, key):
            continue
        value = expand(value, variables)
        if (rel, sec, key, value) == (
                'Factions/0_Builds/0b_resource_structures/tacticalelectricpower TEP/TEP.ini',
                'core', 'tags', 'power,building,fieldPowerPlant'):
            value = 'power,building'  # Only the new counting tag; exact value tested separately.
        # Reviewed gameplay bug: only this exact 1013 -> 13 correction is allowed.
        # Keep the original baseline and continue protecting every other sight value.
        if (rel, sec, key, value) == ('Factions/0_Units Land/2b_ordnance/AT_kaki/deployed.ini',
                                      'core', 'fogOfWarSightRange', '13'):
            value = '1013'
        if (sec, key) == ('hiddenAction_nonspotted', 'autoTrigger') and rel in spotted_equivalence():
            row = spotted_equivalence()[rel]
            if value == row['after']:
                value = row['before']
        if key in {'image', 'image_wreak', 'image_turret', 'image_shadow', 'icon_zoomed_out', 'image_back', 'image_end', 'image_start', 'image_middle', 'image_shield'}:
            value = value.casefold()  # Case-only file repairs do not change the selected asset.
        terms = conjunction(value) if key == 'autoTrigger' else None
        if terms:
            value = 'if ' + ' and '.join(sorted(terms))
        values.append((sec, key, value))
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


@lru_cache(maxsize=1)
def localization_baseline():
    return json.loads((ROOT / 'tests/fixtures/localization-baseline.json').read_text(encoding='utf-8'))


def asset_hashes(root):
    prefixes = ('generic', 'Factions', 'choser', 'common', 'sounds', 'soundtrack', 'NATO_simbols')
    result = {}
    for prefix in prefixes:
        for p in (root / prefix).rglob('*'):
            if p.is_file() and p.suffix.lower() not in {'.ini', '.template'}:
                result[p.relative_to(root).as_posix()] = hashlib.sha256(unit_update_original_bytes(p, root)).hexdigest()
    for name in ('mod-thumbnail.png', 'changelog.txt'):
        p = root / name
        if p.exists():
            result[name] = hashlib.sha256(p.read_bytes()).hexdigest()
    return result


def snapshot(root=ROOT):
    # Config/*.template is outside the historical snapshot list but its exact
    # reviewed bytes (notably construction limits) remain mandatory as well.
    for row in modernization_manifest(root)['file_texts']:
        modernization_original_bytes(root / row['file'], root)
    return {'source': '3a5ca5e / baseline-before-optimization',
            'configs': {p.relative_to(root).as_posix(): protected_hash(p, root) for p in configs(root)},
            'assets_and_history': asset_hashes(root),
            'inheritance': {p.relative_to(root).as_posix(): fields(p).get('core', {}).get('copyFrom', '') for p in configs(root)},
            'ai_limits': {p.relative_to(root).as_posix(): {k: v for k, v in fields(p).get('ai', {}).items() if k in AI_COUNTS} for p in configs(root) if set(fields(p).get('ai', {})) & AI_COUNTS}}


def reference_path(source, value, root):
    value = value.replace('\\', '/').strip()
    if value.startswith('ROOT:'):
        return root / value[5:].lstrip('/')
    return source.parent / value


def audit(root=ROOT):
    paths = configs(root)
    paths.extend(sorted((root / 'config').glob('*.template')))
    parsed = {p: fields(p) for p in paths}
    errors, warnings, edges = [], [], {}
    counts = Counter()
    for p in paths:
        rel = p.relative_to(root).as_posix()
        data, bad = entries(p)
        errors.extend(f'{rel}:{n}: malformed: {v}' for n, v in bad)
        seen = set()
        for sec, key, val, n in data:
            counts[key] += 1
            if (sec, key) in seen:
                warnings.append(f'{rel}:{n}: duplicate [{sec}] {key}')
            seen.add((sec, key))
        parents = []
        for ref in parsed[p].get('core', {}).get('copyFrom', '').split(','):
            if not ref.strip():
                continue
            target = reference_path(p, ref, root).resolve()
            if target not in parsed:
                errors.append(f'{rel}: missing copyFrom: {ref.strip()}')
            else:
                parents.append(target)
        edges[p] = parents
    cache = {}

    def merged(p, chain=()):
        if p in chain:
            errors.append(f'{p.relative_to(root)}: copyFrom cycle')
            return {}
        if p in cache:
            return cache[p]
        result = {}
        for parent in edges.get(p, []):
            for sec, vals in merged(parent, (*chain, p)).items():
                result.setdefault(sec, {}).update(vals)
        for sec, vals in parsed[p].items():
            result.setdefault(sec, {}).update(vals)
        cache[p] = result
        return result

    effective_cache = {}

    def effective(p):
        if p in effective_cache:
            return effective_cache[p]
        # Native loader: explicit parents first, then all-units defaults, then sections.
        result = {sec: dict(vals) for sec, vals in merged(root / 'all-units.template').items()}
        for sec, vals in merged(p).items():
            result.setdefault(sec, {}).update(vals)
        sections = {}

        def section(name, chain=()):
            if name in chain or len(chain) > 10:
                errors.append(f'{p.relative_to(root)}: section inheritance cycle/depth: {name}')
                return {}
            if name in sections:
                return sections[name]
            own = dict(result.get(name, {}))
            for ref in reversed(own.get('@copyFromSection', '').split(',')):
                if ref.strip():
                    for key, value in section(ref.strip(), (*chain, name)).items():
                        own.setdefault(key, value)
            sections[name] = own
            return own
        effective_cache[p] = {name: section(name) for name in result}
        return effective_cache[p]

    image_keys = {'image', 'image_wreak', 'image_turret', 'image_shadow', 'icon_zoomed_out', 'image_back',
                  'image_end', 'image_start', 'image_middle', 'image_shield'}
    for p in paths:
        combined = merged(p)
        # all-units.template applies to every unit; include its sections for reference checks.
        available = set(combined) | set(parsed[root / 'all-units.template'])
        # C0348af loads all-units.template and section inheritance before the
        # C0442a macro pass. Its globals are available even without a direct include.
        variables = {k[8:]: v for vals in effective(p).values() for k, v in vals.items()
                     if k.startswith('@global ')}
        # Templates may require parameters supplied by their concrete child.
        # Validate all inherited values of loadable .ini units, rather than
        # pretending each abstract .template is independently loaded by RW.
        if p.suffix == '.ini':
            for sec, vals in effective(p).items():
                for key, val in vals.items():
                    if '${' not in val:
                        continue
                    for token in re.findall(r'\$\{([A-Z][A-Z_0-9]*)\}', val):
                        if token not in variables:
                            errors.append(f'{p.relative_to(root)}: [{sec}] {key}: unresolved variable {token}')
        for sec, key, val, n in entries(p)[0]:
            loc = f'{p.relative_to(root).as_posix()}:{n}'
            if key == '@copyFromSection':
                for name in val.split(','):
                    if name.strip() not in available:
                        errors.append(f'{loc}: missing section {name.strip()}')
            if sec == 'ai' and key in AI_COUNTS:
                resolved = expand(val, variables)
                if not re.fullmatch(r'\d+', resolved):
                    errors.append(f'{loc}: invalid AI count {key}={resolved}')
    # Relative images from a template are relative to the final unit's directory.
    for p in paths:
        if p.suffix != '.ini':
            continue
        for sec, vals in effective(p).items():
            for key, val in vals.items():
                if key not in image_keys or val.upper().startswith(('NONE', 'AUTO', 'SHADOW:', 'SHARED:', 'CORE:')):
                    continue
                for filename in re.findall(r'([^,]*?\.(?:png|jpg|jpeg|webp))(?:\([^)]*\))?', val, re.I):
                    filename = filename.strip()
                    if not reference_path(p, filename, root).is_file():
                        errors.append(f'{p.relative_to(root).as_posix()}: [{sec}] {key}: missing image {filename}')
    for p in paths:
        combined = effective(p) if p.suffix == '.ini' else merged(p)
        available = set(combined) | set(parsed[root / 'all-units.template'])
        folded = {name.casefold() for name in available}
        properties = [(sec, key, val, 0) for sec, vals in combined.items() for key, val in vals.items()] if p.suffix == '.ini' else entries(p)[0]
        rel = p.relative_to(root).as_posix()
        for sec, key, val, n in properties:
            loc = f'{rel}:{n}'
            for name in re.findall(r'CUSTOM:([\w]+)', val, re.I):
                if 'effect_' + name not in available:
                    errors.append(f'{loc}: missing custom effect {name}')
            if p.suffix == '.ini' and key in {'alsoTriggerAction', 'alsoQueueAction', 'onShoot_triggerActions'}:
                for name in val.split(','):
                    name = name.strip()
                    if name.lower() != 'none' and not {'action_' + name, 'hiddenAction_' + name} & available:
                        errors.append(f'{loc}: missing action {name}')
            if sec.startswith('turret_') and key == 'projectile':
                if ('projectile_' + val).casefold() not in folded:
                    errors.append(f'{loc}: missing projectile {val}')
            if key == 'copyFrom' and sec.startswith(('turret_', 'arm_', 'leg_')):
                if (sec.split('_')[0] + '_' + val).casefold() not in folded:
                    errors.append(f'{loc}: missing local {sec.split("_")[0]} {val}')
            if ('sound' in key.lower() or key == 'alsoPlaySound') and re.search(r'\.(?:ogg|wav)', val, re.I):
                for filename in re.findall(r'(?:ROOT:)?[^,]*?\.(?:ogg|wav)', val, re.I):
                    if not reference_path(p, filename.strip(), root).is_file():
                        errors.append(f'{loc}: missing sound {filename.strip()}')
    unit_names = {}
    for p in paths:
        if p.suffix != '.ini':
            continue
        name = merged(p).get('core', {}).get('name')
        if name:
            unit_names.setdefault(name.lower(), []).append(p.relative_to(root).as_posix())
    duplicates = {n: ps for n, ps in unit_names.items() if len(ps) > 1}
    # Unit references: known engine units remain external dependencies.
    builtins = {'none', 'builder', 'commandcenter', 'tank', 'scout', 'hovertank', 'artillery', 'helicopter',
                'gunship', 'airship', 'heavyinterceptor', 'dropship', 'bomber', 'combatengineer', 'missileship',
                'battleship', 'submarine', 'builderShip', 'experimentalTank', 'mechFactory', 'fabricator',
                'setRally', 'reclaim', 'repair'}
    builtins = {x.lower() for x in builtins}
    for p in paths:
        for sec, key, val, n in entries(p)[0]:
            if key in {'convertTo', 'spawnUnits', 'produceUnits', 'onCreateSpawnUnitOf'} or re.fullmatch(r'canBuild_\d+_name', key) or (sec.startswith('canBuild_') and key == 'name'):
                # Split commas only outside spawn options.
                for ref in re.split(r',\s*(?![^()]*\))', val):
                    name = re.split(r'[*(]', ref.strip(), 1)[0].strip().lower()
                    if name and name not in unit_names and name not in builtins:
                        errors.append(f'{p.relative_to(root).as_posix()}:{n}: unresolved unit {name}')
    return {'configuration_files': len(paths), 'unit_files': sum(p.suffix == '.ini' for p in paths),
            'unique_unit_ids': len(unit_names), 'duplicate_unit_ids': duplicates,
            'property_counts': dict(sorted(counts.items())),
            'errors': sorted(set(errors)), 'warnings': sorted(set(warnings))}
