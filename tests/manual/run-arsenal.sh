#!/usr/bin/env bash
# One mod, private HOME/preferences, unmodified installed game engine.
set -euo pipefail
game="$(realpath -- "${1:?Pass the Rusted Warfare Steam installation directory}")"
repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
d="$(mktemp -d "${TMPDIR:-/tmp}/rw-arsenal-engine.XXXXXX")"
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
cp -- "$repo/tests/manual/BmdLive.java" "$repo/tests/manual/BmdAcceptance.java" "$repo/tests/manual/ArsenalAcceptance.java" .
cp -- "$repo/docs/arsenal_expansion/engine-variants.tsv" "$repo/docs/arsenal_expansion/engine-defenses.tsv" .
javac --release 8 -cp 'game-lib.jar:libs/*' BmdLive.java BmdAcceptance.java ArsenalAcceptance.java
status=0
timeout 180s env LD_LIBRARY_PATH="$game" "$game/jvm-linux/bin/java" -Duser.home="$d/home" \
    "-Djava.library.path=$game" -cp '.:game-lib.jar:libs/*' ArsenalAcceptance \
    -nodisplay -nosound -nomusic -nobackground -log "$d/probe.log" >console.log 2>&1 || status=$?
grep -E 'NATIONAL PASS|ARSENAL COMPLETE|AssertionError|Error loading unit' probe.log || true
if [[ "$status" != 0 ]]; then
    printf 'Engine test failed with status %s; see %s/probe.log\n' "$status" "$d" >&2
    exit "$status"
fi
grep -q 'ARSENAL COMPLETE .*nations=23 nuclearShots=1656' probe.log
