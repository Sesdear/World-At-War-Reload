#!/usr/bin/env python3
"""Build a mod-only archive, excluding engine references and source photographs."""
import argparse
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIRECTORIES = ('Factions', 'NATO_simbols', 'choser', 'common', 'generic', 'sounds', 'soundtrack', 'config', 'docs', 'tools', 'tests')
FILES = ('all-units.template', 'mod-info.txt', 'mod-thumbnail.png', 'sounds.txt', 'changelog.txt', 'README.md', 'CHANGELOG.md')


def members():
    paths = [ROOT / name for name in FILES]
    for folder in DIRECTORIES:
        paths.extend(p for p in (ROOT / folder).rglob('*') if p.is_file() and not p.is_symlink()
                     and '__pycache__' not in p.parts and p.suffix != '.pyc'
                     and 'docs/audit' not in p.relative_to(ROOT).as_posix()
                     and p.name != 'WORK_PLAN.md'
                     and not p.name.endswith('-check.json'))
    return sorted(set(paths))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'dist/World_At_War_Reload_by_HLNikNiky.zip')
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    paths = members()
    with zipfile.ZipFile(args.output, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for path in paths:
            if path.is_symlink():
                raise ValueError(f'Symlink cannot be distributed: {path}')
            archive.write(path, 'World_At_War_Reload/' + path.relative_to(ROOT).as_posix())
    with zipfile.ZipFile(args.output) as archive:
        assert archive.testzip() is None
        assert not any('/references/' in name or '/photos/' in name or '/.git' in name
                       for name in archive.namelist())
    print(f'{args.output}: {len(paths)} files; ZIP integrity OK; references/photos excluded')


if __name__ == '__main__':
    main()
