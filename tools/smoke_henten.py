"""Run the actual game audio functions on an isolated, muted copy; never connect a device."""
import json
from pathlib import Path
import queue
import secrets
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'controller'))
from core import RuleEngine
from henten import EXE_NAME, MAIN, ORIGINAL, install_henten, restore_henten
from media import read_audio
from server import start_server


def main():
    source=Path(sys.argv[1]).resolve()
    report=Path(sys.argv[2]).resolve()
    with tempfile.TemporaryDirectory(prefix='henten-smoke-',dir=ROOT/'build') as directory:
        clone=Path(directory)/'game';clone.mkdir()
        for file in source.iterdir():
            if file.is_file() and (file.name==EXE_NAME or file.suffix in ('.dll','.bin','.pak','.dat')):
                shutil.copy2(file,clone/file.name)
        if (source/'locales').is_dir():shutil.copytree(source/'locales',clone/'locales')
        (clone/'resources').mkdir()
        src=source/'resources/app.asar'
        if not src.is_file():src=source/'resources'/ORIGINAL
        shutil.copy2(src,clone/'resources/app.asar')
        (clone/'dist/audio').mkdir(parents=True)
        shutil.copy2(source/'dist/index.html',clone/'dist/index.html')
        shutil.copytree(source/'dist/audio',clone/'dist/audio',dirs_exist_ok=True)
        events=queue.Queue();token=secrets.token_hex(24)
        server=start_server(0,token,events)
        try:
            install_henten(clone,ROOT/'plugin/HentenAudio',server.server_port,token)
            wrapper=clone/'resources/app'
            bundle=wrapper/'bridge-bundle.js'
            script=bundle.read_text(encoding='utf-8')
            for signature in ('function OF(e,t={}){','function kF(e={}){'):
                assert script.count(signature)==1
                script=script.replace(signature,signature+'if(globalThis.__smokeHenten&&!globalThis.__smokeControl)return;')
            anchor='i.buffer=n,i.loop=!0,a.gain.value=0'
            assert script.count(anchor)==1
            # Keep the real game player, but shorten the first track's loop in the isolated test.
            script=script.replace(anchor,'i.buffer=n,i.loop=!0,i.loopEnd=t===`title`?.38:0,a.gain.value=0')
            script+='\n;globalThis.__smokeHenten = {se:AF,bgm:OF,stop:kF};\n'
            bundle.write_text(script,encoding='utf-8')
            with (wrapper/MAIN).open('a',encoding='utf-8') as stream:
                stream.write('''
app.commandLine.appendSwitch('autoplay-policy','no-user-gesture-required');
app.on('browser-window-created',(_event,win)=>{
    win.hide();win.on('show',()=>win.hide());
    const wc=win.webContents;
    wc.setAudioMuted(true);
    wc.on('did-fail-load',(_event,code,description)=>console.error('smoke load',code,description));
    wc.on('console-message',(_event, details, msg)=>{
        if (details?.level==='error' || details===3) console.error('renderer',details?.message||msg);
    });
    wc.once('did-finish-load',async()=>{
        try {
            await wc.executeJavaScript(`(async()=>{
                const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
                for(let i=0;i<30&&!globalThis.__smokeHenten;i++)await wait(100);
                const h=globalThis.__smokeHenten;
                if(!h)throw Error('frontend did not start');
                const control=fn=>{globalThis.__smokeControl=true;try{fn();}finally{globalThis.__smokeControl=false;}};
                h.se('dice');control(()=>h.bgm('title',{fadeMs:0}));await wait(700);
                h.se('dice');await wait(700);
                const media=new Audio('./audio/se/dice.mp3');media.loop=true;
                await media.play();await wait(1500);media.pause();await wait(140);
                media.loop=false;media.currentTime=0;await media.play();await wait(750);
                control(()=>h.bgm('battle',{fadeMs:120}));await wait(2500);
                control(()=>h.stop({fadeMs:120}));await wait(700);
            })()`,true);
        } catch(e) {console.error(e);process.exitCode=1;}
        app.quit();
    });
});
setTimeout(()=>app.quit(),20000).unref();
''')
            runtime=subprocess.run([str(clone/EXE_NAME)],cwd=clone,capture_output=True,timeout=35,creationflags=subprocess.CREATE_NO_WINDOW)
            if runtime.returncode:
                raise RuntimeError(runtime.stderr.decode('utf-8','replace')[-3000:])
            items=[];engine=RuleEngine([
                dict(name=name,source='audio',audioKind=kind,audioName=name,channel='A',intensity=10,durationMs='s-d',cooldownMs=0)
                for kind,name in [('se','dice'),('bgm','title'),('bgm','battle')]])
            while not events.empty():
                _,event=events.get_nowait()
                result=engine.process(event)
                if result is not None:items.append(result)
            checks=[]
            for kind,name in [('se','dice'),('bgm','title'),('bgm','battle')]:
                starts=[e for e in items if e['audioAction']=='start' and (e['audioKind'],e['audioName'])==(kind,name)]
                if not starts:raise AssertionError((kind,name,[(e['audioAction'],e['text']) for e in items],runtime.stderr.decode('utf-8','replace')[-2000:]))
                start=starts[-1]
                stops=[e for e in items if e['audioAction']=='stop' and e['playbackId']==start['playbackId']]
                assert stops and start['matches'] and start['durationMs']>0,(start,stops)
                assert read_audio(clone,kind,name)[1]=='audio/mpeg'
                checks.append(dict(kind=kind,name=name,durationMs=start['durationMs'],start=True,stop=True,ruleMatch=True))
            grouped={}
            for event in items:
                grouped.setdefault((event['audioKind'],event['audioName'],event['playbackId']),[]).append(event)
            dice=[group for key,group in grouped.items() if key[:2]==('se','dice')]
            assert len(dice)>=4,[(e['audioAction'],e['text'],e['playbackId'],e.get('loopIndex')) for e in items]
            assert all(group[0]['matches'] and group[-1]['audioAction']=='stop' for group in dice)
            for kind,name in [('se','dice'),('bgm','title')]:
                loops=[group for key,group in grouped.items() if key[:2]==(kind,name) and any(event.get('loopIndex') for event in group if event['audioAction']=='start')]
                assert len(loops)==1,(kind,name,[(e['audioAction'],e['text'],e['playbackId'],e.get('loopIndex')) for e in items])
                cycles=[event for event in loops[0] if event['audioAction']=='start']
                assert len(cycles)>=3 and all(event['matches'] for event in cycles)
                assert [event['loopIndex'] for event in cycles]==sorted({event['loopIndex'] for event in cycles})
                assert loops[0][-1]['audioAction']=='stop'
                next(item for item in checks if item['name']==name)['matchedCycles']=len(cycles)
            restore_henten(clone)
            assert (clone/'resources/app.asar').is_file() and not wrapper.exists()
            result=dict(ok=True,realElectron=True,actualAudioFunctions=True,audio=checks,
                        distinctStartsOfSameSE=len(dice),reversibleInstall=True,physicalDevice=False)
            report.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps(result,ensure_ascii=False))
        finally:
            server.shutdown();server.server_close()

if __name__=='__main__':main()
