param(
    [Parameter(Mandatory=$true)][string]$Game,
    [Parameter(Mandatory=$true)][string]$Compiler,
    [string]$Output = 'build/yaku-runtime/Dglab.Yaku.dll',
    [switch]$Smoke
)

$ErrorActionPreference = 'Stop'
$gameRoot = (Resolve-Path -LiteralPath $Game).Path
$compilerDll = (Resolve-Path -LiteralPath $Compiler).Path
$coreRuntime = & dotnet --list-runtimes | Where-Object { $_ -match '^Microsoft.NETCore.App 6\.' } | Select-Object -Last 1
if ($coreRuntime -notmatch '^Microsoft.NETCore.App (6\.\S+) \[(.+)\]$') {
    throw '.NET 6 Desktop Runtime x64 is required for the MelonLoader references.'
}
$framework = Join-Path $Matches[2] $Matches[1]
$references = @(
    'System.Private.CoreLib', 'System.Private.Uri', 'System.Runtime', 'System.Collections',
    'System.Collections.Concurrent', 'System.Linq', 'System.Memory', 'System.Net.Http',
    'System.Net.Primitives', 'System.Text.Json', 'System.Threading', 'System.Threading.Thread',
    'System.Runtime.InteropServices', 'netstandard'
) | ForEach-Object { '/r:' + (Join-Path $framework ($_ + '.dll')) }
$interop = @(
    'net6/MelonLoader.dll', 'net6/0Harmony.dll', 'net6/Il2CppInterop.Runtime.dll',
    'Il2CppAssemblies/UnityEngine.CoreModule.dll', 'Il2CppAssemblies/UnityEngine.AudioModule.dll',
    'Il2CppAssemblies/UnityEngine.AssetBundleModule.dll',
    'Il2CppAssemblies/Il2Cppmscorlib.dll'
) | ForEach-Object { '/r:' + (Join-Path (Join-Path $gameRoot MelonLoader) $_) }
$workspace = Split-Path $PSScriptRoot
$source = Join-Path $workspace 'plugin/YakuAudio/Bridge.cs'
$sources = @($source)
$mode = @()
if ($Smoke) {
    $mode = @('/define:YAKU_SMOKE')
    $sources += Join-Path $workspace 'tests/YakuSmoke.cs'
}
$outputPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
[void][IO.Directory]::CreateDirectory((Split-Path $outputPath))
& dotnet $compilerDll /nologo /noconfig /nostdlib+ /target:library /optimize+ "/out:$outputPath" @mode @references @interop @sources
if ($LASTEXITCODE) { exit $LASTEXITCODE }
