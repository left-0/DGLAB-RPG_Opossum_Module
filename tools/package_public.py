"""Package a fresh public build by allowlist; never copy personal settings."""
import hashlib
import json
from pathlib import Path
import shutil
import zipfile
from audit_public import audit_tree, inspect_archive, inspect_executable, private_credentials

ROOT = Path(__file__).resolve().parents[1]


def package():
    built = ROOT / 'dist/DGLAB-RPG'
    if not (built / 'DGLAB-RPG.exe').is_file() or not (built / '_internal').is_dir():
        raise SystemExit('Run PyInstaller first.')
    allowed = {'DGLAB-RPG.exe', '_internal', 'README.md', 'LICENSE', 'THIRD_PARTY_NOTICES.md',
               'CHANGELOG.md', 'docs', 'examples', 'LICENSES'}
    if any(path.name not in allowed for path in built.iterdir()):
        raise SystemExit('Unexpected file in build output; rebuild from a clean directory.')
    for name in ('README.md', 'LICENSE', 'THIRD_PARTY_NOTICES.md', 'CHANGELOG.md'):
        shutil.copy2(ROOT / name, built / name)
    for name in ('docs', 'examples', 'LICENSES'):
        shutil.copytree(ROOT / name, built / name, dirs_exist_ok=True)
    private = private_credentials(ROOT / 'settings.json') if (ROOT / 'settings.json').is_file() else []
    # Audit after copying docs, and inspect compiled Python rather than compressed bytes alone.
    for report in (audit_tree(built, private, exclude_generated=False),
                   inspect_executable(built / 'DGLAB-RPG.exe', private)):
        if not report['ok']:
            raise SystemExit('Refusing to package private/runtime files: ' + json.dumps(report['issues'], ensure_ascii=False))
    output = ROOT / 'dist/DGLAB-RPG-1.0-public-win64.zip'
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(built.rglob('*')):
            if path.is_file():archive.write(path, 'DGLAB-RPG/' + path.relative_to(built).as_posix())
    issues = inspect_archive(output.read_bytes(), output.name, private)
    if issues:
        output.unlink()
        raise SystemExit('Archive audit failed: ' + json.dumps(issues, ensure_ascii=False))
    (ROOT / 'dist/SHA256SUMS.txt').write_text(hashlib.sha256(output.read_bytes()).hexdigest() + '  ' + output.name + '\n', encoding='utf-8')
    print(output.name, output.stat().st_size)


if __name__ == '__main__':package()
