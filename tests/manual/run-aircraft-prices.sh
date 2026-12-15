#!/usr/bin/env bash
# Only this mod is installed/enabled; user saves and preferences are untouched.
set -euo pipefail
game="$(realpath -- "${1:?Pass the Rusted Warfare Steam installation directory}")"
repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
d="$(mktemp -d "${TMPDIR:-/tmp}/rw-aircraft-engine.XXXXXX")"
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
python3 - "$repo" "$d" <<'PY'
from pathlib import Path
import sys
sys.path.insert(0, str(Path(sys.argv[1]) / 'tools'))
from update_aircraft_prices import Index, WORKBOOK, build_plan, money_oil
root, output = map(Path, sys.argv[1:])
report, edits, _ = build_plan(root, root / WORKBOOK)
if report['errors'] or report['unmatched_table_ids'] or edits:
    raise SystemExit('Apply and validate aircraft prices before the engine test')
rows = report['aircraft']
(output / 'aircraft-prices.tsv').write_text(''.join(f"{r['id']}\t{r['new_money']}\t{r['new_oil']}\n" for r in rows))
index = Index(root)
routes = sorted({(r['producer'], target) for r in report['production'] for target in r['targets']})
native_name = lambda name: index.value(index.units[name], 'core', 'name')
(output / 'aircraft-menus.tsv').write_text(''.join(f'{native_name(p)}\t{native_name(t)}\n' for p, t in routes))
modes = []
for row in rows:
    path = root / row['configuration']
    for section in sorted({s for s, _ in index.effective(path) if s.startswith('action_')}):
        if index.value(path, section, 'convertTo') and index.value(path, section, '@copyFrom_skipThisSection') != 'true':
            money, oil = money_oil(index.price(path, section))
            modes.append(f"{row['id']}\t{section[7:]}\t{money}\t{oil}\n")
(output / 'aircraft-modes.tsv').write_text(''.join(modes))
PY
cp -- "$repo/tests/manual/BmdLive.java" "$repo/tests/manual/BmdAcceptance.java" \
    "$repo/tests/manual/ArsenalAcceptance.java" "$repo/tests/manual/AircraftPriceAcceptance.java" .
javac --release 8 -cp 'game-lib.jar:libs/*' BmdLive.java BmdAcceptance.java ArsenalAcceptance.java AircraftPriceAcceptance.java
status=0
timeout 180s env LD_LIBRARY_PATH="$game" "$game/jvm-linux/bin/java" -Duser.home="$d/home" \
    "-Djava.library.path=$game" -cp '.:game-lib.jar:libs/*' AircraftPriceAcceptance \
    -nodisplay -nosound -nomusic -nobackground -log "$d/probe.log" >console.log 2>&1 || status=$?
grep -E 'AIRCRAFT COMPLETE|CHECK aircraft_|CHECK payload_|AssertionError|Error loading unit' probe.log || true
if [[ "$status" != 0 ]]; then
    printf 'Engine test failed with status %s; see %s/probe.log\n' "$status" "$d" >&2
    exit "$status"
fi
grep -q 'AIRCRAFT COMPLETE configurations=538 ' probe.log
