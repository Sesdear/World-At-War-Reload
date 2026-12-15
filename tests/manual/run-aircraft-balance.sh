#!/usr/bin/env bash
# Native RW loader/probes in a disposable copy with no third-party mods.
# This is a controlled engine test, not a played combat match.
set -euo pipefail
game="$(realpath -- "${1:?Pass the Rusted Warfare Steam installation directory}")"
repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
d="$(mktemp -d "${TMPDIR:-/tmp}/rw-aircraft-balance-engine.XXXXXX")"
printf 'Engine test directory: %s\n' "$d"
cd -- "$d"
for name in assets res font game-lib.jar libs; do ln -s -- "$game/$name" "$name"; done
mkdir -p home mods/units/abm
for name in Factions NATO_simbols all-units.template choser common config generic mod-info.txt mod-thumbnail.png sounds sounds.txt soundtrack; do
    cp -a -- "$repo/$name" mods/units/abm/
done
cat > preferences.ini <<'INI'
[settings]
lastModCount:2
modSettingsVersion:1
modSettings:abm|1C53CA530F58B7961B927EB8AAF4BEFAA748D75E1CBC8E4E50DB792D531162F6|enabled
numIncompleteLoadAttempts:0
numLoadsSinceRunningGameOrNormalExit:0
INI
"${PYTHON:-python3}" - "$repo" "$d" <<'PY'
from pathlib import Path
from decimal import Decimal
import re
import sys
root, output = map(Path, sys.argv[1:])
sys.path.insert(0, str(root / 'tools'))
from apply_aircraft_balance import WORKBOOK, make_plan, fmt, decimal, verify_values, verify_helpers
plan = make_plan(root, root / WORKBOOK)
if plan['edits'] or plan['helpers']:
    raise SystemExit('Apply and statically verify aircraft balance before the native test')
verify_values(plan)
verify_helpers(root)
if len(plan['matches']) != 538:
    raise SystemExit(f"Unexpected aircraft count: {len(plan['matches'])}")
idx, origin = plan['index'], plan['origin']
def native(name):
    return idx.value(idx.units[name], 'core', 'name')
def value(v):
    return '-' if v is None or v == '' else fmt(v)
def write(name, rows):
    (output / name).write_text(''.join('\t'.join(map(value, row)) + '\n' for row in rows), encoding='utf-8')
scalar_rows, weapon_rows, mutator_rows, ew_rows = [], [], [], []
seen_mutators = set()
def projectile_checks(name, path, projectile):
    section = idx.section(path, 'projectile_' + projectile)
    original_section = origin.section(path, 'projectile_' + projectile)
    # Harpoon service units inherit the original shared terminal projectile.
    prefixes = {match[1] for s, key in origin.effective(path)
                if s == original_section
                and (match := re.fullmatch(r'(mutator\w+)_(?:direct|area)DamageMultiplier', key, re.I))}
    for prefix in sorted(prefixes):
        s = original_section
        direct = decimal(origin.value(path, s, prefix + '_directDamageMultiplier'), '1')
        area = decimal(origin.value(path, s, prefix + '_areaDamageMultiplier'), '1')
        if direct == area == 1:
            continue # RW optimizes neutral numeric mutators out of its lists.
        tags = []
        for suffix in ('_ifUnitWithTags', '_ifUnitWithoutTags'):
            raw = origin.value(path, s, prefix + suffix)
            tags.append(','.join(sorted({t.strip().lower() for t in raw.split(',') if t.strip()})) or '-')
        row = (name, projectile, *tags, direct, area)
        if row not in seen_mutators:
            seen_mutators.add(row)
            mutator_rows.append(row)
    return (decimal(idx.value(path, section, 'directDamage'), '0'),
            decimal(idx.value(path, section, 'areaDamage'), '0'),
            decimal(idx.value(path, 'attack', 'shootDamageMultiplier'), '1'),
            decimal(origin.value(path, original_section, 'buildingDamageMultiplier'), '1'),
            decimal(origin.value(path, original_section, 'shieldDamageMultiplier'), '1'),
            decimal(origin.value(path, original_section, 'armourIgnoreAmount'), '0'))
for name, source in sorted(plan['matches'].items()):
    row, path = plan['aircraft'][source], idx.units[name]
    scalar_rows.append((native(name), *(row[col] for col in (11, 19, 23, 21, 25, 27, 29, 31, 39))))
    for w in plan['weapons'][source]:
        turret = idx.section(path, str(w[5]))
        projectile = str(w[7])
        helper = None
        if projectile.lower() == 'harpoon':
            helper = 'harpoon_air_fighter_600' if w[11] == Decimal('52.5') else 'harpoon_air_attacker_600'
            checks = projectile_checks(helper, idx.units[helper], 'harpoondamage')
        else:
            checks = projectile_checks(native(name), path, projectile)
        limiter = w[17] if origin.value(path, turret, 'limitingRange') else None
        weapon_rows.append((native(name), turret[7:], projectile, w[11], w[13], w[15], limiter, helper, *checks))
    if row[41] is not None:
        for s, k in idx.effective(path):
            if s.startswith('turret_') and k == 'interceptProjectiles_andUnderDistance':
                ew_rows.append((native(name), s[7:], row[41]))
services = []
for name in ('f16us', next(n for n, s in sorted(plan['matches'].items())
                         if origin.value(idx.units[n], 'hiddenAction_refueltankernear', 'addResources')
                         and plan['aircraft'][s][33] is not None)):
    row = plan['aircraft'][plan['matches'][name]]
    services.append((native(name), row[33], row[35], row[37]))
write('aircraft-balance-scalars.tsv', scalar_rows)
write('aircraft-balance-weapons.tsv', weapon_rows)
write('aircraft-balance-mutators.tsv', mutator_rows)
write('aircraft-balance-ew.tsv', ew_rows)
write('aircraft-balance-service.tsv', services)
print(f'Native expectations: aircraft={len(scalar_rows)} weaponSlots={len(weapon_rows)} targetMutators={len(mutator_rows)} ewTurrets={len(ew_rows)}')
PY
cp -- "$repo/tests/manual/BmdLive.java" "$repo/tests/manual/BmdAcceptance.java" \
    "$repo/tests/manual/ArsenalAcceptance.java" "$repo/tests/manual/AircraftBalanceAcceptance.java" .
javac --release 8 -cp 'game-lib.jar:libs/*' BmdLive.java BmdAcceptance.java ArsenalAcceptance.java AircraftBalanceAcceptance.java
status=0
timeout 240s env LD_LIBRARY_PATH="$game" "$game/jvm-linux/bin/java" -Duser.home="$d/home" -Djava.awt.headless=true \
    "-Djava.library.path=$game" -cp '.:game-lib.jar:libs/*' AircraftBalanceAcceptance \
    -nodisplay -nosound -nomusic -nobackground -log "$d/probe.log" >console.log 2>&1 || status=$?
grep -E 'AIRCRAFT BALANCE COMPLETE|CHECK aircraft_|AssertionError|Error loading unit' "$d/probe.log" || true
if [[ "$status" != 0 ]]; then
    printf 'Engine test failed with status %s; see %s/probe.log and console.log\n' "$status" "$d" >&2
    exit "$status"
fi
grep -q 'AIRCRAFT BALANCE COMPLETE configurations=538 ' "$d/probe.log"
