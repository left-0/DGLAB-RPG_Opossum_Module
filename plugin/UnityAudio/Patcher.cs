using System;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

static class UnityAudioPatcher {
    static MethodReference Wrapper(ModuleDefinition target, TypeDefinition bridge, string name, int count) {
        return target.ImportReference(bridge.Methods.Single(m => m.Name == name && m.Parameters.Count == count));
    }

    static string Hint(MethodDefinition method) {
        // Use a method's own name first, then the containing type for dedicated players.
        foreach (string value in new[] { method.Name, method.DeclaringType.Name }) {
            string text = value.ToLowerInvariant();
            if (text.Contains("voice") || text.Contains("dialogue")) return "voice";
            if (text.Contains("music") || text.Contains("bgm")) return "bgm";
            if (text.Contains("sfx") || text.Contains("effect") || text.StartsWith("playse") || text.Contains("loopablese")) return "se";
        }
        return "";
    }

    static int Main(string[] args) {
        try {
            if (args.Length != 3 && !(args.Length == 4 && args[3] == "--smoke"))
                throw new ArgumentException("input, bridge, output [, --smoke]");
            var resolver = new DefaultAssemblyResolver();
            resolver.AddSearchDirectory(Environment.CurrentDirectory);
            resolver.AddSearchDirectory(Path.GetDirectoryName(Path.GetFullPath(args[0])));
            using (resolver)
            using (var target = ModuleDefinition.ReadModule(args[0], new ReaderParameters { AssemblyResolver = resolver }))
            using (var helper = ModuleDefinition.ReadModule(args[1])) {
                if (target.AssemblyReferences.Any(r => r.Name == helper.Assembly.Name.Name))
                    throw new InvalidOperationException("Already instrumented");
                if (target.Assembly.Name.HasPublicKey)
                    throw new InvalidOperationException("Signed game assembly needs a dedicated adapter");
                var bridge = helper.GetType("Dglab.Kurea.Bridge");
                int starts = 0, stops = 0, scheduled = 0;
                foreach (var type in target.GetTypes()) foreach (var method in type.Methods.Where(m => m.HasBody)) {
                    var il = method.Body.GetILProcessor();
                    bool inserted = false;
                    foreach (var original in method.Body.Instructions.ToArray()) {
                        var call = original.Operand as MethodReference;
                        if (args.Length == 4 && call != null && call.FullName == "System.String UnityEngine.Application::get_persistentDataPath()") {
                            original.OpCode = OpCodes.Call;
                            original.Operand = Wrapper(target, helper.GetType("Dglab.Kurea.Probe"), "SaveRoot", 0);
                            continue;
                        }
                        if (call == null || call.DeclaringType.FullName != "UnityEngine.AudioSource" ||
                            (original.OpCode != OpCodes.Call && original.OpCode != OpCodes.Callvirt)) continue;
                        int count = call.Parameters.Count;
                        if (count == 0 && (call.Name == "Stop" || call.Name == "Pause")) {
                            original.OpCode = OpCodes.Call;
                            original.Operand = Wrapper(target, bridge, call.Name, 1);
                            ++stops;
                            continue;
                        }
                        string wrapper = null;
                        if (count == 0 && call.Name == "Play") { wrapper = "PlaySound"; ++starts; }
                        else if (count == 1 && call.Name == "PlayScheduled" && call.Parameters[0].ParameterType.FullName == "System.Double") {
                            wrapper = "PlayScheduledSound"; ++starts; ++scheduled;
                        }
                        else if (count == 0 && call.Name == "UnPause") wrapper = "UnPause";
                        else if (call.Name == "PlayOneShot" && (count == 1 || count == 2)) {
                            wrapper = "PlayCategorized"; ++starts;
                        }
                        if (wrapper == null) continue;
                        original.OpCode = OpCodes.Ldstr;
                        original.Operand = Hint(method);
                        il.InsertAfter(original, il.Create(OpCodes.Call, Wrapper(target, bridge, wrapper, count + 2)));
                        method.Body.MaxStackSize += 1;
                        inserted = true;
                    }
                    // New IL can take a short branch target beyond its signed-byte range.
                    if (inserted) foreach (var instruction in method.Body.Instructions) ExpandBranch(instruction);
                }
                if (starts == 0) throw new InvalidOperationException("No supported AudioSource playback calls in " + Path.GetFileName(args[0]));
                target.Write(args[2]);
                Console.WriteLine("starts={0};stops={1};scheduled={2}", starts, stops, scheduled);
                return 0;
            }
        } catch (Exception error) { Console.Error.WriteLine(error.Message); return 1; }
    }

    static void ExpandBranch(Instruction instruction) {
        if (instruction.OpCode.OperandType != OperandType.ShortInlineBrTarget) return;
        switch (instruction.OpCode.Code) {
            case Code.Br_S: instruction.OpCode = OpCodes.Br; break;
            case Code.Brfalse_S: instruction.OpCode = OpCodes.Brfalse; break;
            case Code.Brtrue_S: instruction.OpCode = OpCodes.Brtrue; break;
            case Code.Beq_S: instruction.OpCode = OpCodes.Beq; break;
            case Code.Bge_S: instruction.OpCode = OpCodes.Bge; break;
            case Code.Bge_Un_S: instruction.OpCode = OpCodes.Bge_Un; break;
            case Code.Bgt_S: instruction.OpCode = OpCodes.Bgt; break;
            case Code.Bgt_Un_S: instruction.OpCode = OpCodes.Bgt_Un; break;
            case Code.Ble_S: instruction.OpCode = OpCodes.Ble; break;
            case Code.Ble_Un_S: instruction.OpCode = OpCodes.Ble_Un; break;
            case Code.Blt_S: instruction.OpCode = OpCodes.Blt; break;
            case Code.Blt_Un_S: instruction.OpCode = OpCodes.Blt_Un; break;
            case Code.Bne_Un_S: instruction.OpCode = OpCodes.Bne_Un; break;
            case Code.Leave_S: instruction.OpCode = OpCodes.Leave; break;
        }
    }
}
