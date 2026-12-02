using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Reflection;
using System.Text;
using System.Text.Json;
using System.Threading;
using HarmonyLib;
using MelonLoader;
using UnityEngine;

[assembly: MelonInfo(typeof(Dglab.Yaku.Bridge), "DGLAB Unity IL2CPP Audio", "1.1.0", "DGLAB-RPG")]

namespace Dglab.Yaku {
    public sealed class Bridge : MelonMod {
        sealed class Playback {
            public AudioSource Source;
            public AudioClip Clip;
            public int SourceId, Id, Cycle, LastSample, ClipSamples, Frequency;
            public string Name, Kind;
            public bool OneShot;
            public double Due, BeginAt, LastAdvance;
        }

        static Bridge active;
        readonly List<Playback> playing = new List<Playback>();
        readonly Dictionary<string, List<(string Kind, int Duration)>> catalog = new(StringComparer.Ordinal);
        readonly BlockingCollection<string> messages = new(256);
        readonly string session = Guid.NewGuid().ToString("N");
        Thread sender;
        string root, token;
        Uri endpoint;
        int sequence, eventId;
        double nextScan;
#if YAKU_SMOKE
        Smoke smoke;
#endif

        public override void OnInitializeMelon() {
            root = Directory.GetParent(Application.dataPath).FullName;
            string config = Path.Combine(root, "Mods", "DGLAB-Yaku.config");
            if (!File.Exists(config)) return;
            string[] lines = File.ReadAllLines(config);
            if (lines.Length != 2 || !int.TryParse(lines[0], out int port) || port < 1024 || port > 65535 || lines[1].Length < 32) return;
            token = lines[1];
            endpoint = new Uri($"http://127.0.0.1:{port}/event");
            string indexPath = Path.Combine(root, "Mods", "DGLAB-Yaku-index.json");
            if (File.Exists(indexPath)) using (var index = JsonDocument.Parse(File.ReadAllBytes(indexPath))) {
                foreach (var item in index.RootElement.GetProperty("clips").EnumerateArray()) {
                    string name = item.GetProperty("name").GetString();
                    if (!catalog.TryGetValue(name, out var entries))
                        catalog[name] = entries = new List<(string, int)>();
                    entries.Add((item.GetProperty("kind").GetString(), item.GetProperty("durationMs").GetInt32()));
                }
            }

            active = this;
            int hooks = 0;
            hooks += Hook(nameof(AudioSource.Play), Type.EmptyTypes, nameof(AfterPlay));
            hooks += Hook(nameof(AudioSource.Play), new[] { typeof(ulong) }, nameof(AfterDelayedSamples));
            hooks += Hook(nameof(AudioSource.PlayDelayed), new[] { typeof(float) }, nameof(AfterDelayed));
            hooks += Hook(nameof(AudioSource.PlayScheduled), new[] { typeof(double) }, nameof(AfterScheduled));
            hooks += Hook(nameof(AudioSource.PlayOneShot), new[] { typeof(AudioClip), typeof(float) }, nameof(AfterOneShot));
            hooks += Hook(nameof(AudioSource.Stop), Type.EmptyTypes, nameof(AfterStop));
            hooks += Hook(nameof(AudioSource.Pause), Type.EmptyTypes, nameof(AfterStop));
            hooks += Hook(nameof(AudioSource.UnPause), Type.EmptyTypes, nameof(AfterPlay));
            sender = new Thread(SendMessages) { IsBackground = true, Name = "DGLAB local audio events" };
            sender.Start();
            LoggerInstance.Msg($"Audio bridge ready ({hooks} playback hooks).");
        }

        int Hook(string target, Type[] args, string callback) {
            MethodInfo method = AccessTools.DeclaredMethod(typeof(AudioSource), target, args);
            if (method == null) return 0;
            try {
                HarmonyInstance.Patch(method, postfix: new HarmonyMethod(AccessTools.DeclaredMethod(typeof(Bridge), callback)));
                return 1;
            } catch (Exception error) {
                LoggerInstance.Warning($"AudioSource.{target}: {error.GetType().Name}: {error.Message}");
                return 0;
            }
        }

        static void AfterPlay(AudioSource __instance) => Observe(__instance, __instance.clip, false, AudioSettings.dspTime);
        static void AfterDelayedSamples(AudioSource __instance, ulong __0) => Observe(__instance, __instance.clip, false, AudioSettings.dspTime + __0 / 44100.0);
        static void AfterDelayed(AudioSource __instance, float __0) => Observe(__instance, __instance.clip, false, AudioSettings.dspTime + Math.Max(0, __0));
        static void AfterScheduled(AudioSource __instance, double __0) => Observe(__instance, __instance.clip, false, Math.Max(AudioSettings.dspTime, __0));
        static void AfterOneShot(AudioSource __instance, AudioClip __0) => Observe(__instance, __0, true, AudioSettings.dspTime);
        static void AfterStop(AudioSource __instance) {
            if (active != null && __instance != null) active.EndSource(__instance.GetInstanceID(), true);
        }

        static void Observe(AudioSource source, AudioClip clip, bool oneShot, double at) {
            if (active == null || source == null) return;
            try { active.Begin(source, clip, oneShot, at); }
            catch (Exception error) { active.LoggerInstance.Warning($"Playback start: {error.Message}"); }
        }

        string Category(AudioSource source, AudioClip clip, bool oneShot) {
            if (catalog.TryGetValue(clip.name, out var entries)) {
                if (entries.All(x => x.Kind == entries[0].Kind)) return entries[0].Kind;
                double duration = 1000.0 * clip.length;
                var closest = entries.OrderBy(x => Math.Abs(x.Duration - duration)).ToList();
                if (closest.Where(x => Math.Abs(x.Duration - duration) <= Math.Abs(closest[0].Duration - duration) + 25)
                    .All(x => x.Kind == closest[0].Kind)) return closest[0].Kind;
            }
            var mixer = source.outputAudioMixerGroup;
            string category = mixer == null ? null : Hint(mixer.name);
            if (category != null) return category;
            for (var node = source.transform; node != null; node = node.parent)
                if ((category = Hint(node.name)) != null) return category;
            if ((category = Hint(clip.name)) != null) return category;
            if (oneShot) return "se";
            return source.loop ? "bgm" : "se";
        }

        static string Hint(string name) {
            name = name.ToLowerInvariant();
            if (name.Contains("voice") || name.Contains("dialogue")) return "voice";
            if (name.Contains("bgm") || name.Contains("music")) return "bgm";
            if (name.Contains("sfx") || name.Contains("effect")) return "se";
            return null;
        }

        void Begin(AudioSource source, AudioClip clip, bool oneShot, double at) {
            int sourceId = source.GetInstanceID();
            if (!oneShot) EndSource(sourceId, false);
            if (clip == null || !source.isActiveAndEnabled || string.IsNullOrEmpty(clip.name)) return;
            var play = new Playback {
                Source = source, SourceId = sourceId, Clip = clip, Id = ++sequence,
                Name = clip.name, Kind = Category(source, clip, oneShot), OneShot = oneShot,
                BeginAt = at, ClipSamples = clip.samples, Frequency = clip.frequency
            };
            playing.Add(play);
            if (at <= AudioSettings.dspTime) Start(play, AudioSettings.dspTime);
        }

        static double Rate(AudioSource source) => Math.Max(0.01, Math.Abs(source.pitch));

        void Start(Playback play, double now) {
            int sample = play.OneShot ? 0 : play.Source.timeSamples;
            play.LastSample = sample;
            play.LastAdvance = now;
            double duration = Math.Max(.001, (play.ClipSamples - (double)sample) / Math.Max(1, play.Frequency) / Rate(play.Source));
            play.Due = now + duration;
            Emit(play, "start", duration, !play.OneShot && play.Source.loop);
        }

        void EndSource(int sourceId, bool all) {
            for (int i = playing.Count - 1; i >= 0; i--) {
                var play = playing[i];
                if (play.SourceId == sourceId && (all || !play.OneShot)) End(i);
            }
        }

        void End(int index) {
            var play = playing[index];
            playing.RemoveAt(index);
            if (play.Due != 0) Emit(play, "stop", 0, false);
        }

        public override void OnUpdate() {
            if (active != this) return;
            try {
                UpdatePlayback(AudioSettings.dspTime);
#if YAKU_SMOKE
                if (smoke == null) smoke = new Smoke();
                smoke.Update();
#endif
            }
            catch (Exception error) { LoggerInstance.Warning($"Audio playback monitor: {error.Message}"); }
        }

        void UpdatePlayback(double now) {
            for (int i = playing.Count - 1; i >= 0; i--) {
                var play = playing[i];
                var source = play.Source;
                if (source == null || !source.isActiveAndEnabled || (!play.OneShot && source.clip != play.Clip)) {
                    End(i);
                    continue;
                }
                if (now < play.BeginAt) continue;
                if (play.Due == 0) Start(play, now);
                if (play.OneShot) {
                    if (now >= play.Due || (!source.isPlaying && now - play.BeginAt > .10)) End(i);
                    continue;
                }
                if (!source.isPlaying) {
                    if (now - play.BeginAt > .10) End(i);
                    continue;
                }
                int sample = source.timeSamples;
                if (source.loop && sample < play.LastSample) {
                    play.Cycle++;
                    Start(play, now);
                } else if (sample != play.LastSample) {
                    play.LastAdvance = now;
                } else if (!source.loop && now > play.Due && now - play.LastAdvance > .30) {
                    End(i);
                    continue;
                }
                play.LastSample = sample;
            }

            // Sources configured with Play On Awake can start without an AudioSource.Play call.
            if (now < nextScan) return;
            nextScan = now + .15;
            foreach (var source in UnityEngine.Object.FindObjectsOfType<AudioSource>()) {
                if (source == null || !source.isPlaying || source.clip == null) continue;
                int id = source.GetInstanceID();
                if (!playing.Any(x => x.SourceId == id && !x.OneShot)) Begin(source, source.clip, false, now);
            }
        }

        void Emit(Playback play, string action, double seconds, bool loop) {
            var message = new {
                source = "audio", game = Application.productName, bridgeVersion = "unity-il2cpp-1",
                gameRoot = root, token, session, eventId = ++eventId, playbackId = $"p{play.Id}",
                audioKind = play.Kind, audioName = play.Name, audioAction = action, loop,
                loopIndex = play.Cycle, durationMs = (int)Math.Clamp(Math.Ceiling(seconds * 1000), 0, 86400000)
            };
            if (!messages.TryAdd(JsonSerializer.Serialize(message))) LoggerInstance.Warning("Local audio event queue full.");
        }

        void SendMessages() {
            using var client = new HttpClient(new HttpClientHandler { UseProxy = false }) { Timeout = TimeSpan.FromMilliseconds(400) };
            foreach (string body in messages.GetConsumingEnumerable()) {
                try {
                    using var request = new StringContent(body, Encoding.UTF8, "application/json");
                    using var reply = client.PostAsync(endpoint, request).GetAwaiter().GetResult();
                } catch (HttpRequestException) { }
                catch (OperationCanceledException) { }
            }
        }

        public override void OnApplicationQuit() {
            if (active != this) return;
            while (playing.Count > 0) End(playing.Count - 1);
            active = null;
            messages.CompleteAdding();
            sender?.Join(600);
        }
    }
}
