"""Install or restore the 変転の魔女 audio adapter without starting the game."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

root=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/'controller'))
from henten import ORIGINAL, install_henten, restore_henten


def digest(file):
    with file.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--config',type=Path)
    parser.add_argument('--report',type=Path)
    parser.add_argument('--restore',action='store_true')
    args=parser.parse_args();folder=args.folder.resolve()
    if args.restore:
        print(restore_henten(folder));return
    if not args.config:parser.error('--config is required when installing')
    settings=json.loads(args.config.read_text(encoding='utf-8-sig'))
    archive=folder/'resources/app.asar'
    if not archive.is_file():archive=folder/'resources'/ORIGINAL
    original_hash=digest(archive)
    backup=install_henten(folder,root/'plugin/HentenAudio',settings['port'],settings['token'])
    assert digest(backup)==original_hash and (folder/'resources/app/bridge-index.html').is_file()
    report={'game':str(folder),'originalArchive':str(backup),'archiveSha256':original_hash,'sameArchiveBytes':True,'adapterInstalled':True}
    if args.report:args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))

if __name__=='__main__':main()
