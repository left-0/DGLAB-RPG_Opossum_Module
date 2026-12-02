"""Decode into a new folder inside the selected game; never modify source assets."""
from datetime import datetime
import json
from pathlib import Path
import wave

from features import game_content
from media import audio_key, decode_audio, duration_ms, SUFFIXES, _valid_first_page


VARIANT_ORDER = {suffix: order for order, suffix in enumerate(
    ('.ogg', '.ogg_', '.rpgmvo', '.m4a', '.m4a_', '.rpgmvm'))}


def _audio_variants(files, content):
    groups = {}
    for path in files:
        relative = path.relative_to(content)
        variant = path.suffix.lower() in VARIANT_ORDER
        key = (True, relative.with_suffix('').as_posix().casefold()) if variant else (False, relative)
        groups.setdefault(key, []).append(path)
    return [sorted(group, key=lambda path: VARIANT_ORDER.get(path.suffix.lower(), 0))
            for group in groups.values()]


def _read_export_audio(source, key):
    if source.stat().st_size > 128*1024*1024:
        raise ValueError('音频超过 128 MB')
    data = decode_audio(source.read_bytes(), key)
    if data.startswith(b'OggS'):
        if not _valid_first_page(data):
            raise ValueError('Ogg 首页校验失败')
        return data, '.ogg'
    suffix = '.wav' if data.startswith(b'RIFF') else '.m4a' if data[4:8] == b'ftyp' else '.mp3'
    return data, suffix


def export_game_audio(folder, progress=None, cancel=None, *, parent=None):
    from kawagoe import kawagoe_content
    if kawagoe_content(folder):
        from kawagoe_audio import export_kawagoe
        return export_kawagoe(folder, progress, cancel, parent=parent)
    from nscripter_audio import nscripter_content, export_nscripter
    if nscripter_content(folder):
        return export_nscripter(folder, progress, cancel)
    from heal import heal_content, cocos_content
    if heal_content(folder) or cocos_content(folder):
        from heal_audio import export_heal
        return export_heal(folder, progress, cancel)
    from yaku_audio import export_yaku, yaku_content
    if yaku_content(folder):return export_yaku(folder,progress,cancel)
    from henten import henten_content, electron_content
    if not henten_content(folder) and electron_content(folder):
        from electron_audio import export_electron
        return export_electron(folder, progress, cancel)
    from yaku import il2cpp_content
    if il2cpp_content(folder):
        raise ValueError('这个 Unity IL2CPP 游戏仍需音频资源索引才能导出。')
    from kurea import kurea_content
    from unity_audio import is_mg, is_single, unity_content
    unity = unity_content(folder)
    if is_single(unity):
        from single_audio import export_single
        return export_single(folder, progress, cancel, parent=parent)
    if kurea_content(folder) or is_mg(unity):
        from kurea_audio import export_kurea_audio
        return export_kurea_audio(folder,progress,cancel,parent=parent)
    content = game_content(folder)
    game = content.parent if content.name.lower() == 'www' or content != Path(folder).resolve() else content
    sources = [p for p in (content/'audio', content/'voice') if p.is_dir()]
    files = sorted(p for directory in sources for p in directory.rglob('*')
                   if p.is_file() and p.suffix.lower() in SUFFIXES and p.resolve().is_relative_to(directory.resolve()))
    if not files: raise ValueError('未找到可解析的 audio/voice 音频文件')
    groups = _audio_variants(files, content)
    key = audio_key(content, files)
    if parent is None:
        parent = game/'DGLAB-RPG_可播放音频'
        if not parent.resolve().is_relative_to(game.resolve()):
            raise ValueError('导出目录指向游戏目录之外')
    parent = Path(parent).resolve()
    parent.mkdir(exist_ok=True)
    output = parent/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    output.mkdir()
    records, failures = [], []
    cancelled = False
    duplicates_skipped = 0
    for index, candidates in enumerate(groups, 1):
        if cancel and cancel.is_set():
            cancelled = True
            break
        errors = []
        for source in candidates:
            relative = source.relative_to(content)
            try:
                data, suffix = _read_export_audio(source, key)
                destination = output/relative.with_suffix(suffix)
                if destination.exists():
                    destination = output/relative.with_name(relative.name+suffix)
                destination.parent.mkdir(parents=True, exist_ok=True)
                output_file = destination.open('xb')
                try:
                    with output_file:
                        output_file.write(data)
                except OSError:
                    destination.unlink(missing_ok=True)
                    raise
            except (OSError, ValueError) as error:
                errors.append({'source': relative.as_posix(), 'error': str(error)})
                continue
            try:
                length = duration_ms(data)
            except (ValueError, EOFError, wave.Error):
                length = None
            record = {'source': relative.as_posix(), 'file': destination.relative_to(output).as_posix(),
                      'bytes': len(data), 'durationMs': length}
            if len(candidates) > 1:
                record['alternatives'] = [path.relative_to(content).as_posix() for path in candidates if path != source]
                duplicates_skipped += len(candidates)-1
            records.append(record)
            break
        else:
            failure = errors[0].copy()
            if len(errors) > 1:
                failure['variants'] = errors
            failures.append(failure)
        if progress and (index == 1 or index % 25 == 0 or index == len(groups)):
            progress({'done': index, 'total': len(groups), 'exported': len(records), 'failed': len(failures)})
    report = {'output': str(output), 'total': len(groups), 'sourceFiles': len(files),
              'duplicatesSkipped': duplicates_skipped, 'exported': len(records), 'failed': len(failures),
              'cancelled': cancelled, 'files': records, 'errors': failures}
    (output/'导出记录.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return report
