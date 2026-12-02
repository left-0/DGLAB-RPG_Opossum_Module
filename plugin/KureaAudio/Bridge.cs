using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Text;
using System.Threading;
using UnityEngine;

namespace Dglab.Kurea {
    public sealed class Bridge : MonoBehaviour {
        sealed class Playback {
            public AudioSource Source;
            public AudioClip Clip;
            public string Kind, Name, Id;
            public bool OneShot, Announced;
            public double EndAt, StartedAt;
            public int LastSample, Cycle;
        }
        static Bridge instance;
        static bool disabled;
        readonly List<Playback> active=new List<Playback>();
        readonly Queue<string> queue=new Queue<string>();
        readonly string session=Guid.NewGuid().ToString("N");
        int sequence, eventId, port;
        string token, root;
        bool sending, closing;

#if UNITY_MONO
        const string ConfigName = "DGLAB-UnityAudio.config", Version = "unity-mono-2";
        static string GameName { get { return Application.productName; } }

        static string Detect(string text) {
            if (string.IsNullOrEmpty(text)) return null;
            text = text.ToLowerInvariant();
            if (text.Contains("voice") || text.Contains("dialogue")) return "voice";
            if (text.Contains("music") || text.Contains("bgm")) return "bgm";
            if (text.Contains("ambience")) return "bgs";
            if (text.Contains("effect") || text.Contains("sfx") || text=="se" || text.StartsWith("se(") || text.StartsWith("se_")) return "se";
            if (text.Length>4 && text[4]=='_' && (text[0]=='l' || text[0]=='p') &&
                char.IsDigit(text[1]) && char.IsDigit(text[2]) && char.IsDigit(text[3])) return "voice";
            if (text.Length>2 && char.IsDigit(text[0]) && text[1]=='p' && (text[2]=='_' || text[2]==' ')) return "bgm";
            return null;
        }

        static string Kind(AudioSource source, AudioClip clip, string hint, bool oneShot) {
            var mixer = source.outputAudioMixerGroup;
            if (!string.IsNullOrEmpty(hint)) return hint;
            string group = mixer == null ? null : Detect(mixer.name);
            for (var node=source.transform; node!=null && group==null; node=node.parent) group=Detect(node.name);
            return group ?? (clip == null ? null : Detect(clip.name)) ?? (!oneShot && source.loop ? "bgm" : "se");
        }

        public static void PlaySound(AudioSource source, string hint) {
            source.Play(); Observe(source, source.clip, Kind(source, source.clip, hint, false), false);
        }
        public static void PlayScheduledSound(AudioSource source, double start, string hint) {
            source.PlayScheduled(start);
            Observe(source, source.clip, Kind(source, source.clip, hint, false), false, start);
        }
        public static void PlayCategorized(AudioSource source, AudioClip clip, string hint) {
            source.PlayOneShot(clip); Observe(source, clip, Kind(source, clip, hint, true), true);
        }
        public static void PlayCategorized(AudioSource source, AudioClip clip, float scale, string hint) {
            source.PlayOneShot(clip, scale); Observe(source, clip, Kind(source, clip, hint, true), true);
        }
        public static void Pause(AudioSource source) {
            source.Pause();
            try { if (instance != null) instance.EndSource(source, true); } catch (Exception error) { Log(error); }
        }
        public static void UnPause(AudioSource source, string hint) {
            source.UnPause();
            if (source.isPlaying) Observe(source, source.clip, Kind(source, source.clip, hint, false), false);
        }
#else
        const string ConfigName = "DGLAB-Kurea.config", Version = "kurea-1";
        const string GameName = "Kurea Struggle";
#endif

        public static void PlayMusic(AudioSource source) { source.Play(); Observe(source,source.clip,"bgm",false); }
        public static void PlayEffect(AudioSource source,bool voice) { source.Play(); Observe(source,source.clip,voice?"voice":"se",false); }
        public static void PlayOneShot(AudioSource source, AudioClip clip) {
            source.PlayOneShot(clip); Observe(source,clip,"se",true);
        }
        public static void PlayOneShot(AudioSource source, AudioClip clip, float scale) {
            source.PlayOneShot(clip,scale); Observe(source,clip,"se",true);
        }
        public static void Stop(AudioSource source) {
            source.Stop();
            try { if(instance!=null)instance.EndSource(source,true); } catch(Exception error) { Log(error); }
        }
        static void Log(Exception error) { Debug.LogWarning("[DGLAB Audio] "+error.GetType().Name); }
        static void Observe(AudioSource source,AudioClip clip,string kind,bool oneShot,double scheduled=0) {
            try {
                if(disabled||source==null||clip==null||!source.isActiveAndEnabled||string.IsNullOrWhiteSpace(clip.name))return;
                if(instance==null) {
                    string config=Path.Combine(Application.dataPath,"Managed/"+ConfigName);
                    if(!File.Exists(config)) {disabled=true;return;}
                    string[] lines=File.ReadAllLines(config);
                    int value;
                    if(lines.Length!=2||!int.TryParse(lines[0],out value)||value<1024||value>65535||lines[1].Length<32) {disabled=true;return;}
                    var host=new GameObject("DGLAB Audio");
                    DontDestroyOnLoad(host);
                    instance=host.AddComponent<Bridge>();
                    instance.port=value;instance.token=lines[1];instance.root=Directory.GetParent(Application.dataPath).FullName;
#if KUREA_SMOKE || MG_SMOKE || SINGLE_SMOKE
                    host.AddComponent<Probe>();
#endif
                }
                instance.Begin(source,clip,kind,oneShot,scheduled);
            } catch(Exception error) { Log(error); }
        }
        static double Rate(AudioSource source) { return Math.Max(.01,Math.Abs(source.pitch)); }
        void Begin(AudioSource source,AudioClip clip,string kind,bool oneShot,double scheduled) {
            if(closing)return;
            if(!oneShot)EndSource(source,false);
            double now=AudioSettings.dspTime;
            var p=new Playback {Source=source,Clip=clip,Kind=kind,Name=clip.name,Id="p"+(++sequence),OneShot=oneShot,
                StartedAt=Math.Max(now,scheduled)};
            active.Add(p);
            if(p.StartedAt<=now) Announce(p,now);
        }
        void Announce(Playback p,double now) {
            p.LastSample=p.OneShot?0:p.Source.timeSamples;
            var duration=Math.Max(.001,(p.Clip.length-(double)p.LastSample/p.Clip.frequency)/Rate(p.Source));
            p.EndAt=now+duration;
            p.Announced=true;
            Send(p,"start",duration,!p.OneShot&&p.Source.loop);
        }
        void EndSource(AudioSource source,bool all) {
            for(int i=active.Count-1;i>=0;i--)
                if(active[i].Source==source&&(all||!active[i].OneShot))End(i);
        }
        void End(int index) {
            var p=active[index];active.RemoveAt(index);if(p.Announced)Send(p,"stop",0,false);
        }
        void Update() {
            try {
                double now=AudioSettings.dspTime;
                for(int i=active.Count-1;i>=0;i--) {
                    var p=active[i];var source=p.Source;
                    if(source==null||!source.isActiveAndEnabled) { End(i);continue; }
                    if(p.OneShot) { if(now>=p.EndAt)End(i);continue; }
                    if(source.clip!=p.Clip||(!source.isPlaying&&now-p.StartedAt>.08)) {End(i);continue;}
                    if(!p.Announced) {
                        if(now>=p.StartedAt&&source.isPlaying)Announce(p,now);
                        continue;
                    }
                    if(!source.isPlaying)continue;
                    int sample=source.timeSamples;
                    if(source.loop&&sample<p.LastSample) {
                        p.Cycle++;
                        p.LastSample=sample;
                        Send(p,"start",Math.Max(.001,(p.Clip.length-(double)sample/p.Clip.frequency)/Rate(source)),true);
                    }
                    p.LastSample=sample;
                }
            } catch(Exception error) { Log(error); }
        }
        static string Quote(string value) {
            var result=new StringBuilder("\"");
            foreach(char c in value) {
                if(c=='\\'||c=='\"')result.Append('\\').Append(c);
                else if(c<32)result.Append("\\u").Append(((int)c).ToString("x4"));
                else result.Append(c);
            }
            return result.Append('"').ToString();
        }
        void Send(Playback p,string action,double duration,bool loop) {
            int ms=(int)Math.Min(86400000,Math.Max(0,Math.Ceiling(duration*1000)));
            var json="{\"source\":\"audio\",\"game\":"+Quote(GameName)+",\"bridgeVersion\":\""+Version+"\",\"gameRoot\":"+Quote(root)+",\"token\":"+Quote(token)+
                ",\"session\":"+Quote(session)+",\"eventId\":"+(++eventId)+",\"audioKind\":"+Quote(p.Kind)+",\"audioName\":"+Quote(p.Name)+
                ",\"playbackId\":"+Quote(p.Id)+",\"audioAction\":"+Quote(action)+",\"loopIndex\":"+p.Cycle+",\"loop\":"+(loop?"true":"false")+",\"durationMs\":"+ms+
                (action=="start"?",\"offset\":"+((double)p.LastSample/p.Clip.frequency).ToString("R",System.Globalization.CultureInfo.InvariantCulture)+
                    ",\"pitch\":"+Rate(p.Source).ToString("R",System.Globalization.CultureInfo.InvariantCulture):"")+"}";
            lock(queue) {
                if(queue.Count>=256)queue.Dequeue();
                queue.Enqueue(json);
                if(!sending) {sending=true;ThreadPool.QueueUserWorkItem(Transmit);}
            }
        }
        void Transmit(object ignored) {
            while(true) {
                string json;
                lock(queue) {
                    if(queue.Count==0) {sending=false;Monitor.PulseAll(queue);return;}
                    json=queue.Dequeue();
                }
                try {
                    var req=(HttpWebRequest)WebRequest.Create("http://127.0.0.1:"+port+"/event");
                    req.Proxy=null;req.Method="POST";req.ContentType="application/json";req.Timeout=250;req.ReadWriteTimeout=250;
                    byte[] bytes=Encoding.UTF8.GetBytes(json);req.ContentLength=bytes.Length;
                    using(var stream=req.GetRequestStream())stream.Write(bytes,0,bytes.Length);
                    using(var reply=req.GetResponse()) {}
                } catch(WebException) {} catch(Exception) {}
            }
        }
        void OnApplicationQuit() {
            closing=true;
            for(int i=active.Count-1;i>=0;i--)End(i);
            lock(queue) {if(sending)Monitor.Wait(queue,400);}
        }
    }
}
