using System;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

static class KureaPatcher {
    static bool IsAudio(MethodReference method) {return method!=null&&method.DeclaringType.FullName=="UnityEngine.AudioSource";}
    static MethodReference Wrapper(ModuleDefinition game,TypeDefinition bridge,string name,int parameters) {
        return game.ImportReference(bridge.Methods.Single(m=>m.Name==name&&m.Parameters.Count==parameters));
    }
    static void Replace(Instruction operation,MethodReference target) {operation.OpCode=OpCodes.Call;operation.Operand=target;}
    static int Main(string[] args) {
        try {
            if(args.Length!=3&&args.Length!=4&&args.Length!=5)throw new ArgumentException("input, bridge, output [, smoke | --refs directory]");
            bool smoke=args.Length==4&&args[3]=="--smoke";
            using(var resolver=new DefaultAssemblyResolver())
            using(var game=ModuleDefinition.ReadModule(args[0],new ReaderParameters {AssemblyResolver=resolver}))
            using(var helper=ModuleDefinition.ReadModule(args[1])) {
                resolver.AddSearchDirectory(Path.GetDirectoryName(Path.GetFullPath(args[0])));
                if(args.Length==5&&args[3]=="--refs")resolver.AddSearchDirectory(args[4]);
                var manager=game.GetType("PCompany.Managers.AudioManager");
                if(manager==null||game.AssemblyReferences.Any(reference=>reference.Name=="Dglab.Kurea"))throw new InvalidOperationException("Unsupported game assembly or already patched");
                var voiceList=manager.Fields.Single(f=>f.Name=="voiceSourceList");
                var bridge=helper.GetType("Dglab.Kurea.Bridge");
                int effect=0,bgm=0,shot=0,stop=0,paths=0;
                foreach(var type in game.GetTypes())foreach(var method in type.Methods.Where(m=>m.HasBody)) {
                    var body=method.Body;
                    foreach(var instruction in body.Instructions.ToArray()) {
                        if(smoke&&type.FullName=="PCompany.Utils.WindowsSingleInstanceGuard"&&
                            (instruction.Operand as string)==@"Local\KureaStruggle.SingleInstance")
                            instruction.Operand=@"Local\DGLAB.Kurea.Smoke."+Guid.NewGuid().ToString("N");
                        var call=instruction.Operand as MethodReference;
                        if(smoke&&call!=null&&call.FullName=="System.String UnityEngine.Application::get_persistentDataPath()") {
                            Replace(instruction,Wrapper(game,helper.GetType("Dglab.Kurea.Probe"),"SaveRoot",0));paths++;continue;
                        }
                        if(!IsAudio(call))continue;
                        if(call.Name=="Play"&&call.Parameters.Count==0&&type==manager&&method.Name=="PlayEffect") {
                            // Check the source pool against voiceSourceList while preserving the original Play call.
                            var processor=body.GetILProcessor();
                            processor.InsertBefore(instruction,processor.Create(OpCodes.Ldarg_2));
                            processor.InsertBefore(instruction,processor.Create(OpCodes.Ldarg_0));
                            processor.InsertBefore(instruction,processor.Create(OpCodes.Ldfld,voiceList));
                            processor.InsertBefore(instruction,processor.Create(OpCodes.Ceq));
                            body.MaxStackSize+=2;
                            Replace(instruction,Wrapper(game,bridge,"PlayEffect",2));effect++;
                        } else if(call.Name=="Play"&&call.Parameters.Count==0&&
                            ((type==manager&&method.Name=="HandleMusicQueue")||(type.DeclaringType==manager&&type.Name.StartsWith("<CrossFadeMusic>")))) {
                            Replace(instruction,Wrapper(game,bridge,"PlayMusic",1));bgm++;
                        } else if(call.Name=="Stop"&&call.Parameters.Count==0&&(type==manager||type.DeclaringType==manager)) {
                            Replace(instruction,Wrapper(game,bridge,"Stop",1));stop++;
                        } else if(call.Name=="PlayOneShot") {
                            Replace(instruction,Wrapper(game,bridge,"PlayOneShot",call.Parameters.Count+1));shot++;
                        }
                    }
                }
                if(effect!=1||bgm!=2||stop!=4||shot!=1||(smoke&&paths<1))throw new InvalidOperationException("Audio call sites do not match: "+effect+","+bgm+","+stop+","+shot);
                game.Write(args[2]);
                Console.WriteLine("effect={0};bgm={1};stop={2};oneShot={3};isolatedPaths={4}",effect,bgm,stop,shot,paths);
            }
            return 0;
        } catch(Exception error) {Console.Error.WriteLine(error.ToString());return 1;}
    }
}
