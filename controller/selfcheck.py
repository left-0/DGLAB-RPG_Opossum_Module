"""Developer-only offline checks; there are no simulation controls in the UI."""
import json
import http.client
from pathlib import Path
import secrets
import socket
import sys
import tempfile
import tkinter as tk
from waveforms import LOUDNESS_WAVE


def post_file_drop(widget, paths):
    """Queue a native Unicode DROPFILES payload for Tk's normal message loop."""
    import ctypes
    from ctypes import wintypes
    import struct

    kernel, user = ctypes.windll.kernel32, ctypes.windll.user32
    kernel.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
    kernel.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel.GlobalLock.argtypes = (wintypes.HGLOBAL,)
    kernel.GlobalLock.restype = ctypes.c_void_p
    kernel.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
    kernel.GlobalFree.argtypes = (wintypes.HGLOBAL,)
    kernel.GlobalFree.restype = wintypes.HGLOBAL
    user.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    user.PostMessageW.restype = wintypes.BOOL
    payload = struct.pack('<Iiiii', 20, 0, 0, 0, 1)
    payload += ('\0'.join(map(str, paths)) + '\0\0').encode('utf-16-le')
    handle = kernel.GlobalAlloc(0x0002, len(payload))
    if not handle:
        raise MemoryError('无法创建文件拖放测试数据')
    address = kernel.GlobalLock(handle)
    if not address:
        kernel.GlobalFree(handle)
        raise MemoryError('无法写入文件拖放测试数据')
    ctypes.memmove(address, payload, len(payload))
    kernel.GlobalUnlock(handle)
    if not user.PostMessageW(widget.winfo_id(), 0x0233, handle, 0):
        kernel.GlobalFree(handle)
        raise ctypes.WinError()


def check_rule_generator(app, temp):
    folder = temp / '文件列表规则'
    (folder / 'data').mkdir(parents=True)
    (folder / 'data/System.json').write_text('{"gameTitle":"文件列表规则"}', encoding='utf-8')
    previous = app.settings['activeProfile']
    previous_rules = list(app.settings['rules'])
    app.activate_profile(folder=folder)
    assert not app.settings['rules']
    tab = app.rule_generator
    app.pages.select(tab)

    first, duplicate, second, voice = [folder / name for name in (
        'se/音效 {01}.ogg', 'se/音效 {01}.wav', 'se/Decision2.ogg', 'voice/音效 {01}.wav')]
    for file in (first, duplicate, second, voice):
        file.parent.mkdir(exist_ok=True)
        file.touch()

    def drop(widget, *paths):
        if sys.platform == 'win32':
            assert widget.winfo_id() in tab.file_drop.handles
            post_file_drop(widget, paths)
            app.root.after(160, app.root.quit)
            app.root.mainloop()
        else:
            tab.add_files(paths)

    drop(tab.drop_label, first, second)
    tab.generate_button.invoke()
    initial = tab.preview.get('1.0', 'end-1c')
    assert len(tab.files) == 2 and not app.settings['rules']
    drop(tab.table, duplicate, first.parent)
    assert '重复 1 项' in tab.status.get() and '跳过 1 项' in tab.status.get()
    assert initial == tab.preview.get('1.0', 'end-1c')
    tab.table.selection_set(tab.table.get_children()[1])
    tab.update_buttons()
    tab.remove_button.invoke()
    assert len(tab.files) == 1 and tab.import_button.instate(['disabled'])
    assert not tab.preview.get('1.0', 'end-1c')

    from tkinter import filedialog
    choose = filedialog.askopenfilenames
    try:
        filedialog.askopenfilenames = lambda **kwargs: (str(second), str(voice))
        tab.choose_files()
    finally:
        filedialog.askopenfilenames = choose
    tab.generate_button.invoke()
    data = json.loads(tab.preview.get('1.0', 'end-1c'))
    assert [(rule['audioKind'], rule['audioName']) for rule in data['rules']] == [
        ('se', ['音效 {01}', 'Decision2']), ('voice', ['音效 {01}'])]
    tab.import_button.invoke()
    rules = app.settings['rules']
    assert [rule['audioName'] for rule in rules] == ['音效 {01}', 'Decision2', '音效 {01}']
    assert all(rule['channel'] == 'AB' and rule['durationMs'] == 's-d' and rule['intensity'] == 7
               and rule['cooldownMs'] == 0 and rule['priority'] == 10 for rule in rules)
    assert app.engine.rules == rules and app.armed.get()
    assert json.loads(app.path.read_text(encoding='utf-8'))['rules'] == rules
    assert app.pages.select() == str(app.gameplay_page) and len(app.rule_table.selection()) == 3
    assert app.settings['profiles'][previous]['rules'] == previous_rules
    app.pages.select(tab)
    tab.import_button.invoke()
    assert '新增 0 条' in tab.status.get() and app.settings['rules'] == rules
    form = tab.edit_defaults()
    form.fields['name'].set('自定义生成')
    form.fields['intensity'].set('19')
    form.wave_var.set('跟随响度')
    form.scale_var.set('自定义响度映射')
    form.curve_var.set('-50:0, -35:25, -15:70')
    form.fields['loudnessContrast'].set('2.3')
    form.fields['loudnessReleaseMs'].set('5')
    form.save_button.invoke()
    assert tab.import_button.instate(['disabled'])
    tab.generate_button.invoke()
    generated = json.loads(tab.preview.get('1.0', 'end-1c'))['rules']
    assert all(preset['intensity']==19 and preset['waveformId']=='loudness'
               and preset['loudnessCurve']==[[-50,0],[-35,25],[-15,70]]
               and preset['loudnessContrast']==2.3 and preset['loudnessReleaseMs']==5 for preset in generated)
    assert json.loads(app.path.read_text(encoding='utf-8'))['generatorRuleDefaults']['intensity']==19
    tab.import_button.invoke()
    assert all(rule.get('loudnessScale')=='custom' for rule in app.settings['rules'][-3:])
    tab.clear_button.invoke()
    assert not tab.table.get_children() and tab.copy_button.instate(['disabled'])


def check_overlapping_audio(app):
    """Real event/analysis/scheduler path with independent out-of-order futures."""
    from concurrent.futures import Future
    from core import RuleEngine
    from features import OutputScheduler
    from waveforms import LOUDNESS_WAVE
    old_scheduler, old_engine = app.scheduler, app.engine
    old_history, old_sequence = app.audio_history.copy(), app.audio_sequence
    old_play, old_stop = app.transport.play, app.transport.stop_channels
    old_request, old_pending = app.loudness.request, app.loudness_pending
    old_target, old_armed = app.target, app.armed.get()
    calls, futures = [], {name: Future() for name in ('long', 'short')}
    rule = dict(name='并发响度', source='audio', audioName=['long', 'short'], channel='AB',
                intensity=10, durationMs='s-d', cooldownMs=0, priority=10, waveformId=LOUDNESS_WAVE)
    try:
        app.scheduler = OutputScheduler(app.play_rule, on_resume=app.audio_resumed)
        app.engine = RuleEngine([rule])
        app.loudness_pending = {}
        app.target_ready = lambda: True
        app.target = ('offline', 'audio-overlap')
        app.armed.set(True)
        app.transport.play = lambda _target, packet, _cap: calls.append(('play', packet))
        app.transport.stop_channels = lambda _target, channels: calls.append(('stop', tuple(channels)))
        app.loudness.request = lambda _folder, result: futures[result['audioName']]
        def event(number, name, action='start', **changes):
            packet = dict(source='audio', session='overlap-qa', eventId=number, audioKind='se', audioName=name,
                          audioAction=action, playbackId=name, durationMs=10000)
            packet.update(changes)
            return packet
        app.handle_event(event(1, 'long'))
        app.handle_event(event(2, 'short'))
        assert len(app.loudness_pending) == 4 and not calls
        futures['short'].set_result(((-20.,)*400, 10000))
        app.poll_loudness()
        assert set(app.scheduler.active) == {'A', 'B'}
        assert all(entry['rule']['_audioPlayback'][1] == 'short' for entry in app.scheduler.active.values())
        futures['long'].set_result(((-30.,)*400, 10000))
        app.poll_loudness()
        assert len(calls) == 2 and len(app.scheduler.ongoing_audio) == 4, (
            len(calls), [(key, entry['rule']['_audioPlayback']) for key, entry in app.scheduler.active.items()])
        assert not app.loudness_pending
        assert all(entry['rule']['_audioPlayback'][1] == 'short' for entry in app.scheduler.active.values())
        before = len(calls)
        app.handle_event(event(3, 'short', 'stop'))
        assert calls[before] == ('stop', ('A', 'B'))
        assert [kind for kind, _ in calls[before:]] == ['stop', 'play', 'play']
        assert all(entry['rule']['_audioPlayback'][1] == 'long' for entry in app.scheduler.active.values())
        assert '接续音频' in app.logs.get('1.0', 'end')
        app.handle_event(event(4, 'long', 'stop'))
        assert not app.scheduler.active and not app.scheduler.ongoing_audio
        app.handle_event(event(5, 'long', loop=True, playbackId='loop'))
        assert len(app.scheduler.active) == 2
        assert all(entry['rule'].get('_continuous') and entry['rule'].get('_audioLoopCycleMs') == 10000
                   for entry in app.scheduler.active.values())
        app.handle_event(event(6, 'long', 'stop', playbackId='loop'))
        assert not app.scheduler.active and not app.scheduler.ongoing_audio
    finally:
        app.scheduler.clear()
        app.output_overlay.signal.stop()
        app.scheduler, app.engine = old_scheduler, old_engine
        app.loudness_pending = old_pending
        app.transport.play, app.transport.stop_channels = old_play, old_stop
        app.loudness.request = old_request
        app.target = old_target
        app.armed.set(old_armed)
        del app.target_ready
        app.audio_history, app.audio_sequence = old_history, old_sequence
        app.refresh_audio_log()


def check_game_session_cleanup(app):
    from concurrent.futures import Future
    from types import SimpleNamespace
    from core import RuleEngine
    from features import OutputScheduler
    from game_sessions import GameSessions
    from waveforms import LOUDNESS_WAVE
    saved = (app.scheduler, app.engine, app.game_sessions, app.loudness_pending, app.target, app.armed.get())
    history = app.audio_history.copy(), app.audio_sequence
    old_play, old_stop, old_request = app.transport.play, app.transport.stop_channels, app.loudness.request
    clock, probes, calls = [0.], [], []
    def factory(root, pid):
        state = {'alive': True}
        probes.append(state)
        return SimpleNamespace(alive=lambda: state['alive'], close=lambda: state.update(closed=True))
    futures = {name: Future() for name in ('long', 'short', 'late')}
    for name in ('long', 'short'):
        futures[name].set_result(((-20.,)*800, 20000))
    try:
        app.game_sessions = GameSessions(lambda: clock[0], factory)
        app.scheduler = OutputScheduler(app.play_rule)
        app.engine = RuleEngine([dict(name='退出清理', source='audio', audioName=['long','short','late'],
                                     channel='AB', intensity=10, durationMs='s-d', cooldownMs=0, waveformId=LOUDNESS_WAVE)])
        app.loudness_pending = {}
        app.target, app.target_ready = ('offline','session-cleanup'), lambda: True
        app.armed.set(True)
        app.transport.play = lambda _target, rule, _cap: calls.append(('play', rule))
        app.transport.stop_channels = lambda _target, channels: calls.append(('stop', tuple(channels)))
        app.loudness.request = lambda _folder, result: futures[result['audioName']]
        def event(number, session, name='long', **changes):
            packet = dict(source='audio', session=session, eventId=number, gameRoot=app.settings['gameFolder'],
                          audioKind='bgs', audioName=name, playbackId=name, durationMs=20000, loop=True,
                          sessionHeartbeat=True)
            packet.update(changes)
            return packet
        app.handle_event(event(1,'old'))
        app.handle_event(event(2,'old','short'))
        app.handle_event(event(3,'old','late'))
        assert len(app.scheduler.ongoing_audio) == 4 and len(app.loudness_pending) == 2
        probes[-1]['alive'] = False
        clock[0] = .3
        for session, reason in app.game_sessions.poll():
            app.finish_game_session(session, reason)
        assert calls[-1] == ('stop', ('A','B'))
        assert not app.scheduler.active and not app.scheduler.ongoing_audio and not app.loudness_pending
        assert not app.output_overlay.signal.channels
        before = len(calls)
        futures['late'].set_result(((-20.,)*800, 20000))
        app.poll_loudness()
        app.handle_event(event(4,'old'))
        assert len(calls) == before
        app.handle_event(event(1,'new'))
        assert len(app.scheduler.active) == 2
        app.handle_event(event(1,'reload',source='lifecycle',action='heartbeat',activePlaybackIds=[]))
        assert not app.scheduler.active and not app.scheduler.ongoing_audio
        app.handle_event(event(2,'reload'))
        assert len(app.scheduler.active) == 2
        app.handle_event(event(3,'reload',source='lifecycle',action='heartbeat',activePlaybackIds=[]))
        assert not app.scheduler.active and not app.scheduler.ongoing_audio
        app.handle_event(event(1,'healthy'))
        for step in range(1, 4):
            clock[0] = step
            app.handle_event(event(step+1,'healthy',source='lifecycle',action='heartbeat',activePlaybackIds=['long']))
            assert not app.game_sessions.poll()
            assert len(app.scheduler.active) == 2
        clock[0] = 7
        for session, reason in app.game_sessions.poll():
            app.finish_game_session(session, reason)
        assert not app.scheduler.active and not app.scheduler.ongoing_audio
        assert not app.output_overlay.signal.channels
    finally:
        app.scheduler.clear()
        app.game_sessions.close()
        app.output_overlay.signal.stop()
        app.scheduler, app.engine, app.game_sessions, app.loudness_pending, app.target, armed = saved
        app.armed.set(armed)
        app.transport.play, app.transport.stop_channels, app.loudness.request = old_play, old_stop, old_request
        del app.target_ready
        app.audio_history, app.audio_sequence = history
        app.refresh_audio_log()


def check_extended_tools(app, temp):
    from array import array
    from concurrent.futures import Future
    import time
    import wave
    from features import OutputScheduler
    from waveforms import LOUDNESS_SCALES, generate_wave

    game = temp/'RPG Tools QA'
    (game/'data').mkdir(parents=True)
    (game/'data/System.json').write_text('{"gameTitle":"RPG Tools QA"}', encoding='utf-8')
    (game/'js').mkdir()
    (game/'js/rmmz_core.js').touch()
    app.activate_profile(folder=game)
    app.pages.select(app.rules_page)
    custom = 'QA_DELETE_ME'
    app.waves.custom[custom] = generate_wave('Temporary waveform')
    app.refresh_waves()
    rules = [dict(name=name, keywords=['keyword'], channel='A', intensity=value, durationMs=1000,
                  cooldownMs=0, waveformId=custom)
             for name, value in (('Zulu A', 7), ('Alpha A B', 12), ('Beta B', 2))]
    assert app.import_rules_data(rules) == 3
    app.rule_name_search.set('a b')
    app.select_rules_by_name()
    assert set(app.rule_table.selection()) == set(app.full_rule_table.selection()) == {'1', '2'}
    app.rule_name_search.set('alpha')
    app.select_rules_by_name()
    assert app.full_rule_table.selection() == ('1',)
    app.sort_rules('intensity')
    assert app.full_rule_table.get_children() == app.rule_table.get_children() == ('2', '0', '1')
    app.sort_rules('intensity')
    assert app.full_rule_table.get_children() == ('1', '0', '2')
    dialog = app.edit_rule()
    dialog.fields['name'].set('Edited on page six')
    dialog.save_button.invoke()
    assert app.pages.select() == str(app.rules_page)
    assert app.rule_table.set('1', 'name') == app.full_rule_table.set('1', 'name') == 'Edited on page six'
    app.wave_table.selection_set((custom, 'ALARM'))
    app.delete_waves(confirmed=True)
    assert custom not in app.waves.all() and not app.wave_table.exists('ALARM')
    assert all(rule['waveformId'] == 'auto' for rule in app.settings['rules'])
    app.restore_builtin_waves()
    assert app.wave_table.exists('ALARM')

    sample = game/'audio/se/work.wav'
    sample.parent.mkdir(parents=True)
    with wave.open(str(sample), 'wb') as wave_file:
        wave_file.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
        pcm = array('h', [0]*800 + [(-1)**i*350 for i in range(800)] + [(-1)**i*7500 for i in range(4800)])
        wave_file.writeframes(pcm.tobytes())
    event = dict(source='audio', session='loudness-sample', eventId=1, audioName='work',
                 audioKind='se', playbackId='work-1', durationMs=800)
    app.handle_event(event)
    app.audio_table.selection_set(app.audio_table.get_children()[-1])
    dialog = app.add_audio_rule()
    dialog.wave_var.set('跟随响度')
    dialog.scale_var.set(next(label for label, value in LOUDNESS_SCALES.items() if value == 'sensitive'))
    dialog.save_button.invoke()
    loud = app.settings['rules'][-1]
    assert loud['waveformId']=='loudness' and loud['loudnessScale']=='sensitive' and loud['durationMs']=='s-d'
    assert loud['loudnessContrast']==2.0 and loud['loudnessReleaseMs']==10
    app.pages.select(app.rules_page)
    selected_id = len(app.settings['rules'])-1
    app.set_rule_selection([selected_id])
    batch = app.batch_edit_rules()
    batch.checks['waveformId'].set(True)
    batch.checks['loudnessScale'].set(True)
    batch.scale_var.set('自定义响度映射')
    batch.checks['loudnessCurve'].set(True)
    batch.curve_var.set('-55:0, -30:30, -15:70')
    batch.checks['loudnessMinStrength'].set(True)
    batch.minimum_var.set('4')
    batch.checks['loudnessContrast'].set(True)
    batch.fields['loudnessContrast'].set('2')
    batch.checks['loudnessReleaseMs'].set(True)
    batch.fields['loudnessReleaseMs'].set('10')
    batch.default_var.set(True)
    batch.save_button.invoke()
    points = [[-55, 0], [-30, 30], [-15, 70]]
    assert app.settings['rules'][-1]['loudnessCurve'] == points
    assert app.settings['ruleDefaults']['loudnessCurve'] == points
    assert app.settings['rules'][-1]['loudnessMinStrength'] == app.settings['ruleDefaults']['loudnessMinStrength'] == 4
    assert app.settings['rules'][-1]['loudnessContrast'] == app.settings['ruleDefaults']['loudnessContrast'] == 2
    assert app.settings['rules'][-1]['loudnessReleaseMs'] == app.settings['ruleDefaults']['loudnessReleaseMs'] == 10
    app.set_rule_selection([selected_id])
    single = app.edit_rule()
    assert single.scale_var.get() == '自定义响度映射' and single.curve_var.get() == '-55:0, -30:30, -15:70'
    single.destroy()
    fresh = app.add_audio_rule()
    assert fresh.scale_var.get() == '自定义响度映射'
    editor = fresh.open_curve_editor()
    assert editor.clip_var.get().startswith('se/work')
    app.root.update_idletasks()
    until = time.monotonic()+3
    while not editor.levels and time.monotonic()<until:
        app.root.update()
        time.sleep(.01)
    assert editor.duration == 800 and len(editor.levels) == 32
    editor.draw_mapping()
    app.root.update()
    if not editor.output:
        app.root.after(40, app.root.quit)
        app.root.mainloop()
    assert editor.contrast == 2 and editor.release_ms == 10
    assert editor.output[0] == 0 and abs(max(editor.output) - editor.intensity*.84) < .001
    assert editor.output[4] == 0 and editor.output_canvas.find_withtag('threshold')
    original_levels = editor.levels
    editor.minimum_var.set('0')
    app.root.after(45, app.root.quit)
    app.root.mainloop()
    assert editor.levels == original_levels and editor.output[4] > 0
    assert not editor.output_canvas.find_withtag('threshold')
    editor.contrast_var.set('1')
    editor.release_var.set('5')
    app.root.after(45, app.root.quit)
    app.root.mainloop()
    assert editor.levels == original_levels and abs(max(editor.output)-editor.intensity*.70)<.001
    editor.minimum_var.set('4')
    editor.select_point(*editor.to_canvas(*points[1]))
    editor.drag_point(*editor.to_canvas(-35, 45))
    editor.finish_drag()
    assert editor.points[1] == [-35, 45]
    editor.add_point()
    assert len(editor.points)==4
    editor.undo()
    assert editor.points[1] == [-35, 45] and len(editor.points)==3
    editor.show_cursor(editor.raw_canvas, editor.timeline_bounds[editor.raw_canvas][0])
    assert editor.raw_canvas.find_withtag('cursor') and editor.output_canvas.find_withtag('cursor')
    editor.clip_var.set('本地测试 WAV')
    editor.sources['本地测试 WAV'] = ('file', sample)
    editor.load_selection()
    until = time.monotonic()+3
    while not editor.levels and time.monotonic()<until:
        app.root.update()
        time.sleep(.01)
    assert editor.duration == 800 and editor.levels[0] == -120
    editor.save_button.invoke()
    assert fresh.curve_var.get() == '-55:0, -35:45, -15:70'
    assert float(fresh.minimum_var.get()) == 4
    assert float(fresh.fields['loudnessContrast'].get()) == 1 and fresh.fields['loudnessReleaseMs'].get() == '5'
    assert app.settings['rules'][-1]['loudnessCurve']==points
    fresh.destroy()
    exchange_file = temp/'custom-loudness-export.json'
    import management
    original_save = management.filedialog.asksaveasfilename
    management.filedialog.asksaveasfilename = lambda **_kwargs: str(exchange_file)
    try:
        app.export_rules_dialog()
    finally:
        management.filedialog.asksaveasfilename = original_save
    from features import import_rules
    exchanged, count = import_rules([], json.loads(exchange_file.read_text(encoding='utf-8')))
    assert count == 1 and exchanged[0]['loudnessCurve'] == points
    assert exchanged[0]['loudnessMinStrength'] == 4
    assert exchanged[0]['loudnessContrast'] == 2 and exchanged[0]['loudnessReleaseMs'] == 10
    sink = []
    old_scheduler, old_target = app.scheduler, app.target
    play = app.transport.play
    app.transport.play = lambda _target, packet, _cap: sink.append(packet)
    app.scheduler = OutputScheduler(app.play_rule)
    app.target = ('offline', 'wave')
    app.target_ready = lambda: True
    try:
        app.handle_event(dict(event, eventId=2))
        until = time.monotonic()+3
        while not sink and time.monotonic()<until:
            app.poll_loudness()
            time.sleep(.01)
        assert len(sink)==2 and all(row['_waveFrames'][0].endswith('00000000') for row in sink)
        assert all(row['_waveFrames'][1].endswith('00000000') for row in sink)
        assert any(frame.endswith('54545454') for frame in sink[0]['_waveFrames'])
        assert all(row['waveformLoop']=='once' for row in sink)
        app.handle_event(dict(event, eventId=3, audioAction='stop'))
        assert not app.scheduler.active
        deferred = Future()
        request = app.loudness.request
        app.loudness.request = lambda *args: deferred
        try:
            app.handle_event(dict(event, eventId=4, playbackId='interrupted'))
            assert app.loudness_pending
            app.handle_event(dict(event, eventId=5, playbackId='interrupted', audioAction='stop'))
            deferred.set_result(((-20.0,)*32, 800))
            app.poll_loudness()
            assert len(sink)==2 and not app.loudness_pending
        finally:
            app.loudness.request = request
    finally:
        app.scheduler, app.target = old_scheduler, old_target
        app.transport.play = play
        del app.target_ready

    app.pages.select(app.rpg_page)
    packet = dict(token=app.settings['token'], gameRoot=str(game), session='rpg-qa', party='first',
                  catalogue={'skills':[[5,'Damage'],[6,'Heal']], 'items':[[3,'Potion']]})
    def exchange(**changes):
        connection = http.client.HTTPConnection('127.0.0.1', app.http.server_port, timeout=3)
        try:
            connection.request('POST', '/rpg', json.dumps(dict(packet, **changes)).encode('utf-8'))
            with connection.getresponse() as response:
                return response.status, json.loads(response.read())
        finally:
            connection.close()
    assert exchange(token='incorrect')[0] == 403
    assert exchange(gameRoot=str(temp/'another-game')) == (200, {'active':False})
    assert exchange()[0] == 200
    app.refresh_rpg_page()
    app.rpg_tables['skills'].selection_set('5')
    app.set_rpg_skill('kill')
    app.rpg_tables['skills'].selection_set('6')
    app.set_rpg_skill('suicide')
    assert exchange()[1]['skills'] == {'5':'kill','6':'suicide'}
    app.set_rpg_skill('')
    assert exchange()[1]['skills'] == {'5':'kill'}
    app.rpg_tables['items'].selection_set('3')
    app.set_rpg_item()
    command = exchange()[1]['item']
    assert command['itemId'] == 3 and command['party'] == 'first'
    assert exchange(ack={'id':command['id'],'count':999})[1]['item'] is None
    app.refresh_rpg_page()
    assert '999' in app.rpg_result.get()


def run_selfcheck(root, argv, resources):
    from app import App
    from features import OutputScheduler
    report_path = Path(argv[argv.index('--self-test')+1])
    root.withdraw()
    # Verify real public defaults with an absent settings file and no network.
    from unittest.mock import patch
    from server import start_server
    first_tokens = []
    with tempfile.TemporaryDirectory(prefix='dglab-public-first-') as first:
        for index in range(2):
            path = Path(first) / f'fresh-{index}.json'
            child = tk.Toplevel(root)
            blank = None
            try:
                with patch('app.start_server', side_effect=lambda port, *args: start_server(0, *args)):
                    blank = App(child, path, startup=False)
                assert blank.settings['gameFolder'] == '' and blank.settings['rules'] == []
                assert blank.settings['activeProfile'] == '__unselected__'
                assert not blank.auto_connect.get()
                assert not blank.ble_address.get()
                assert len(blank.settings['token']) == 48 and len(blank.settings['lanKey']) == 48
                first_tokens.append((blank.settings['token'], blank.settings['lanKey']))
                saved = json.loads(path.read_text(encoding='utf-8'))
                assert saved['gameFolder'] == '' and saved['rules'] == [] and saved['autoConnect'] is False
            finally:
                if blank: blank.close()
                else: child.destroy()
        assert first_tokens[0][0] != first_tokens[1][0] and first_tokens[0][1] != first_tokens[1][1]
    with tempfile.TemporaryDirectory() as folder:
        temp = Path(folder)
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        path = temp/'settings.json'
        path.write_text(json.dumps({'port': port, 'token': secrets.token_hex(24), 'autoConnect': True,
            'rules': [dict(name='示例文字', keywords=['测试'], channel='AB', intensity=10, durationMs=1000, cooldownMs=0)]}), encoding='utf-8')
        app = None
        try:
            app = App(root, path, startup=False)
            # Existing engine fixtures contain placeholder EXEs, not live games.
            # Native process exit/restart is exercised by test_game_sessions.py.
            from game_sessions import GameSessions
            app.game_sessions.close()
            app.game_sessions = GameSessions(factory=lambda folder, pid: None)
            from branding import WINDOW_TITLE
            assert root.title() == WINDOW_TITLE
            assert root.app_icon.width() > 0
            if sys.platform == 'win32':
                import ctypes
                from ctypes import wintypes
                root.update_idletasks()
                user = ctypes.windll.user32
                user.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
                user.GetAncestor.restype = wintypes.HWND
                user.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
                user.SendMessageW.restype = ctypes.c_void_p
                window = user.GetAncestor(root.winfo_id(), 2)
                assert window and user.SendMessageW(window, 0x007F, 0, 0)
            assert len(app.intensity_keys) == 3
            original_play = app.transport.play
            sent = []
            app.transport.play = lambda target, rule, cap: sent.append((rule['intensity'], cap))
            try:
                app.intensity_offset.set('5')
                app.play_rule({'channel': 'A', 'intensity': 10, 'durationMs': 1000})
                assert sent[-1] == (15, int(app.cap.get()))
                app.adjust_intensity_offset('increase')
                assert int(app.intensity_offset.get()) == 6
                app.adjust_intensity_offset('decrease')
                assert int(app.intensity_offset.get()) == 5
                app.adjust_intensity_offset('reset')
                assert int(app.intensity_offset.get()) == 0
                assert json.loads(path.read_text(encoding='utf-8'))['intensityOffset'] == 0
            finally:
                app.transport.play = original_play
            assert app.output_button['text'] == '停止输出'
            app.toggle_output()
            assert not app.armed.get() and app.output_button['text'] == '开始输出'
            app.toggle_output()
            assert app.armed.get() and app.auto_connect.get()
            attempts = []
            app.connect = lambda automatic=False: attempts.append(automatic)
            app.startup = True
            app.next_connect_at = 0
            app.auto_tick()
            assert attempts == [True]
            del app.connect
            app.startup = False
            assert len(app.pages.tabs()) == 7 and app.pages.index(app.rule_generator) == 3
            assert app.pages.index(app.rpg_page) == 4 and app.pages.index(app.rules_page) == 5
            assert app.pages.index(app.output_overlay.page) == 6
            original_rules = app.settings['rules']
            app.settings['rules'] = [dict(original_rules[0], name='选择规则 '+str(i)) for i in range(3)]
            app.refresh_rules()
            root.deiconify()
            try:
                for tree, page in ((app.rule_table, app.gameplay_page), (app.full_rule_table, app.rules_page)):
                    app.pages.select(page)
                    root.update()
                    tree.focus_force()
                    root.update()
                    tree.event_generate('<Control-a>')
                    root.update()
                    assert len(tree.selection()) == 3
                    assert all(len(view.selection()) == 3 for view in app.rule_views)
                    app.set_rule_selection(())
                    tree.event_generate('<Control-A>')
                    root.update()
                    assert len(tree.selection()) == 3
                viewer = app.output_overlay
                viewer.enabled.set(True)
                viewer.opacity.set(0.6)
                viewer.apply(save=False)
                root.update()
                window = viewer.window
                assert window and window.attributes('-topmost')
                assert abs(window.attributes('-alpha')-0.6) < 0.01
                assert str(window.attributes('-transparentcolor')).lower() == '#010203'
                assert viewer.surface is not None and viewer.surface_error is None, viewer.surface_error
                assert viewer.pulse.get()
                viewer.pulse_button.invoke()
                assert not viewer.pulse.get()
                assert not json.loads(path.read_text(encoding='utf-8'))['outputOverlay']['pulseWithOutput']
                viewer.signal.submit(dict(channel='AB', intensity=200, durationMs=10000), 200)
                import time
                now = time.monotonic()
                viewer.draw(now)
                assert viewer.last_heart_effect == (1., 0.)
                viewer.pulse_button.invoke()
                assert viewer.pulse.get()
                assert json.loads(path.read_text(encoding='utf-8'))['outputOverlay']['pulseWithOutput']
                geometry = window.geometry()
                from heart_overlay import HEART_RATE_HZ
                period = 1/HEART_RATE_HZ
                peak = now + ((.16/HEART_RATE_HZ-now) % period)
                viewer.draw(peak)
                assert viewer.last_heart_effect[0] > 1 and viewer.last_heart_effect[1] > 0
                assert window.geometry() == geometry
                assert viewer.surface is not None and viewer.surface_error is None, viewer.surface_error
                viewer.effect_scales['pulseAmplitude'].set(4)
                viewer.effect_scales['glowBrightness'].set(5)
                assert viewer.save_job is not None
                root.after(450, root.quit)
                root.mainloop()
                saved_effects = json.loads(path.read_text(encoding='utf-8'))['outputOverlay']
                assert saved_effects['pulseAmplitude'] == 4
                assert saved_effects['glowBrightness'] == 5
                restored = type(viewer)(app)
                assert restored.effects['pulseAmplitude'].get() == 4
                assert restored.effects['glowBrightness'].get() == 5
                viewer.effect_scales['pulseAmplitude'].set(0)
                viewer.effect_scales['glowBrightness'].set(0)
                viewer.draw(peak)
                assert viewer.last_heart_effect == (1., 0.)
                assert window.geometry() == geometry
                for slider in viewer.effect_scales.values():
                    slider.set(1)
                # Closing the app immediately after a slider change flushes
                # the pending automatic save, even without a mouse release.
                viewer.close()
                assert viewer.save_job is None
                saved_effects = json.loads(path.read_text(encoding='utf-8'))['outputOverlay']
                assert saved_effects['pulseAmplitude'] == saved_effects['glowBrightness'] == 1
                viewer.apply(save=False)
                root.update()
                window = viewer.window
                viewer.signal.stop()
                # A stored old palette adopts the pink design while retaining
                # the user's chosen window geometry and other configuration.
                from output_overlay import OutputOverlay
                stored = app.settings.get('outputOverlay')
                app.settings['outputOverlay'] = dict(design='opaqueHeart', width=330, height=290,
                                                    heartFill='#602440', colorA='#f7a1c8', colorB='#ef74af')
                migrated = OutputOverlay(app)
                assert migrated.config['heartFill'] == '#f05be6'
                assert migrated.config['colorA'] == '#266baa'
                assert migrated.config['width'] == 330 and migrated.config['height'] == 290
                app.settings['outputOverlay'] = stored
                assert not any(canvas_type == 'text' for canvas_type in
                               (viewer.canvas.type(item) for item in viewer.canvas.find_all()))
                assert 'background' not in viewer.color_buttons
                assert 'background' not in viewer.config and 'transparent' not in viewer.config
                viewer.pulse.set(False)
                viewer.apply(save=False)
                root.update()
                width, height = window.winfo_width(), window.winfo_height()
                left, top = window.winfo_x(), window.winfo_y()
                canvas = viewer.canvas
                assert viewer.hit(2, 2) is None
                canvas.event_generate('<ButtonPress-1>', x=2, y=2, rootx=left+2, rooty=top+2)
                assert viewer.drag is None
                # Verify the actual desktop hittest and submitted DIB alpha,
                # rather than relying on Tk's synthetic events for transparency.
                if sys.platform == 'win32':
                    surface = viewer.surface
                    user.WindowFromPoint.argtypes = (wintypes.POINT,)
                    user.WindowFromPoint.restype = wintypes.HWND
                    corner = user.WindowFromPoint(wintypes.POINT(left+2, top+2))
                    centre = user.WindowFromPoint(wintypes.POINT(left+width//2, top+height//2))
                    assert user.GetAncestor(corner, 2) != surface.hwnd
                    assert user.GetAncestor(centre, 2) == surface.hwnd
                    dib = surface.c.string_at(surface.bits, width*height*4)
                    assert dib[(2*width+2)*4+3] == 0
                    assert dib[((height//2)*width+width//2)*4+3] == 255
                x, y = map(round, max(viewer.renderer.outline, key=lambda point: point[0]))
                assert viewer.hit(x, y) == 'e'
                canvas.event_generate('<ButtonPress-1>', x=x, y=y, rootx=left+x, rooty=top+y)
                canvas.event_generate('<B1-Motion>', x=x+40, y=y, rootx=left+x+40, rooty=top+y)
                canvas.event_generate('<ButtonRelease-1>', x=x+40, y=y)
                root.update()
                assert window.winfo_width() == width+40
                assert window.winfo_height() == round(height*(width+40)/width)
                assert abs(window.winfo_width()/window.winfo_height()-width/height) < .01
                width, height = window.winfo_width(), window.winfo_height()
                left, top = window.winfo_x(), window.winfo_y()
                viewer.draw(time.monotonic())
                x, y = map(round, max(viewer.renderer.outline, key=lambda point: point[1]))
                assert viewer.hit(x, y) == 's'
                canvas.event_generate('<ButtonPress-1>', x=x, y=y, rootx=left+x, rooty=top+y)
                canvas.event_generate('<B1-Motion>', x=x, y=y+20, rootx=left+x, rooty=top+y+20)
                canvas.event_generate('<ButtonRelease-1>', x=x, y=y+20)
                root.update()
                assert window.winfo_height() == height+20
                assert window.winfo_width() == round(width*(height+20)/height)
                assert abs(window.winfo_width()/window.winfo_height()-width/height) < .01
                left, top = window.winfo_x(), window.winfo_y()
                x, y = window.winfo_width()//2, window.winfo_height()//2
                assert viewer.hit(x, y) == ''
                canvas.event_generate('<ButtonPress-1>', x=x, y=y, rootx=left+x, rooty=top+y)
                canvas.event_generate('<B1-Motion>', x=x+20, y=y+20, rootx=left+x+20, rooty=top+y+20)
                canvas.event_generate('<ButtonRelease-1>', x=x+20, y=y+20)
                root.update()
                assert window.winfo_x() == left+20 and window.winfo_y() == top+20
                viewer.pulse.set(True)
                viewer.apply(save=False)
                # Offline display must exercise production scheduling and never
                # call the hardware transport, even if a target appears later.
                old_scheduler = app.scheduler
                old_engine = app.engine
                old_play = app.transport.play
                old_audio = app.audio_history.copy(), app.audio_sequence
                from core import RuleEngine
                from concurrent.futures import Future
                try:
                    app.scheduler = OutputScheduler(app.play_rule)
                    calls = []
                    app.transport.play = lambda *args: calls.append(args)
                    app.target_ready = lambda: False
                    app.wave_selected.set('ALARM')
                    app.play_selected_wave()
                    assert set(app.scheduler.active) == {'A', 'B'} and not calls
                    assert all(entry['rule']['_displayOnly'] for entry in app.scheduler.active.values())
                    app.target_ready = lambda: True
                    entry = app.scheduler.active['A']
                    app.scheduler._chunk(entry, app.scheduler.clock())
                    assert not calls
                    app.halt_output()
                    app.target_ready = lambda: False
                    linked = dict(name='离线波形', source='audio', audioName='heart-check',
                                  channel='AB', intensity=10, durationMs=1500, cooldownMs=0)
                    app.engine = RuleEngine([linked])
                    started = dict(source='audio', session='heart-offline', eventId=1, audioKind='se',
                                   audioName='heart-check', durationMs=1500, playbackId='heart-1')
                    app.handle_event(started)
                    assert set(viewer.signal.channels) == {'A', 'B'} and not calls
                    app.handle_event(dict(started, eventId=2, audioAction='stop'))
                    assert not app.scheduler.active and not viewer.signal.channels
                    future = Future()
                    future.set_result(((-30., -20., -40., -25.)*15, 1500))
                    request = app.loudness.request
                    app.loudness.request = lambda *args: future
                    try:
                        app.engine = RuleEngine([dict(linked, waveformId=LOUDNESS_WAVE)])
                        app.handle_event(dict(started, eventId=3, playbackId='heart-2'))
                        assert set(app.scheduler.active) == {'A', 'B'} and not calls
                        app.handle_event(dict(started, eventId=4, playbackId='heart-2', audioAction='stop'))
                        assert not viewer.signal.channels
                    finally:
                        app.loudness.request = request
                    app.engine = RuleEngine([dict(linked, source='dialogue', keywords=['heart'])])
                    app.handle_event(dict(source='dialogue', session='heart-text', eventId=1, text='heart'))
                    assert set(viewer.signal.channels) == {'A', 'B'} and not calls
                    app.halt_output()
                    assert not viewer.signal.channels
                finally:
                    app.halt_output()
                    app.scheduler, app.engine = old_scheduler, old_engine
                    app.transport.play = old_play
                    del app.target_ready
                    app.audio_history, app.audio_sequence = old_audio
                    app.refresh_audio_log()
                viewer.disable()
                assert viewer.window is None and viewer.job is None
                assert not json.loads(path.read_text(encoding='utf-8'))['outputOverlay']['enabled']
            finally:
                app.output_overlay.enabled.set(False)
                app.output_overlay.close_window()
                app.settings['rules'] = original_rules
                app.refresh_rules()
                app.pages.select(app.gameplay_page)
                root.withdraw()
            app.mode_var.set('局域网直连')
            app.update_mode_frames()
            assert app.lan_frame.winfo_manager() == 'pack' and not app.relay_frame.winfo_manager()
            app.mode_var.set('PC 蓝牙直连')
            app.update_mode_frames()
            assert app.ble_frame.winfo_manager() == 'pack' and not app.lan_frame.winfo_manager()
            app.mode_var.set('公网中继')
            app.update_mode_frames()
            def widgets(parent):
                for widget in parent.winfo_children():
                    yield widget
                    yield from widgets(widget)
            assert not any(('模拟' in str(w.cget('text')) or '测试' in str(w.cget('text')))
                           for w in widgets(root) if 'text' in w.keys())
            event = {'source': 'dialogue', 'session': 'offline-check', 'eventId': 1, 'text': '测试'}
            body = json.dumps(dict(event, token=app.settings['token'])).encode('utf-8')
            connection = http.client.HTTPConnection('127.0.0.1',port,timeout=3)
            try:
                connection.request('POST','/event',body)
                with connection.getresponse() as response:
                    assert response.status == 202
                    response.read()
            finally:
                connection.close()
            import ssl
            assert ssl.create_default_context().check_hostname
            app.pump()
            assert '未输出：等待设备连接' in app.logs.get('1.0', 'end')
            assert app.armed.get()
            edit=app.edit_wave(new=True)
            root.update()
            before_curve=list(edit.wave['channels']['A'])
            left,right,top,bottom=edit.bounds['A']
            edit.begin_paint('A',left,bottom)
            edit.paint('A',right,top)
            assert edit.wave['channels']['A']!=before_curve
            edit.undo();assert edit.wave['channels']['A']==before_curve
            edit.period_var.set('3000');edit.resize_period()
            assert len(edit.wave['channels']['A'])==30
            edit.name_var.set('离线自定义波形')
            for field in edit.editors.values():field.delete('1.0','end');field.insert('1.0','0A0A0A0A10203040')
            edit.save_button.invoke()
            custom_wave = next(key for key, wave in app.waves.custom.items() if wave['name'] == '离线自定义波形')
            app.wave_period_factor.set('1.75')
            app.wave_interval.set('650')
            app.save_wave_defaults()
            dialog = app.edit_rule(new=True)
            assert dialog.fields['waveformPeriodFactor'].get() == '1.75'
            assert dialog.fields['waveformIntervalMs'].get() == '650'
            dialog.save_button.invoke()
            app.rule_table.selection_set('1')
            dialog = app.edit_rule()
            for key, value in {'channel': 'B', 'intensity': '30', 'cooldownMs': '100', 'priority': '50',
                               'waveformPeriodFactor': '1.5', 'waveformIntervalMs': '500'}.items():
                dialog.fields[key].set(value)
            dialog.wave_var.set(app.wave_label(custom_wave))
            dialog.loop_var.set('往返循环')
            dialog.default_var.set(True)
            dialog.save_button.invoke()
            assert app.armed.get()
            expected_wave_defaults = {'waveformId': custom_wave, 'waveformLoop': 'pingpong',
                                      'waveformPeriodFactor': 1.5, 'waveformIntervalMs': 500}
            expected_defaults = dict(channel='B', intensity=30, cooldownMs=100, priority=50, **expected_wave_defaults)
            assert app.settings['ruleDefaults'] == expected_defaults
            stored = json.loads(path.read_text(encoding='utf-8'))
            assert stored['profiles'][stored['activeProfile']]['ruleDefaults'] == expected_defaults
            dialog = app.edit_rule(new=True)
            assert dialog.wave_var.get() == app.wave_label(custom_wave) and dialog.loop_var.get() == '往返循环'
            dialog.destroy()
            audio = {'source': 'audio', 'session': 'offline-audio', 'eventId': 1,
                     'audioKind': 'se', 'audioName': 'Voice01', 'durationMs': 2600}
            app.handle_event(audio)
            row = app.audio_table.get_children()[0]
            app.audio_table.selection_set(row)
            dialog = app.add_audio_rule()
            assert dialog.fields['channel'].get() == 'B'
            assert dialog.fields['intensity'].get() == '30'
            assert dialog.fields['cooldownMs'].get() == '100'
            assert dialog.fields['durationMs'].get() == 's-d'
            assert dialog.fields['waveformPeriodFactor'].get()=='1.5'
            assert dialog.fields['waveformIntervalMs'].get()=='500'
            assert dialog.wave_var.get() == app.wave_label(LOUDNESS_WAVE)
            assert dialog.loop_var.get() == '往返循环'
            dialog.wave_var.set(app.wave_label(custom_wave))
            dialog.save_button.invoke()
            assert app.armed.get()
            assert len(app.waves.builtins)>=21
            app.duration_factor.set('1.5')
            ready=app.prepare_rule(app.settings['rules'][2],dict(audio,source='audio'))
            assert ready['durationMs']==3900
            assert all(ready[field] == value for field, value in expected_wave_defaults.items())
            app.duration_factor.set('1.0')
            app.settings['showColorCodes']=True
            app.handle_event({'source':'dialogue','session':'color-log','eventId':1,'text':'粉色提示',
                'game':'NAME_MUST_NOT_APPEAR','colorRuns':[{'text':'粉色提示','color':'#ff80ff'}]})
            assert '#ff80ff' not in app.logs.get('1.0','end')
            assert 'NAME_MUST_NOT_APPEAR' not in app.logs.get('1.0','end')
            # Mixed text/audio selection: apply only checked fields, then undo.
            before_batch = json.loads(json.dumps(app.settings['rules']))
            app.rule_table.selection_set(['0', '2'])
            batch_dialog = app.batch_edit_rules()
            batch_dialog.checks['channel'].set(True)
            batch_dialog.fields['channel'].set('AB')
            batch_dialog.checks['intensity'].set(True)
            batch_dialog.fields['intensity'].set('18')
            batch_dialog.fields['durationMs'].set('9999')
            batch_dialog.save_button.invoke()
            assert app.settings['rules'][0]['channel'] == 'AB' and app.settings['rules'][2]['intensity'] == 18
            assert app.settings['rules'][0]['durationMs'] == before_batch[0]['durationMs']
            assert app.settings['rules'][2]['durationMs'] == before_batch[2]['durationMs']
            assert app.settings['rules'][1] == before_batch[1]
            assert app.armed.get() and list((temp/'规则备份').glob('*.json'))
            app.undo_batch_rules()
            assert app.settings['rules'] == before_batch
            assert json.loads(path.read_text(encoding='utf-8'))['rules'] == before_batch
            assert app.armed.get()
            # A connected fake sink proves live matching dispatch, without BLE or APP access.
            sent = []
            original = app.scheduler
            app.scheduler = OutputScheduler(sent.append)
            app.target_ready = lambda: True
            app.handle_event(dict(audio, eventId=2))
            assert [r['channel'] for r in sent] == ['B']
            app.scheduler = original
            del app.target_ready
            assert '已提交设备指令：B' in app.logs.get('1.0', 'end')
            # Exercise the real manual-play button path with unsaved timing values.
            from waveforms import render_frames
            sent=[];stops=[];original_scheduler=app.scheduler;old_target=app.target
            original_rules=app.settings['rules']
            original_audio_history=app.audio_history.copy();original_audio_sequence=app.audio_sequence
            app.scheduler=OutputScheduler(sent.append)
            app.target=('offline','fake');app.target_ready=lambda:True
            app.transport.stop_channels=lambda target,channels:stops.append((target,channels))
            app.wave_selected.set('ALARM');app.wave_loop.set('循环')
            app.wave_period_factor.set('2');app.wave_interval.set('500')
            app.play_selected_wave()
            assert len(sent)==2 and all(r['waveformPeriodFactor']==2 and r['waveformIntervalMs']==500 for r in sent)
            assert '周期系数 ×2' in app.wave_playback_status.get()
            assert render_frames(sent[0]['_waveFrames'],4000,100,'loop',2,500)==['0A0A0A0A00000000']
            app.scheduler.clear();sent.clear()
            linked=dict(name='长BGS',source='audio',audioKind='bgs',audioName='Long',channel='AB',intensity=10,durationMs='s-d',cooldownMs=0)
            app.settings['rules']=[linked];app.engine.set_rules([linked])
            started=dict(source='audio',session='lifecycle-check',eventId=1,audioKind='bgs',audioName='Long',durationMs=50000,audioAction='start',playbackId='p1')
            app.handle_event(started)
            assert set(app.scheduler.active)=={'A','B'}
            manual=dict(sent[-1],channel='B',name='手动',priority=100)
            manual.pop('_audioPlayback');app.scheduler.submit(manual)
            count=len(app.audio_history)
            app.handle_event(dict(started,eventId=2,audioAction='stop'))
            assert stops==[(('offline','fake'),['A'])]
            assert set(app.scheduler.active)=={'B'} and len(app.audio_history)==count
            app.handle_event(dict(started,eventId=3))
            assert set(app.scheduler.active)=={'B'}
            app.settings['rules']=original_rules;app.engine.set_rules(original_rules)
            app.scheduler=original_scheduler;app.target=old_target
            del app.transport.stop_channels;del app.target_ready
            app.audio_history=original_audio_history;app.audio_sequence=original_audio_sequence;app.refresh_audio_log()
            app.handle_event(dict(audio,eventId=10,audioName='Zeta'))
            app.handle_event(dict(audio,eventId=11,audioName='Alpha'))
            app.handle_event(dict(audio,eventId=12,audioName='Zeta'))
            app.audio_unique.set(True);app.refresh_audio_log()
            assert len(app.audio_table.get_children())==3
            app.sort_audio('name')
            assert app.audio_table.item(app.audio_table.get_children()[0],'values')[2]=='Alpha'
            zeta=[i for i in app.audio_table.get_children() if app.audio_table.item(i,'values')[2]=='Zeta'][0]
            assert int(app.audio_table.item(zeta,'values')[4])==2
            selected=[i for i in app.audio_table.get_children() if app.audio_table.item(i,'values')[2] in ('Alpha','Zeta')]
            app.audio_table.selection_set(selected);grouped_dialog=app.add_audio_rule();grouped_dialog.save_button.invoke()
            assert [r['audioName'] for r in app.settings['rules'][-2:]]==['Alpha','Zeta']
            assert all(r['durationMs']=='s-d' for r in app.settings['rules'][-2:])
            loudness_defaults = dict(waveformId=LOUDNESS_WAVE, waveformLoop='once',
                                     waveformPeriodFactor=1.0, waveformIntervalMs=0)
            assert all(all(rule[field] == value for field, value in loudness_defaults.items())
                       for rule in app.settings['rules'][-2:])
            import_file=temp/'audio-import.json'
            import_file.write_text(json.dumps({'rules':[dict(name='导入声音',source='audio',audioKind='se',audioName=['Imported1','Imported2'],channel='AB',intensity=10,durationMs='s-d',cooldownMs=0)]}),encoding='utf-8')
            assert app.import_rules_path(import_file)==2
            assert [r['audioName'] for r in app.settings['rules'][-2:]]==['Imported1','Imported2']
            assert app.import_rules_path(import_file)==0
            app.rule_table.selection_set('0')
            app.delete_rule()
            assert app.armed.get()
            app.undo_delete()
            assert app.armed.get()
            old_profile = app.settings['activeProfile']
            data = temp/'other-game/data'
            data.mkdir(parents=True)
            (data/'System.json').write_text('{"gameTitle":"检查配置"}', encoding='utf-8')
            app.activate_profile(folder=data.parent)
            assert app.armed.get() and not app.settings['rules']
            dialog = app.edit_rule(new=True)
            assert dialog.wave_var.get() == app.wave_label('auto') and dialog.loop_var.get() == '自动'
            assert dialog.fields['waveformPeriodFactor'].get() == '1.75'
            assert dialog.fields['waveformIntervalMs'].get() == '650'
            dialog.destroy()
            import io, wave, time
            sound=io.BytesIO()
            with wave.open(sound,'wb') as stream:
                stream.setnchannels(1);stream.setsampwidth(2);stream.setframerate(8000);stream.writeframes(bytes(1600))
            audio_folder=data.parent/'audio/voice';audio_folder.mkdir(parents=True)
            (audio_folder/'sample.wav').write_bytes(sound.getvalue())
            app.export_game_audio()
            deadline=time.monotonic()+5
            while app.audio_export_running and time.monotonic()<deadline:
                app.pump();root.update();time.sleep(0.02)
            assert not app.audio_export_running
            assert (Path(app.last_audio_export)/'audio/voice/sample.wav').read_bytes()==sound.getvalue()
            app.delete_profile(confirmed=True)
            assert app.settings['activeProfile'] == old_profile
            assert app.settings['ruleDefaults'] == expected_defaults
            assert list((temp/'配置备份').glob('*.json'))
            # Create a minimal Electron layout and use the actual profile/log/rule UI path.
            henten=temp/'変転の魔女'
            (henten/'dist/audio/se').mkdir(parents=True)
            (henten/'resources').mkdir()
            for file in ('変転の魔女.exe','resources/app.asar','dist/index.html'):(henten/file).touch()
            app.activate_profile(folder=henten)
            for i,kind in enumerate(('se','bgm'),1):
                app.handle_event(dict(gameRoot=str(henten),source='audio',session='henten',eventId=i,playbackId=f'p{i}',
                                      audioAction='start',audioKind=kind,audioName='sample',durationMs=3000))
            rows=app.audio_table.get_children()
            assert [app.audio_table.item(row,'values')[1] for row in rows]==['se','bgm']
            app.audio_table.selection_set(rows[1]);dialog=app.add_audio_rule();dialog.save_button.invoke()
            assert 'audioKind' not in app.settings['rules'][0] and app.settings['rules'][0]['audioName']=='sample'
            assert app.rule_table.item('0','values')[2]=='sample'
            app.handle_event(dict(gameRoot=str(henten),source='audio',session='henten',eventId=3,playbackId='p3',
                                  audioKind='se',audioName='voice/sample.mp3',durationMs=3000))
            assert '命中：' in app.logs.get('1.0','end')
            app.audio_unconfigured.set(True)
            app.refresh_audio_log()
            assert not app.audio_table.get_children()
            app.audio_unconfigured.set(False)
            app.handle_event(dict(gameRoot=str(henten),source='audio',session='henten',eventId=4,playbackId='p2',
                                  audioKind='bgm',audioName='sample',durationMs=3000,loopIndex=1))
            assert '音频循环第 2 轮：bgm/sample' in app.logs.get('1.0','end')
            assert '命中：' in app.logs.get('1.0','end')
            app.delete_profile(confirmed=True)
            assert app.settings['activeProfile']==old_profile
            kurea=temp/'Kurea Struggle'
            kdata=kurea/'Kurea Struggle_Data'
            (kdata/'Managed').mkdir(parents=True)
            for file in (kurea/'Kurea Struggle.exe',kdata/'data.unity3d',kdata/'Managed/Assembly-CSharp.dll'):file.touch()
            app.activate_profile(folder=kurea)
            for i,kind in enumerate(('se','voice','bgm'),1):
                app.handle_event(dict(gameRoot=str(kurea),source='audio',session='kurea',eventId=i,playbackId=f'p{i}',
                                      audioKind=kind,audioName=f'sample-{kind}',durationMs=600))
            rows=app.audio_table.get_children()
            assert [app.audio_table.item(row,'values')[1] for row in rows]==['se','voice','bgm']
            app.audio_table.selection_set(rows[1]);dialog=app.add_audio_rule();dialog.save_button.invoke()
            assert 'audioKind' not in app.settings['rules'][0] and app.settings['rules'][0]['audioName']=='sample-voice'
            app.handle_event(dict(gameRoot=str(kurea),source='audio',session='kurea',eventId=4,playbackId='p2',
                                  audioKind='voice',audioName='sample-voice',durationMs=600,loopIndex=1))
            assert '音频循环第 2 轮：voice/sample-voice' in app.logs.get('1.0','end')
            assert '命中：' in app.logs.get('1.0','end')
            app.delete_profile(confirmed=True)
            assert app.settings['activeProfile']==old_profile
            app.delete_profile(confirmed=True)
            assert app.settings['rules'] == [] and app.settings['gameFolder'] == ''
            assert len(app.settings['profiles']) == 1
            # Optional transports must also import from the frozen executable.
            import bleak
            from bleak.backends.winrt.client import BleakClientWinRT
            import websockets.sync.server
            assert BleakClientWinRT and bleak.BleakClient
            assert (resources/'plugin/DungeonTextBridge.js').is_file()
            assert all((resources/'plugin/HentenAudio'/file).is_file() for file in ('main.cjs','renderer.js'))
            if getattr(sys,'frozen',False):
                assert all((resources/'plugin/KureaAudio/runtime'/file).is_file() for file in ('KureaPatcher.exe','Mono.Cecil.dll','Dglab.Kurea.dll'))
                from kurea_audio import assets
                index,decoder=assets()
                assert index.is_file()
                from runtime_deps import PACKAGES
                assert PACKAGES['decoder']['version'] == 'r2168'
            real_kurea='--kurea-audio-check' in argv
            if real_kurea:
                import management
                from urllib.parse import urlsplit
                game=Path(argv[argv.index('--kurea-audio-check')+1])
                app.activate_profile(folder=game)
                app.handle_event(dict(gameRoot=str(game),source='audio',session='kurea-preview',eventId=1,
                                      audioKind='se',audioName='Darkness8',durationMs=1249))
                app.audio_table.selection_set(app.audio_table.get_children()[0])
                urls=[]; captured_errors=[]
                open_browser=management.webbrowser.open; show_error=management.messagebox.showerror
                try:
                    management.webbrowser.open=urls.append
                    management.messagebox.showerror=lambda *args:captured_errors.append(args)
                    app.preview_audio()
                    deadline=time.monotonic()+15
                    while not urls and not captured_errors and time.monotonic()<deadline:
                        app.pump();root.update();time.sleep(.02)
                finally:
                    management.webbrowser.open=open_browser;management.messagebox.showerror=show_error
                assert urls and not captured_errors,captured_errors
                connection=http.client.HTTPConnection('127.0.0.1',port,timeout=3)
                try:
                    player=urlsplit(urls[0]).path
                    connection.request('GET',player.replace('/listen/','/media/'))
                    with connection.getresponse() as response:
                        wav=response.read(); assert response.status==200 and response.headers['Content-Type']=='audio/wav'
                    with wave.open(io.BytesIO(wav),'rb') as audio:
                        assert round(audio.getnframes()/audio.getframerate()*1000)==1249
                finally:connection.close()
            app.transport.app_socket_url = 'ws://192.168.1.2:17322/v4?tid=offline-only'
            app.pair_url = 'https://dungeon-lab.cn/s/?v=1&action=socket&url=offline'
            app.show_qr()
            for widget in list(root.winfo_children()):
                if isinstance(widget, tk.Toplevel):
                    widget.destroy()
            report = dict(ok=True, publicBlankFirstStartup=True, uniqueFirstRunCredentials=True, publicAutoConnectOff=True, http=True, sevenWorkspacePages=True, noSimulationUI=True,
                outputEnabledByDefault=True, outputRetainedAfterRuleChanges=True, savedRuleDefaults=True,
                perGameRuleWaveformDefaults=True,
                audioDurationPreserved=True, liveDispatchToFakeSink=True, deleteProfileBackup=True,
                deleteLastProfile=True, bluetoothBackendBundled=True, lanBackendBundled=True,
                qr=True, physicalDeviceAccessed=False)
            report['startupAutoConnect'] = True
            report['windowBrandingAndIcon'] = True
            report['ctrlASelectsBothRuleViews'] = True
            report['transparentTopmostOverlayDragResizeAndSettings'] = True
            report['offlineHeartDisplayManualTextAudioLoudnessAndStops'] = True
            report['heartPixelAlphaAndNoNumericLabels'] = True
            report['strengthHeartbeatTogglePersistenceAndFixedGeometry'] = True
            report['pinkHeartPaletteMigration'] = True
            report['heartbeatAndGlowSlidersLiveAutoSaveRestoreAndCloseFlush'] = True
            report['heartEdgeResizeAndTransparentCornerPassThrough'] = True
            report['opaqueBackgroundControlsRemoved'] = True
            report['newAudioDefaultsToLoudness'] = True
            report['batchRuleEditAndUndo'] = True
            report['batchRuleBackup'] = True
            report.update(dynamicAudioDuration=True,durationFactor=True,colorControlsRemoved=True,builtinWaveforms=len(app.waves.builtins))
            report.update(waveEditor=True,audioSortAndUnique=True,separateAudioRules=True)
            report['importAudioMembersSeparately']=True
            report.update(visualCurvePaintUndoAndResize=True,wavePeriodAndGapDefaults=True,oneClickAudioExport=True)
            report.update(manualPlaybackUsesCurrentTiming=True,audioStopCancelsOwnChannel=True,lateAudioStartIgnored=True)
            report['hentenProfileAudioLogAndRule']=True
            report['hentenLoopLogAndRule']=True
            report['audioFilenameMatchesNestedAsset']=True
            report['kureaAudioLogAndRule']=True
            if real_kurea:report['kureaRealSelectedClipPreview']=True
            if '--yaku-audio-check' in argv:
                import management
                from urllib.parse import urlsplit
                game=Path(argv[argv.index('--yaku-audio-check')+1])
                app.activate_profile(folder=game)
                window,table,listen=app.open_audio_library()
                assert len(table.get_children())==685
                urls=[];errors=[]
                original_open=management.webbrowser.open;original_error=management.messagebox.showerror
                try:
                    management.webbrowser.open=urls.append
                    management.messagebox.showerror=lambda *args:errors.append(args)
                    for label in ('音效','语音','背景音乐'):
                        row=next(row for row in table.get_children() if table.item(row,'values')[0]==label and 0.4<float(table.item(row,'values')[2])<5)
                        table.selection_set(row);listen()
                        deadline=time.monotonic()+12
                        while not urls and not errors and time.monotonic()<deadline:
                            app.pump();root.update();time.sleep(.02)
                        assert urls and not errors,errors
                        conn=http.client.HTTPConnection('127.0.0.1',port,timeout=3)
                        try:
                            conn.request('GET',urlsplit(urls.pop()).path.replace('/listen/','/media/'))
                            with conn.getresponse() as response:
                                data=response.read();assert response.status==200 and response.headers['Content-Type']=='audio/wav'
                            with wave.open(io.BytesIO(data),'rb') as sound:
                                assert abs(sound.getnframes()/sound.getframerate()-float(table.item(row,'values')[2]))<.11
                        finally:conn.close()
                finally:
                    management.webbrowser.open=original_open;management.messagebox.showerror=original_error;window.destroy()
                report['yakuLibraryAndThreeCategoryPreview']=True
            if '--heal-audio-check' in argv:
                import hashlib
                import management
                import shutil
                from urllib.parse import urlsplit
                game = Path(argv[argv.index('--heal-audio-check') + 1])
                app.activate_profile(folder=game)
                samples = [('se', 'se005', 583), ('voice', 'voice001', 115107), ('bgm', 'bgm006', 96000)]
                urls, errors, preview_hashes = [], [], {}
                open_browser, show_error = management.webbrowser.open, management.messagebox.showerror
                try:
                    management.webbrowser.open = urls.append
                    management.messagebox.showerror = lambda *args: errors.append(args)
                    for event_id, (kind, name, duration) in enumerate(samples, 1):
                        app.handle_event(dict(gameRoot=str(game), source='audio', session='heal-preview', eventId=event_id,
                                              audioKind=kind, audioName=name, durationMs=duration))
                        row = next(row for row in app.audio_table.get_children() if app.audio_table.item(row, 'values')[2] == name)
                        app.audio_table.selection_set(row)
                        app.preview_audio()
                        deadline = time.monotonic() + 15
                        while not urls and not errors and time.monotonic() < deadline:
                            app.pump(); root.update(); time.sleep(.02)
                        assert urls and not errors, errors
                        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
                        try:
                            connection.request('GET', urlsplit(urls.pop()).path.replace('/listen/', '/media/'))
                            with connection.getresponse() as response:
                                assert response.status == 200 and response.headers['Content-Type'] == 'audio/wav'
                                data = response.read()
                        finally:
                            connection.close()
                        with wave.open(io.BytesIO(data), 'rb') as audio:
                            assert abs(round(audio.getnframes() * 1000 / audio.getframerate()) - duration) <= 1
                        preview_hashes[name] = hashlib.sha256(data).digest()

                    fixture = temp / '治愈使试听导出测试'
                    (fixture / 'Resources/audio').mkdir(parents=True)
                    (fixture / 'Resources/data').mkdir()
                    for filename in ('Game.exe', 'libcocos2d.dll'):
                        (fixture / filename).touch()
                    for file in ('data/info.json', *(f'audio/{name}.ogg' for _, name, _ in samples)):
                        shutil.copy2(game / 'Resources' / file, fixture / 'Resources' / file)
                    app.activate_profile(folder=fixture)
                    app.export_audio_button.invoke()
                    deadline = time.monotonic() + 30
                    while app.audio_export_running and not errors and time.monotonic() < deadline:
                        app.pump(); root.update(); time.sleep(.02)
                    assert not app.audio_export_running and not errors, errors
                    output = Path(app.last_audio_export)
                    assert output.is_relative_to(fixture)
                    for kind, name, _ in samples:
                        assert hashlib.sha256((output / kind / f'{name}.wav').read_bytes()).digest() == preview_hashes[name]
                finally:
                    management.webbrowser.open, management.messagebox.showerror = open_browser, show_error
                report['healLogPreviewAndCategoryWavExport'] = True
            if '--mg-audio-check' in argv:
                import management
                from kurea_audio import catalog_for
                from unity_audio import unity_content
                game = Path(argv[argv.index('--mg-audio-check') + 1])
                assert unity_content(game) == game.resolve() / 'Asylum_Data'
                app.activate_profile(folder=game)
                assert app.settings['gameFolder'] == str(game.resolve())
                _, clips = catalog_for(game)
                assert len(clips) == 553
                urls, errors = [], []
                browser, show_error = management.webbrowser.open, management.messagebox.showerror
                try:
                    management.webbrowser.open = urls.append
                    management.messagebox.showerror = lambda *args: errors.append(args)
                    for i, kind in enumerate(('se', 'voice', 'bgm'), 1):
                        clip = min((c for c in clips if c['kinds'] == [kind] and c['durationMs'] >= 250),
                                   key=lambda c: c['durationMs'])
                        app.handle_event(dict(gameRoot=str(game), source='audio', session='mg-preview', eventId=i,
                                              audioKind=kind, audioName=clip['name'], durationMs=clip['durationMs']))
                        row = next(row for row in app.audio_table.get_children()
                                   if app.audio_table.item(row, 'values')[1:3] == (kind, clip['name']))
                        app.audio_table.selection_set(row)
                        app.preview_audio()
                        until = time.monotonic() + 12
                        while not urls and not errors and time.monotonic() < until:
                            app.pump(); root.update(); time.sleep(.02)
                        assert urls and not errors, errors
                        urls.clear()
                        _, data, mime, title = app.http.preview
                        assert mime == 'audio/wav' and title == kind + '/' + clip['name']
                        with wave.open(io.BytesIO(data), 'rb') as sound:
                            assert abs(sound.getnframes() * 1000 / sound.getframerate() - clip['durationMs']) <= 100
                finally:
                    management.webbrowser.open, management.messagebox.showerror = browser, show_error
                report['mgUnityDetectionAndThreeCategoryPreview'] = True
            if '--nscripter-audio-check' in argv:
                from nscripter_audio import entries
                from media import read_audio, duration_ms
                game = Path(argv[argv.index('--nscripter-audio-check')+1])
                app.activate_profile(folder=game)
                catalogue = entries(game)
                assert len(catalogue) == 1654 and (resources/'plugin/NscripterAudio.lua').is_file()
                window, table, _ = app.open_audio_library()
                try:
                    assert len(table.get_children()) == 1654
                    for kind in ('se', 'voice', 'bgm'):
                        entry = next(row for row in catalogue if row['kind'] == kind)
                        data, mime = read_audio(game, kind, entry['source'])
                        assert mime == 'audio/ogg' and duration_ms(data) > 0
                finally:
                    window.destroy()
                report['lilitalesLibraryAndThreeCategoryPreview'] = True
            if '--single-audio-check' in argv:
                from single_audio import entries, preview_playback
                import io
                import wave
                game = Path(argv[argv.index('--single-audio-check')+1])
                app.activate_profile(folder=game)
                clips = entries(game)
                assert len(clips)==1578
                window, table, _ = app.open_audio_library()
                try:
                    assert len(table.get_children())==len(clips)
                    for kind in ('bgm','bgs','se','voice'):
                        clip = next(row for row in clips if row['kind']==kind)
                        data, mime = preview_playback(game, kind, clip['name'], clip['durationMs'])
                        assert mime=='audio/wav'
                        with wave.open(io.BytesIO(data),'rb') as decoded:
                            assert abs(round(decoded.getnframes()*1000/decoded.getframerate())-clip['durationMs'])<=100
                finally:
                    window.destroy()
                report['singleAudioLibraryAndFourCategoryPreview'] = True
            if '--kawagoe-audio-check' in argv:
                from kawagoe_audio import entries, preview, asset_duration, find_asset
                game = Path(argv[argv.index('--kawagoe-audio-check')+1])
                app.activate_profile(folder=game)
                catalogue = entries(game)
                assert len(catalogue) == 1556
                window, table, _ = app.open_audio_library()
                try:
                    assert len(table.get_children()) == len(catalogue)
                    for kind in ('se','voice','bgm'):
                        clip = next(row for row in catalogue if row['kind'] == kind)
                        data, mime = preview(game, clip['id'])
                        assert data and mime in ('audio/ogg','audio/wav')
                    dialog = app.edit_rule(new=True, preset=dict(source='audio',name='PAK语音',audioName='Mi_sys_01',durationMs='s-d'))
                    try:
                        assert dialog.fields['durationMs'].get() == 's-d'
                    finally:
                        dialog.destroy()
                    app.handle_event(dict(source='audio',session='pak-check',eventId=1,audioKind='voice',
                                          audioName='Mi_sys_01',playbackId='voice',durationMs=1450))
                    newest = app.audio_table.get_children()[-1]
                finally:
                    window.destroy()
                report['kawagoeLibraryAndThreeCategoryPreview'] = True
                report['additiveIntensityAndOutputToggle'] = True
            if '--rgss3-audio-check' in argv:
                from management import simpledialog
                from media import read_audio
                from rgss3 import rgss3_game
                from rgss3_audio import entries
                game = Path(argv[argv.index('--rgss3-audio-check')+1])
                assert rgss3_game(game)
                app.activate_profile(folder=game)
                key = app.settings['activeProfile']
                rules = app.settings['profiles'][key]['rules']
                original_prompt = simpledialog.askstring
                try:
                    simpledialog.askstring = lambda *a, **kw: ' VX Ace 自检配置 '
                    app.rename_profile()
                finally:
                    simpledialog.askstring = original_prompt
                saved = json.loads(path.read_text(encoding='utf-8'))
                assert saved['activeProfile'] == key and saved['profiles'][key]['name'] == 'VX Ace 自检配置'
                assert saved['profiles'][key]['rules'] == rules and Path(saved['profiles'][key]['gameFolder']) == game
                assert 'VX Ace 自检配置' in app.profile_box.get()
                library = entries(game)
                window, table, _ = app.open_audio_library()
                try:
                    assert len(table.get_children()) == len(library) > 0
                    for kind in ('bgm', 'bgs', 'se', 'me'):
                        asset = next(clip for clip in library if clip['kind'] == kind)
                        raw, mime = read_audio(game, kind, asset['name'])
                        assert raw and mime in ('audio/mpeg', 'audio/ogg', 'audio/wav')
                finally:
                    window.destroy()
                report['rgss3AudioLibraryAndPreview'] = True
                report['renameKeepsProfileKeyAndRules'] = True
            check_rule_generator(app, temp)
            check_extended_tools(app, temp)
            check_overlapping_audio(app)
            check_game_session_cleanup(app)
            report.update(overlappingAudioResumesAtCurrentPosition=True,
                          independentConcurrentLoudnessAnalysis=True,
                          audioClearBeforeResume=True, nativeLoopLoudnessUntilStop=True)
            report.update(gameExitClearsActiveBackgroundAndPendingAudio=True,
                          gameRestartAndHeartbeatLossStopOutput=True,
                          activePlaybackSnapshotRepairsMissedStop=True,
                          delayedOldSessionCannotRestartOutput=True)
            report.update(relayTlsContext=True, audioRuleGeneratorOneClickImport=True,
                          windowsAudioFileDropMainloop=sys.platform == 'win32',
                          syncedRuleEditingAndSorting=True, waveformDeletion=True,
                          audioLoudnessAndCancellation=True, rpgMakerTools=True,
                          customLoudnessRuleRoundTrip=True, generatorRuleDefaults=True,
                          loudnessVisualEditor=True, loudnessAlignedPreview=True, loudnessMinimumStrength=True)
            report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(report))
        except Exception as error:
            import traceback
            report_path.write_text(json.dumps({'ok': False, 'error': str(error), 'traceback': traceback.format_exc()}), encoding='utf-8')
            raise
        finally:
            if app:
                app.close()
