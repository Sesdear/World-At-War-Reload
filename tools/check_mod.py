#!/usr/bin/env python3
"""Run from any directory. No third-party packages or game installation needed."""
import argparse
import json
from pathlib import Path
from modlib import ROOT, audit, snapshot

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--root', type=Path, default=ROOT)
parser.add_argument('--snapshot', type=Path, help='write baseline BEFORE editing the mod')
parser.add_argument('--report', type=Path)
args = parser.parse_args()
root = args.root.resolve()
if args.snapshot:
    args.snapshot.write_text(json.dumps(snapshot(root), ensure_ascii=False, indent=2) + '\n')
    print('Baseline written:', args.snapshot)
else:
    report = audit(root)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: report[k] for k in ('configuration_files', 'unit_files', 'unique_unit_ids')}, ensure_ascii=False))
    print(f"Reference/syntax findings: {len(report['errors'])}; duplicate-key warnings: {len(report['warnings'])}")
    print('Duplicate unit IDs:', len(report['duplicate_unit_ids']))
    for error in report['errors'][:12]:
        print(error)
    baseline = ROOT / 'tests/fixtures/optimization-baseline.json'
    if baseline.exists():
        try:
            old, new = json.loads(baseline.read_text()), snapshot(root)
        except ValueError as exc:
            print('Exact modernization review failed:', exc)
            raise SystemExit(1)
        failures = [p for p, signature in old['configs'].items() if new['configs'].get(p) != signature]
        assets = [p for p, signature in old['assets_and_history'].items() if new['assets_and_history'].get(p) != signature]
        print(f'Protected configuration changes: {len(failures)}; changed/missing assets/history: {len(assets)}')
        for failure in failures[:12]:
            print('PROTECTED:', failure)
        if failures or assets:
            raise SystemExit(1)
    # Baseline defects are reported separately; new findings fail the check.
    previous = ROOT / 'tests/fixtures/optimization-audit.json'
    if previous.exists():
        # Line numbers move when includes/rates are added; compare semantic messages.
        import re
        normalize = lambda s: re.sub(r':\d+:', ':', s)
        known = {normalize(s) for s in json.loads(previous.read_text())['errors']}
        new_errors = [s for s in report['errors'] if normalize(s) not in known]
        print('New reference/syntax findings:', len(new_errors))
        if new_errors:
            print('\n'.join(new_errors[:15]))
            raise SystemExit(1)
    if report['errors'] or report['duplicate_unit_ids']:
        raise SystemExit(1)
