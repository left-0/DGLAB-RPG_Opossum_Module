"""Read-only public-tree audit. Never print secret values; optional private file stays local."""
import argparse
import hashlib
import io
import json
import marshal
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OMIT = {'.git', '.venv', 'build', 'dist', '__pycache__', '.pytest_cache'}
PRIVATE_PARTS = {'配置备份', '第三方组件', '音频试听', '.dglab-kurea', '.dglab-yaku', '.dglab-rgss3'}
PRIVATE_NAMES = {'settings.json', 'settings.json.tmp', '.env', 'DungeonTextBridgeConfig.js'}
PRIVATE_SUFFIXES = {'.log', '.wav', '.ogg', '.m4a', '.mp3', '.rpgmvo', '.ogg_', '.m4a_', '.pfx', '.pem', '.key', '.pdb'}


def check_bytes(data, label, private_values=()):
    issues = []
    # Resolve the operator's home at runtime; no author's identity/path is embedded.
    markers = [str(Path.home())]
    for marker in markers:
        for value in {marker, marker.replace('\\', '/'), marker.replace('\\', '\\\\')}:
            for encoding in ('utf-8', 'utf-16-le'):
                if value.casefold().encode(encoding) in data.lower():
                    issues.append({'file': label, 'type': 'private-machine-path'})
    for value in private_values:
        variants = {value, value.replace('\\', '/'), value.replace('\\', '\\\\')}
        if value and any(text.encode(enc) in data for text in variants for enc in ('utf-8', 'utf-16-le')):
            issues.append({'file': label, 'type': 'known-private-credential'})
    key_pattern = rb'-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----'
    if re.search(key_pattern, data) or re.search(rb'gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}', data):
        issues.append({'file': label, 'type': 'credential-pattern'})
    return issues


def check_name(name):
    path = Path(name)
    return (path.name in PRIVATE_NAMES or path.name.startswith('.env.')
            or any(part.lower().startswith('.dglab-') for part in path.parts)
            or (path.name.startswith('DGLAB-') and path.suffix.lower() == '.config')
            or bool(set(path.parts) & PRIVATE_PARTS) or path.suffix.lower() in PRIVATE_SUFFIXES)


def inspect_executable(path, private_values=()):
    from PyInstaller.archive.readers import CArchiveReader
    archive = CArchiveReader(str(path))
    issues = []
    for name, entry in archive.toc.items():
        if entry[-1] == 's':
            issues += check_bytes(archive.extract(name), path.name + '!' + name, private_values)
    embedded = archive.open_embedded_archive('PYZ.pyz')
    for name in embedded.toc:
        code = embedded.extract(name)
        if code is not None:
            issues += check_bytes(marshal.dumps(code), path.name + '!' + name, private_values)
    return dict(ok=not issues, compiledModulesChecked=len(embedded.toc), issues=issues)


def inspect_archive(data, label, private_values=()):
    issues = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for entry in archive.infolist():
            if entry.is_dir(): continue
            name = label + '!' + entry.filename
            if check_name(entry.filename):issues.append({'file': name, 'type': 'private-or-runtime-file'})
            raw = archive.read(entry)
            issues += check_bytes(raw, name, private_values)
            if entry.filename.endswith('.zip'):
                issues += inspect_archive(raw, name, private_values)
    return issues


def audit_tree(root, private_values=(), exclude_generated=True):
    issues, count = [], 0
    for path in root.rglob('*'):
        relative = path.relative_to(root)
        if not path.is_file() or (exclude_generated and set(relative.parts) & OMIT): continue
        count += 1
        label = relative.as_posix()
        if check_name(label):issues.append({'file': label, 'type': 'private-or-runtime-file'})
        raw = path.read_bytes()
        issues += check_bytes(raw, label, private_values)
        if path.suffix.lower() == '.zip':issues += inspect_archive(raw, label, private_values)
    return dict(ok=not issues, checkedFiles=count, issues=issues)


def private_credentials(path):
    values = []
    def visit(item):
        if isinstance(item, dict):
            for key, value in item.items():
                if isinstance(value, str):
                    if any(word in key.lower() for word in ('token', 'password', 'secret', 'lankey')) and len(value) >= 16:
                        values.append(value)
                    if key.lower() in ('gamefolder', 'translationfile', 'bleaddress', 'lanaddress') and len(value) >= 6 and value not in ('127.0.0.1', '0.0.0.0', 'localhost'):
                        values.append(value)
                visit(value)
        elif isinstance(item, list):
            for value in item:visit(value)
    visit(json.loads(path.read_text(encoding='utf-8-sig')))
    return list(set(values))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', nargs='?', type=Path, default=ROOT)
    parser.add_argument('--private-settings', type=Path, action='append', help='Local comparison only, repeatable; never copied or printed')
    parser.add_argument('--include-generated', action='store_true')
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    values = list({value for path in args.private_settings or [] for value in private_credentials(path)})
    report = audit_tree(args.folder, values, not args.include_generated)
    if args.report:args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False))
    raise SystemExit(0 if report['ok'] else 1)
