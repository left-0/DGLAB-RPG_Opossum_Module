"""Index the verified Asylum PC game's clips and serialized SoundManager categories."""
import hashlib
import json
from pathlib import Path
import struct
import sys

import UnityPy


def build_catalog(data):
    bundle, resource, level = (data / name for name in ('sharedassets0.assets', 'sharedassets0.resource', 'level0'))
    obj = next(obj for obj in UnityPy.load(str(level)).objects if obj.path_id == 518 and obj.type.name == 'MonoBehaviour')
    raw = obj.get_raw_data()
    assert len(raw) == 7124 and struct.unpack_from('<iq', raw, 16) == (1, 1833)
    categories = {}
    main = struct.unpack_from('<iq', raw, 152)
    assert main[0] == 2
    categories[main[1]] = ['bgm']
    position = 164
    for kind in ('bgm', 'se', 'voice'):
        count, = struct.unpack_from('<i', raw, position)
        position += 4
        for _ in range(count):
            file_id, clip_id = struct.unpack_from('<iq', raw, position)
            position += 12
            if clip_id:
                assert file_id == 2
                kinds = categories.setdefault(clip_id, [])
                if kind not in kinds:
                    kinds.append(kind)
    assert raw[position:] == bytes(12)
    clips = []
    with resource.open('rb') as stream:
        for obj in UnityPy.load(str(bundle)).objects:
            if obj.type.name != 'AudioClip':
                continue
            clip = obj.parse_as_object()
            audio = clip.m_Resource
            assert audio.m_Source == resource.name and audio.m_Size > 0
            stream.seek(audio.m_Offset)
            assert stream.read(4) == b'FSB5'
            clips.append(dict(id=obj.path_id, name=clip.m_Name, kinds=categories.get(obj.path_id, ['other']),
                              offset=audio.m_Offset, size=audio.m_Size, durationMs=round(clip.m_Length * 1000),
                              rate=clip.m_Frequency, channels=clip.m_Channels))
    files = {}
    for file in (bundle, resource, level):
        with file.open('rb') as src:
            files[file.name] = dict(size=file.stat().st_size, sha256=hashlib.file_digest(src, 'sha256').hexdigest())
    return dict(schema=1, resource=resource.name, files=files, clips=sorted(clips, key=lambda clip: clip['id']))


if __name__ == '__main__':
    from collections import Counter
    index = build_catalog(Path(sys.argv[1]) / 'Asylum_Data')
    target = Path(sys.argv[2]); target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(index, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    print(len(index['clips']), Counter(tuple(clip['kinds']) for clip in index['clips']))
