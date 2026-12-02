"""Build the x86 Cocos audio bridge against the verified PC player imports."""
import argparse
import json
from pathlib import Path
import subprocess

import pefile


AUDIO = '@AudioEngine@experimental@cocos2d@@'
HOOKS = {
    f'?play2d{AUDIO}': 'heal_play',
    f'?stop{AUDIO}': 'heal_stop',
    f'?pause{AUDIO}': 'heal_pause',
    f'?pauseAll{AUDIO}': 'heal_pause_all',
    f'?resume{AUDIO}': 'heal_resume',
    f'?resumeAll{AUDIO}': 'heal_resume_all',
    f'?setCurrentTime{AUDIO}': 'heal_seek',
    '?getInstance@Director@cocos2d@@': 'heal_director',
    '?getDeltaTime@Director@cocos2d@@': 'heal_delta',
}
GETTERS = {f'?{name}{AUDIO}': name for name in ['getState', 'getDuration', 'getCurrentTime', 'isLoop']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('game', type=Path)
    parser.add_argument('zig', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--smoke', action='store_true')
    args = parser.parse_args()
    player = pefile.PE(str(args.game / 'Game.exe'))
    engine = pefile.PE(str(args.game / 'libcocos2d.dll'), max_symbol_exports=50000)
    directory = next(item for item in player.DIRECTORY_ENTRY_IMPORT if item.dll.lower() == b'libcocos2d.dll')
    imported = {item.name.decode('ascii'): item.address - player.OPTIONAL_HEADER.ImageBase for item in directory.imports}
    exported = [item.name.decode('ascii') for item in engine.DIRECTORY_ENTRY_EXPORT.symbols if item.name]
    symbols = {}
    for pattern, target in {**HOOKS, **GETTERS}.items():
        choices = [name for name in (imported if pattern in HOOKS else exported) if name.startswith(pattern)]
        if len(choices) != 1:
            raise ValueError(f'{pattern} needs one exact match, found {len(choices)}')
        symbols[target] = choices[0]
    work = args.output.resolve()
    work.mkdir(parents=True, exist_ok=True)
    header = ''.join(f'#define SYMBOL_{key} "{value}"\n' for key, value in symbols.items())
    (work / 'symbols.h').write_text(header, encoding='ascii')
    (work / 'cocos-imports.json').write_text(json.dumps({key: symbols[key] for key in HOOKS.values()}), encoding='ascii')
    zig = str(args.zig.resolve())
    openal = pefile.PE(str(args.game / 'OpenAL32.dll'))
    definitions = ['LIBRARY OpenAL32.dll', 'EXPORTS']
    imports = ['LIBRARY DglabAL.dll', 'EXPORTS']
    assembly = ['.text']
    for export in openal.DIRECTORY_ENTRY_EXPORT.symbols:
        name = export.name.decode('ascii') if export.name else f'Ordinal{export.ordinal}'
        ordinal = f' @{export.ordinal}' + ('' if export.name else ' NONAME')
        stub = f'dglab_openal_{export.ordinal}'
        definitions.append(f'"{name}"={stub}{ordinal}')
        imports.append(f'"{name}"{ordinal}')
        assembly.extend([f'.globl _{stub}', f'_{stub}:', f'    jmp *__imp__{name}'])
    exports = work / 'openal.def'
    exports.write_text('\n'.join(definitions) + '\n', encoding='ascii')
    imports_def = work / 'stock.def'
    imports_def.write_text('\n'.join(imports) + '\n', encoding='ascii')
    import_lib = work / 'stock.a'
    subprocess.run([zig, 'dlltool', '-m', 'i386', '-d', str(imports_def), '-l', str(import_lib)], check=True)
    stubs = work / 'openal.s'
    stubs.write_text('\n'.join(assembly) + '\n', encoding='ascii')
    source = Path(__file__).resolve().parents[1] / 'plugin/HealAudio/bridge.c'
    cmd = [zig, 'cc', '-target', 'x86-windows-gnu', '-shared', '-O2', '-s', '-Wall',
           '-I', str(work), str(source), str(exports), str(stubs), str(import_lib), '-lwinhttp',
           '-o', str(work / 'dglabcocos.dll')]
    if args.smoke:
        cmd.append('-DHEAL_SMOKE')
    subprocess.run(cmd, check=True)
    print('Audio bridge built for the verified Cocos import slots.')


if __name__ == '__main__':
    main()
