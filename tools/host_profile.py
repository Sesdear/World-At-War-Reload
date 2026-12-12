#!/usr/bin/env python3
"""Change only the native hosted-game cap; preview unless --apply is given."""
import argparse
import os
import re
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def configured_cap():
    text = (ROOT / 'config/unit_limits.template').read_text(encoding='utf-8')
    match = re.search(r'^@global MULTIPLAYER_UNIT_CAP:\s*(\d+)\s*$', text, re.M)
    if not match or not 1 <= int(match[1]) <= 2147483647:
        raise ValueError('Invalid MULTIPLAYER_UNIT_CAP in unit_limits.template')
    return int(match[1])


def patch_preferences(data, cap):
    """Preserve every byte except one numeric value; reject ambiguous inputs."""
    if not 1 <= cap <= 2147483647:
        raise ValueError('Cap must fit a positive Java int')
    lines = data.splitlines(keepends=True)
    section, matches, settings = None, [], 0
    pattern = re.compile(rb'^(\s*teamUnitCapHostedGame\s*[:=]\s*)(\d+)([ \t]*(?:\r?\n)?)$')
    for i, line in enumerate(lines):
        stripped = line.strip().removeprefix(b'\xef\xbb\xbf')
        if stripped.startswith((b'#', b';')):
            continue
        if stripped.startswith(b'[') and stripped.endswith(b']'):
            section = stripped[1:-1]
            settings += section == b'settings'
        elif section == b'settings' and re.match(rb'\s*teamUnitCapHostedGame\s*[:=]', line):
            match = pattern.fullmatch(line)
            if not match:
                raise ValueError('Malformed hosted-game cap; refusing to rewrite preferences')
            matches.append((i, match))
    if settings != 1 or len(matches) != 1:
        raise ValueError('Expected one [settings] section and one existing teamUnitCapHostedGame key')
    index, match = matches[0]
    lines[index] = match[1] + str(cap).encode('ascii') + match[3]
    return b''.join(lines)


def apply(path, original, updated):
    if path.is_symlink() or not stat.S_ISREG(path.stat().st_mode):
        raise ValueError('Expected a regular preferences file, not a symlink')
    if path.read_bytes() != original:
        raise ValueError('Preferences changed since preview; close the game and retry')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    backup = path.with_name(path.name + '.waw-' + stamp + '.bak')
    mode = stat.S_IMODE(path.stat().st_mode)
    with backup.open('xb') as handle:
        os.chmod(backup, mode)
        handle.write(original)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.waw-prefs-', delete=False) as handle:
            temp = Path(handle.name)
            os.fchmod(handle.fileno(), mode)
            handle.write(updated)
            handle.flush()
            os.fsync(handle.fileno())
        if path.is_symlink() or path.read_bytes() != original:
            raise ValueError('Preferences changed during update; backup retained')
        os.replace(temp, path)
    finally:
        if temp is not None and temp.exists():
            temp.unlink()
    return backup


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('preferences', type=Path, help='existing preferences.ini; close the game first')
    parser.add_argument('--apply', action='store_true', help='write with a timestamped backup')
    args = parser.parse_args()
    try:
        if args.preferences.is_symlink():
            raise ValueError('Symlink preferences are not supported')
        original = args.preferences.read_bytes()
        cap = configured_cap()
        updated = patch_preferences(original, cap)
        if updated == original:
            print(f'Already configured: teamUnitCapHostedGame:{cap}')
        elif args.apply:
            backup = apply(args.preferences, original, updated)
            print(f'Applied teamUnitCapHostedGame:{cap}; backup: {backup}')
        else:
            print(f'Preview: teamUnitCapHostedGame will become {cap}. No files written. Add --apply to write.')
    except (OSError, ValueError) as error:
        parser.exit(1, str(error) + '\n')


if __name__ == '__main__':
    main()
