"""Export this user's local RPG Maker MV encrypted OGG files without changing the game."""
import argparse
import json
import shutil
from pathlib import Path

HEADER = bytes.fromhex('5250474d560000000003010000000000')


def export(game_root, output):
    game_root, output = Path(game_root).resolve(), Path(output).resolve()
    content = game_root / 'www' if (game_root / 'www' / 'data' / 'System.json').exists() else game_root
    audio = content / 'audio'
    if output == game_root or game_root in output.parents:
        raise ValueError('请选择游戏目录之外的导出位置，保留原文件')
    system = json.loads((content / 'data' / 'System.json').read_text(encoding='utf-8-sig'))
    key = bytes.fromhex(system.get('encryptionKey', ''))
    if len(key) != 16:
        raise ValueError('没有找到标准 MV 的 16 字节音频密钥')
    files = sorted(audio.rglob('*.rpgmvo'))
    if not files:
        raise ValueError('没有找到 rpgmvo 音频文件')
    records = []
    for source in files:
        destination = output / source.relative_to(audio).with_suffix('.ogg')
        if destination.exists():
            raise FileExistsError(f'目标文件已存在，不覆盖：{destination}')
        with source.open('rb') as stream:
            if stream.read(16) != HEADER:
                raise ValueError(f'非标准 RPG Maker MV 文件头：{source.name}')
            encrypted = stream.read(16)
            if len(encrypted) != 16:
                raise ValueError(f'音频文件过短：{source.name}')
            decoded = bytes(value ^ key[i] for i, value in enumerate(encrypted))
            if not decoded.startswith(b'OggS'):
                raise ValueError(f'解码后的 OGG 文件头无效：{source.name}')
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open('xb') as result:
                result.write(decoded)
                shutil.copyfileobj(stream, result)
        records.append({'file': str(destination.relative_to(output)), 'bytes': destination.stat().st_size})
    (output / '导出记录.json').write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')
    return records


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('game_root')
    parser.add_argument('output')
    args = parser.parse_args()
    results = export(args.game_root, args.output)
    print(json.dumps({'exported': len(results), 'output': str(Path(args.output).resolve())}, ensure_ascii=True))
