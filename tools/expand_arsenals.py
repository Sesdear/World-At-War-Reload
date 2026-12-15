"""Reproducible national variants: inheritance, production and state links only.

Run after arsenal_audit.py snapshot. Existing game files only receive verified
production appendices through arsenal_production.
Graphics adaptation is handled separately by arsenal_textures.py.
"""
from __future__ import annotations

import gzip
import json
import re
from collections import defaultdict
from pathlib import Path

from arsenal_audit import BASE, DOCS, ROOT, inherited, unit_names
from modlib import reference_path

OUT = ROOT / 'Factions/arsenal_expansion'
NATO = {'US', 'FR', 'UK', 'GR', 'SP', 'CN', 'TK', 'AUS', 'JPN', 'PH', 'ARG', 'ITA', 'ROK', 'BR', 'PN'}
RUSSIAN = {'RU', 'SY', 'UKR'}
REFS = {'convertTo', 'ai_considerSameAsBuilding', 'unitShownInUI', 'textAddUnitName',
        'descriptionAddFromUnit', 'descriptionAddUnitStats', 'upgradedFrom', 'onCreateSpawnUnitOf',
        'spawnUnits', 'produceUnits', 'attachments_addNewUnits', 'unitsSpawnedOnDeath', 'convertTo_keepCurrentTags'}
STATE_REFS = {'convertTo', 'onCreateSpawnUnitOf', 'attachments_addNewUnits', 'spawnUnits',
              'produceUnits', 'unitsSpawnedOnDeath'}
IMAGE_KEYS = {'image', 'image_wreak', 'image_turret', 'image_shadow', 'icon_zoomed_out', 'image_back',
              'image_end', 'image_start', 'image_middle', 'image_shield'}


def load_baseline():
    b = json.loads(gzip.decompress(BASE.read_bytes()))
    data = {n: inherited((ROOT / p).resolve()) for n, p in b['unit_paths'].items()}
    return b, data


def model(data):
    return re.sub(r'[^a-z0-9]', '', data.get('core', {}).get('displayText', '').lower())


def block(code):
    if code in NATO:
        return 'НАТО (игровой блок)', 'US'
    if code in RUSSIAN:
        return 'Российский блок / СНГ (игровой)', 'RU'
    return {'CH': ('Китай; совместимый российский арсенал', 'RU'),
            'IS': ('Израиль; совместимый арсенал НАТО', 'US'),
            'IRN': ('Иран; совместимый российский арсенал', 'RU'),
            'DPRK': ('КНДР; совместимый российский арсенал', 'RU'),
            'IND': ('Индия; совместимый российский арсенал', 'RU'),
            'VN': ('Российский блок (игровой); исключение по ПРО', 'RU')}[code]


def main():
    b, data = load_baseline()
    manifest_path = DOCS / 'expansion-manifest.json'
    previous_files = {r['file'] for r in json.loads(manifest_path.read_text())['units']} if manifest_path.exists() else set()
    menus = b['menus']
    nations = []
    for row in b['nations']:
        code = row['hq'][2:].upper()
        game_block, donor = block(code)
        nation_tag = [t.strip() for t in data[row['hq']]['core']['tags'].split(',')][-1]
        nations.append({**row, 'code': code, 'block': game_block, 'donor': donor, 'tag': nation_tag})
    by_code = {n['code']: n for n in nations}
    # Subfaction factories already exist. They receive their own state-safe variants.
    for code, parent, factory, tag in [('USMC', 'US', 'marinesus_factory', 'usa'),
                                      ('RUVDV', 'RU', 'ru_vdv_factory', 'russia'),
                                      ('EUAF', 'US', 'euaf_factory', 'euaf')]:
        if factory in data:
            nations.append({'code': code, 'donor': by_code[parent]['donor'], 'block': by_code[parent]['block'],
                            'name': code, 'name_ru': code, 'hq': '', 'tag': tag, 'reachable': [],
                            'factory': {factory: menus.get(factory, [])}, 'modern_factory': {}, 'subfaction': True})
    plans, roots, all_states = [], defaultdict(dict), {}

    def select(nation, source, producer, donor_producer=None, reason='arsenal'):
        if source not in data or producer not in data:
            raise ValueError(f'Unknown source/producer {source}, {producer}')
        code = nation['code']
        accessible = set(nation['reachable'])
        # A model already in the nation's effective tree is not added twice.
        existing_models = {model(data[n]) for n in accessible}
        if source in accessible or model(data[source]) in existing_models:
            return
        if source in roots[code]:
            if producer not in roots[code][source]['producers']:
                roots[code][source]['producers'].append(producer)
            return
        if model(data[source]) and model(data[source]) in {model(data[n]) for n in roots[code]}:
            return
        record = {'source': source, 'producers': [producer], 'donor_producer': donor_producer,
                  'reason': reason, 'nation': code}
        roots[code][source] = record

    # P0: complete donor Factory rosters, plus compatible old-factory NATO models.
    # These are their ACTUAL master placements, including its uncertain entries.
    nato_old = [('us_factory', ['m1134', 'm10booker']), ('uk_factory', ['ares']),
                ('sp_factory', ['m113toa']), ('rok_factory', ['m48a3k']), ('br_factory', ['m60br'])]
    for nation in nations:
        code, donor = nation['code'], nation['donor']
        target_factories = [n for n in nation['factory'] if n not in {'marinesus_factory', 'ru_vdv_factory'}
                            or nation.get('subfaction')]
        donor_rosters = nato_old if donor == 'US' else [('ru_factory', menus['ru_factory'])]
        for target in target_factories:
            for donor_producer, roster in donor_rosters:
                for source in roster:
                    select(nation, source, target, donor_producer, 'P0 Factory')

    # P0: missing ABM families only; keep every existing national family unchanged.
    for nation in nations:
        if nation.get('subfaction') or nation['code'] == 'VN':
            continue
        donor = nation['donor']
        factory = next(iter(nation['modern_factory']))
        family = ['bmdpatriotpac3', 'bmdthaad', 'bmdaegisashorekit'] if donor == 'US' else [
            'bmds300v4', 'bmds400', 'bmds500', 'bmda135kit']
        if not nation['bmd']:
            for source in family:
                select(nation, source, factory, donor.lower() + '_modernfactory', 'P0 ПРО')
        if not nation['radar']:
            # Existing national builders, not a new production building.
            engineers = [n for n in nation['reachable'] if '/0a_engineer/' in b['unit_paths'][n]
                         or '/0a1_engineer_heavy/' in b['unit_paths'][n]]
            source = 'bmdradarnato' if donor == 'US' else 'bmdradarru'
            for engineer in engineers:
                select(nation, source, engineer, None, 'P0 РЛС')

    # P1: donor Modern Factory (excluding builders and original ABM already covered).
    for nation in nations:
        if nation.get('subfaction'):
            continue
        donor = nation['donor'].lower()
        target = next(iter(nation['modern_factory']))
        origin = donor + '_modernfactory'
        for source in menus[origin]:
            path = b['unit_paths'][source]
            if '/0_Units Land/' not in path or '/missile_defense/' in path or '_engineer' in path:
                continue
            select(nation, source, target, origin, 'P1 Modern Factory')
        # US/Russia's existing rich arsenals stay intact. NATO's existing European
        # artillery supplements the US family, including the US recipient itself.
        if nation['donor'] == 'US':
            for origin in ['fr_modernfactory', 'gr_modernfactory']:
                for source in menus[origin]:
                    if any(f in b['unit_paths'][source] for f in ['/5a_spa/', '/5c_spaa/']):
                        select(nation, source, target, origin, 'P1 европейская артиллерия/ПВО')

    # P2: several complementary platforms per category, preserving donor buildings.
    choices = {
        'US': {'/3b_airstrip/': ['f16us', 'a10aus', 'f15us', 'c130us'],
               '/3a_helipad/': ['uh60us', 'ch47us', 'ah64us', 'mh6us'],
               '/3c_strategic_airstrips/': ['e3sentryus', 'kc135us', 'b52'],
               '/3d_drone airstrips/': ['mq9reaper', 'xb_47'],
               '/4a_docks/': ['cyclone', 'oliverhazardperry', 'burkeclass']},
        'RU': {'/3b_airstrip/': ['mig29ru', 'su25aru', 'sukhoi27ru', 'an12ru'],
               '/3a_helipad/': ['mi17ru', 'mi26ru', 'ka52ru', 'mi28'],
               '/3c_strategic_airstrips/': ['berieva50', 'il78ru', 'tu95'],
               '/3d_drone airstrips/': ['forpost', 'su70'],
               '/4a_docks/': ['buyanru', 'udaloy_ii_ru', 'kilo']}}
    for nation in nations:
        if nation.get('subfaction'):
            continue
        for folder, candidates in choices[nation['donor']].items():
            targets = [n for n in nation['reachable'] if folder in b['unit_paths'][n]
                       and n != 'generic_strategic_airstrip']
            if not targets:
                continue  # Never invent a production building.
            targets.sort(key=lambda n: ('ext' in n, n))
            donor_builders = [n for n in by_code[nation['donor']]['reachable'] if folder in b['unit_paths'][n]]
            for source in candidates:
                origins = [n for n in donor_builders if source in menus.get(n, [])]
                if not origins:
                    continue
                for target in targets:
                    # Preserve the base/extended Airstrip production division.
                    compatible = [p for p in origins if folder != '/3b_airstrip/' or ('ext' in target) == ('ext' in p)]
                    if not compatible:
                        continue
                    select(nation, source, target, compatible[0], 'P2 авиация/флот')

    # P3: combat support, light armor and established infantry variants.
    shared_producers = defaultdict(set)
    for nation in nations:
        for producer in nation['reachable']:
            shared_producers[producer].add(nation['code'])
    for nation in nations:
        if nation.get('subfaction'):
            continue
        donor = nation['donor'].lower()
        target_lights = [n for n in nation['reachable'] if '/2a_lightfactory/' in b['unit_paths'][n]]
        origin = donor + '_lightfactory'
        for target in target_lights:
            for source in menus[origin]:
                path = b['unit_paths'][source]
                if any(f in path for f in ['/3a_jeep/', '/3b_mrap/', '/2b_ordnance/']):
                    select(nation, source, target, origin, 'P3 лёгкая техника/поддержка')

    def closure(initial):
        seen, pending = set(), list(initial)
        while pending:
            source = pending.pop()
            if source in seen:
                continue
            seen.add(source)
            for section, values in data[source].items():
                for key, value in values.items():
                    if key not in STATE_REFS:
                        continue
                    for target in unit_names(value):
                        if target not in data or target in seen:
                            continue
                        path = b['unit_paths'][target]
                        if any(f in path for f in ['/0_Units Land/', '/0_Units Air/', '/0_Units Navy/']):
                            pending.append(target)
        return seen

    for nation in nations:
        code = nation['code']
        states = closure(roots[code])
        mapping = {source: f'ars_{code}_{data[source]["core"]["name"]}' for source in states}
        all_states[code] = mapping
        for source in sorted(states):
            raw, source_path = data[source], ROOT / b['unit_paths'][source]
            new = {'core': {'copyFrom': 'ROOT:' + b['unit_paths'][source], 'name': mapping[source]}}
            core = raw['core']
            new['core']['tags'] = ', '.join(dict.fromkeys([
                *[t.strip() for t in core.get('tags', '').split(',') if t.strip()], nation['tag']]))
            if core.get('displayText'):
                new['core']['displayText'] = core['displayText'] + f' ({code})'
                new['core']['displayText_ru'] = core.get('displayText_ru', core['displayText']) + f' ({code})'
            # No inherited builtFrom route may leak the clone into donor factories.
            for key in core:
                if re.fullmatch(r'builtFrom_\d+_name', key):
                    new['core'][key] = 'NONE'
            root = roots[code].get(source)
            # User restriction: retain saved-unit/state IDs, but only Russia
            # may produce Iskander. Regeneration must preserve this restriction.
            restricted = source in {'9k720', '9k72030dep'} and code not in {'RU', 'RUVDV'}
            if restricted:
                root = None
                new['core']['builtFrom_1_name'] = 'NONE'
            if root:
                new['core']['builtFrom_1_name'] = ', '.join(data[p]['core']['name'] for p in root['producers'])
                new['core']['builtFrom_1_pos'] = '8'
                if root['reason'] == 'P0 РЛС':
                    # Inherit the complete existing radar power/factory/cap locks.
                    new['core']['builtFrom_1_pos'] = '3.35'
                elif root['donor_producer']:
                    producer_core = data[root['donor_producer']]['core']
                    for key, value in producer_core.items():
                        match = re.fullmatch(r'canBuild_(\d+)_name', key)
                        if match and source in unit_names(value):
                            prefix = f'canBuild_{match[1]}_'
                            for k, v in producer_core.items():
                                if k.startswith(prefix + 'isLocked'):
                                    new['core']['builtFrom_1_' + k[len(prefix):]] = v
                if any(len(shared_producers[p]) > 1 for p in root['producers']):
                    # Several existing nations use the same drone airstrip ID.
                    # Keep its new national options restricted to the recipient.
                    lock = new['core'].get('builtFrom_1_isLocked', 'false').removeprefix('if ').strip()
                    new['core']['builtFrom_1_isLocked'] = f"if numberOfUnitsInTeam(withTag='{nation['tag']}',lessThan=1) or ({lock})"
                    new['core']['builtFrom_1_isLockedMessage'] = f"Requires {nation['name']} units"
                    new['core']['builtFrom_1_isLockedMessage_ru'] = f"Требуется техника нации: {nation['name_ru']}"
            graphics = []
            for section, values in raw.items():
                for key, value in values.items():
                    if key in REFS:
                        changed = re.sub(r'(?<![\w])(' + '|'.join(map(re.escape, sorted(mapping, key=len, reverse=True))) + r')(?![\w])',
                                         lambda m: mapping[m[0].lower()], value, flags=re.I) if mapping else value
                        if changed != value:
                            new.setdefault(section, {})[key] = changed
                    # Parent image paths are relative to the final unit, not parent.
                    if key in IMAGE_KEYS and not value.upper().startswith(('NONE', 'AUTO', 'SHADOW:', 'SHARED:', 'CORE:')):
                        path = reference_path(source_path, value, ROOT).resolve()
                        if path.is_file():
                            new.setdefault(section, {})[key] = 'ROOT:' + path.relative_to(ROOT).as_posix()
                            if not section.startswith(('projectile_', 'effect_')) and path.suffix.lower() == '.png' and 'common' not in path.parts:
                                graphics.append({'section': section, 'key': key, 'source': path.relative_to(ROOT).as_posix()})
                    if ('sound' in key.lower() or key == 'alsoPlaySound') and re.search(r'\.(?:ogg|wav)', value, re.I):
                        changed = re.sub(r'(?:ROOT:)?[^,]*?\.(?:ogg|wav)',
                                         lambda m: 'ROOT:' + reference_path(source_path, m[0].strip(), ROOT).resolve().relative_to(ROOT).as_posix(), value, flags=re.I)
                        if changed != value:
                            new.setdefault(section, {})[key] = changed
            path = OUT / code / (mapping[source] + '.ini')
            path.parent.mkdir(parents=True, exist_ok=True)
            content = '# National game adaptation; combat/economy/AI inherited unchanged.\n'
            for section, values in new.items():
                content += '\n[' + section + ']\n' + ''.join(f'{k}: {v}\n' for k, v in values.items())
            path.write_text(content)
            plans.append({'nation': code, 'id': mapping[source], 'source': core['name'],
                          'source_file': b['unit_paths'][source], 'file': path.relative_to(ROOT).as_posix(),
                          'production': root, 'graphics': graphics})
            if restricted:
                plans[-1]['availability'] = 'Russia only; retained for saved units'
    result = {'schema': 1, 'baseline_commit': b['commit'],
              'nations': [{k: n[k] for k in ['code', 'hq', 'name', 'name_ru', 'block', 'donor', 'tag']}
                          for n in nations if not n.get('subfaction')], 'units': plans}
    manifest_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    from arsenal_production import apply_production
    apply_production(result)
    for obsolete in previous_files - {r['file'] for r in plans}:
        # Only this generator's untracked output; never a baseline file.
        assert obsolete not in b['files'] and obsolete.startswith('Factions/arsenal_expansion/')
        (ROOT / obsolete).unlink()
    print(f'Generated {len(plans)} state-safe configs, {sum(bool(r["production"]) for r in plans)} production roots')
    for n in nations:
        print(n['code'], 'roots', len(roots[n['code']]), 'states', len(all_states[n['code']]))


if __name__ == '__main__':
    main()
