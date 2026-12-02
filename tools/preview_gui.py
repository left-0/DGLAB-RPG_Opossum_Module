"""Capture only this program's windows using disposable data and no hardware."""
import json
import math
import secrets
import socket
import sys
import tempfile
import time
import wave
from pathlib import Path
import tkinter as tk
from PIL import ImageGrab

base=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(base/'controller'))
from app import App,configure_dpi


def capture_window(widget,destination):
    widget.lift();widget.attributes('-topmost',True);widget.focus_force()
    widget.update();time.sleep(.4);widget.update()
    if sys.platform=='win32':
        import ctypes
        user=ctypes.windll.user32
        user.GetAncestor.restype=ctypes.c_void_p
        user.GetAncestor.argtypes=(ctypes.c_void_p,ctypes.c_uint)
        user.GetForegroundWindow.restype=ctypes.c_void_p
        if user.GetForegroundWindow()!=user.GetAncestor(widget.winfo_id(),2):
            raise RuntimeError('本程序窗口未获得焦点，停止截图')
    bounds=(widget.winfo_rootx(),widget.winfo_rooty(),widget.winfo_rootx()+widget.winfo_width(),widget.winfo_rooty()+widget.winfo_height())
    ImageGrab.grab(bbox=bounds).save(destination)
    widget.attributes('-topmost',False)


def main():
    with tempfile.TemporaryDirectory(prefix='DGLAB-layout-') as folder:
        temp=Path(folder);game=temp/'game'
        (game/'data').mkdir(parents=True)
        (game/'data/System.json').write_text('{"gameTitle":"界面检查"}',encoding='utf-8')
        sample=game/'audio/se/pulse.wav';sample.parent.mkdir(parents=True)
        with wave.open(str(sample),'wb') as writer:
            writer.setparams((1,2,8000,0,'NONE',''))
            writer.writeframes(b''.join((int(14000*math.sin(i*.4)) if i%1600<400 else 0).to_bytes(2,'little',signed=True) for i in range(16000)))
        with socket.socket() as probe:probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
        settings=temp/'settings.json'
        settings.write_text(json.dumps(dict(port=port,token=secrets.token_hex(24),gameFolder=str(game),rules=[],autoConnect=False)),encoding='utf-8')
        configure_dpi();root=tk.Tk();app=App(root,settings,startup=False)
        try:
            app.handle_event(dict(source='audio',session='preview',eventId=1,audioKind='se',audioName='pulse',playbackId='p1',durationMs=2000))
            app.audio_table.selection_set(app.audio_table.get_children()[-1])
            for index,page in enumerate(app.pages.tabs(),1):
                app.pages.select(page);root.update()
                capture_window(root,base/'build'/f'1.0-page-{index}.png')
            app.pages.select(app.gameplay_page)
            dialog=app.add_audio_rule()
            dialog.wave_var.set('跟随响度');dialog.scale_var.set('自定义响度映射')
            root.update();capture_window(dialog,base/'build/1.0-rule-dialog.png')
            editor=dialog.open_curve_editor()
            end=time.monotonic()+4
            while not editor.levels and time.monotonic()<end:root.update();time.sleep(.01)
            editor.draw_preview();root.update()
            capture_window(editor,base/'build/1.0-loudness-editor.png')
            editor.destroy();dialog.destroy()
        finally:app.close()


if __name__=='__main__':main()
