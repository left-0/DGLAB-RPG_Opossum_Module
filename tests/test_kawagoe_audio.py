import io
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import wave
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'controller'))
from kawagoe_audio import _index, _signature, asset_duration


def archive(name, payload):
    def packed(data):
        stream = zlib.compressobj(wbits=-15)
        return stream.compress(data)+stream.flush()
    audio = packed(payload)
    record = struct.pack('<QQQI', 0, len(payload), len(audio), 0)+bytes(24)+name.encode('cp932')+bytes(1)
    directory = packed(record)
    return b'PAK\x00\x10\x00\x06\x00'+bytes(8)+struct.pack('<I4xIII',24,1,len(record),len(directory))+bytes(4)+directory+audio


class PakAudioTests(unittest.TestCase):
    def test_directory_payload_and_exact_short_audio_duration(self):
        raw = io.BytesIO()
        with wave.open(raw, 'wb') as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(8000)
            wav.writeframes(bytes(800))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'voice.pak'
            path.write_bytes(archive('voice/test.wav',raw.getvalue()))
            assets = _index(_signature(path),'voice')
            self.assertEqual(len(assets),1)
            self.assertEqual(assets[0].read(),raw.getvalue())
            self.assertEqual(asset_duration(assets[0]),50)

    def test_rejects_parent_paths_and_truncated_audio(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'sound.pak'
            path.write_bytes(archive('../sample.wav',b'bad'))
            with self.assertRaises(ValueError):
                _index(_signature(path),'se')
            path.write_bytes(archive('sound/sample.wav',b'payload')[:-2])
            with self.assertRaises(ValueError):
                _index(_signature(path),'se')


if __name__ == '__main__':
    unittest.main()
