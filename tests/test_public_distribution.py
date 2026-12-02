import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'controller'))
from features import import_rules, migrate_profiles
import runtime_deps as deps


class PublicDistributionTests(unittest.TestCase):
    def test_blank_profile_never_resolves_working_directory_as_game(self):
        settings = dict(gameFolder='', rules=[], cap=20, translationFile='')
        self.assertEqual(migrate_profiles(settings), '__unselected__')
        self.assertEqual(settings['profiles']['__unselected__']['name'], '未选择游戏')
        self.assertEqual(settings['gameFolder'], '')
        self.assertEqual(settings['rules'], [])

    def test_example_rules_import_disabled_with_actual_loudness_id(self):
        data = json.loads((Path(__file__).resolve().parents[1] / 'examples/rules.json').read_text(encoding='utf-8'))
        rules, count = import_rules([], data)
        self.assertEqual(count, 2)
        self.assertFalse(any(rule['enabled'] for rule in rules))
        self.assertEqual(rules[1]['waveformId'], 'loudness')

    def test_official_component_archive_allowlist_and_reuse(self):
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, 'w') as archive:
            archive.writestr('player.exe', b'player')
            archive.writestr('../../outside.txt', b'do not extract')
        package = dict(version='test', url='https://example.invalid/file.zip',
                       sha256=hashlib.sha256(payload.getvalue()).hexdigest(), maxBytes=2048,
                       files=('player.exe',), fileHashes={'player.exe': hashlib.sha256(b'player').hexdigest()})
        with tempfile.TemporaryDirectory() as temporary:
            with patch.dict(deps.PACKAGES, {'fixture': package}), \
                 patch.object(deps, 'cache_root', return_value=Path(temporary)), \
                 patch.object(deps, '_download', return_value=payload.getvalue()) as download:
                folder = deps.ensure_package('fixture')
                self.assertEqual((folder / 'player.exe').read_bytes(), b'player')
                self.assertEqual(set(p.name for p in folder.iterdir()), {'player.exe', 'verified.json'})
                self.assertEqual(deps.ensure_package('fixture'), folder)
                download.assert_called_once()
                (folder / 'player.exe').write_bytes(b'damaged')
                # Updating the writable cache manifest must not legitimize the tampered executable.
                (folder / 'verified.json').write_text(json.dumps({'player.exe': hashlib.sha256(b'damaged').hexdigest()}))
                deps.ensure_package('fixture')
                self.assertEqual(download.call_count, 2)
                self.assertEqual((folder / 'player.exe').read_bytes(), b'player')

    def test_download_rejects_hash_failure_and_network_error(self):
        class Response(io.BytesIO):
            def geturl(self): return 'https://example.invalid/asset'
        package = dict(url='https://example.invalid/asset', sha256='0' * 64, maxBytes=100)
        with patch.object(deps.urllib.request, 'urlopen', return_value=Response(b'bad')):
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                deps._download(package)
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(deps, 'cache_root', return_value=Path(temporary)), \
             patch.object(deps, '_download', side_effect=OSError('offline')):
            with self.assertRaisesRegex(ValueError, '离线准备'):
                deps.ensure_package('decoder')
            self.assertFalse(deps.package_path('decoder').exists())


if __name__ == '__main__':
    unittest.main()
