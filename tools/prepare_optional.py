"""Explicitly prefetch pinned optional tools for this computer (not for upload)."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'controller'))
from runtime_deps import ensure_package

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('component', choices=('decoder', 'loader', 'all'), default='all', nargs='?')
args = parser.parse_args()
for kind in ('decoder', 'loader') if args.component == 'all' else (args.component,):
    print(kind, ensure_package(kind))
