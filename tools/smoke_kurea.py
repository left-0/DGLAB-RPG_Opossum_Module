"""Test sound events from the real Unity player on a muted, isolated copy."""
import json
from pathlib import Path
import queue
import secrets
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'controller'))
from server import start_server
from core import RuleEngine


def run(source,report):
    deps=ROOT/'build/kurea-runtime'
    events=queue.Queue(); token=secrets.token_hex(24)
    server=start_server(0,token,events)
    try:
        with tempfile.TemporaryDirectory(prefix='kurea-probe-',dir=ROOT/'build') as temp:
            clone=Path(temp)/'Kurea';shutil.copytree(source,clone,ignore=shutil.ignore_patterns('.add_ad_build','.dglab-kurea','*.dll.bak','DGLAB-Kurea.config'))
            managed=clone/'Kurea Struggle_Data/Managed';game=managed/'Assembly-CSharp.dll'
            if (source/'.dglab-kurea/Assembly-CSharp.dll').is_file():shutil.copy2(source/'.dglab-kurea/Assembly-CSharp.dll',game)
            shutil.copy2(deps/'smoke/Dglab.Kurea.dll',managed/'Dglab.Kurea.dll')
            subprocess.run([str(deps/'KureaPatcher.exe'),str(game),str(managed/'Dglab.Kurea.dll'),str(managed/'test.dll'),'--smoke'],check=True)
            (managed/'test.dll').replace(game)
            (managed/'DGLAB-Kurea.config').write_text(f'{server.server_port}\n{token}\n',encoding='utf-8')
            log=clone/'unity-probe.log'
            try:
                subprocess.run([str(clone/'Kurea Struggle.exe'),'-batchmode','-logFile',str(log)],cwd=clone,timeout=35,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
            except (subprocess.TimeoutExpired,subprocess.CalledProcessError):
                if log.is_file():print(log.read_text(encoding='utf-8',errors='replace')[-7000:])
                raise
            if not (clone/'probe-save/finished.txt').is_file():raise RuntimeError(log.read_text(encoding='utf-8',errors='replace')[-6500:])
            items=[]
            while not events.empty():
                _,event=events.get_nowait();items.append(event)
            starts=[e for e in items if e['audioAction']=='start']; stops={e['playbackId'] for e in items if e['audioAction']=='stop'}
            assert {e['audioKind'] for e in starts}=={'bgm','se','voice'},[(e['audioKind'],e['audioAction']) for e in items]
            assert all(e['playbackId'] in stops for e in starts),[(e['audioKind'],e['audioAction'],e['playbackId']) for e in items]
            effects=[e for e in starts if e['audioKind']=='se']; voices=[e for e in starts if e['audioKind']=='voice']; music=[e for e in starts if e['audioKind']=='bgm']
            assert any(a['audioName']==b['audioName'] and a['playbackId']!=b['playbackId'] for a in effects for b in effects)
            assert any(e['loopIndex']>=1 for e in voices) and any(e['loopIndex']>=1 for e in music),[(e['audioKind'],e['loopIndex'],e['loop']) for e in starts]
            assert len({e['audioName'] for e in music})>=2
            pairs={(e['audioKind'],e['audioName']) for e in starts}
            engine=RuleEngine([dict(name=name,source='audio',audioKind=kind,audioName=name,channel='A',intensity=10,durationMs='s-d',cooldownMs=0) for kind,name in pairs]);
            for event in items:
                result=engine.process(event)
                if event['audioAction']=='start':assert len(result['matches'])==1 and result['durationMs']>0
            summary=dict(ok=True,unityCopy=True,physicalDevice=False,gameSaveRedirected=True,matching=True,
                         effects=len(effects),voice=len(voices),bgm=len(music),voiceCycles=sum(e['loopIndex']>0 for e in voices),
                         bgmCycles=sum(e['loopIndex']>0 for e in music),stops=len(stops))
            report.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(summary))
    finally:server.shutdown();server.server_close()

if __name__=='__main__':run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
