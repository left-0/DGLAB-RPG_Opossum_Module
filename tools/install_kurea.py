"""Install or restore Kurea audio monitoring using the local controller settings."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'controller'))
from kurea import ORIGINAL_SHA, digest, install_kurea, restore_kurea


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--config',type=Path)
    parser.add_argument('--report',type=Path)
    parser.add_argument('--restore',action='store_true')
    args=parser.parse_args()
    if args.restore:
        print(restore_kurea(args.folder));return
    if args.config is None:parser.error('--config is required for installation')
    config=json.loads(args.config.read_text(encoding='utf-8-sig'))
    backup=install_kurea(args.folder,ROOT/'vendor/kurea-runtime',config['port'],config['token'])
    assert digest(backup)==ORIGINAL_SHA
    result={'installed':True,'game':str(args.folder.resolve()),'backup':str(backup),'originalSha256':ORIGINAL_SHA}
    if args.report:args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':main()
