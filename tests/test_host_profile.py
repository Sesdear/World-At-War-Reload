import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from host_profile import apply, configured_cap, patch_preferences


class HostProfile(unittest.TestCase):
    def test_only_host_number_changes_and_singleplayer_is_preserved(self):
        source = b'\xef\xbb\xbf[settings]\r\n# original\r\nteamUnitCapSinglePlayer:731\r\n teamUnitCapHostedGame : 250 \r\nvolume:0.7\r\n[keys]\r\nfoo:bar\r\n'
        self.assertEqual(patch_preferences(source, 40000), source.replace(b'250', b'40000'))
        self.assertEqual(configured_cap(), 150000)

    def test_current_target_matches_fragment_and_preserves_singleplayer(self):
        root = Path(__file__).resolve().parents[1]
        fragment = (root / 'config/host_40000.preferences.fragment').read_bytes()
        self.assertIn(b'teamUnitCapHostedGame:150000', fragment)
        source = b'[settings]\nteamUnitCapHostedGame:40000\nteamUnitCapSinglePlayer:731\n'
        self.assertEqual(patch_preferences(source, configured_cap()),
                         source.replace(b'HostedGame:40000', b'HostedGame:150000'))

    def test_ambiguous_or_missing_inputs_rejected(self):
        for data in (b'[settings]\nx:1\n', b'[settings]\nteamUnitCapHostedGame:xx\n',
                     b'[settings]\nteamUnitCapHostedGame:1\nteamUnitCapHostedGame:2\n',
                     b'[settings]\nteamUnitCapHostedGame:1\n[settings]\nx:2\n'):
            with self.subTest(data=data), self.assertRaises(ValueError):
                patch_preferences(data, 40000)
        with self.assertRaises(ValueError):
            patch_preferences(b'[settings]\nteamUnitCapHostedGame:1\n', 2147483648)

    def test_backup_atomic_update_and_concurrent_change_guard(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'preferences.ini'
            before = b'[settings]\nteamUnitCapHostedGame:250\nother:keep\n'
            after = patch_preferences(before, 40000)
            path.write_bytes(before)
            backup = apply(path, before, after)
            self.assertEqual(backup.read_bytes(), before)
            self.assertEqual(path.read_bytes(), after)
            with self.assertRaises(ValueError):
                apply(path, before, after)
            link = Path(folder) / 'link.ini'
            link.symlink_to(path)
            with self.assertRaises(ValueError):
                apply(link, after, before)
