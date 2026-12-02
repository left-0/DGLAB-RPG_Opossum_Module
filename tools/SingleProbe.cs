using System;
using System.Collections;
using System.IO;
using UnityEngine;

namespace Dglab.Kurea {
    public sealed class Probe : MonoBehaviour {
        public static string SaveRoot() {
            return Path.Combine(Directory.GetParent(Application.dataPath).FullName, "dglab-probe-save");
        }

        AudioSource Source(string name, float length, bool loop) {
            var child = new GameObject(name);
            child.transform.SetParent(transform);
            var source = child.AddComponent<AudioSource>();
            source.clip = AudioClip.Create(name, (int)(22050*length), 1, 22050, false);
            source.loop = loop;
            return source;
        }

        IEnumerator Start() {
            Application.runInBackground = true;
            AudioListener.volume = 0;
            yield return new WaitForSecondsRealtime(.4f);
            var effect = Source("qa-effect", .5f, false);
            var voice = Source("qa-voice", .38f, true);
            var music = Source("qa-bgm-old", .65f, true);
            var replacement = Source("qa-bgm-new", 1.3f, false);
            var cancelled = Source("qa-never-played", 2, false);
            Bridge.PlayScheduledSound(cancelled, AudioSettings.dspTime+1.2, "bgm");
            Bridge.Stop(cancelled);
            Bridge.PlaySound(effect, "se");
            Bridge.PlaySound(voice, "voice");
            Bridge.PlayScheduledSound(music, AudioSettings.dspTime+.45, "bgm");
            yield return new WaitForSecondsRealtime(.65f);
            Bridge.PlaySound(effect, "se");
            yield return new WaitForSecondsRealtime(1f);
            Bridge.Stop(music);
            Bridge.PlayScheduledSound(replacement, AudioSettings.dspTime+.2, "bgm");
            Bridge.Stop(voice);
            yield return new WaitForSecondsRealtime(.65f);
            Bridge.Stop(replacement);
            Directory.CreateDirectory(SaveRoot());
            File.WriteAllText(Path.Combine(SaveRoot(), "finished.txt"), "ok");
            Application.Quit();
        }
    }
}
