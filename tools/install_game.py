"""Developer installer: python tools/install_game.py GAME_FOLDER."""
import json
import argparse
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / 'controller'))
from core import install_plugin

parser = argparse.ArgumentParser()
parser.add_argument('game_folder')
parser.add_argument('--config', type=Path, default=root / 'settings.json')
args = parser.parse_args()
settings_file = args.config
if not settings_file.exists():
    raise SystemExit('请先启动控制窗口生成 settings.json')
settings = json.loads(settings_file.read_text(encoding='utf-8'))
backup = install_plugin(args.game_folder, root / 'plugin' / 'DungeonTextBridge.js',
                        settings['port'], settings['token'])
print('Installed. Backup:', backup)
