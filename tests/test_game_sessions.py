from pathlib import Path
import subprocess
import sys
import ctypes
from ctypes import wintypes
import shutil
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'controller'))
from game_sessions import GameSessions, WindowsGameProcesses
from features import OutputScheduler


class Probe:
    def __init__(self):
        self.running = True
        self.closed = False
    def alive(self):
        return self.running
    def close(self):
        self.closed = True


def event(session='game', **changes):
    result = dict(source='audio', session=session, gameRoot=str(Path('build/session-fixture').resolve()))
    result.update(changes)
    return result


class GameSessionTests(unittest.TestCase):
    def test_process_exit_cleans_session_and_rejects_delayed_old_packets(self):
        clock, probe = [0.], Probe()
        guard = GameSessions(lambda: clock[0], lambda root, pid: probe)
        self.assertEqual(guard.observe(event()), (True, []))
        probe.running = False
        clock[0] = .3
        self.assertEqual(guard.poll(), [('game', '游戏进程已退出')])
        self.assertTrue(probe.closed)
        self.assertEqual(guard.observe(event()), (False, []))
        self.assertFalse(guard.poll())

    def test_restart_clears_the_old_session_even_when_the_same_process_survives(self):
        probes = []
        def factory(root, pid):
            probe = Probe()
            probes.append(probe)
            return probe
        guard = GameSessions(factory=factory)
        guard.observe(event('old'))
        allowed, ended = guard.observe(event('new', source='lifecycle', action='heartbeat'))
        self.assertTrue(allowed)
        self.assertEqual(ended, [('old', '游戏会话已重启')])
        self.assertTrue(probes[0].closed)
        self.assertFalse(probes[1].closed)
        self.assertEqual(guard.observe(event('old')), (False, []))
        guard.close()
        self.assertTrue(probes[1].closed)

    def test_heartbeat_loss_expires_but_healthy_quiet_loops_and_legacy_games_do_not(self):
        clock = [0.]
        guard = GameSessions(lambda: clock[0], lambda root, pid: Probe())
        guard.observe(event(sessionHeartbeat=True))
        for step in range(1, 21):
            clock[0] = step
            guard.observe(event(source='lifecycle', action='heartbeat'))
            self.assertFalse(guard.poll())
        clock[0] = 24
        self.assertEqual(guard.poll(), [('game', '游戏会话已失联')])
        guard.observe(event('legacy'))
        clock[0] = 1000
        self.assertFalse(guard.poll())
        guard.close()

    def test_close_event_is_immediate_and_cannot_be_revived_by_queued_heartbeat(self):
        guard = GameSessions(factory=lambda root, pid: Probe())
        guard.observe(event())
        allowed, ended = guard.observe(event(source='lifecycle', action='closed'))
        self.assertFalse(allowed)
        self.assertEqual(ended, [('game', '游戏已退出或重新加载')])
        self.assertEqual(guard.observe(event(source='lifecycle', action='heartbeat')), (False, []))

    def test_session_end_clears_background_audio_and_text_without_stopping_manual_output(self):
        sent = []
        scheduler = OutputScheduler(sent.append, lambda: 0.)
        base = dict(name='game', channel='AB', intensity=10, durationMs=50000, _continuous=True,
                    _audioPlayback=('game', 'p1'), _gameSession='game')
        scheduler.submit(base)
        scheduler.submit(dict(base, channel='A', name='short', _audioPlayback=('game', 'p2')))
        scheduler.submit(dict(name='manual', channel='B', intensity=10, durationMs=5000, priority=100))
        self.assertEqual(scheduler.cancel_session('game'), ['A'])
        scheduler.resume_channels(['A'])
        self.assertFalse(scheduler.ongoing_audio)
        self.assertEqual(set(scheduler.active), {'B'})
        self.assertEqual(scheduler.active['B']['rule']['name'], 'manual')
        self.assertTrue(all(packet['durationMs'] <= 1000 for packet in sent if packet.get('_audioPlayback')))
        scheduler.clear()
        scheduler.submit(dict(name='text', channel='A', intensity=10, durationMs=1000, _gameSession='game'))
        self.assertEqual(scheduler.cancel_session('game'), ['A'])


FIXTURE = Path(__file__).resolve().parents[1]/'build/session-fixture/GameSessionFixture.exe'


@unittest.skipUnless(sys.platform == 'win32' and FIXTURE.is_file(), 'native process fixture not built')
class NativeProcessTests(unittest.TestCase):
    def test_unity_game_exit_is_detected_while_its_launcher_stays_running(self):
        launcher_source=FIXTURE.parents[1]/'KureaLifecycleLauncher.exe'
        if not launcher_source.is_file():
            self.skipTest('controlled launcher fixture not built')
        with tempfile.TemporaryDirectory(prefix='unity-owner-test-',dir=FIXTURE.parents[1]) as folder:
            root=Path(folder).resolve()
            self.assertTrue(root.is_relative_to(FIXTURE.parents[1].resolve()))
            game=root/'Player.exe';launcher=root/'Launcher.exe'
            shutil.copy2(FIXTURE,game);shutil.copy2(launcher_source,launcher)
            (root/'Player_Data').mkdir()
            pidfile=root/'child.pid'
            parent=subprocess.Popen([str(launcher),str(game),str(root/'unused.log'),str(pidfile)],
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            handle=None;watch=None
            kernel=ctypes.WinDLL('kernel32',use_last_error=True)
            kernel.OpenProcess.argtypes=(wintypes.DWORD,wintypes.BOOL,wintypes.DWORD)
            kernel.OpenProcess.restype=wintypes.HANDLE
            kernel.TerminateProcess.argtypes=(wintypes.HANDLE,wintypes.UINT)
            kernel.WaitForSingleObject.argtypes=(wintypes.HANDLE,wintypes.DWORD)
            kernel.CloseHandle.argtypes=(wintypes.HANDLE,)
            try:
                deadline=time.monotonic()+5
                while not pidfile.is_file() and time.monotonic()<deadline:time.sleep(.01)
                self.assertTrue(pidfile.is_file())
                child=int(pidfile.read_text())
                handle=kernel.OpenProcess(0x100001,False,child)
                self.assertTrue(handle)
                watch=WindowsGameProcesses(root)
                self.assertTrue(watch.alive())
                self.assertTrue(kernel.TerminateProcess(handle,1))
                kernel.WaitForSingleObject(handle,5000)
                self.assertIsNone(parent.poll())
                self.assertFalse(watch.alive())
            finally:
                if handle:
                    if kernel.WaitForSingleObject(handle,0)!=0:
                        kernel.TerminateProcess(handle,1);kernel.WaitForSingleObject(handle,5000)
                    kernel.CloseHandle(handle)
                if watch:watch.close()
                if parent.poll() is None:parent.terminate();parent.wait(timeout=5)

    def test_terminated_process_handle_stays_dead_after_a_fast_same_exe_restart(self):
        first = subprocess.Popen([str(FIXTURE)], creationflags=subprocess.CREATE_NO_WINDOW)
        second, watch, new_watch = None, None, None
        try:
            watch = WindowsGameProcesses(FIXTURE.parent, first.pid)
            self.assertTrue(watch.alive())
            first.terminate()
            first.wait(timeout=5)
            second = subprocess.Popen([str(FIXTURE)], creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertFalse(watch.alive())
            new_watch = WindowsGameProcesses(FIXTURE.parent, second.pid)
            self.assertTrue(new_watch.alive())
        finally:
            for process in (first, second):
                if process is not None and process.poll() is None:
                    process.terminate()
                    process.wait(timeout=5)
            for handle in (watch, new_watch):
                if handle:
                    handle.close()
