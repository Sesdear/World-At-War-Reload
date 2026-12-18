"""Static BMD contracts, not game trials or a simulation of interception odds.

Native shot ordering, projectile removal and multiplayer determinism additionally
require the documented engine inspection and real-client acceptance scenarios.
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from modlib import ROOT, fields, globals_for
from check_localization import supported, tokens
from test_bmd_actions import inherited
from test_bmd_assets import pixels


COMMON = ROOT / 'generic/missile_defense.template'
GROUND = ROOT / 'generic/missile_defense_ground.template'
FOLDER = ROOT / 'Factions/0_Units Land/missile_defense'
TIERS = {
    1: {'PRICE': '165000', 'HP': '1200', 'AMMO': '4', 'RELOAD': '15',
        'STANDALONE_CHANCE': '0.30', 'RADAR_CHANCE': '0.50'},
    2: {'PRICE': '330000', 'HP': '1800', 'AMMO': '6', 'RELOAD': '12',
        'STANDALONE_CHANCE': '0.40', 'RADAR_CHANCE': '0.70'},
    3: {'PRICE': '550000', 'HP': '2500', 'AMMO': '8', 'RELOAD': '10',
        'STANDALONE_CHANCE': '0.50', 'RADAR_CHANCE': '0.70'},
}
ROSTER = {
    'RU': {1: ['bmdS300V4', 'bmdS400'], 2: ['bmdS500'], 3: ['bmdA135', 'bmdA235']},
    'NATO': {1: ['bmdPatriotPAC3'], 2: ['bmdTHAAD'], 3: ['bmdAegisAshore']},
    'CHN': {1: ['bmdHQ9B'], 2: ['bmdHQ19'], 3: ['bmdHQ29']},
    'ISR': {1: ['bmdDavidsSling'], 2: ['bmdArrow2'], 3: ['bmdArrow3']},
    'IRN': {1: ['bmdKhordad15'], 2: ['bmdArman'], 3: ['bmdBavar373']},
    'DPRK': {1: ['bmdS200'], 2: ['bmdPyongae5'], 3: ['bmdPyongae6']},
}


def definitions(data):
    return [(section, key, value) for section, values in data.items()
            for key, value in values.items()]


def resolve_section(data, name, chain=()):
    if name in chain:
        raise AssertionError(f'Section inheritance cycle: {name}')
    values = dict(data[name])
    for reference in values.get('@copyFromSection', '').split(','):
        reference = reference.strip()
        if reference:
            for key, value in resolve_section(data, reference, (*chain, name)).items():
                values.setdefault(key, value)
    return values


def tier_selection(suffix):
    """The loader expands literal globals once; tier selection happens at runtime."""
    return ('select(${BMD_TIER} == 1,${BMD_TIER1_' + suffix + '},'
            'select(${BMD_TIER} == 2,${BMD_TIER2_' + suffix + '},${BMD_TIER3_' + suffix + '}))')


class MissileDefense(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = fields(COMMON)
        cls.ground = fields(GROUND)
        cls.variables = globals_for(ROOT)

    def test_exact_balance_is_centralized_and_referenced_by_each_tier(self):
        for tier, values in TIERS.items():
            with self.subTest(tier=tier):
                core = fields(ROOT / f'generic/missile_defense_tier{tier}.template')['core']
                for suffix, value in values.items():
                    key = f'BMD_TIER{tier}_{suffix}'
                    self.assertEqual(self.variables[key], value)
                    reference = '${' + key + '}'
                    if suffix in {'PRICE', 'HP'}:
                        self.assertIn(reference, core.values())
                    else:
                        self.assertIn(reference, COMMON.read_text())
                self.assertEqual(core['@global BMD_TIER'], str(tier))
                self.assertEqual(core['price'], '${BMD_TIER' + str(tier) + '_PRICE}')
                self.assertEqual(core['maxHp'], '${BMD_TIER' + str(tier) + '_HP}')
                self.assertLessEqual(float(values['RADAR_CHANCE']), 0.95)
        for key, value in {'BMD_MAX_INTERCEPT_CHANCE': '0.95', 'BMD_STANDALONE_RANGE': '200',
                           'BMD_RADAR_RANGE': '600', 'BMD_SHOT_INTERVAL': '2',
                           'BMD_STATE_INTERVAL': '1'}.items():
            self.assertEqual(self.variables[key], value)
            self.assertIn('${' + key + '}', COMMON.read_text())

    def test_single_pass_macros_have_only_literal_definitions_and_no_chaining(self):
        paths = [ROOT / 'config/missile_defense.template', COMMON, GROUND,
                 *ROOT.glob('generic/missile_defense_tier*.template'), *FOLDER.glob('*/*.ini')]
        for path in paths:
            with self.subTest(path=path):
                for section, key, value in definitions(fields(path)):
                    if key.startswith(('@global ', '@define ')):
                        self.assertNotIn('${', value, (section, key, 'single-pass macro chaining'))
                self.assertNotRegex(path.read_text(), r'\$\{core\.bmd')
        self.assertEqual(self.data['core']['@global BMD_INITIALLY_ENABLED'], 'true')
        for suffix in ('AMMO', 'RELOAD', 'STANDALONE_CHANCE', 'RADAR_CHANCE'):
            self.assertIn(tier_selection(suffix), COMMON.read_text())

    def test_all_missile_defense_states_inherit_central_tier_chances(self):
        paths = sorted([*FOLDER.glob('*/*.ini'),
                        *ROOT.glob('Factions/arsenal_expansion/*/ars_*_bmd*.ini')])
        checked = []
        for path in paths:
            data = inherited(path.resolve())
            tags = {tag.strip() for tag in data.get('core', {}).get('tags', '').split(',')}
            if 'missileDefense' not in tags:
                continue
            checked.append(path)
            tier = int(data['core']['@global BMD_TIER'])
            self.assertIn(tier, TIERS, path)
            for table_tier, values in TIERS.items():
                for suffix in ('STANDALONE_CHANCE', 'RADAR_CHANCE'):
                    key = f'@global BMD_TIER{table_tier}_{suffix}'
                    self.assertEqual(data['core'][key], values[suffix],
                                     (path, tier, key))
        self.assertGreaterEqual(len(checked), 40)
        self.assertTrue(any('arsenal_expansion' in path.parts for path in checked))

    def test_national_systems_share_the_corresponding_tier_implementation(self):
        expected = set()
        wide = {'bmdA135', 'bmdA235', 'bmdAegisAshore'}
        for family, tiers in ROSTER.items():
            for tier, names in tiers.items():
                for name in names:
                    shared = FOLDER / family / (name + '.template')
                    self.assertEqual(fields(shared)['core']['copyFrom'],
                                     f'ROOT:generic/missile_defense_tier{tier}.template')
                    mobile = name + 'Kit' if name in wide else name
                    deployed = name if name in wide else name + 'Deployed'
                    for unit in (mobile, deployed):
                        path = FOLDER / family / (unit + '.ini')
                        expected.add(path)
                        with self.subTest(unit=unit):
                            data = fields(path)
                            self.assertEqual(data['core']['name'], unit)
                            action, target = ('action_bmdDeploy', deployed) if unit == mobile else ('action_bmdUndeploy', mobile)
                            self.assertEqual(data[action], {'convertTo': target})
                            self.assertTrue(data['core']['copyFrom'].startswith(shared.name + ', '))
                            self.assertEqual(inherited(path.resolve())['core']['@global BMD_TIER'], str(tier))
                            self.assertFalse(any(k in {'price', 'maxHp'} for k in data['core']))
                            self.assertFalse(any(x.startswith(('turret_', 'projectile_', 'hiddenAction_'))
                                                 for x in data))
        self.assertEqual(set(FOLDER.glob('*/*.ini')), expected)

    def test_one_random_draw_is_only_executed_by_a_paid_native_shot(self):
        random_values = [(s, k, v) for s, k, v in definitions(self.data) if re.search(r'\brnd\s*\(', v)]
        self.assertEqual([(s, k) for s, k, _ in random_values],
                         [('hiddenAction_bmdAttempt', 'setUnitMemory')])
        self.assertEqual(len(re.findall(r'\brnd\s*\(', random_values[0][2])), 1)
        self.assertIn('bmdRoll=rnd(0,1)', random_values[0][2])
        callers = [(s, k) for s, k, v in definitions(self.data)
                   if 'bmdAttempt' in [part.strip() for part in v.split(',')]]
        self.assertEqual(callers, [('turret_bmdSolo', 'onShoot_triggerActions'),
                                  ('turret_bmdRadar', 'onShoot_triggerActions')])
        self.assertEqual(self.data['turret_bmdSolo']['altProjectileCondition'], 'if memory.bmdHit')
        self.assertIn('memory.bmdRoll < min(${BMD_MAX_INTERCEPT_CHANCE}',
                      self.data['hiddenAction_bmdResolveAttempt']['setUnitMemory'])

    def test_native_interception_spends_one_round_and_one_exclusive_gate(self):
        solo, radar = self.data['turret_bmdSolo'], self.data['turret_bmdRadar']
        self.assertEqual(solo['resourceUsage'], 'bmdAmmo=1,bmdSoloGate=1')
        self.assertEqual(radar['resourceUsage'], 'bmdAmmo=1,bmdRadarGate=1')
        self.assertEqual(radar['copyFrom'], 'bmdSolo')
        self.assertEqual(solo['interceptProjectiles_withTags'], 'bmdTarget')
        self.assertEqual(solo['interceptProjectiles_andUnderDistance'], '${BMD_STANDALONE_RANGE}')
        self.assertEqual(radar['interceptProjectiles_andUnderDistance'], '${BMD_RADAR_RANGE}')
        self.assertEqual(solo['interceptProjectiles_andTargetingGroundUnderDistance'], '-1')
        self.assertEqual(solo['interceptProjectiles_andOverHeight'], '0')
        self.assertEqual(solo['canShoot'], 'false')  # Native interception owns targeting.

    def test_attempt_closes_both_gates_and_sets_the_shared_two_second_deadline(self):
        attempt = self.data['hiddenAction_bmdAttempt']
        self.assertEqual(attempt['setResourcesWithLogic'], 'bmdSoloGate=0, bmdRadarGate=0')
        self.assertIn('bmdNextShot=self.timeAlive()+${BMD_SHOT_INTERVAL}', attempt['setUnitMemory'])
        arm = self.data['hiddenAction_bmdArm']
        for guard in ('memory.bmdEnabled', 'self.completed', 'self.timeAlive() >= memory.bmdNextShot'):
            self.assertIn(guard, arm['requireConditional'])
        self.assertEqual(arm['setResourcesWithLogic'],
                         'bmdSoloGate=select(memory.bmdAssisted,0,1), '
                         'bmdRadarGate=select(memory.bmdAssisted,1,0)')
        writers = {s for s, k, v in definitions(self.data)
                   if k == 'setResourcesWithLogic' and re.search(r'\bbmd(?:Solo|Radar)Gate=', v)}
        self.assertEqual(writers, {'hiddenAction_bmdInitialize', 'hiddenAction_bmdAttempt',
                                   'hiddenAction_bmdArm'})

    def test_ammunition_starts_full_and_only_one_capped_round_is_replenished(self):
        initial = self.data['hiddenAction_bmdInitialize']
        self.assertEqual(initial['autoTriggerOnEvent'], 'created')
        ammo = tier_selection('AMMO')
        reload_time = tier_selection('RELOAD')
        self.assertEqual(initial['setResourcesWithLogic'],
                         'bmdAmmo=' + ammo + ', bmdSoloGate=0, bmdRadarGate=0')
        reload = self.data['hiddenAction_bmdReload']
        self.assertIn("self.resource(type='bmdAmmo') < " + ammo, reload['requireConditional'])
        self.assertIn('self.timeAlive() >= memory.bmdNextReload', reload['requireConditional'])
        self.assertEqual(reload['setResourcesWithLogic'],
                         'bmdAmmo=min(' + ammo + ", self.resource(type='bmdAmmo')+1)")
        self.assertEqual(reload['setUnitMemory'], 'bmdNextReload=self.timeAlive()+' + reload_time)
        writers = {s for s, k, v in definitions(self.data)
                   if k == 'setResourcesWithLogic' and re.search(r'\bbmdAmmo=', v)}
        self.assertEqual(writers, {'hiddenAction_bmdInitialize', 'hiddenAction_bmdReload'})
        self.assertNotIn('Radar', repr(reload))
        self.assertNotIn('Chance', repr(reload))
        self.assertIn("self.resource(type='bmdAmmo') == (" + ammo + '-1)',
                      self.data['hiddenAction_bmdAttempt']['setUnitMemory'])

    def test_assisted_chance_requires_live_owner_radar_at_launcher_and_target(self):
        query = self.data['hiddenAction_bmdRefreshRadar']['setUnitMemory']
        self.assertIn("nearestUnit(withTag='bmdRadarOnline'", query)
        self.assertIn('withinRange=${BMD_RADAR_COVERAGE}', query)
        self.assertIn("relation='own'", query)
        target_query = self.data['hiddenAction_bmdAttempt']['setUnitMemory']
        self.assertIn('createMarker(thisActionTarget.x,thisActionTarget.y,teamId=self.teamId)', target_query)
        self.assertIn("relation='own'", target_query)
        for reference, value in [('bmdRadar', self.data['hiddenAction_bmdSetMode']['setUnitMemory']),
                                 ('bmdTargetRadar', self.data['hiddenAction_bmdResolveAttempt']['setUnitMemory'])]:
            for predicate in (f'memory.{reference} != null', f'memory.{reference}.completed',
                              f"memory.{reference}.readUnitMemory('radarEnabled',type='bool',default=false)",
                              f"memory.{reference}.resource(type='power') >= 0"):
                self.assertIn(predicate, value)
        resolve = self.data['hiddenAction_bmdResolveAttempt']['setUnitMemory']
        self.assertIn(tier_selection('RADAR_CHANCE'), resolve)
        self.assertIn('distanceBetween(self,thisActionTarget) < ${BMD_STANDALONE_RANGE}', resolve)
        self.assertIn(tier_selection('STANDALONE_CHANCE') + ',0)', resolve)

    def test_each_attempt_refreshes_support_before_using_the_stored_roll(self):
        self.assertEqual(self.data['hiddenAction_bmdAttempt']['alsoTriggerAction'],
                         'bmdRefreshRadar, bmdResolveAttempt')
        self.assertEqual(self.data['hiddenAction_bmdRefreshRadar']['alsoTriggerAction'], 'bmdSetMode')
        self.assertNotIn('setResourcesWithLogic', self.data['hiddenAction_bmdResolveAttempt'])
        self.assertFalse(any('rnd(' in section.get('autoTrigger', '') for section in self.data.values()))

    def test_miss_expires_without_colliding_or_damaging_the_target(self):
        miss = self.data['projectile_bmdMiss']
        for key in ('life', 'speed', 'targetSpeed', 'initialUnguidedSpeedHeight',
                    'initialUnguidedSpeedX', 'initialUnguidedSpeedY', 'gravity',
                    'directDamage', 'areaDamage', 'areaRadius'):
            self.assertEqual(miss[key], '0', key)
        for key in ('instant', 'ballistic', 'explodeOnEndOfLife'):
            self.assertEqual(miss[key], 'false', key)
        self.assertLess(float(self.variables['BMD_LAUNCH_HEIGHT']), -6)
        # Native turret copyFrom does not carry these parsed coordinates/height.
        for turret in ('turret_bmdSolo', 'turret_bmdRadar'):
            self.assertEqual(self.data[turret]['height'], '${BMD_LAUNCH_HEIGHT}')
            self.assertEqual(self.data[turret]['x'], '0')
            self.assertEqual(self.data[turret]['y'], '0')
        self.assertEqual(miss['explodeEffect'], 'NONE')
        self.assertEqual(miss['explodeEffectOnShield'], 'NONE')

    def test_success_uses_native_target_removal_and_cannot_be_a_bmd_target(self):
        miss, hit = self.data['projectile_bmdMiss'], self.data['projectile_bmdHit']
        self.assertEqual(hit['@copyFromSection'], 'projectile_bmdMiss')
        self.assertEqual(hit['instant'], 'false')
        self.assertEqual(hit['explodeEffect'], 'CUSTOM:bmdIntercept')
        self.assertEqual(miss['interceptProjectile_removeTargetLifeOnly'], 'false')
        self.assertNotIn('bmdTarget', ','.join(miss.values()) + ','.join(hit.values()))
        self.assertNotIn('tags', miss)
        self.assertNotIn('tags', hit)

    def test_shared_projectiles_use_the_transparent_nose_up_interceptor_texture(self):
        texture = ROOT / 'common/bmd_interceptor_missile.png'
        self.assertTrue(texture.is_file())
        width, height, rgba = pixels(texture)
        self.assertEqual((width, height), (15, 35))
        self.assertTrue(any(pixel[3] == 0 for pixel in rgba))
        self.assertTrue(any(pixel[3] == 255 for pixel in rgba))
        # Nose points up: the first painted row is narrower than the fin row near the bottom.
        rows = {y: sum(1 for x in range(width) if rgba[y * width + x][3] > 128)
                for y in range(height)}
        first_painted = min(y for y, count in rows.items() if count)
        last_painted = max(y for y, count in rows.items() if count)
        self.assertLess(first_painted, height // 4)
        self.assertGreater(last_painted, height * 3 // 4)
        self.assertLess(rows[first_painted], max(rows.values()))

    def test_all_shared_projectiles_use_visible_bmd_sprite_and_native_flight(self):
        expected_image = 'ROOT:common/bmd_interceptor_missile.png'
        for name in ('projectile_bmdMiss', 'projectile_bmdHit', 'projectile_bmdVisual'):
            with self.subTest(section=name):
                project = resolve_section(self.data, name)
                self.assertEqual(project['image'], expected_image)
                self.assertGreater(float(project['drawSize']), 0.4)
                self.assertLess(float(project['drawSize']), 1.2)
                self.assertNotEqual(project.get('invisible', 'false').lower(), 'true')
                self.assertEqual(project.get('trailEffect', '').lower(), 'true')
                self.assertEqual(project.get('directDamage'), '0')
                self.assertEqual(project.get('areaDamage'), '0')
                self.assertNotIn('bmdtarget', project.get('tags', '').casefold())
        miss = resolve_section(self.data, 'projectile_bmdMiss')
        self.assertEqual(miss['spawnProjectilesOnCreate'], 'bmdVisual(offsetHeight=16)')
        hit = resolve_section(self.data, 'projectile_bmdHit')
        self.assertEqual(hit['instant'], 'false')
        self.assertEqual(hit.get('spawnProjectilesOnCreate', 'NONE').upper(), 'NONE')
        # Native interception removes the target projectile on any interceptor
        # collision, so the successful path must use the visible native homing
        # projectile itself; the fastest bmdTarget targetSpeed is 16.
        self.assertGreater(float(hit['speed']), 16)
        self.assertGreaterEqual(float(hit['speed']) * float(hit['life']),
                                float(self.variables['BMD_RADAR_RANGE']))
        visual = resolve_section(self.data, 'projectile_bmdVisual')
        self.assertEqual(visual['targetSpeed'], '0')
        self.assertFalse(visual.get('tags'))
        self.assertEqual(visual['explodeEffect'], 'NONE')
        self.assertGreater(float(visual['speed']), 16)
        self.assertEqual(visual['speed'], hit['speed'])
        self.assertGreater(float(visual['life']), 0)
        self.assertGreaterEqual(float(visual['speed']) * float(visual['life']),
                                float(self.variables['BMD_RADAR_RANGE']))
        self.assertEqual(self.data['turret_bmdSolo']['shoot_flame'], 'smoke')
        self.assertEqual(self.data['turret_bmdSolo']['shoot_light'], '#ffcc00')

    def test_every_tier_and_national_definition_inherits_the_shared_interceptor_projectile(self):
        for family, tiers in ROSTER.items():
            for tier, names in tiers.items():
                for name in names:
                    template = inherited((FOLDER / family / (name + '.template')).resolve())
                    for section in ('projectile_bmdMiss', 'projectile_bmdHit', 'projectile_bmdVisual'):
                        with self.subTest(system=name, section=section):
                            project = resolve_section(template, section)
                            self.assertEqual(project['image'],
                                             'ROOT:common/bmd_interceptor_missile.png')
                            self.assertEqual(project['drawSize'], '0.8')
                    hit = resolve_section(template, 'projectile_bmdHit')
                    self.assertEqual(hit['instant'], 'false')
                    self.assertEqual(hit.get('spawnProjectilesOnCreate', 'NONE').upper(), 'NONE')
                    self.assertGreater(float(hit['speed']), 16)
                    self.assertEqual(resolve_section(template, 'projectile_bmdMiss')
                                     ['spawnProjectilesOnCreate'], 'bmdVisual(offsetHeight=16)')
                    self.assertEqual(template['turret_bmdSolo']['projectile'], 'bmdMiss')
                    self.assertEqual(template['turret_bmdSolo']['altProjectile'], 'bmdHit')
                    self.assertEqual(template['turret_bmdSolo']['altProjectileCondition'],
                                     'if memory.bmdHit')

    def test_periodic_work_is_a_bounded_clock_and_has_no_custom_projectile_scan(self):
        self.assertEqual(self.data['core']['autoTriggerCheckRate'], 'every8Frames')
        periodic = [(s, v) for s, v in self.data.items() if 'autoTrigger' in v]
        self.assertEqual([s for s, _ in periodic], ['hiddenAction_bmdClock'])
        self.assertIn('int(self.timeAlive()/${BMD_STATE_INTERVAL}) > memory.bmdSecond',
                      periodic[0][1]['autoTrigger'])
        self.assertEqual(periodic[0][1]['alsoTriggerAction'], 'bmdRefreshRadar, bmdReload, bmdArm')
        for forbidden in ('globalSearchForFirstUnit(', 'spawnUnits:', 'produceUnits:', 'convertTo:'):
            self.assertNotIn(forbidden, COMMON.read_text())

    def test_deployment_replaces_disabled_vehicle_with_one_stationary_installation(self):
        for family, mobile, station, footprint in [
            ('RU', 'bmdA135Kit', 'bmdA135', '-1,-1,1,1'),
            ('NATO', 'bmdAegisAshoreKit', 'bmdAegisAshore', '-1,-1,1,1'),
            ('RU', 'bmdS400', 'bmdS400Deployed', '0,0,0,0'),
        ]:
            with self.subTest(system=station):
                kit = inherited((FOLDER / family / (mobile + '.ini')).resolve())
                deployed = inherited((FOLDER / family / (station + '.ini')).resolve())
                self.assertEqual(kit['core']['@global BMD_INITIALLY_ENABLED'], 'false')
                self.assertEqual(kit['core']['isBuilding'], 'false')
                self.assertEqual(kit['movement']['movementType'], 'LAND')
                self.assertEqual(kit['attack']['maxAttackRange'], '0')
                self.assertEqual(kit['attack']['showRangeUIGuide'], 'false')
                self.assertEqual(set(k for k in kit if k.endswith(('bmdDeploy', 'bmdUndeploy'))),
                                 {'action_bmdDeploy'})
                self.assertEqual(set(k for k in deployed if k.endswith(('bmdDeploy', 'bmdUndeploy'))),
                                 {'action_bmdUndeploy'})
                deploy, undeploy = kit['action_bmdDeploy'], deployed['action_bmdUndeploy']
                self.assertEqual(deploy['convertTo'], station)
                self.assertEqual(undeploy['convertTo'], mobile)
                self.assertEqual(deploy['whenBuilding_cannotMove'], 'true')
                self.assertEqual(deploy['setUnitMemory'], 'bmdEnabled=true')
                self.assertEqual(undeploy['setUnitMemory'], 'bmdEnabled=false')
                self.assertEqual(deploy['requireConditional'].count('isOverPassableTile'),
                                 1 if footprint == '0,0,0,0' else 9)
                self.assertEqual(deployed['core']['isBuilding'], 'true')
                self.assertEqual(deployed['core']['footprint'], footprint)
                self.assertEqual(deployed['core']['constructionFootprint'], footprint)
                self.assertEqual(deployed['movement']['movementType'], 'NONE')
                self.assertEqual(deployed['movement']['moveSpeed'], '0')
                for action in (deploy, undeploy):
                    self.assertEqual(action['alsoTriggerAction'], 'bmdPrepareConversion')
                    self.assertFalse(any(k in {'spawnUnits', 'produceUnits'} for k in action))

    def test_conversion_clears_mode_without_resetting_timers_magazine_or_team_cap(self):
        prepared = self.ground['hiddenAction_bmdPrepareConversion']
        for field in ('bmdNextShot', 'bmdNextReload'):
            self.assertNotIn(field, prepared['setUnitMemory'])
        self.assertNotIn('bmdAmmo', prepared['setResourcesWithLogic'])
        self.assertEqual(self.ground['core']['ignoreInUnitCapCalculation'], 'false')
        self.assertEqual(prepared['setResourcesWithLogic'], 'bmdSoloGate=0, bmdRadarGate=0')

    def test_a235_is_only_an_in_place_tier_three_upgrade(self):
        amur = inherited((FOLDER / 'RU/bmdA135.ini').resolve())
        nudol = inherited((FOLDER / 'RU/bmdA235.ini').resolve())
        action = amur['action_bmdUpgrade']
        self.assertEqual(action['convertTo'], 'bmdA235')
        self.assertEqual(action['alsoTriggerAction'], 'bmdPrepareConversion')
        self.assertEqual(amur['core']['@global BMD_TIER'], nudol['core']['@global BMD_TIER'])
        self.assertNotIn('action_bmdUpgrade', nudol)
        self.assertFalse(any(k in {'spawnUnits', 'produceUnits'} for k in action))
        kit = inherited((FOLDER / 'RU/bmdA135Kit.ini').resolve())
        self.assertNotIn('action_bmdUpgrade', kit)
        self.assertEqual(fields(FOLDER / 'RU/bmdA235Kit.ini')['core']['showInEditor'], 'false')

    def test_native_ai_uses_central_limits_and_a_low_priority(self):
        ai = self.ground['ai']
        self.assertEqual(ai['maxGlobal'], '${AI_BMD_MAXGLOBAL}')
        self.assertEqual(ai['maxEachBase'], '${AI_BMD_MAXEACHBASE}')
        self.assertLess(float(ai['buildPriority']), 0.1)
        self.assertEqual(ai['useAsAttacker'], 'false')
        self.assertEqual(ai['useAsTransport'], 'false')

    def test_english_and_russian_status_preserve_live_values(self):
        for path in [COMMON, *FOLDER.glob('*/*.ini')]:
            for section, values in fields(path).items():
                for key, value in values.items():
                    if supported(section, key):
                        self.assertIn(key + '_ru', values, (path, section, key))
                        self.assertEqual(tokens(value), tokens(values[key + '_ru']), (path, section, key))
        status = self.data['action_bmdStatus']
        self.assertIn("%{self.resource(type='bmdAmmo')}", status['text'])
        self.assertIn('%{' + tier_selection('AMMO') + '}', status['text'])
        self.assertIn('${BMD_TIER}', status['text'])
        for section in ('Autonomous', 'Assisted', 'Empty', 'Reloading', 'Ready'):
            self.assertIn('action_bmd' + section, self.data)


if __name__ == '__main__':
    unittest.main()
