"""Conservative source checks for this mod; not an implementation of the RW loader."""
from __future__ import annotations

import hashlib
import base64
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


@lru_cache(maxsize=None)
def modernization_manifest(root=ROOT):
    """Exact feature changes; the historical optimization baseline stays immutable.

    The manifest registers files individually, never by directory/prefix. Full
    before/after texts preserve ordering, BOM, whitespace and removed fields.
    Semantic rows separately prove that these texts contain only reviewed edits.
    """
    fixture = root / 'tests/fixtures/modernization-changes.json'
    if not fixture.is_file():
        return {'changes': [], 'file_texts': [], 'new_configs': [], 'new_assets': [],
                'new_localization_configs': [], 'original_sha256': {}}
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


def aircraft_original_bytes(path, root=ROOT, content=None):
    """Undo only the exact reviewed price lines, retaining historical fixtures.

    Both complete-file hashes are checked. Any other edit (including a changed
    price outside this manifest) still fails the original preservation tests.
    """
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
    """Normalize exact reviewed prices only for pre-update preservation checks."""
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
