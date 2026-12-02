using System;
using System.Collections;
using System.IO;
using System.Reflection;
using UnityEngine;

namespace Dglab.Kurea {
    public sealed class Probe : MonoBehaviour {
        const BindingFlags Fields = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;
        public static string SaveRoot() { return Path.Combine(Directory.GetParent(Application.dataPath).FullName, "probe-save"); }

        static object SoundManager() {
            foreach (var assembly in AppDomain.CurrentDomain.GetAssemblies()) {
                var type = assembly.GetType("SoundManager");
                if (type != null) return FindObjectOfType(type);
            }
            throw new InvalidOperationException("SoundManager missing");
        }

        static object Field(object manager, string name) { return manager.GetType().GetField(name, Fields).GetValue(manager); }
        static void Call(object manager, string method, params object[] args) { manager.GetType().GetMethod(method, Fields).Invoke(manager, args); }

        static string Choose(object manager, string field, float max, string other) {
            foreach (DictionaryEntry entry in (IDictionary)Field(manager, field)) {
                var clip = (AudioClip)entry.Value;
                if (clip != null && (string)entry.Key != other && clip.length > .24f && clip.length < max) return (string)entry.Key;
            }
            throw new InvalidOperationException("No fixture clip for " + field);
        }

        IEnumerator Start() {
            Application.runInBackground = true;
            AudioListener.volume = 0;
            yield return new WaitForSecondsRealtime(1.2f);
            object manager = SoundManager();
            var source = (AudioSource)Field(manager, "bgmPlayer");
            string first = Choose(manager, "bgmAudioClipsDic", 360, null);
            string second = Choose(manager, "bgmAudioClipsDic", 360, first);
            string effect = Choose(manager, "sfxAudioClipsDic", 1.3f, null);
            string voice = Choose(manager, "voiceAudioClipsDic", 1.3f, null);
            Call(manager, "PlayBGMSound", first, .10f);
            Call(manager, "PlaySFXSound", effect, .10f);
            Call(manager, "PlayVoiceLoopSound", voice, .10f);
            yield return new WaitForSecondsRealtime(.35f);
            if (source.loop && source.isPlaying) source.timeSamples = Math.Max(0, source.clip.samples - source.clip.frequency / 3);
            yield return new WaitForSecondsRealtime(1.6f);
            Call(manager, "PlaySFXSound", effect, .10f);
            Call(manager, "StopVoiceLoopSound");
            Call(manager, "PlayVoiceSound", voice, .10f);
            Call(manager, "PlayBGMSound", second, .10f);
            yield return new WaitForSecondsRealtime(2);
            Call(manager, "StopBGMSound");
            Directory.CreateDirectory(SaveRoot());
            File.WriteAllText(Path.Combine(SaveRoot(), "finished.txt"), "ok");
            Application.Quit();
        }
    }
}
