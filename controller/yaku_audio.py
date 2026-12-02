"""Read the verified Yakuzarogue 1.1.3 audio catalog without starting the game."""
from collections import defaultdict
from datetime import datetime
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import wave

from kurea_audio import _file_stem, decode_payload


CATEGORIES={'se':'音效','voice':'语音','bgm':'背景音乐'}


def yaku_content(folder):
    root=Path(folder).resolve()
    data=root/'Yakuzarogue_Data'
    if (root/'Yakuzarogue.exe').is_file() and (data/'globalgamemanagers').is_file() and (data/'StreamingAssets/DefaultPackage').is_dir():
        return data
    return None


@lru_cache(maxsize=1)
def _index():
    base=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parents[1]))
    return json.loads((base/'plugin/YakuAudio/audio-index.json').read_text(encoding='utf-8'))


@lru_cache(maxsize=256)
def _verify(path, size, stamp, expected):
    with path.open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest()!=expected:
            raise ValueError(f'资源包与 v1.1.3 索引不符：{path.name}')


def catalog(folder):
    data=yaku_content(folder)
    if data is None:raise ValueError('请选择《Yakuzarogue v1.1.3》的游戏根目录。')
    index=_index()
    manifest=index['manifest']
    path=data/manifest['file']
    stat=path.stat()
    _verify(path,stat.st_size,stat.st_mtime_ns,manifest['sha256'])
    return data,index


def entries(folder):
    return catalog(folder)[1]['clips']


def _blocks(path, meta):
    from lz4.block import decompress

    stat=path.stat()
    if stat.st_size!=meta['size']:raise ValueError(f'资源包大小与索引不符：{path.name}')
    _verify(path,stat.st_size,stat.st_mtime_ns,meta['sha256'])
    if 'blocks' not in meta:return path.read_bytes()
    key=meta['key']; table=bytes(i^key for i in range(256)) if key else None
    with path.open('rb') as stream:
        stream.seek(meta['start'])
        result=bytearray()
        for size,raw_size,codec in meta['blocks']:
            data=stream.read(size)
            if len(data)!=size:raise ValueError('Unity 资源块不完整。')
            if table:data=data.translate(table)
            if codec in (2,3):data=decompress(data,uncompressed_size=raw_size)
            elif codec!=0:raise ValueError('不支持此资源块的压缩格式。')
            if len(data)!=raw_size:raise ValueError('Unity 资源块大小不符。')
            result.extend(data)
    return result


def _extract(blocks,clip,output,scratch):
    start=clip['offset']; stop=start+clip['size']
    if start<0 or stop>len(blocks):raise ValueError('索引中的音频范围超出资源包。')
    payload=blocks[start:stop]
    return decode_payload(payload,clip['durationMs'],output,scratch)


def preview(folder, clip_id):
    data,index=catalog(folder)
    clip=next((item for item in index['clips'] if item['id']==clip_id),None)
    if clip is None:raise ValueError('该音频已经不在资源列表中。')
    source=clip['bundle']
    payload=_blocks(data/source,index['bundles'][source])
    with tempfile.TemporaryDirectory(prefix='dglab-yaku-preview-') as temp:
        return _extract(payload,clip,None,Path(temp)), 'audio/wav'


def preview_playback(folder, kind, name, observed_duration=None):
    matches=[clip for clip in entries(folder) if clip['name']==name and clip['kind']==kind]
    if not matches:
        raise FileNotFoundError('音频资源索引中未找到：'+name)
    if len(matches)>1:
        if not observed_duration:
            raise ValueError('有多个同名音频，请在“游戏音频库”选择。')
        matches.sort(key=lambda clip:abs(clip['durationMs']-observed_duration))
        if abs(matches[0]['durationMs']-observed_duration)+25 >= abs(matches[1]['durationMs']-observed_duration):
            raise ValueError('有多个同名音频，请在“游戏音频库”选择。')
    return preview(folder,matches[0]['id'])


def export_yaku(folder,progress=None,cancel=None,*,parent=None):
    data,index=catalog(folder)
    clips=index['clips']; grouped=defaultdict(list)
    for clip in clips:grouped[clip['bundle']].append(clip)
    game=Path(folder).resolve()
    if parent is None:
        parent=game/'DGLAB-RPG_可播放音频'
        if not parent.resolve().is_relative_to(game):raise ValueError('导出目录指向游戏目录之外。')
    parent=Path(parent).resolve()
    needed=sum((c['durationMs']+100)*c['rate']*c['channels']*2//1000 for c in clips)+128*1024**2
    if shutil.disk_usage(parent if parent.is_dir() else parent.parent).free<needed:
        raise ValueError(f'全部导出为 WAV 约需 {needed/1024**3:.1f} GiB，请先腾出空间。')
    parent.mkdir(exist_ok=True)
    output=parent/datetime.now().strftime('%Y%m%d-%H%M%S-%f'); output.mkdir()
    for kind in CATEGORIES:(output/kind).mkdir()
    used=set(); successes=[]; failures=[]; done=0
    with tempfile.TemporaryDirectory(prefix='.decode-',dir=output) as work:
        for bundle,group in grouped.items():
            if cancel and cancel.is_set():break
            try:
                blocks=_blocks(data/bundle,index['bundles'][bundle]); load_error=None
            except (OSError,ValueError,RuntimeError) as error:
                blocks=None;load_error=str(error)
            for clip in group:
                if cancel and cancel.is_set():break
                metadata={key:clip[key] for key in ('id','name','kind','source','basis')}
                relative=Path(clip['kind'])/(_file_stem(clip['name'])+'.wav')
                if relative.as_posix().casefold() in used:
                    stem=relative.stem; suffix=clip['id']; collision=1
                    while relative.as_posix().casefold() in used:
                        relative=relative.with_name(f'{stem} [{suffix}-{collision}].wav');collision+=1
                used.add(relative.as_posix().casefold())
                try:
                    if load_error:raise ValueError(load_error)
                    target=output/relative
                    duration=_extract(blocks,clip,target,Path(work))
                    successes.append(dict(metadata,file=relative.as_posix(),durationMs=duration,bytes=target.stat().st_size))
                except (OSError,ValueError,EOFError,wave.Error,subprocess.TimeoutExpired) as error:
                    failures.append(dict(metadata,error=str(error)))
                done+=1
                if progress and (done==1 or done%10==0 or done==len(clips)):
                    progress({'done':done,'total':len(clips),'exported':len(successes),'failed':len(failures)})
    report={'output':str(output),'total':len(clips),'exported':len(successes),'failed':len(failures),
            'cancelled':done<len(clips),'files':successes,'errors':failures}
    (output/'导出记录.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return report
