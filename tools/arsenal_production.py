"""Append explicit production buttons where builtFrom's tech gate would hide them."""
import gzip
import hashlib
import json
from collections import defaultdict

from arsenal_audit import BASE, DOCS, ROOT, inherited
from modlib import fields


def apply_production(manifest):
    baseline = json.loads(gzip.decompress(BASE.read_bytes()))
    target = DOCS / 'production-additions.json'
    previous = {r['file']: r for r in json.loads(target.read_text())} if target.exists() else {}
    additions = defaultdict(list)
    for row in manifest['units']:
        production = row['production']
        if not production:
            continue
        source = inherited(ROOT / row['source_file'])
        level = int(source['core'].get('techLevel', '1'))
        explicit, native = [], []
        for producer in production['producers']:
            path = baseline['unit_paths'][producer]
            data = inherited(ROOT / path)
            (explicit if int(data['core'].get('techLevel', '1')) < level else native).append(producer)
        path = ROOT / row['file']
        own = fields(path)
        own['core']['builtFrom_1_name'] = ', '.join(
            inherited(ROOT / baseline['unit_paths'][p])['core']['name'] for p in native) or 'NONE'
        for producer in explicit:
            values = {'name': row['id'], 'pos': own['core']['builtFrom_1_pos']}
            for k, v in own['core'].items():
                if k.startswith('builtFrom_1_isLocked'):
                    values[k[len('builtFrom_1_'):]] = v
            additions[baseline['unit_paths'][producer]].append(values)
        path.write_text('# National game adaptation; combat/economy/AI inherited unchanged.\n' + ''.join(
            '\n[' + s + ']\n' + ''.join(f'{k}: {v}\n' for k, v in values.items()) for s, values in own.items()))
    records = []
    for relative in sorted(additions.keys() | previous.keys()):
        path = ROOT / relative
        original = path.read_bytes()
        if relative in previous:
            suffix = previous[relative]['append_text'].encode()
            assert original.endswith(suffix), relative
            original = original[:-len(suffix)]
        assert hashlib.sha256(original).hexdigest() == baseline['files'][relative], relative
        appendix = ''
        for index, values in enumerate(additions[relative], 1):
            appendix += f'\n[canBuild_arsenal_{index}]\n' + ''.join(f'{k}: {v}\n' for k, v in values.items())
        path.write_bytes(original + appendix.encode())
        if appendix:
            records.append({'file': relative, 'original_sha256': baseline['files'][relative],
                            'append_text': appendix, 'options': [r['name'] for r in additions[relative]]})
    target.write_text(json.dumps(records, ensure_ascii=False, indent=2) + '\n')
    print('Explicit production additions:', sum(len(r['options']) for r in records), 'in', len(records), 'existing producers')


if __name__ == '__main__':
    apply_production(json.loads((DOCS / 'expansion-manifest.json').read_text()))
