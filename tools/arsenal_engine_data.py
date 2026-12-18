"""Export independently resolved production/defense cases for the real engine."""
import json
from arsenal_audit import DOCS, Inventory


def main():
    inv = Inventory()
    def engine_name(name):
        return inv.data[name.lower()]['core']['name']
    manifest = json.loads((DOCS / 'expansion-manifest.json').read_text())
    rows = []
    for row in manifest['units']:
        production = row['production']
        rows.append('\t'.join([row['id'], row['source'],
                              ','.join(engine_name(p) for p in production['producers']) if production else '-',
                              engine_name('hq' + {'USMC': 'US', 'RUVDV': 'RU', 'EUAF': 'US'}.get(row['nation'], row['nation'])),
                              'guard' if ' or (' in inv.data[row['id'].lower()]['core'].get('builtFrom_1_isLocked', '') else '-']))
    (DOCS / 'engine-variants.tsv').write_text('\n'.join(rows) + '\n')
    cases = []
    report = inv.report()
    (DOCS / 'after-summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    for n in report:
        if n['hq'] == 'hqvn':
            assert not n['bmd'] and not n['radar']
            continue
        radar = n['radar'][0]
        builder = next(p for p in n['reachable'] if radar in inv.menus[p])
        factory = next(p for p in n['modern_factory'] if not any(x in p for x in ('vdv', 'marines')))
        systems = []
        for cost in ('165000', '330000', '550000'):
            systems.append(next(u for u in n['bmd'] if inv.data[u]['core']['price'] == cost
                                and 'action_bmdDeploy' in inv.data[u] and u in inv.menus[factory]))
        cases.append('\t'.join([n['hq'][2:].upper(), *map(engine_name, (n['hq'], factory, radar, builder, *systems))]))
    (DOCS / 'engine-defenses.tsv').write_text('\n'.join(cases) + '\n')
    print(len(rows), 'variants;', len(cases), 'national defense cases')


if __name__ == '__main__':
    main()
