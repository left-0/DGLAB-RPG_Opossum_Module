using UnityEngine;
using MelonLoader;

namespace Dglab.Yaku {
    // Built only for the isolated game-copy integration test.
    sealed class Smoke {
        readonly double start = AudioSettings.dspTime;
        AudioSource music, effects, voice;
        AudioClip seClip, voiceClip, firstMusic, secondMusic;
        int step;
        double nextDiagnostic, playbackStarted;

        public Smoke() { Application.runInBackground = true; }

        static AudioSource Source(string name) {
            var host = new GameObject(name);
            UnityEngine.Object.DontDestroyOnLoad(host);
            var source = host.AddComponent<AudioSource>();
            source.playOnAwake = false;
            source.ignoreListenerPause = true;
            return source;
        }

        static AudioClip Clip(string name, float seconds) {
            var samples = new float[(int)(44100 * seconds)];
            for (int i = 0; i < samples.Length; i++) samples[i] = (float)(.001 * System.Math.Sin(i * .06));
            var clip = AudioClip.Create(name, samples.Length, 1, 44100, false);
            clip.SetData(samples, 0);
            return clip;
        }

        public void Update() {
            double t = AudioSettings.dspTime - start;
            if (step > 0 && t >= nextDiagnostic) {
                nextDiagnostic = t + .2;
                MelonLogger.Msg($"DGLAB probe step {step}, time {t:F3}; source {music.isActiveAndEnabled}/{music.isPlaying}/{music.timeSamples}; clip {music.clip?.name}");
            }
            if (step == 0 && t >= 19) {
                music = Source("DGLAB probe BGM");
                effects = Source("DGLAB probe SFX");
                voice = Source("DGLAB probe Voice");
                seClip = Clip("DGLAB_Probe_SE", .8f);
                voiceClip = Clip("DGLAB_Probe_Voice", 4);
                firstMusic = Clip("DGLAB_Probe_Loop", .55f);
                secondMusic = Clip("DGLAB_Probe_Replacement", 4);
                effects.PlayOneShot(seClip);
                voice.clip = voiceClip;
                voice.Play();
                music.loop = true;
                music.clip = firstMusic;
                music.Play();
                step++;
                playbackStarted = t;
                nextDiagnostic = t + .2;
            } else if (step == 1 && t >= playbackStarted + .3) {
                effects.PlayOneShot(seClip, .5f);
                voice.Play();
                step++;
            } else if (step == 2 && t >= playbackStarted + 2.2) {
                music.clip = secondMusic;
                music.Play();
                voice.Stop();
                MelonLogger.Msg($"DGLAB probe switched to {music.clip?.name} ({music.isActiveAndEnabled}/{music.isPlaying})");
                step++;
            } else if (step == 3 && t >= playbackStarted + 3.1) {
                music.Stop();
                step++;
            } else if (step == 4 && t >= playbackStarted + 3.7) {
                Application.Quit(0);
                step++;
            }
        }
    }
}
