"""Adapt copies of painted sprite surfaces; retain alpha and protected pixels.

ImageMagick only decodes originals. All masks and output RGBA PNGs are recorded
and checked, without modifying an original or projectile/effect image.
"""
import colorsys
import gzip
import hashlib
import json
import struct
import subprocess
import zlib
from functools import lru_cache

from arsenal_audit import BASE, DOCS, ROOT, inherited
from modlib import reference_path, fields


@lru_cache(None)
def rgba(relative):
    path = ROOT / relative
    w, h = map(int, subprocess.check_output(['magick', 'identify', '-format', '%w %h', str(path)]).split())
    raw = subprocess.check_output(['magick', str(path), '-depth', '8', 'rgba:-'])
    assert len(raw) == w * h * 4, relative
    return w, h, raw


def team(r, g, b):
    return (g > r * 1.5 and g > b * 1.5) or (r == b and g > r)


def paint(pixel):
    r, g, b, a = pixel
    if a < 128 or team(r, g, b):
        return False
    h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    # Protect dark wheels/tracks/shadows, neutral metal, bright markings and
    # saturated glass/insignia. The paint mask is deliberately conservative.
    return .17 < v < .93 and .12 < s < .78 and .055 < h < .50


def png(path, w, h, raw):
    def chunk(kind, payload):
        return struct.pack('>I', len(payload)) + kind + payload + struct.pack('>I', zlib.crc32(kind + payload) & 0xffffffff)
    rows = b''.join(b'\0' + raw[y * w * 4:(y + 1) * w * 4] for y in range(h))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
                     + chunk(b'IDAT', zlib.compress(rows, 9)) + chunk(b'IEND', b''))


def main():
    manifest = json.loads((DOCS / 'expansion-manifest.json').read_text())
    baseline = json.loads(gzip.decompress(BASE.read_bytes()))
    prior = json.loads((DOCS / 'texture-manifest.json').read_text()) if (DOCS / 'texture-manifest.json').exists() else {'files': []}
    samples, palettes = {}, {}
    for nation in baseline['nations']:
        code = nation['hq'][2:].upper()
        candidates = []
        for name in nation['reachable']:
            path = baseline['unit_paths'][name]
            if not any(x in path for x in ('/4a_apc_ifv_mcv/', '/6a_mbt/', '/5a_spa/', '/5b_mlrs/', '/5c_spaa/')):
                continue
            data = inherited(ROOT / path)
            image = data.get('graphics', {}).get('image', 'NONE')
            if image.upper() in {'NONE', 'AUTO'}:
                continue
            p = reference_path(ROOT / path, image, ROOT).resolve()
            if p.is_file():
                rel = p.relative_to(ROOT).as_posix()
                candidates.append((0 if code.lower() in path.lower() else 1, rel))
        chosen = list(dict.fromkeys(p for _, p in sorted(candidates)))[:5]
        samples[code] = chosen
        colors = []
        for p in chosen:
            _, _, raw = rgba(p)
            for i in range(0, len(raw), 4):
                pixel = raw[i:i + 4]
                if paint(pixel):
                    colors.append(colorsys.rgb_to_hsv(*(v / 255 for v in pixel[:3])))
        assert colors, code
        colors.sort(key=lambda c: c[2])
        # Keep the recipient's observed dark/mid/light paint hues and saturation;
        # source brightness retains highlights, wear and fine sprite detail.
        palettes[code] = [colors[int((len(colors) - 1) * q)][:2] for q in (.2, .5, .8)]
    for code, parent in [('USMC', 'US'), ('RUVDV', 'RU'), ('EUAF', 'US')]:
        samples[code], palettes[code] = samples[parent], palettes[parent]
    records, destinations = [], {}
    for row in manifest['units']:
        code = row['nation']
        replacements = {}
        for component in row['graphics']:
            source = component['source']
            identity = (code, source)
            if identity not in destinations:
                w, h, raw = rgba(source)
                result, changed, mask = bytearray(raw), 0, bytearray(w * h)
                for i in range(0, len(raw), 4):
                    old = raw[i:i + 4]
                    if not paint(old):
                        continue
                    hue, sat, value = colorsys.rgb_to_hsv(*(v / 255 for v in old[:3]))
                    band = min(2, int(value * 3))
                    target_hue, target_sat = palettes[code][band]
                    rgb = bytes(round(v * 255) for v in colorsys.hsv_to_rgb(target_hue, target_sat, value))
                    if rgb != old[:3]:
                        result[i:i + 3] = rgb
                        mask[i // 4] = 255
                        changed += 1
                assert result[3::4] == raw[3::4]
                assert all(result[i:i + 4] == raw[i:i + 4] for i in range(0, len(raw), 4) if not paint(raw[i:i + 4]))
                destination = None
                if changed:
                    token = hashlib.sha256(source.encode()).hexdigest()[:16]
                    destination = f'Factions/arsenal_expansion/{code}/sprites/{token}.png'
                    png(ROOT / destination, w, h, result)
                    mask_path = f'docs/arsenal_expansion/masks/{code}/{token}.png'
                    png(ROOT / mask_path, w, h, b''.join(bytes([v, v, v, 255]) for v in mask))
                records.append({'nation': code, 'source': source, 'file': destination, 'width': w, 'height': h,
                                'changed_pixels': changed, 'protected_pixels': w * h - changed,
                                'source_sha256': hashlib.sha256((ROOT / source).read_bytes()).hexdigest(),
                                'alpha_sha256': hashlib.sha256(raw[3::4]).hexdigest(),
                                'mask': mask_path if changed else None,
                                'status': 'adapted' if changed else 'retained: no eligible painted surface'})
                destinations[identity] = destination
            replacements[(component['section'], component['key'])] = destinations[identity] or source
        path = ROOT / row['file']
        data = fields(path)
        for (section, key), destination in replacements.items():
            data.setdefault(section, {})[key] = 'ROOT:' + destination
        text = '# National game adaptation; combat/economy/AI inherited unchanged.\n'
        for section, values in data.items():
            text += '\n[' + section + ']\n' + ''.join(f'{key}: {value}\n' for key, value in values.items())
        path.write_text(text)
    retained = {r[k] for r in records for k in ('file', 'mask') if r[k]}
    for r in prior['files']:
        for key in ('file', 'mask'):
            path = r[key]
            if path and path not in retained:
                assert path not in baseline['files'] and path.startswith(('Factions/arsenal_expansion/', 'docs/arsenal_expansion/masks/'))
                (ROOT / path).unlink(missing_ok=True)
    (DOCS / 'texture-manifest.json').write_text(json.dumps({'samples': samples, 'palettes_hs': palettes, 'files': records}, ensure_ascii=False, indent=2) + '\n')
    # Exact additions let the existing preservation suite keep checking every
    # original path while accepting only this generated namespace.
    fixture = {'schema': 1,
               'new_configs': sorted(row['file'] for row in manifest['units']),
               'new_assets': sorted(row['file'] for row in records if row['file']),
               'new_localization_configs': sorted(row['file'] for row in manifest['units'])}
    (ROOT / 'tests/fixtures/arsenal-additions.json').write_text(json.dumps(fixture, ensure_ascii=False, indent=2) + '\n')
    # A contact sheet supports human review of multiple existing sprites/nation.
    args = ['magick', 'montage']
    for code, paths in samples.items():
        if code in {'USMC', 'RUVDV', 'EUAF'}:
            continue
        for path in paths[:3]:
            args.extend(['-label', code, str(ROOT / path)])
    subprocess.run(args + ['-font', 'DejaVu-Sans', '-pointsize', '12', '-background', '#30343a', '-fill', 'white',
                           '-geometry', '100x100+4+4', '-tile', '6x', str(DOCS / 'national-style-reference.png')], check=True)
    print('Texture copies:', sum(bool(r['file']) for r in records), 'retained neutral components:', sum(not r['file'] for r in records))


if __name__ == '__main__':
    main()
