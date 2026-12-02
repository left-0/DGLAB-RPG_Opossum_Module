"""Build the metadata-only Yakuzarogue 1.1.3 catalog from a UnityPy discovery dump."""
from collections import Counter
from pathlib import Path, PurePosixPath
import hashlib
import json
import ntpath
import re
import struct
import sys

from lz4.block import decompress


def classify(asset):
    path=PurePosixPath(asset.casefold()); parts=path.parts[:-1]; name=path.stem
    if any(x in ('背景音乐','bgm','music') for x in parts):return 'bgm','原始音乐目录'
    if name.startswith(('bgm_','au_bgm_')) or name.endswith('_bgm'):
        return 'bgm','音乐文件名'
    if len(parts)==3 and parts[-1]=='audio' and name in {
        'battle1','battle2','blank','event_1','event_2','rikanight','rikanoon','normalxun','fishing',
    }:return 'bgm','根目录曲目名称'
    if any(x in ('男女声','voice','语音','宣传') for x in parts):return 'voice','原始人声目录'
    if name in {'talkman','xianliao','801_jiao','manbehit','behit','au_role_rika_first','rika2'}:
        return 'voice','人声文件名'
    if any(x.startswith(('h音效','新h音效','处刑音效')) and x!='h音效其他' for x in parts) or any(x in ('拘束','自慰') for x in parts):
        return 'voice','场景人声或人声混合轨目录'
    if re.match(r'^\d+_(?:h_(?:fast|middle|slow)|rouxiong|tianb)',name):return 'voice','场景轨文件名'
    return 'se','音效、环境音或未单独标注的原始目录'


def bundle_index(path):
    packed=path.read_bytes(); key=packed[0]^ord('U')
    data=packed.translate(bytes(value^key for value in range(256))) if key else packed
    signature,position=data[:8],8
    assert signature==b'UnityFS\0'
    version,=struct.unpack_from('>I',data,position);position+=4
    for _ in range(2):position=data.index(0,position)+1
    size,metadata_size,metadata_raw,flags=struct.unpack_from('>QIII',data,position);position+=20
    assert size==len(data)
    if version>=7:position=(position+15)&~15
    if flags&128:raw=data[-metadata_size:]
    else:raw=data[position:position+metadata_size];position+=metadata_size
    mode=flags&63
    if mode in (2,3):raw=decompress(raw,uncompressed_size=metadata_raw)
    else:assert mode==0
    assert len(raw)==metadata_raw
    if flags&512:position=(position+15)&~15
    count,=struct.unpack_from('>I',raw,16);offset=20; blocks=[]
    for _ in range(count):
        expanded,compressed,flag=struct.unpack_from('>IIH',raw,offset);offset+=10
        assert flag&63 in (0,2,3)
        blocks.append([compressed,expanded,flag&63])
    nodes,=struct.unpack_from('>I',raw,offset);offset+=4; sections={}
    for _ in range(nodes):
        start,length,_flags=struct.unpack_from('>QQI',raw,offset);offset+=20
        end=raw.index(0,offset);name=raw[offset:end].decode('utf-8');offset=end+1
        sections[name]=(start,length)
    assert position+sum(block[0] for block in blocks)<=len(data)
    return dict(sha256=hashlib.sha256(packed).hexdigest(),size=len(data),key=key,start=position,blocks=blocks),sections


def build(data, discovery):
    # Confirm that every audio asset declared by the package manifest was found.
    manifest,=sorted((data/'StreamingAssets/DefaultPackage').glob('DefaultPackage_*.bytes'))
    raw=manifest.read_bytes()
    declared={m.decode().casefold() for m in re.findall(rb'(Assets/[\x20-\x7e\x80-\xff]{1,200}?\.(?:wav|mp3|ogg))(?=\x00|[^\x20-\x7e\x80-\xff])',raw,re.I)}
    assert declared and declared <= {clip['asset'].casefold() for clip in discovery}
    bundles={}; sections={}; clips=[]
    for clip in sorted(discovery,key=lambda item:(item['asset'].casefold(),item['id'])):
        bundle='StreamingAssets/'+clip['bundle']
        if bundle not in bundles:bundles[bundle],sections[bundle]=bundle_index(data/bundle)
        relative,length=sections[bundle][ntpath.basename(clip['source'])]
        assert 0<=clip['off']<clip['off']+clip['size']<=length
        kind,basis=classify(clip['asset'])
        clips.append(dict(id=len(clips)+1,kind=kind,basis=basis,source=clip['asset'],name=clip['name'],
                          durationMs=round(clip['time']*1000),rate=clip['rate'],channels=clip['channels'],
                          bundle=bundle,offset=relative+clip['off'],size=clip['size']))
    # Two short startup clips live outside the streaming packages.
    import UnityPy
    base='sharedassets0.resource'; payload=(data/base).read_bytes()
    bundles[base]=dict(size=len(payload),sha256=hashlib.sha256(payload).hexdigest())
    env=UnityPy.load(str(data/'sharedassets0.assets'))
    for reader in env.objects:
        if reader.type.name!='AudioClip':continue
        obj=reader.parse_as_object(); res=obj.m_Resource
        assert res.m_Source==base and payload[res.m_Offset:res.m_Offset+4]==b'FSB5'
        clips.append(dict(id=len(clips)+1,kind='se',basis='内置界面音效',source=f'sharedassets0.assets/{obj.m_Name}',
                          name=obj.m_Name,durationMs=round(obj.m_Length*1000),rate=obj.m_Frequency,channels=obj.m_Channels,
                          bundle=base,offset=res.m_Offset,size=res.m_Size))
    return dict(schema=1,manifest=dict(file=manifest.relative_to(data).as_posix(),sha256=hashlib.sha256(raw).hexdigest()),
                bundles=bundles,clips=clips)


if __name__=='__main__':
    discovery=json.loads(Path(sys.argv[2]).read_text(encoding='utf-8'))
    result=build(Path(sys.argv[1])/'Yakuzarogue_Data',discovery)
    output=Path(sys.argv[3]);output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(result,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8')
    print(dict(Counter(item['kind'] for item in result['clips'])))
