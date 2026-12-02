import io
from pathlib import Path
import sys
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from audit_public import check_bytes, check_name, inspect_archive


class PrivacyAuditTests(unittest.TestCase):
    def test_private_credentials_detected_in_raw_and_utf16(self):
        private = 'private-fixture-value-never-real'
        for encoding in ('utf-8', 'utf-16-le'):
            self.assertTrue(check_bytes(private.encode(encoding), 'fixture', [private]))

    def test_escaped_and_forward_slash_private_paths_detected(self):
        path = 'Q:\\private-fixture\\game'
        for text in (path, path.replace('\\', '/'), path.replace('\\', '\\\\')):
            self.assertTrue(check_bytes(text.encode(), 'fixture', [path]))

    def test_game_install_files_and_env_variants_rejected(self):
        for name in ('.env.local', 'game/.dglab-heal/state.json', 'DGLAB-Kurea.config', 'settings.json'):
            self.assertTrue(check_name(name), name)
        self.assertFalse(check_name('examples/rules.json'))

    def test_nested_archive_is_checked(self):
        inner, outer = io.BytesIO(), io.BytesIO()
        with zipfile.ZipFile(inner, 'w') as archive: archive.writestr('settings.json', '{}')
        with zipfile.ZipFile(outer, 'w') as archive: archive.writestr('nested.zip', inner.getvalue())
        self.assertTrue(inspect_archive(outer.getvalue(), 'fixture.zip'))
