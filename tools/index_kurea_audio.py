"""Generate the metadata-only audio catalog for the supported Kurea build.

Requires UnityPy at build time. No audio bytes are written to the catalog.
"""
import hashlib
import json
from pathlib import Path
import struct
import sys

import UnityPy


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def build_catalog(data):
    bundle=data/'data.unity3d'
    resource=data/'resources.resource'
    env=UnityPy.load(str(bundle))
    clips={(obj.assets_file.name,obj.path_id):obj.parse_as_object()
           for obj in env.objects if obj.type.name=='AudioClip'}
    library,= [ref.deref() for obj in env.objects if obj.type.name=='ResourceManager'
              for name,ref in obj.parse_as_object().m_Container if name=='buildgenerated/audiolibrary']
    raw=library.get_raw_data(); endian=library.reader.endian
    # MonoBehaviour base (28 bytes), followed by the serialized, padded object name.
    length,=struct.unpack_from(endian+'I',raw,28)
    assert raw[32:32+length]==b'AudioLibrary'
    pos=32+((length+3)&~3); entries={}
    for kind in ('bgm','se','voice'):
        count,=struct.unpack_from(endian+'I',raw,pos);pos+=4
        assert 0<count<=len(clips)
        for _ in range(count):
            length,=struct.unpack_from(endian+'I',raw,pos);pos+=4
            assert 0<length<512
            raw[pos:pos+length].decode('utf-8')
            pos+=(length+3)&~3
            file_id,path_id,_volume=struct.unpack_from(endian+'iqf',raw,pos);pos+=16
            assert file_id==0
            key=(library.assets_file.name,path_id)
            clip=clips[key]; stream=clip.m_Resource
            assert stream.m_Source==resource.name and stream.m_Size>0
            if key not in entries:
                entries[key]=dict(id=path_id,name=clip.m_Name,kinds=[],offset=stream.m_Offset,size=stream.m_Size,
                                  durationMs=round(clip.m_Length*1000),rate=clip.m_Frequency,channels=clip.m_Channels)
            if kind not in entries[key]['kinds']:entries[key]['kinds'].append(kind)
    assert pos==len(raw) and set(entries)==set(clips)
    with resource.open('rb') as stream:
        for entry in entries.values():
            assert 0<=entry['offset']<=resource.stat().st_size-entry['size']
            stream.seek(entry['offset']); assert stream.read(4)==b'FSB5'
    return {'schema':1,'files':{path.name:{'size':path.stat().st_size,'sha256':sha256(path)} for path in (bundle,resource)},
            'clips':sorted(entries.values(),key=lambda entry:entry['id'])}


if __name__=='__main__':
    data=Path(sys.argv[1])/'Kurea Struggle_Data'
    output=Path(sys.argv[2]);catalog=build_catalog(data)
    output.write_text(json.dumps(catalog,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8')
    print(f"Indexed {len(catalog['clips'])} clips")
