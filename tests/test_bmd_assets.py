"""Validate shipped sprite pixels, not just filenames or PNG headers."""
import hashlib
import json
from pathlib import Path
import struct
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]


def pixels(path):
    data = path.read_bytes()
    assert data[:8] == b'\x89PNG\r\n\x1a\n', path
    offset, compressed = 8, bytearray()
    while offset < len(data):
        length, = struct.unpack_from('>I', data, offset)
        kind = data[offset + 4:offset + 8]
        payload = data[offset + 8:offset + 8 + length]
        crc, = struct.unpack_from('>I', data, offset + 8 + length)
        assert zlib.crc32(kind + payload) & 0xffffffff == crc, path
        if kind == b'IHDR':
            width, height, depth, color, compression, filtering, interlace = struct.unpack('>IIBBBBB', payload)
            assert (depth, color, compression, filtering, interlace) == (8, 6, 0, 0, 0), path
        elif kind == b'IDAT':
            compressed.extend(payload)
        offset += length + 12
    raw = zlib.decompress(compressed)
    stride, previous, result = width * 4, bytearray(width * 4), []
    assert len(raw) == height * (stride + 1), path
    for y in range(height):
        base = y * (stride + 1)
        mode, row = raw[base], bytearray(raw[base + 1:base + 1 + stride])
        assert mode in range(5), path
        for i in range(stride):
            left, above = (row[i - 4] if i >= 4 else 0), previous[i]
            upper_left = previous[i - 4] if i >= 4 else 0
            if mode == 1:
                predictor = left
            elif mode == 2:
                predictor = above
            elif mode == 3:
                predictor = (left + above) // 2
            elif mode == 4:
                p = left + above - upper_left
                distances = (abs(p - left), abs(p - above), abs(p - upper_left))
                predictor = (left, above, upper_left)[distances.index(min(distances))]
            else:
                predictor = 0
            row[i] = (row[i] + predictor) & 255
        result.extend(tuple(row[i:i + 4]) for i in range(0, stride, 4))
        previous = row
    return width, height, result


class BmdAssets(unittest.TestCase):
    def test_all_26_systems_have_distinct_complete_transparent_artwork(self):
        records = json.loads((ROOT / 'docs/bmd-assets.json').read_text())
        self.assertEqual(len(records), 26)
        signatures = set()
        for record in records:
            radar = record.get('kind') == 'radar'
            self.assertEqual(len(record['files']), 2 if radar else 4)
            for index, name in enumerate(record['files']):
                with self.subTest(file=name):
                    path = ROOT / name
                    digest = hashlib.sha256(path.read_bytes()).digest()
                    self.assertNotIn(digest, signatures)
                    signatures.add(digest)
                    width, height, rgba = pixels(path)
                    self.assertEqual((width, height), (60, 60) if radar or record['static'] and index in (1, 3) else (48, 80))
                    self.assertTrue(any(pixel[3] == 0 for pixel in rgba))
                    painted = [(i % width, i // width) for i, pixel in enumerate(rgba) if pixel[3] > 25]
                    self.assertTrue(painted)
                    xs, ys = zip(*painted)
                    paint_width, paint_height = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
                    # Faint alpha noise previously shrank detailed vehicles to 12x23.
                    if radar:
                        self.assertGreaterEqual(paint_width, 35)
                        self.assertGreaterEqual(paint_height, 35)
                    elif index == 0:
                        self.assertGreaterEqual(paint_width, 18)
                        self.assertGreaterEqual(paint_height, 55)
                    self.assertGreater(min(xs), 0)
                    self.assertLess(max(xs), width - 1)
                    self.assertGreater(min(ys), 0)
                    self.assertLess(max(ys), height - 1)
                    if index == 0:
                        self.assertTrue(any(g > 150 and g > r * 1.5 and g > b * 1.5 and a > 128
                                            for r, g, b, a in rgba), 'Missing team-color green')
        self.assertEqual(len(signatures), 92)


if __name__ == '__main__':
    unittest.main()
