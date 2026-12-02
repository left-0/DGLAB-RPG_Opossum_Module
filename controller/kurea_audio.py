"""Read audio by verified offset in the known Kurea resource pack (no game launch)."""
from datetime import datetime
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import wave

from kurea import kurea_content
from unity_audio import is_mg, unity_content


def assets():
    base=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parents[1]))
    from runtime_deps import package_path
    decoder=package_path('decoder')
    return base/'plugin/KureaAudio/audio-index.json', decoder/'vgmstream-cli.exe'


@lru_cache(maxsize=6)
def _verified_catalog(folder, index, stamp):
    catalog=json.loads(index.read_text(encoding='utf-8'))
    data=Path(folder)
    for name, expected in catalog['files'].items():
        path = data / name
        if path.stat().st_size!=expected['size']:
            raise ValueError('游戏音频资源版本与内置索引不同，不能安全试听或导出。')
        with path.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=expected['sha256']:
                raise ValueError('游戏音频资源版本与内置索引不同，不能安全试听或导出。')
    return catalog['clips']


def catalog_for(folder):
    data=kurea_content(folder)
    index, _ = assets()
    if data is not None:
        resource = 'resources.resource'
        files = ('data.unity3d', resource)
    else:
        data = unity_content(folder)
        if not is_mg(data):raise ValueError('这个 Unity 游戏还没有音频资源索引。')
        resource = 'sharedassets0.resource'
        files = ('sharedassets0.assets', resource, 'level0')
        index = index.parent.parent/'UnityAudio/mg-audio-index.json'
    stamp=tuple((stat.st_size,stat.st_mtime_ns) for stat in ((data/name).stat() for name in files))
    return data/resource, _verified_catalog(str(data),index,stamp)


def wav_export_bytes(clips):
    return sum((clip['durationMs']+10)*clip['rate']*clip['channels']*2//1000 for clip in clips)+64*1024**2


def find_clip(clips, kind, name, duration_ms=None):
    matches=[clip for clip in clips if clip['name'].casefold()==name.casefold() and kind in clip['kinds']]
    if not matches:raise FileNotFoundError(f'音频索引中没有 {kind}/{name}。')
    if len(matches)==1:return matches[0]
    if type(duration_ms) in (int,float) and duration_ms>0:
        nearby=[clip for clip in matches if abs(clip['durationMs']-duration_ms)<=max(80,clip['durationMs']*.06)]
        if len(nearby)==1:return nearby[0]
    raise ValueError(f'{name} 有多个同名片段，这条日志的时长不足以区分。可导出后按编号分别试听。')


def decode_clip(resource, clip, output, scratch):
    with resource.open('rb') as stream:
        stream.seek(clip['offset']); payload=stream.read(clip['size'])
    if len(payload)!=clip['size']:
        raise ValueError('音频资源不完整或与索引不符。')
    return decode_payload(payload,clip['durationMs'],output,scratch)


def decode_payload(payload, expected_ms, output, scratch):
    _,decoder=assets()
    from runtime_deps import ensure_package
    decoder = ensure_package('decoder') / 'vgmstream-cli.exe'
    if not payload.startswith(b'FSB5'):raise ValueError('音频资源不是已支持的 FSB5 格式。')
    sample=scratch/'clip.fsb'
    sample.write_bytes(payload)
    staged=scratch/'clip.wav'
    staged.unlink(missing_ok=True)
    command=[str(decoder),'-i','-o',str(staged),str(sample)]
    process=subprocess.run(command,capture_output=True,timeout=90,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if process.returncode or not staged.is_file():raise ValueError('无法解码此音频。')
    with wave.open(str(staged),'rb') as wav:
        duration=round(wav.getnframes()/wav.getframerate()*1000)
        if abs(duration-expected_ms)>100 or wav.getnframes()==0:
            raise ValueError('解码后时长不符。')
    if output is not None:
        # scratch preview is on a temp drive, bulk scratch is on the output drive.
        staged.replace(output)
        return duration
    return staged.read_bytes()


def preview(folder, kind, name, duration_ms=None):
    resource,clips=catalog_for(folder)
    clip=find_clip(clips,kind,name,duration_ms)
    with tempfile.TemporaryDirectory(prefix='dglab-unity-audio-') as temp:
        return decode_clip(resource,clip,None,Path(temp)),'audio/wav'


def _file_stem(name):
    stem=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',name).strip(' .')[:110].rstrip(' .') or 'AudioClip'
    if re.fullmatch(r'(?i:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])',stem.split('.')[0]):stem='_'+stem
    return stem


def export_kurea_audio(folder, progress=None, cancel=None, *, parent=None):
    resource,clips=catalog_for(folder)
    return export_indexed_audio(folder, clips, lambda clip, output, scratch: decode_clip(resource, clip, output, scratch),
                                progress, cancel, parent=parent)


def export_indexed_audio(folder, clips, decode, progress=None, cancel=None, *, parent=None):
    game=Path(folder).resolve()
    if parent is None:
        parent=game/'DGLAB-RPG_可播放音频'
        if not parent.resolve().is_relative_to(game):raise ValueError('导出目录指向游戏目录之外。')
    # One copy per clip; extra disk headroom accounts for headers and temporary compressed data.
    needed=wav_export_bytes(clips)
    parent=Path(parent).resolve()
    if shutil.disk_usage(parent if parent.is_dir() else parent.parent).free<needed:
        raise ValueError(f'导出 WAV 约需要 {needed/1024**3:.1f} GB，请先腾出空间。')
    parent.mkdir(exist_ok=True)
    output=parent/datetime.now().strftime('%Y%m%d-%H%M%S-%f');output.mkdir()
    records=[];failures=[];used=set();cancelled=False
    with tempfile.TemporaryDirectory(prefix='.decode-',dir=output) as work:
        for index,clip in enumerate(clips,1):
            if cancel and cancel.is_set():cancelled=True;break
            kind=clip['kinds'][0]; stem=_file_stem(clip['name']); target=output/kind/(stem+'.wav')
            while target.relative_to(output).as_posix().casefold() in used:
                stem+=f' [{clip["id"]}]';target=output/kind/(stem+'.wav')
            used.add(target.relative_to(output).as_posix().casefold())
            target.parent.mkdir(exist_ok=True)
            metadata={'name':clip['name'],'categories':clip['kinds'],'assetId':clip['id']}
            try:
                duration=decode(clip,target,Path(work))
                records.append(dict(metadata,file=target.relative_to(output).as_posix(),durationMs=duration,bytes=target.stat().st_size))
            except (OSError,ValueError,EOFError,wave.Error,subprocess.TimeoutExpired) as error:
                failures.append(dict(metadata,error=str(error)))
            if progress and (index==1 or index%10==0 or index==len(clips)):
                progress({'done':index,'total':len(clips),'exported':len(records),'failed':len(failures)})
    report={'output':str(output),'total':len(clips),'exported':len(records),'failed':len(failures),
            'cancelled':cancelled,'files':records,'errors':failures}
    (output/'导出记录.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return report
