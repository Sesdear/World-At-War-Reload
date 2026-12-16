#!/usr/bin/env bash
# Run with: bash tests/manual/run-bmd.sh "/path/to/Steam/steamapps/common/Rusted Warfare"
set -euo pipefail
game="$(realpath -- "${1:?Pass the Rusted Warfare Steam installation directory}")"
repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
[[ -x "$game/jvm-linux/bin/java" && -r "$game/game-lib.jar" ]]
d="$(mktemp -d "${TMPDIR:-/tmp}/rw-bmd-engine.XXXXXX")"
printf 'Engine test directory: %s\n' "$d"
cd -- "$d"
for name in assets res font game-lib.jar libs; do ln -s -- "$game/$name" "$name"; done
mkdir -p home mods/units/abm
# The asset loader rejects cross-root symlinks in mods. Copy data, not game binaries.
for name in Factions NATO_simbols all-units.template choser common config generic mod-info.txt mod-thumbnail.png sounds sounds.txt soundtrack; do
    cp -a -- "$repo/$name" mods/units/abm/
done
# This temporary profile enables only the test mod (SHA-256 of folder name "abm").
cat > preferences.ini <<'INI'
[settings]
lastModCount:2
modSettingsVersion:1
modSettings:abm|1C53CA530F58B7961B927EB8AAF4BEFAA748D75E1CBC8E4E50DB792D531162F6|enabled
numIncompleteLoadAttempts:0
numLoadsSinceRunningGameOrNormalExit:0
INI
suite="${2:-BmdLive}"
[[ "$suite" == BmdLive || "$suite" == BmdAcceptance || "$suite" == BmdVisual || "$suite" == LimitsElephantAcceptance ]]
cp -- "$repo/tests/manual/BmdLive.java" "$repo/tests/manual/BmdAcceptance.java" "$repo/tests/manual/BmdVisual.java" "$repo/tests/manual/ArsenalAcceptance.java" "$repo/tests/manual/LimitsElephantAcceptance.java" .
javac --release 8 -cp 'game-lib.jar:libs/*' BmdLive.java BmdAcceptance.java BmdVisual.java ArsenalAcceptance.java LimitsElephantAcceptance.java
status=0
timeout 90s env LD_LIBRARY_PATH="$game" "$game/jvm-linux/bin/java" -Duser.home="$d/home" \
    "-Djava.library.path=$game" -cp '.:game-lib.jar:libs/*' "$suite" \
    -nodisplay -nosound -nomusic -nobackground -log "$d/probe.log" >console.log 2>&1 || status=$?
grep -E 'CHECK|PROBE SUMMARY|FREQUENCY|ACCEPTANCE|AssertionError|Error loading unit' probe.log | head -60 || true
if [[ "$status" != 0 ]]; then
    printf 'Engine test failed with status %s; see %s/probe.log\n' "$status" "$d" >&2
    exit "$status"
fi
if [[ "$suite" == BmdLive ]]; then grep -q 'PROBE SUMMARY nativeShots=100 ' probe.log
elif [[ "$suite" == BmdVisual ]]; then grep -q 'BMD VISUAL COMPLETE' probe.log
elif [[ "$suite" == LimitsElephantAcceptance ]]; then grep -q 'LIMITS ELEPHANT COMPLETE' probe.log
else grep -q 'ACCEPTANCE COMPLETE normalUnitUpdateAttempts=12000' probe.log; fi
