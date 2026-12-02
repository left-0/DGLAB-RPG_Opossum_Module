// Compiled only into the temporary smoke-test copy.
using System;
using System.Collections;
using System.IO;
using System.Reflection;
using UnityEngine;

namespace Dglab.Kurea {
    public sealed class Probe : MonoBehaviour {
        const BindingFlags Members=BindingFlags.Public|BindingFlags.NonPublic|BindingFlags.Instance;
        public static string SaveRoot() {return Directory.GetParent(Application.dataPath).FullName+"/probe-save";}
        static object Manager() {
            foreach(var assembly in AppDomain.CurrentDomain.GetAssemblies()) {
                var type=assembly.GetType("PCompany.Managers.AudioManager");
                if(type!=null)return FindFirstObjectByType(type);
            }
            return null;
        }
        static string ShortClip(object library,string field) {
            var map=(IDictionary)library.GetType().GetField(field,Members).GetValue(library);
            foreach(DictionaryEntry entry in map) {
                var clip=(AudioClip)entry.Value.GetType().GetField("Clip",Members).GetValue(entry.Value);
                if(clip!=null&&clip.length>.20f&&clip.length<1.4f)return (string)entry.Key;
            }
            throw new InvalidOperationException("No short clip for "+field);
        }
        static void Call(object manager,string method,string key) {
            manager.GetType().GetMethod(method,Members,null,new[]{typeof(string)},null).Invoke(manager,new object[]{key});
        }
        IEnumerator Start() {
            AudioListener.volume=0;
            yield return new WaitForSecondsRealtime(.7f);
            var manager=Manager();
            var library=manager.GetType().GetField("audioLibrary",Members).GetValue(manager);
            var music=(AudioSource)manager.GetType().GetField("musicSource",Members).GetValue(manager);
            var songs=(IDictionary)library.GetType().GetField("BGMDirectory",Members).GetValue(library);
            string song1=null,song2=null,clip1=null;
            foreach(DictionaryEntry entry in songs) {
                var clip=(AudioClip)entry.Value.GetType().GetField("Clip",Members).GetValue(entry.Value);
                if(clip==null)continue;
                if(song1==null){song1=(string)entry.Key;clip1=clip.name;}
                else if(clip.name!=clip1){song2=(string)entry.Key;break;}
            }
            var playMusic=manager.GetType().GetMethod("PlayRequestBackgroundMusic",Members,null,new[]{typeof(string),typeof(bool)},null);
            playMusic.Invoke(manager,new object[]{song1,false});
            string effect=ShortClip(library,"SFXDirectory"),voice=ShortClip(library,"VoiceDirectory");
            Call(manager,"PlayEffect2D",effect);
            yield return new WaitForSecondsRealtime(1.5f);
            Call(manager,"PlayEffect2D",effect);
            Call(manager,"PlayVoiceLoop",voice);
            if(music.isPlaying&&music.clip!=null&&music.loop)music.timeSamples=Math.Max(0,music.clip.samples-music.clip.frequency/3);
            yield return new WaitForSecondsRealtime(3.1f);
            playMusic.Invoke(manager,new object[]{song2,false});
            Call(manager,"StopVoice",voice);
            yield return new WaitForSecondsRealtime(.45f);
            Call(manager,"PlayVoiceOnce",voice);
            yield return new WaitForSecondsRealtime(1.6f);
            Directory.CreateDirectory(SaveRoot());
            File.WriteAllText(Path.Combine(SaveRoot(),"finished.txt"),"ok");
            Application.Quit();
        }
    }
}
