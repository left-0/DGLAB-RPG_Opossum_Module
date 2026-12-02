param(
    [Parameter(Mandatory=$true)][string]$Zig,
    [string]$Output = 'build/heal-audio-runtime/dglab-heal-audio.dll'
)

$ErrorActionPreference = 'Stop'
$compiler = (Resolve-Path -LiteralPath $Zig).Path
$module = Join-Path (Split-Path $PSScriptRoot) 'plugin/HealAudio'
$target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
[void][IO.Directory]::CreateDirectory((Split-Path $target))
& $compiler cc -target x86_64-windows-gnu -shared -O2 -s -o $target (Join-Path $module 'decrypt_audio.c') (Join-Path $module 'third_party/twofish.c')
exit $LASTEXITCODE
