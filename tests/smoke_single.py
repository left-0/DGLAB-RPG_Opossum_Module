"""Exercise the stock Unity player and the scheduled playback bridge in a temporary copy."""
import json
from pathlib import Path
import queue
import secrets
import shutil
import subprocess
import sys
import tempfile

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE/'controller'))
from core import RuleEngine
from features import OutputScheduler
from server import start_server
from unity_audio import ASSEMBLY, CONFIG, LIBRARY, SINGLE_ASSEMBLY, STATE, install_unity, restore_unity


def smoke(folder):
    token = secrets.token_hex(24)
    events = queue.Queue()
    local = start_server(0, token, events)
    runtime = BASE/'build/unity-runtime'
    try:
        with tempfile.TemporaryDirectory(prefix='single-qa-',dir=BASE/'build') as temp:
            copied = Path(temp)/'Single'
            shutil.copytree(folder, copied, ignore=shutil.ignore_patterns(STATE, CONFIG, LIBRARY))
            managed = copied/'Single By Choice_Data/Managed'
            original = managed/SINGLE_ASSEMBLY
            vanilla = original.read_bytes()
            if (folder/STATE/SINGLE_ASSEMBLY).is_file():
                shutil.copy2(folder/STATE/SINGLE_ASSEMBLY,original)
                vanilla = original.read_bytes()
            untouched = (managed/ASSEMBLY).read_bytes()
            backup = install_unity(copied, runtime, local.server_port, token)
            assert backup.read_bytes()==vanilla and original.read_bytes()!=vanilla
            restore_unity(copied)
            assert original.read_bytes()==vanilla and (managed/ASSEMBLY).read_bytes()==untouched

            # Isolate Unity player preferences as well as the game's persistent file calls.
            (managed.parent/'app.info').write_text('DG-LAB QA\nSingle By Choice smoke '+secrets.token_hex(5),encoding='utf-8')
            shutil.copy2(BASE/'build/single-smoke'/LIBRARY, managed/LIBRARY)
            staged = managed/'patched-qa.dll'
            subprocess.run([str(runtime/'UnityAudioPatcher.exe'),str(original),str(managed/LIBRARY),str(staged),'--smoke'],
                           cwd=managed,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
            staged.replace(original)
            (managed/CONFIG).write_text(f'{local.server_port}\n{token}\n',encoding='utf-8')
            log = copied/'single-player.log'
            try:
                subprocess.run([str(copied/'Single By Choice.exe'),'-batchmode','-logFile',str(log)], cwd=copied,
                               timeout=38,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
            except (subprocess.TimeoutExpired,subprocess.CalledProcessError):
                if log.exists():
                    print(log.read_text(encoding='utf-8',errors='replace')[-6500:])
                raise
            assert (copied/'dglab-probe-save/finished.txt').exists(), log.read_text(encoding='utf-8',errors='replace')[-6500:]
            records = []
            while not events.empty():
                records.append(events.get_nowait()[1])
            starts = [record for record in records if record['audioAction']=='start']
            stops = {record['playbackId'] for record in records if record['audioAction']=='stop'}
            assert any(track['audioName']=='3P_StartScreen' and track['audioKind']=='bgm'
                       for track in starts), [(row['audioKind'],row['audioName']) for row in starts]
            assert all(track['playbackId'] in stops for track in starts)
            assert not any(track['audioName']=='qa-never-played' for track in starts)
            assert len({row['playbackId'] for row in starts if row['audioName']=='qa-effect'})==2
            assert all(any(row['audioKind']==kind and row['loopIndex']>0 for row in starts) for kind in ('voice','bgm'))
            old_stop = next(index for index,row in enumerate(records) if row['audioName']=='qa-bgm-old' and row['audioAction']=='stop')
            new_start = next(index for index,row in enumerate(records) if row['audioName']=='qa-bgm-new' and row['audioAction']=='start')
            assert old_stop<new_start
            rules = [dict(name=name,source='audio',audioName=name,channel='A',intensity=10,durationMs='s-d',cooldownMs=0)
                     for name in {record['audioName'] for record in starts}]
            engine = RuleEngine(rules)
            scheduler = OutputScheduler(lambda packet: None)
            for record in records:
                result = engine.process(record)
                if record['audioAction']=='start':
                    rule, = result['matches']
                    scheduler.submit(dict(rule,durationMs=result['durationMs'],_audioPlayback=(record['session'],record['playbackId'])))
                else:
                    scheduler.cancel_audio(record['session'],record['playbackId'])
            assert not scheduler.active
            return dict(native=True, title=[x['audioName'] for x in starts if not x['audioName'].startswith('qa-')],
                        kinds=sorted({row['audioKind'] for row in starts}), starts=len(starts), stops=len(stops),
                        cycles=sum(x['loopIndex']>0 for x in starts), scheduledCancellation=True,
                        restore=True, physicalDevice=False)
    finally:
        local.shutdown()
        local.server_close()


if __name__=='__main__':
    summary = smoke(Path(sys.argv[1]).resolve())
    Path(sys.argv[2]).write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False))
