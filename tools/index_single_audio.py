"""Build an offset index for the game's original UnityFS and raw audio resources."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
from pathlib import Path
import re
import struct
import sys

import UnityPy

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE/'controller'))
from single_audio import decompress


def read_struct(stream, fmt):
    return struct.unpack('>'+fmt, stream.read(struct.calcsize('>'+fmt)))


def string(stream):
    out = bytearray()
    for _ in range(1024):
        data = stream.read(1)
        if data == b'\0':
            return out.decode('utf-8')
        if not data:
            break
        out.extend(data)
    raise ValueError('Incomplete UnityFS string')


def storage(file):
    with file.open('rb') as stream:
        assert string(stream)=='UnityFS'
        version, = read_struct(stream,'I')
        string(stream)
        string(stream)
        total, compressed, uncompressed, flags = read_struct(stream,'QIII')
        if version>=7:
            stream.seek((stream.tell()+15)&~15)
        start = stream.tell()
        if flags&128:
            stream.seek(total-compressed)
        metadata = io.BytesIO(decompress(stream.read(compressed), uncompressed, flags&63))
        start = start if flags&128 else stream.tell()
        if flags&512:
            start = (start+15)&~15
    metadata.seek(16)
    count, = read_struct(metadata,'I')
    blocks = []
    position = 0
    for _ in range(count):
        size, packed, mode = read_struct(metadata,'IIH')
        blocks.append((position, start, packed, size, mode&63))
        position += size
        start += packed
    nodes = {}
    count, = read_struct(metadata,'I')
    for _ in range(count):
        start, size, _flags = read_struct(metadata,'QQI')
        nodes[string(metadata)] = (start, size)
    return blocks, nodes


def clip_blocks(blocks, offset, length):
    end = offset+length
    result = []
    for start, physical, packed, size, mode in blocks:
        first, last = max(start, offset), min(start+size, end)
        if first<last:
            result.append([physical, packed, size, mode, first-start, last-first])
    assert sum(row[-1] for row in result)==length
    return result


def kind_for(relative, name):
    if 'sound' in relative.parts:
        folder = relative.parts[relative.parts.index('sound')+1]
        return {'ambience':'bgs', 'bgm':'bgm', 'se':'se', 'voice':'voice'}.get(folder,'other')
    if re.match(r'(?i)[lp]\d{3}_',name):
        return 'voice'
    if re.match(r'(?i)\dP[_ ]',name):
        return 'bgm'
    return 'se' if name.casefold().startswith('se_') else 'other'


def index_file(root, file):
    from UnityPy.helpers.ResourceReader import get_resource_data
    relative = file.relative_to(root)
    env = UnityPy.load(str(file))
    rows = []
    block_map = None
    for obj in env.objects:
        if obj.type.name!='AudioClip':
            continue
        clip = obj.read()
        audio = clip.m_Resource
        node = audio.m_Source.replace('\\','/').rsplit('/',1)[-1]
        offset, size = audio.m_Offset, audio.m_Size
        payload = get_resource_data(audio.m_Source, obj.assets_file, offset, size)
        assert payload.startswith(b'FSB5') and len(payload)==size
        if len(relative.parts)==1:
            source = Path(node)
            descriptors = [[offset, size, size, 0, 0, size]]
        else:
            if block_map is None:
                block_map = storage(file)
            blocks, nodes = block_map
            node_start, node_size = nodes[node]
            assert offset+size<=node_size
            source = relative
            descriptors = clip_blocks(blocks, node_start+offset, size)
        rows.append(dict(name=clip.m_Name, source=source.as_posix(), kinds=[kind_for(relative,clip.m_Name)],
                         durationMs=round(clip.m_Length*1000), rate=clip.m_Frequency, channels=clip.m_Channels,
                         sha256=hashlib.sha256(payload).hexdigest(), blocks=descriptors))
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('game', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    root = args.game.resolve()/'Single By Choice_Data'
    sounds = root/'StreamingAssets/ProfessionalSingle/Windows/sound'
    paths = sorted(sounds.rglob('*.asset'))+sorted(root.glob('*.assets'))
    with ThreadPoolExecutor(4) as pool:
        rows = [row for parts in pool.map(lambda file: index_file(root,file), paths) for row in parts]
    # Exact copies are represented once. Preserve every proven category.
    unique = {}
    for row in rows:
        key = row['name'].casefold(), row['sha256']
        previous = unique.setdefault(key,row)
        for kind in row['kinds']:
            if kind not in previous['kinds']:
                previous['kinds'].append(kind)
    clips = sorted(unique.values(), key=lambda row: (row['kinds'][0], row['name'].casefold(), row['source']))
    for identity, clip in enumerate(clips,1):
        clip['id'] = identity
    args.output.write_text(json.dumps({'clips':clips},ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8')
    print(len(rows), 'source clips;', len(clips), 'unique clips',Counter(row['kinds'][0] for row in clips))


if __name__=='__main__':
    main()
